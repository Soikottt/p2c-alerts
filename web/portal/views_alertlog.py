"""Alert Log: every alert with its state, sending the queue, paused alerts, a backup, and deleting test alerts."""
import re

from django.contrib import messages
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import alerts  # main project
import audit  # main project
import backup  # main project
import cases  # main project
import chain  # main project
import db  # main project
import dids as didtools  # main project
import mailer  # main project

from . import attention, display, filters as F, labels, mailguard, ringbajob, tables
from .safe import scrub
from .views_admin import admins_only
from .views_alerts import MAX_ID
from .views_tasks import outbox_words

ROW_LIMIT = 3000        # was 20000: every page view read all of them from the database (about 1.8 MB for 20,000 alerts)
MAX_DELETE_PICK = 500
CODE = re.compile(r"^\s*(?:\[?\s*#?\s*A?)\s*(\d{1,10})\s*\]?\s*$", re.I)
CATEGORIES = (("needs", "Needs action", "bad"), ("wait", "Waiting", "warn"), ("done", "Done", "ok"), ("info", "Info only", "gray"))
EMAIL_STATES = ("pending", "sent", "dry_run", "failed", "skipped")
RANK = {"needs": 0, "wait": 1, "info": 2, "done": 3}


def log_state(r, has_buttons):
    """(group, words) for one alert, so you see at a glance what needs you. Same rules as the Streamlit app."""
    status, case = r["status"], (r["case_status"] or "open")
    if status == "failed":
        return "needs", "E-mail failed"
    if status == "pending":
        return "wait", "Queued, not sent yet"
    if status == "skipped":
        return "info", "Skipped"
    if status == "dry_run":
        return "info", "Test, not really sent"
    return {"follow_up": ("needs", "Needs action: answered"), "pending": ("needs", "Needs action: not started"),
            "in_progress": ("wait", "In progress"), "waiting": ("wait", "Waiting for publisher / AM"),
            "done": ("done", "Done"), "no_action": ("done", "No action needed")}.get(
        case, ("wait", "Waiting for an answer") if has_buttons else ("info", "Info only"))


ANSWERED = ("COALESCE(response_label,'') <> '' OR EXISTS (SELECT 1 FROM alert_notes n WHERE n.alert_id = alerts.id AND n.source IN ('email','answer'))")
BY_EMAIL = "EXISTS (SELECT 1 FROM alert_notes n WHERE n.alert_id = alerts.id AND n.source = 'email')"
ASKS = "EXISTS (SELECT 1 FROM alert_actions a WHERE a.alert_id = alerts.id)"
AM_FILTERS = (("answered", "Answered (any way)"), ("email", "Answered by e-mail reply"), ("button", "Answered with the button / link"),
              ("none", "Waiting for the AM's answer"))


def _records(email, team, words, am="", label=""):
    """The log rows (newest first) with everything the table shows."""
    sql = ("SELECT id, created_at, alert_type, dedupe_key, thread_id, subject, to_emails, cc_emails, status, last_error, "
           "case_status, response_label, response_note, responded_by, responded_at FROM alerts WHERE ")
    values = {}
    if email:
        sql += "status = :status"
        values["status"] = email
    else:
        sql += "status <> 'skipped'"
    if team:
        sql += " AND COALESCE(NULLIF(case_status,''),'open') = :team"
        values["team"] = team
    if am == "answered":
        sql += f" AND ({ANSWERED})"
    elif am == "email":
        sql += f" AND {BY_EMAIL}"
    elif am == "button":
        sql += " AND COALESCE(response_label,'') <> '' AND NOT " + BY_EMAIL
    elif am == "none":
        sql += f" AND {ASKS} AND NOT ({ANSWERED})"
    if label:
        sql += " AND response_label = :label"
        values["label"] = label
    if words:
        sql += (" AND (COALESCE(subject,'') ILIKE :l OR COALESCE(to_emails,'') ILIKE :l OR COALESCE(cc_emails,'') ILIKE :l "
                "OR COALESCE(responded_by,'') ILIKE :l OR COALESCE(response_label,'') ILIKE :l)")
        values["l"] = tables.like(words)
    rows = db.q(sql + " ORDER BY id DESC LIMIT :limit", limit=ROW_LIMIT, **values)
    if not rows:
        return []
    ids = [r["id"] for r in rows]
    with_buttons = {r["alert_id"] for r in db.q_in("SELECT DISTINCT alert_id FROM alert_actions WHERE alert_id IN :i", "i", ids)}
    last_note, replied_by = {}, {}
    for n in db.q_in("SELECT alert_id, source, author, text FROM alert_notes WHERE alert_id IN :i ORDER BY id", "i", ids):
        who = n["author"] or {"answer": "AM", "email": "AM", "team": "Team"}.get(n["source"], "")
        last_note[n["alert_id"]] = f"{n['text']}  - {who} ({n['source']})"
        if n["source"] == "email":
            replied_by[n["alert_id"]] = who

    def parent_id(r):
        parts = str(r["dedupe_key"]).split(":")
        if r["alert_type"] == "alert_response" and parts[0].startswith("resp") and len(parts) > 1 and parts[1].isdigit():
            n = int(parts[1])
            return n if n <= MAX_ID else None
        return None

    wanted = sorted({p for p in map(parent_id, rows) if p})
    parents = {p["id"]: p for p in db.q_in("SELECT id, response_label, response_note, responded_by FROM alerts WHERE id IN :i",
                                           "i", wanted)} if wanted else {}
    for r in rows:
        r["_cat"], r["_state"] = log_state(r, r["id"] in with_buttons)
        parent = parents.get(parent_id(r)) or {}
        source = r if r["response_label"] else parent
        r["_answer"] = (f"{source['response_label']} - {source.get('responded_by') or 'name not given'}"
                        if source.get("response_label") else "")
        r["_note"] = (parent.get("response_note") if r["alert_type"] == "alert_response"
                      else r["response_note"] or parent.get("response_note")) or ""
        r["_latest"] = last_note.get(r["id"], "")
        r["_by"] = r["responded_by"] or (f"(email reply) {replied_by[r['id']]}" if r["id"] in replied_by else "")
        r["_kind"] = chain.kind_of(r) + (" - email reply" if str(r["dedupe_key"]).startswith("resp-mail") else "")
    return rows


