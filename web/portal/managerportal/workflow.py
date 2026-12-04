"""The Change Request & Approval Center: submitting, answering and every admin action.

* The original submission is never changed or deleted (the database refuses it too).
* Every step adds a line to the timeline (rows are only added).
* "Approved" means the admin agrees. "Completed" is possible only after the admin wrote down that the change was made
  and ticked that it was checked.
Nothing here changes publishers, numbers or payouts: the admin makes the real change in the usual pages or in Ringba.
"""
import json
import re
import secrets
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

import audit  # main project
import db  # main project

from . import attachments, forms, notices, paudit, prefs, store  # noqa: E402

REFERENCE = re.compile(r"^REQ-[0-9]{4}-[0-9]{6,12}$")
NOTE_MAX = 4000
PER_PAGE = 50

STATUSES = {"submitted": "New", "needs_info": "Needs information", "approved": "Approved – in progress",
            "completed": "Completed", "declined": "Declined", "cancelled": "Cancelled"}
STATUS_COLOUR = {"submitted": "info", "needs_info": "warn", "approved": "warn", "completed": "ok", "declined": "bad",
                 "cancelled": "gray"}
OPEN = ("submitted", "needs_info", "approved")

# action -> statuses in which it is allowed
ALLOWED = {
    "approve": ("submitted", "needs_info"),
    "decline": ("submitted", "needs_info"),
    "need_info": ("submitted", "needs_info"),
    "amend": ("submitted", "needs_info", "approved"),
    "execute": ("approved",),
    "complete": ("approved",),
    "cancel": ("submitted", "needs_info", "approved"),
    "reopen": ("completed", "declined", "cancelled"),
    "respond": tuple(STATUSES),
    "note": tuple(STATUSES),
}

EVENTS = {"submitted": "Request sent", "reply": "Answer from the manager", "approved": "Approved",
          "declined": "Declined", "info_requested": "More information asked", "amended": "Changed by the admin team",
          "response": "Message", "internal_note": "Internal note", "executed": "Work recorded",
          "execution_summary": "Update on the work", "completed": "Completed", "cancelled": "Cancelled",
          "reopened": "Opened again"}


MAX_REQUESTS_PER_DAY = 30


# Steps that are only news inside the portal. The manager gets an e-mail for the final answer or when an answer is needed
# (declined, more information, completed, cancelled, reopened, a message), not for every step on the way.
IN_APP_ONLY = ("approve", "amend", "execute")


class Problem(ValueError):
    """Something the person can fix; the text is shown to them."""