def _paused():
    """The paused (snoozed) alerts, with names a person understands."""
    now = db.now_utc()
    rows = [r for r in db.q("SELECT entity_key, snooze_until, reason FROM snoozes ORDER BY snooze_until, entity_key")
            if r["snooze_until"] and db.to_dt(r["snooze_until"]) > now]
    if not rows:
        return []
    publishers = {p["id"]: p["name"] for p in db.q("SELECT id, name FROM publishers")}
    buyers = {b["id"]: b["name"] for b in db.q("SELECT id, name FROM buyers")}
    wanted = [int(k[1]) for k in (r["entity_key"].split(":") for r in rows) if k[0] == "did" and len(k) > 1 and k[1].isdigit()]
    numbers = {d["id"]: d for d in db.q_in("SELECT id, number, publisher_id, affiliate_name, campaign_id FROM dids WHERE id IN :i",
                                           "i", wanted)} if wanted else {}
    campaigns = didtools.campaign_names(list(numbers.values())) if numbers else {}
    caps = {c["id"]: c for c in db.q("SELECT id, entity_type, entity_id, campaign_name FROM caps")}
    targets = {t["id"]: t for t in db.q("SELECT id, name FROM targets")}
    for r in rows:
        kind, _, ident = r["entity_key"].partition(":")
        r["campaign"], r["publisher"], r["what"] = "", "", r["entity_key"]
        if kind == "did" and ident.isdigit() and int(ident) in numbers:
            d = numbers[int(ident)]
            r["what"] = f"DID {d['number']}"
            r["campaign"] = campaigns.get(d["id"], "")
            r["publisher"] = publishers.get(d["publisher_id"]) or d["affiliate_name"] or ""
        elif kind == "cap" and ident.isdigit() and int(ident) in caps:
            c = caps[int(ident)]
            if c["entity_type"] == "publisher":
                r["publisher"] = publishers.get(c["entity_id"], "")
                r["campaign"] = c["campaign_name"] or ""
                r["what"] = f"Publisher cap: {r['publisher']}" + (f" / {c['campaign_name']}" if c["campaign_name"] else "")
            else:
                r["what"] = f"Buyer cap: {buyers.get(c['entity_id'], '?')}"
        elif kind == "target":
            number, _, period = ident.partition(":")
            found = targets.get(int(number)) if number.isdigit() else None
            if found:
                r["what"] = f"Target cap ({period}): {found['name']}"
    return rows


@require_safe
def alert_log(request):
    db.clear_settings_cache()
    words = F.clean_text(request.GET.get("q"), 100)
    code = CODE.match(words) if words else None
    if code and 0 < int(code.group(1)) <= MAX_ID:
        if db.q1("SELECT 1 AS x FROM alerts WHERE id=:i", i=int(code.group(1))):
            return HttpResponseRedirect(reverse("alert_detail", args=[int(code.group(1))]))
        messages.warning(request, f"No alert with the code #A{int(code.group(1))} was found.")
        return HttpResponseRedirect(reverse("alert_log"))
    tz = display.timezone()
    email = request.GET.get("email", "")
    email = email if email in EMAIL_STATES else ""
    team = request.GET.get("team", "")
    team = team if team in cases.STATUSES else ""
    category = request.GET.get("show", "")
    category = category if category in RANK else ""
    am = request.GET.get("am", "")
    am = am if am in dict(AM_FILTERS) else ""
    label = F.clean_text(request.GET.get("label"), 100)
    rows = _records(email, team, words, am, label)
    counts = {key: sum(1 for r in rows if r["_cat"] == key) for key in RANK}
    shown = sorted((r for r in rows if not category or r["_cat"] == category), key=lambda r: (RANK[r["_cat"]], -r["id"]))
    colours = {key: colour for key, _, colour in CATEGORIES}

    def make(r):
        when = db.to_dt(r["responded_at"]) if r["responded_at"] else None
        root = r["thread_id"] or r["id"]
        code = f"#A{root}" if root == r["id"] else f"#A{root} · {r['id']}"    # a follow-up also shows its own number
        return [tables.cell(code, url=reverse("alert_detail", args=[r["id"]])),
                tables.cell(r["_state"], colour=colours[r["_cat"]]),
                tables.date_cell(db.to_dt(r["created_at"]), tz, display.short), tables.cell(r["_kind"]),
                tables.cell(r["subject"]), tables.cell(labels.team_long(r["case_status"] or "open")), tables.cell(r["_answer"]),
                tables.cell(r["_note"][:300], csv=r["_note"]), tables.cell(r["_latest"][:300], csv=r["_latest"]),
                tables.cell(r["_by"]), tables.date_cell(when, tz, display.short) if when else tables.cell(""),
                tables.cell(labels.email(r["status"])["label"]), tables.cell(r["to_emails"]), tables.cell(r["cc_emails"]),
                tables.cell((r["last_error"] or "")[:300])]

    columns = ["Code · alert", "State", "Created", "What is this", "Subject", "Team status", "AM answer", "Note for the team",
               "Latest note or reply", "Answered by", "Answered at", "E-mail", "To", "CC", "Error"]
    listing = tables.Listing.of("alert_log", columns, shown, make, "Nothing to show.")
    if tables.wants_csv(request):
        return listing.csv()
    totals = db.q("SELECT status, COUNT(*) AS n FROM alerts GROUP BY status ORDER BY status")
    query = request.GET.copy()
    for key in ("show", "page", "download"):
        query.pop(key, None)
    base = reverse("alert_log") + "?" + (query.urlencode() + "&" if query else "")
    problem = db.get_setting("inbox_last_error", "")
    last_ok = db.get_setting("inbox_last_ok", "")
    now = db.now_utc()
    paused = _paused()
    return render(request, "portal/alert_log.html", {
        "active": "alert_log", "words": words, "email": email, "team": team, "am": am, "am_filters": AM_FILTERS, "label": label,
        "labels": [r["response_label"] for r in db.q("SELECT DISTINCT response_label FROM alerts WHERE COALESCE(response_label,'') <> '' ORDER BY 1")], "category": category,
        "email_states": [(s, labels.email(s)["label"]) for s in EMAIL_STATES], "team_states": labels.team_options(),
        "totals": [(labels.email(r["status"])["label"], r["n"]) for r in totals],
        "mail_problem": scrub(problem) if problem else "",
        "mail_ok": display.short(db.to_dt(last_ok), tz) if last_ok else "",
        "kpis": [(name, counts[key], colour, base + f"show={key}", category == key) for key, name, colour in CATEGORIES],
        "all_url": base.rstrip("?&"), "cut": len(rows) >= ROW_LIMIT, "row_limit": f"{ROW_LIMIT:,}",
        "grid": listing.show(request),
        "paused": [{"key": r["entity_key"], "what": r["what"], "campaign": r["campaign"], "publisher": r["publisher"],
                    "until": display.when(db.to_dt(r["snooze_until"]), tz), "reason": r["reason"] or ""} for r in paused],
        "dry_run": mailer.is_dry_run(), "is_admin": request.p2c_user["role"] == "admin",
        "dry_count": db.q1("SELECT COUNT(*) AS n FROM alerts WHERE status='dry_run'")["n"],
        "types": [(r["alert_type"], labels.alert_type(r["alert_type"]))
                  for r in db.q("SELECT DISTINCT alert_type FROM alerts ORDER BY alert_type")],
        "now": now,
    })