def _json(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def _message(value, needed="", limit=NOTE_MAX):
    text = forms.text_value(value)
    if needed and not text:
        raise Problem(needed)
    if len(text) > limit:
        raise Problem(f"A message can have at most {limit} characters.")
    return text


def _event(t, request_id, kind, before, after, actor_type, actor_name, account_id=None, visible=True, message=None, data=None,
           now=None):
    return t.q1("INSERT INTO manager_request_events (request_id, event_type, from_status, to_status, actor_type, actor_name, "
                "actor_account_id, visibility, message, data, created_at) VALUES (:r,:k,:f,:to,:at,:an,:a,:v,:m,"
                "CAST(:d AS jsonb),:now) RETURNING id",
                r=request_id, k=kind, f=before, to=after, at=actor_type, an=actor_name[:200], a=account_id,
                v="manager" if visible else "internal", m=message or None, d=_json(data or {}), now=now or db.now_utc())["id"]


# ------------------------------------------------------------------ categories a manager may use
def categories_for(manager):
    """Switched-on categories this manager may use, without any category whose wording mentions a buyer."""
    rows = store.q("SELECT c.* FROM manager_request_categories c WHERE c.enabled AND (c.audience = 'all' OR EXISTS "
                   "(SELECT 1 FROM manager_category_access x WHERE x.category_id = c.id AND x.account_id = :a)) "
                   "ORDER BY c.sort_order, LOWER(c.name), c.id", a=manager.account_id)
    out = []
    for c in rows:
        if c["attachment"] == "required" and not manager.has("requests_attach"):
            continue
        if not manager.guard.contains(category_words(c)):
            out.append(c)
    return out


def category_words(category):
    """Every text of a category that a manager reads."""
    parts = [category["name"], category.get("description") or ""]
    for f in category["fields"]:
        parts += [f.get("label", ""), f.get("help", ""), f.get("key", "")] + list(f.get("options", []))
    return " | ".join(str(p) for p in parts)


def attachment_rule(manager, category_attachment):
    """'none', 'optional' or 'required' for this manager."""
    return category_attachment if manager.has("requests_attach") else "none"


# ------------------------------------------------------------------ manager: submit and answer
def new_token():
    return secrets.token_urlsafe(24)


def _by_token(t, token, account_id):
    row = t.q1("SELECT reference, account_id FROM manager_requests WHERE submit_token=:t", t=token)
    if not row:
        return None
    if row["account_id"] != account_id:
        raise Problem("Start the request again.")
    return row["reference"]


def submit(manager, category, publisher_id, did_id, values, note, files, token, address):
    """Saves a checked request. Returns (reference, ids of new notices). Sending the same form twice saves it once."""
    note = _message(note, "Write a short note that explains your request.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,60}", token or ""):
        raise Problem("Start the request again.")
    if category["publisher_required"] and not publisher_id:
        raise Problem("Choose a publisher.")
    if category["did_required"] and not did_id:
        raise Problem("Choose a DID.")
    if publisher_id and publisher_id not in manager.scope:
        raise Problem("This publisher is not assigned to you.")
    if did_id and not publisher_id:
        raise Problem("Choose the publisher of the DID.")
    rule = attachment_rule(manager, category["attachment"])
    if files and rule == "none":
        raise Problem("Files cannot be attached to this request.")
    try:
        with store.tx() as t:
            done = _by_token(t, token, manager.account_id)
            if done:
                return done, []
            if rule == "required" and not files:
                raise Problem("This kind of request needs an attached file.")
            sent = t.q1("SELECT COUNT(*) AS n FROM manager_requests WHERE account_id=:a AND created_at > :since",
                        a=manager.account_id, since=db.now_utc() - timedelta(days=1))["n"]
            if sent >= MAX_REQUESTS_PER_DAY:
                raise Problem("Too many requests were sent today. Please wait until tomorrow, or write to the admin.")
            publisher = number = None
            if publisher_id:
                publisher = t.q1("SELECT p.name FROM publisher_managers pm JOIN publishers p ON p.id = pm.publisher_id "
                                 "WHERE pm.manager_id=:m AND pm.publisher_id=:p FOR SHARE OF pm",
                                 m=manager.manager_id, p=publisher_id)
                if not publisher:
                    raise Problem("This publisher is not assigned to you.")
            if did_id:
                number = t.q1("SELECT number FROM dids WHERE id=:d AND publisher_id=:p", d=did_id, p=publisher_id)
                if not number:
                    raise Problem("This DID does not belong to the chosen publisher.")
            now = db.now_utc()
            request_id = t.q1("SELECT nextval('manager_request_number') AS n")["n"]
            reference = f"REQ-{now.astimezone(prefs.zone()).year}-{request_id:06d}"
            snapshot = {k: category[k] for k in ("name", "description", "fields", "publisher_required", "did_required",
                                                 "attachment", "version")}
            t.x("INSERT INTO manager_requests (id, reference, submit_token, account_id, manager_id, manager_name, manager_email, "
                "publisher_id, publisher_name, did_id, did_number, category_id, category_name, category_snapshot, "
                "original_values, original_note, status, current_values, created_at, updated_at) VALUES "
                "(:id,:ref,:tok,:a,:m,:mn,:me,:p,:pn,:d,:dn,:c,:cn,CAST(:snap AS jsonb),CAST(:val AS jsonb),:note,"
                "'submitted',CAST(:val AS jsonb),:now,:now)",
                id=request_id, ref=reference, tok=token, a=manager.account_id, m=manager.manager_id, mn=manager.name,
                me=manager.email, p=publisher_id, pn=publisher["name"] if publisher else None, d=did_id,
                dn=number["number"] if number else None, c=category["id"], cn=category["name"], snap=_json(snapshot),
                val=_json(values), note=note, now=now)
            event = _event(t, request_id, "submitted", None, "submitted", "manager", manager.name, manager.account_id,
                           message=note, data={"files": [f.name for f in files]}, now=now)
            attachments.save(t, request_id, event, manager.account_id, files, now)
            paudit.write(t, "request_submitted", "manager", manager.email, account_id=manager.account_id, target=reference,
                         new=category["name"], detail=f"{len(files)} file(s)", address=address)
            notice = notices.create(t, "admin", None, request_id, event, f"Request {reference}: new",
                                    f"New request from a manager ({reference}).")
    except IntegrityError:
        with store.tx() as t:
            done = _by_token(t, token, manager.account_id)
        if done:
            return done, []
        raise
    except attachments.Problem as e:
        raise Problem(str(e)) from None
    audit.log("manager_request_submitted", "manager_request", reference, who=f"manager: {manager.email}",
              detail="affiliate portal")
    return reference, [notice]


_MANAGER_VISIBLE = ("account_id = :a AND (publisher_id IS NULL OR publisher_id = ANY(CAST(:scope AS int[])))")


def visible(manager, reference):
    """The manager's own request, as long as its publisher is still assigned to them. Otherwise None."""
    if not REFERENCE.match(reference or ""):
        return None
    return store.q1(f"SELECT * FROM manager_requests WHERE reference=:r AND {_MANAGER_VISIBLE}",
                    r=reference, a=manager.account_id, scope=manager.scope)


def manager_list(manager, status, limit, offset):
    where, values = _MANAGER_VISIBLE, {"a": manager.account_id, "scope": manager.scope}
    if status == "open":
        where += " AND status IN ('submitted','needs_info','approved')"
    elif status in STATUSES:
        where += " AND status = :st"
        values["st"] = status
    total = store.q1(f"SELECT COUNT(*) AS n FROM manager_requests WHERE {where}", **values)["n"]
    rows = store.q(f"SELECT reference, category_id, category_name, publisher_id, publisher_name, did_number, status, "
                   f"created_at, updated_at FROM manager_requests WHERE {where} ORDER BY id DESC LIMIT :limit OFFSET :offset",
                   limit=limit, offset=offset, **values)
    return total, rows


def manager_counts(manager):
    row = store.q1(f"SELECT COUNT(*) FILTER (WHERE status IN ('submitted','needs_info','approved')) AS open, "
                   f"COUNT(*) FILTER (WHERE status = 'needs_info') AS needs_info FROM manager_requests WHERE {_MANAGER_VISIBLE}",
                   a=manager.account_id, scope=manager.scope)
    return {"open": row["open"], "needs_info": row["needs_info"]}


def reply(manager, reference, version, message, files, address):
    """The manager's answer to 'we need more information'."""
    message = _message(message, "Write your answer.")
    if files and not manager.has("requests_attach"):
        raise Problem("Your login cannot attach files.")
    try:
        with store.tx() as t:
            row = t.q1(f"SELECT * FROM manager_requests WHERE reference=:r AND {_MANAGER_VISIBLE} FOR UPDATE",
                       r=reference, a=manager.account_id, scope=manager.scope)
            if not row:
                raise Problem("This request is not available.")
            if row["status"] != "needs_info" or str(row["version"]) != str(version):
                raise Problem("This request changed meanwhile (or your answer was already saved). Look at it again.")
            now = db.now_utc()
            t.x("UPDATE manager_requests SET status='submitted', version=version+1, updated_at=:at WHERE id=:i",
                at=now, i=row["id"])
            event = _event(t, row["id"], "reply", "needs_info", "submitted", "manager", manager.name, manager.account_id,
                           message=message, data={"files": [f.name for f in files]}, now=now)
            attachments.save(t, row["id"], event, manager.account_id, files, now)
            paudit.write(t, "request_reply", "manager", manager.email, account_id=manager.account_id, target=reference,
                         detail=f"{len(files)} file(s)", address=address)
            notice = notices.create(t, "admin", None, row["id"], event, f"Request {reference}: answered",
                                    f"The manager answered the question on {reference}.")
    except attachments.Problem as e:
        raise Problem(str(e)) from None
    audit.log("manager_request_reply", "manager_request", reference, who=f"manager: {manager.email}",
              detail="affiliate portal")
    return [notice]


def events(request_id, managers_view=False):
    where = " AND visibility='manager'" if managers_view else ""
    return store.q(f"SELECT * FROM manager_request_events WHERE request_id=:r{where} ORDER BY id", r=request_id)


def files_of(request_id):
    return store.q("SELECT id, event_id, file_name, size_bytes, sha256, created_at FROM manager_request_attachments "
                   "WHERE request_id=:r ORDER BY id", r=request_id)


def file_data(request_id, file_id):
    return store.q1("SELECT file_name, data FROM manager_request_attachments WHERE id=:i AND request_id=:r",
                    i=file_id, r=request_id)


# ------------------------------------------------------------------ admin actions
def admin_row(reference):
    if not REFERENCE.match(reference or ""):
        return None
    return store.q1("SELECT * FROM manager_requests WHERE reference=:r", r=reference)


def execution_recorded(t_or_rows, request_id=None):
    """True when work was recorded after the last approval, change or re-opening (rows = events, oldest first)."""
    rows = t_or_rows if request_id is None else t_or_rows.q(
        "SELECT id, event_type FROM manager_request_events WHERE request_id=:r ORDER BY id", r=request_id)
    recorded = False
    for e in rows:
        if e["event_type"] == "executed":
            recorded = True
        elif e["event_type"] in ("approved", "amended", "reopened"):
            recorded = False
    return recorded


def has_access(t, row):
    """Does the manager who asked still see this request (login on, publisher still assigned)?"""
    q1 = t.q1 if t else store.q1
    return bool(q1("SELECT 1 AS x FROM manager_accounts a JOIN affiliate_managers m ON m.id = a.manager_id AND m.active "
                   "WHERE a.id=:a AND a.active AND (CAST(:p AS int) IS NULL OR EXISTS (SELECT 1 FROM publisher_managers pm "
                   "WHERE pm.manager_id = a.manager_id AND pm.publisher_id = :p))", a=row["account_id"], p=row["publisher_id"]))


def _check_words(checker, *texts):
    """Managers read these texts, so they must not name a buyer or a target."""
    found = sorted({word for text in texts if text for word in checker.found(str(text))})
    if found:
        raise Problem("The manager would see this text, and it contains the name of a buyer or target ("
                      + ", ".join(found[:5]) + "). Write it without that name. Nothing was saved.")


def amendment(row, post, checker):
    """(new values, new action text, list of changes) for an amend form."""
    fields = row["category_snapshot"]["fields"]
    relaxed = [{**f, "required": False} for f in fields]
    values, problems, general = forms.parse(relaxed, post)
    if general or problems:
        label = {f["key"]: f["label"] for f in fields}
        raise Problem(general or " ".join(f"{label[k]}: {v}" for k, v in problems.items()))
    old = row["current_values"]
    changes = []
    for f in fields:
        before, after = old.get(f["key"]), values[f["key"]]
        if forms.shown(f, before) != forms.shown(f, after):
            changes.append({"key": f["key"], "label": f["label"], "old": forms.shown(f, before), "new": forms.shown(f, after)})
    values = {**old, **{c["key"]: values[c["key"]] for c in changes}}
    action = _message(post.get("action_text"), limit=NOTE_MAX)
    previous = row["current_action"] or ""
    if action != previous:
        changes.append({"key": "", "label": "Action to be taken", "old": previous or "-", "new": action or "-"})
    if not changes:
        raise Problem("Nothing was changed in the values or the action.")
    _check_words(checker, action, *[c["new"] for c in changes])
    return values, action or None, changes


def performed_time(text):
    """The time typed by the admin (portal time zone), not in the future."""
    from datetime import datetime
    try:
        local = datetime.fromisoformat((text or "").strip())
    except ValueError:
        raise Problem("Write when the work was done.") from None
    if local.tzinfo is None:
        local = local.replace(tzinfo=prefs.zone())
    if local.year < 2000:
        raise Problem("This date is out of range.")
    if local > db.now_utc() + timedelta(minutes=2):
        raise Problem("The time of the work cannot be in the future.")
    return local


def admin_action(reference, action, admin, post, checker):
    """Does one admin action. Returns (ids of new notices, True when the manager could not be told)."""
    if action not in ALLOWED:
        raise Problem("Unknown action.")
    message = ""
    if action in ("approve", "complete"):
        message = _message(post.get("message"))
    elif action in ("decline", "need_info", "cancel", "reopen", "respond", "note", "amend"):
        message = _message(post.get("message"), {
            "decline": "Write the reason for declining.", "need_info": "Write what you need to know.",
            "cancel": "Write the reason for cancelling.", "reopen": "Write why the request is opened again.",
            "respond": "Write the message.", "note": "Write the note.", "amend": "Write the reason for the change."}[action])
    with store.tx() as t:
        row = t.q1("SELECT * FROM manager_requests WHERE reference=:r FOR UPDATE", r=reference)
        if not row:
            raise Problem("This request does not exist.")
        status = row["status"]
        if status not in ALLOWED[action]:
            raise Problem(f"This is not possible while the request is “{STATUSES[status]}”.")
        if action not in ("note", "respond") and str(row["version"]) != str(post.get("version")):
            raise Problem("This request changed while you had it open. Look at it again, then repeat your action.")
        if action != "note":
            _check_words(checker, message)
        now = db.now_utc()
        new_status, changes, extra_events = status, {}, []
        kind = {"approve": "approved", "decline": "declined", "need_info": "info_requested", "amend": "amended",
                "execute": "executed", "complete": "completed", "cancel": "cancelled", "reopen": "reopened",
                "respond": "response", "note": "internal_note"}[action]
        data, visible_to_manager = {}, action not in ("note", "execute")
        if action == "approve":
            new_status = "approved"
        elif action == "decline":
            new_status = "declined"
        elif action == "need_info":
            new_status = "needs_info"
        elif action == "cancel":
            new_status = "cancelled"
        elif action == "reopen":
            new_status = "submitted"
            changes["completed_at"] = None
        elif action == "amend":
            values, action_text, differences = amendment(row, post, checker)
            data = {"changes": differences}
            changes.update(current_values=_json(values), current_action=action_text)
        elif action == "execute":
            message = _message(post.get("internal"), "Write what was done.")
            summary = _message(post.get("summary"))
            _check_words(checker, summary)
            done_at = performed_time(post.get("performed_at"))
            who = " ".join(forms.text_value(post.get("performed_by")).split())[:120] or admin
            data = {"performed_at": done_at.isoformat(), "performed_by": who}
            if summary:
                extra_events.append(("execution_summary", summary))
        elif action == "complete":
            if not execution_recorded(t, row["id"]):
                raise Problem("First record the work that was done (since the last approval or change). Then complete the request.")
            if post.get("verified") != "1":
                raise Problem("Tick that you checked the change was really made.")
            new_status = "completed"
            changes["completed_at"] = now
            data = {"verified_by": admin}
        event = _event(t, row["id"], kind, status, new_status, "admin", admin, visible=visible_to_manager,
                       message=message, data=data, now=now)
        for extra_kind, text in extra_events:
            event = _event(t, row["id"], extra_kind, status, new_status, "admin", admin, message=text, now=now)
        if action not in ("note", "respond"):
            sets, values = ["status=:status", "version=version+1", "updated_at=:now"], {"status": new_status, "now": now,
                                                                                       "i": row["id"]}
            for column, value in changes.items():          # column names are the fixed words used above
                sets.append(f"{column}=CAST(:{column} AS jsonb)" if column == "current_values" else f"{column}=:{column}")
                values[column] = value
            t.x(f"UPDATE manager_requests SET {', '.join(sets)} WHERE id=:i", **values)
        else:
            t.x("UPDATE manager_requests SET updated_at=:now WHERE id=:i", now=now, i=row["id"])
        paudit.write(t, f"request_{kind}", "admin", admin, account_id=row["account_id"], target=reference,
                     old=status, new=new_status)
        # opening or acting on a request also marks the admin notices of it as read
        t.x("UPDATE manager_notifications SET read_at=:at, read_by=:by WHERE audience='admin' AND request_id=:r "
            "AND read_at IS NULL", at=now, by=admin, r=row["id"])
        notice_ids, unreachable = [], False
        tell = action in ("approve", "decline", "need_info", "amend", "complete", "cancel", "reopen", "respond") or extra_events
        if tell:
            if has_access(t, row):
                title = f"Request {reference}: " + {
                    "approve": "approved", "decline": "declined", "need_info": "more information needed", "amend": "changed",
                    "complete": "completed", "cancel": "cancelled", "reopen": "opened again", "respond": "new message",
                    "execute": "update on the work"}[action]
                text = title + ". Open the request to see the details."
                by_email = action not in IN_APP_ONLY
                if action == "approve":
                    text = title + ". The work is not done yet: you get ONE e-mail when the request is completed."
                notice_ids.append(notices.create(t, "manager", row["account_id"], row["id"], event, title, text, email=by_email))
            else:
                unreachable = True
    audit.log(f"manager_request_{kind}", "manager_request", reference, old=status, new=new_status, who=admin,
              detail="affiliate portal")
    return notice_ids, unreachable


def admin_list(filters, limit, offset):
    """filters: tab, manager (account id), publisher, category, did (digits), first, last (dates in the portal zone)."""
    where, values = ["TRUE"], {}
    tab = filters.get("tab")
    if tab == "new":
        where.append("r.status = 'submitted'")
    elif tab == "needs_info":
        where.append("r.status = 'needs_info'")
    elif tab == "approved":
        where.append("r.status = 'approved'")
    elif tab == "completed":
        where.append("r.status = 'completed'")
    elif tab == "declined":
        where.append("r.status = 'declined'")
    elif tab == "cancelled":
        where.append("(r.status = 'cancelled' OR (r.status IN ('submitted','needs_info','approved') AND EXISTS "
                     "(SELECT 1 FROM manager_request_events e WHERE e.request_id = r.id AND e.event_type = 'reopened')))")
    status = filters.get("status")
    if status in STATUSES:
        where.append("r.status = :status")
        values["status"] = status
    for key, column in (("manager", "r.account_id"), ("publisher", "r.publisher_id"), ("category", "r.category_id")):
        if filters.get(key):
            where.append(f"{column} = :{key}")
            values[key] = filters[key]
    if filters.get("did"):
        where.append("regexp_replace(COALESCE(r.did_number,''), '[^0-9]', '', 'g') LIKE :did")
        values["did"] = f"%{filters['did']}%"
    if filters.get("start"):
        where.append("r.created_at >= :start")
        values["start"] = filters["start"]
    if filters.get("end"):
        where.append("r.created_at < :end")
        values["end"] = filters["end"]
    source = f"FROM manager_requests r WHERE {' AND '.join(where)}"
    total = store.q1(f"SELECT COUNT(*) AS n {source}", **values)["n"]
    rows = store.q(f"SELECT r.reference, r.status, r.category_name, r.manager_name, r.publisher_id, r.publisher_name, r.did_id, r.did_number, "
                   f"r.created_at, r.updated_at, EXISTS (SELECT 1 FROM manager_notifications n WHERE n.request_id = r.id "
                   f"AND n.audience='admin' AND n.read_at IS NULL) AS unread {source} ORDER BY r.id DESC "
                   f"LIMIT :limit OFFSET :offset", limit=limit, offset=offset, **values)
    names = campaign_names(rows)
    for r in rows:
        r["campaigns"] = names.get((r["did_id"], r["publisher_id"]), "-")
    return total, rows


def campaign_names(rows, per_request=3):
    """For the ADMIN only: the campaigns a request is about, taken from the calls. A request about a DID shows that DID's
    campaigns (latest first); a request about a publisher only shows the publisher's campaigns of the last 90 days.
    Returns {(did_id, publisher_id): "Campaign A, Campaign B"}. Managers never get this."""
    did_ids = sorted({r["did_id"] for r in rows if r.get("did_id")})
    pub_ids = sorted({r["publisher_id"] for r in rows if r.get("publisher_id") and not r.get("did_id")})
    by_did, by_pub = {}, {}
    if did_ids:
        for c in db.q("SELECT did_id, campaign_name FROM calls WHERE did_id = ANY(CAST(:ids AS int[])) AND campaign_name IS NOT NULL "
                      "AND campaign_name <> '' GROUP BY did_id, campaign_name ORDER BY MAX(call_at) DESC", ids=did_ids):
            by_did.setdefault(c["did_id"], []).append(c["campaign_name"])
    if pub_ids:
        for c in db.q("SELECT publisher_id, campaign_name FROM calls WHERE publisher_id = ANY(CAST(:ids AS int[])) "
                      "AND call_at > NOW() - INTERVAL '90 days' AND campaign_name IS NOT NULL AND campaign_name <> '' "
                      "GROUP BY publisher_id, campaign_name ORDER BY MAX(call_at) DESC", ids=pub_ids):
            by_pub.setdefault(c["publisher_id"], []).append(c["campaign_name"])
    out = {}
    for r in rows:
        found = by_did.get(r.get("did_id")) if r.get("did_id") else by_pub.get(r.get("publisher_id"))
        out[(r.get("did_id"), r.get("publisher_id"))] = ", ".join((found or [])[:per_request]) or "-"
    return out


def tab_counts():
    return store.q1(
        "WITH r AS (SELECT status, EXISTS (SELECT 1 FROM manager_request_events e WHERE e.request_id = q.id "
        "AND e.event_type = 'reopened') AS reopened FROM manager_requests q) "
        "SELECT COUNT(*) FILTER (WHERE status='submitted') AS new, "
        "COUNT(*) FILTER (WHERE status='needs_info') AS needs_info, COUNT(*) FILTER (WHERE status='approved') AS approved, "
        "COUNT(*) FILTER (WHERE status='completed') AS completed, COUNT(*) FILTER (WHERE status='declined') AS declined, "
        "COUNT(*) FILTER (WHERE status='cancelled' OR (status IN ('submitted','needs_info','approved') AND reopened)) "
        "AS cancelled, COUNT(*) AS total FROM r")