def _home(anchor=""):
    return HttpResponseRedirect(reverse("alert_log") + anchor)


@require_POST
def send_pending(request):
    db.clear_settings_cache()
    if not ringbajob.sending.acquire(blocking=False):
        messages.info(request, "E-mails are already being sent. Wait a minute.")
        return _home()
    try:
        problem = mailguard.problem()
        if problem:
            messages.warning(request, f"{problem} Nothing was changed: the engine sends the waiting e-mails on its next run.")
        else:
            result = mailer.process_outbox(max_seconds=40)
            audit.log("send_pending", "alert", "queue", detail=str(result)[:500])
            messages.success(request, outbox_words(result))
    except Exception as e:
        messages.error(request, ringbajob.clip(f"Could not send: {scrub(e)}"))
    finally:
        ringbajob.sending.release()
        attention.clear_cache()
    return _home()


@require_POST
def retry_all(request):
    n = db.x("UPDATE alerts SET status='pending', attempts=0, last_error=NULL, claimed_at=NULL WHERE status='failed'")
    if n:
        audit.log("email_retry", "alert", "all failed", detail=f"{n} failed e-mails put back in the queue")
        attention.clear_cache()
        messages.success(request, f"{n} e-mail(s) put back in the queue. The engine sends them on its next run.")
    else:
        messages.info(request, "No failed e-mail.")
    return _home()


@require_POST
def resume(request):
    keys = set(request.POST.getlist("key"))
    done = 0
    for row in _paused():
        key = row["entity_key"]
        if key not in keys:
            continue
        if db.x("DELETE FROM snoozes WHERE entity_key=:k", k=key):
            number = int(key[4:]) if key.startswith("did:") and key[4:].isdigit() else None
            audit.log("followup_resumed", "snooze", key, did_id=number, detail=row["what"])
            done += 1
    if done:
        messages.success(request, f"Resumed {done}.")
    else:
        messages.error(request, "Tick at least one paused alert (it may already be running again).")
    return _home("#paused")


@require_POST
def download_backup(request):
    """All decisions and history as CSV files in one zip (admin only)."""
    denied = admins_only(request)
    if denied:
        return denied
    name, data = backup.build_zip()
    audit.log("backup_downloaded", "settings", name)
    response = HttpResponse(data, content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


@require_POST
def delete(request):
    """Delete test alerts for good (admin only)."""
    denied = admins_only(request)
    if denied:
        return denied
    db.clear_settings_cache()
    how = request.POST.get("how", "")
    also = request.POST.get("resume") == "1"
    ids = []
    if how == "pick":
        parts = [p for p in re.split(r"[,;\s]+", str(request.POST.get("codes", ""))[:5000]) if p]
        found = [CODE.match(p) for p in parts]
        if not parts or len(parts) > MAX_DELETE_PICK or any(not m or not 0 < int(m.group(1)) <= MAX_ID for m in found):
            messages.error(request, f"Nothing deleted: write alert numbers like 306, A307 (at most {MAX_DELETE_PICK}).")
            return _home("#cleanup")
        asked = sorted({int(m.group(1)) for m in found})
        ids = [r["id"] for r in db.q_in("SELECT id FROM alerts WHERE id IN :i", "i", asked)]
        missing = sorted(set(asked) - set(ids))
        if missing:
            messages.warning(request, ringbajob.clip("Not found: " + ", ".join(str(i) for i in missing[:20])))
    elif how == "dry":
        ids = [r["id"] for r in db.q("SELECT id FROM alerts WHERE status='dry_run'")]
    elif how == "all":
        kind = request.POST.get("type", "")
        if request.POST.get("word", "").strip() != "DELETE":
            messages.error(request, "Nothing deleted: type DELETE (capital letters) to confirm.")
            return _home("#cleanup")
        if kind == "(all)":
            ids = [r["id"] for r in db.q("SELECT id FROM alerts")]
        elif kind:
            ids = [r["id"] for r in db.q("SELECT id FROM alerts WHERE alert_type=:t", t=kind)]
        else:
            messages.error(request, "Choose the alert type. Nothing deleted.")
            return _home("#cleanup")
    else:
        messages.error(request, "Choose what to delete.")
        return _home("#cleanup")
    count = alerts.delete_alerts(ids, also) if ids else 0
    attention.clear_cache()
    messages.success(request, f"Deleted {count} alert(s).")
    return _home("#cleanup")
