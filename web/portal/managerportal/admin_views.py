"""The admin's pages for the manager portal (under /portal-admin/). Admin role only."""
import json
import re
from datetime import date, datetime, time, timedelta
from functools import wraps

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from sqlalchemy.exc import IntegrityError

import alerts as mainalerts  # main project
import audit  # main project
import db  # main project
import templates as mailtemplates  # main project

from .. import impersonate
from ..views import _address
from ..views_admin import admins_only
from . import attachments, forms, guard, maccounts, notices, paudit, pending, perms, prefs, present, schema, sessions, store, workflow

MAX_RECIPIENTS = 10
NEW_ROWS = 5


def admin_page(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        denied = admins_only(request)
        if denied:
            return denied
        if not schema.installed():
            return render(request, "portal/pa_setup.html", {"active": "pa_managers"},
                          status=200 if request.method in ("GET", "HEAD") else 409)
        return view(request, *args, **kwargs)
    return wrapped


def _admin(request):
    return request.p2c_user["name"]


def _int(value):
    value = str(value or "")
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 9 else None


def _ints(values):
    return {n for n in (_int(v) for v in values) if n}


def _when(value, zone=None):
    return present.when(value, zone or prefs.zone())


def _back(name, *args):
    return HttpResponseRedirect(reverse(name, args=args))


# ------------------------------------------------------------------ manager logins
def _rights(chosen):
    return [{"name": group, "items": [{"key": k, "label": label, "on": k in chosen} for k, label in items]}
            for group, items in perms.GROUPS]


@admin_page
@require_safe
def managers(request):
    zone = prefs.zone()
    rows = [{**r, "last": _when(r["last_login_at"], zone) if r["last_login_at"] else "never"} for r in maccounts.accounts()]
    return render(request, "portal/pa_managers.html", {
        "active": "pa_managers", "accounts": rows, "others": maccounts.without_login(),
        "login_url": request.build_absolute_uri(reverse("manager:login"))})


@admin_page
@require_http_methods(["GET", "HEAD", "POST"])
def manager_new(request):
    manager_id = _int(request.POST.get("manager") if request.method == "POST" else request.GET.get("manager"))
    person = maccounts.manager(manager_id) if manager_id else None
    if not person:
        raise Http404("No such affiliate manager")
    choices = maccounts.publisher_choices(manager_id)
    checker = guard.Guard()
    for p in choices:
        p["hidden_name"] = checker.contains(p["name"])
    email = (person["email"] or "").split(",")[0].split(";")[0].strip()
    chosen, picked = set(perms.KEYS), {p["id"] for p in choices if p["assigned"]}
    code = 200
    if request.method == "POST":
        email = request.POST.get("email", "")
        chosen = set(request.POST.getlist("right")) & set(perms.KEYS)
        shown = _ints(request.POST.getlist("shown"))
        picked = (_ints(request.POST.getlist("publisher")) & shown) | (picked - shown)
        try:
            account_id = maccounts.create(manager_id, email, chosen, picked, _admin(request), _ints(request.POST.getlist("boss")))
        except maccounts.Problem as e:
            messages.error(request, f"{e} Nothing was saved.")
            code = 400
        else:
            messages.success(request, "Login created. Now make a password link and give it to the manager.")
            return _back("pa_manager", account_id)
    return render(request, "portal/pa_manager_new.html", {
        "active": "pa_managers", "person": person, "email": email, "rights": _rights(chosen),
        "publishers": [{**p, "on": p["id"] in picked} for p in choices], "owners": schema.has_roles()}, status=code)


def _account_or_404(pk):
    found = next((a for a in maccounts.accounts() if a["id"] == pk), None)
    if not found:
        raise Http404("No such login")
    return found


def _manager_page(request, pk, status=200, **more):
    account = _account_or_404(pk)
    zone = prefs.zone()
    checker = guard.Guard()
    choices = maccounts.publisher_choices(account["manager_id"])
    for p in choices:
        p["hidden_name"] = checker.contains(p["name"])
    chosen = {r["permission"] for r in store.q("SELECT permission FROM manager_permissions WHERE account_id=:a", a=pk)}
    person = maccounts.manager(account["manager_id"])
    total, requests = workflow.admin_list({"manager": pk}, 20, 0)
    row = store.q1("SELECT created_at, created_by, password_changed_at, setup_token_hash IS NOT NULL AS has_link, "
                   "setup_expires_at FROM manager_accounts WHERE id=:a", a=pk)
    link_open = bool(row["has_link"] and row["setup_expires_at"] and db.to_dt(row["setup_expires_at"]) > db.now_utc())
    context = {
        "active": "pa_managers", "account": account, "person": person, "publishers": choices, "owners": schema.has_roles(),
        "rights": _rights(chosen), "requests_total": total,
        "requests": [{**r, "state": workflow.STATUSES[r["status"]], "colour": workflow.STATUS_COLOUR[r["status"]],
                      "created": _when(r["created_at"], zone)} for r in requests],
        "activity": [{**a, "when": _when(a["at"], zone)} for a in paudit.recent(pk)],
        "created": _when(row["created_at"], zone), "created_by": row["created_by"],
        "password_changed": _when(row["password_changed_at"], zone) if row["password_changed_at"] else "never",
        "last_login": _when(account["last_login_at"], zone) if account["last_login_at"] else "never",
        "link_open": link_open, "link_until": _when(row["setup_expires_at"], zone) if link_open else "",
        "login_url": request.build_absolute_uri(reverse("manager:login"))}
    context.update(more)
    return render(request, "portal/pa_manager.html", context, status=status)


@admin_page
@require_safe
def manager_detail(request, pk):
    return _manager_page(request, pk)


def _change(request, pk, action, done, nothing="Nothing changed."):
    _account_or_404(pk)
    try:
        changed = action()
    except maccounts.Problem as e:
        messages.error(request, f"{e} Nothing was saved.")
    else:
        if changed is False:
            messages.info(request, nothing)
        else:
            messages.success(request, done)
    return _back("pa_manager", pk)


@admin_page
@require_POST
def manager_email(request, pk):
    return _change(request, pk, lambda: maccounts.set_email(pk, request.POST.get("email", ""), _admin(request)),
                   "Sign-in e-mail changed. The manager has to sign in again.")


@admin_page
@require_POST
def manager_active(request, pk):
    wanted = request.POST.get("active") == "1"
    return _change(request, pk, lambda: maccounts.set_active(pk, wanted, _admin(request)),
                   "Login switched on." if wanted else "Login switched off. Open sessions ended at once.")


@admin_page
@require_POST
def manager_permissions(request, pk):
    chosen = set(request.POST.getlist("right")) & set(perms.KEYS)
    return _change(request, pk, lambda: maccounts.set_permissions(pk, chosen, _admin(request)),
                   "Permissions saved. They apply from the manager's next click.")


@admin_page
@require_POST
def manager_publishers(request, pk):
    shown, picked = _ints(request.POST.getlist("shown")), _ints(request.POST.getlist("publisher"))
    boss = _ints(request.POST.getlist("boss"))
    return _change(request, pk, lambda: maccounts.set_publishers(pk, picked, _admin(request), shown, boss),
                   "Publishers saved. They apply from the manager's next click.")


@admin_page
@require_POST
def manager_link(request, pk):
    """Shows the new password link ONCE, on this page. It is not stored in readable form and not e-mailed."""
    _account_or_404(pk)
    try:
        token = maccounts.new_link(pk, _admin(request))
    except maccounts.Problem as e:
        messages.error(request, str(e))
        return _back("pa_manager", pk)
    link = request.build_absolute_uri(reverse("manager:setup_link", args=[token]))
    return _manager_page(request, pk, new_link=link, link_hours=maccounts.LINK_HOURS)


@admin_page
@require_POST
def manager_2fa_reset(request, pk):
    """The manager lost the phone and the recovery codes: switch the two-step login off so the manager can set it up again."""
    from .. import secnotice, twofa, views_security
    account = _account_or_404(pk)
    if views_security.needs_stepup(request):
        messages.info(request, "Type your code, then press the button again.")
        return views_security.stepup_redirect(request, reverse("pa_manager", args=[pk]))
    twofa.disable(f"m:{pk}")
    secnotice.send("twofa_reset", _admin(request), f"two-step login of manager {account['email']} was reset", _address(request))
    paudit.note("manager_2fa_reset", "admin", _admin(request), account_id=pk, target=account["email"])
    messages.success(request, "Two-step login of this manager is reset. The manager can set it up again after signing in.")
    return _back("pa_manager", pk)


@admin_page
@require_POST
def manager_unpassword(request, pk):
    return _change(request, pk, lambda: maccounts.remove_password(pk, _admin(request)),
                   "Password removed and all sessions ended. Make a new password link when the manager should come back.")


# ------------------------------------------------------------------ requests
TABS = (("new", "New"), ("needs_info", "Needs info"), ("approved", "Approved / in progress"), ("completed", "Completed"),
        ("declined", "Declined"), ("cancelled", "Cancelled / reopened"), ("all", "All"))


def _day(value):
    try:
        found = date.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return found if date(2000, 1, 1) <= found <= date(2100, 12, 31) else None


@admin_page
@require_safe
def requests_list(request):
    zone = prefs.zone()
    tab = request.GET.get("tab", "new")
    tab = tab if tab in dict(TABS) else "new"
    status = request.GET.get("status", "")
    filters = {"tab": tab, "status": status if status in workflow.STATUSES else "",
               "manager": _int(request.GET.get("manager")), "publisher": _int(request.GET.get("publisher")),
               "category": _int(request.GET.get("category")),
               "did": "".join(c for c in request.GET.get("did", "") if c in "0123456789")[:20]}
    first, last = _day(request.GET.get("first")), _day(request.GET.get("last"))
    if first:
        filters["start"] = datetime.combine(first, time.min, tzinfo=zone)
    if last:
        filters["end"] = datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone)
    page = min(max(_int(request.GET.get("page")) or 1, 1), 100000)
    total, rows = workflow.admin_list(filters, workflow.PER_PAGE, (page - 1) * workflow.PER_PAGE)
    counts = workflow.tab_counts()

    def url(**changes):
        query = request.GET.copy()
        query.pop("page", None)
        for key, value in changes.items():
            query[key] = value
        return reverse("pa_requests") + "?" + query.urlencode()

    return render(request, "portal/pa_requests.html", {
        "active": "pa_requests", "tab": tab, "total": total, "filters": filters,
        "tabs": [{"key": k, "title": t, "count": counts["total" if k == "all" else k], "url": url(tab=k)} for k, t in TABS],
        "rows": [{**r, "state": workflow.STATUSES[r["status"]], "colour": workflow.STATUS_COLOUR[r["status"]],
                  "created": _when(r["created_at"], zone), "updated": _when(r["updated_at"], zone)} for r in rows],
        "statuses": list(workflow.STATUSES.items()), "first": str(first or ""), "last": str(last or ""),
        "managers": store.q("SELECT DISTINCT account_id AS id, manager_name AS name FROM manager_requests ORDER BY 2, 1"),
        "publisher_choices": store.q("SELECT DISTINCT publisher_id AS id, publisher_name AS name FROM manager_requests "
                                     "WHERE publisher_id IS NOT NULL ORDER BY 2, 1"),
        "category_choices": store.q("SELECT id, name FROM manager_request_categories ORDER BY sort_order, LOWER(name)"),
        "page": {"page": page, "pages": max(1, (total + workflow.PER_PAGE - 1) // workflow.PER_PAGE)},
        "previous_url": url(page=page - 1) if page > 1 else "",
        "next_url": url(page=page + 1) if page * workflow.PER_PAGE < total else "",
        "unread": notices.unread_for_admin()})


@admin_page
@require_POST
def requests_read(request):
    notices.mark_read_by_admin(_admin(request))
    messages.success(request, "All request notices marked as read.")
    return _back("pa_requests")


def _request_page(request, reference, status=200, typed=None, problem="", open_action=""):
    row = workflow.admin_row(reference)
    if not row:
        raise Http404("No such request")
    zone = prefs.zone()
    notices.sync_delivery(row["id"])
    events = workflow.events(row["id"])
    files = {}
    for f in workflow.files_of(row["id"]):
        files.setdefault(f["event_id"], []).append(f)
    fields = row["category_snapshot"]["fields"]
    answers = [{"label": f["label"], "sent": forms.shown(f, row["original_values"].get(f["key"])),
                "now": forms.shown(f, row["current_values"].get(f["key"]))} for f in fields]
    timeline = []
    for e in events:
        data = e["data"] or {}
        done_at = ""
        if data.get("performed_at"):
            done_at = present.when(datetime.fromisoformat(data["performed_at"]), zone)
        timeline.append({"title": workflow.EVENTS.get(e["event_type"], e["event_type"]), "who": e["actor_name"],
                         "role": e["actor_type"], "when": _when(e["created_at"], zone), "message": e["message"] or "",
                         "internal": e["visibility"] == "internal", "changes": data.get("changes", []), "done_at": done_at,
                         "done_by": data.get("performed_by", ""), "files": files.get(e["id"], [])})
    sent = store.q("SELECT n.*, a.manager_email FROM manager_notifications n JOIN manager_requests a ON a.id = n.request_id "
                   "WHERE n.request_id=:r ORDER BY n.id DESC", r=row["id"])
    notice_rows = [{**n, "when": _when(n["created_at"], zone), "words": notices.delivery_words(n),
                    "delivered": _when(n["delivery_sent_at"], zone) if n["delivery_sent_at"] else "",
                    "error": n["email_error"] or n["delivery_error"] or "",
                    "can_retry": n["email_state"] in ("not_queued", "waiting"),
                    "read": _when(n["read_at"], zone) if n["read_at"] else ""} for n in sent]
    campaigns = workflow.campaign_names([row]).get((row["did_id"], row["publisher_id"]), "-")
    notices.mark_read_by_admin(_admin(request), row["id"])
    allowed = {a for a, states in workflow.ALLOWED.items() if row["status"] in states}
    typed = typed or {}
    current = {f["key"]: forms.typed(f, row["current_values"].get(f["key"])) for f in fields}
    if open_action == "amend":
        current = {f["key"]: typed.get(forms.PREFIX + f["key"], "") for f in fields}
    now_local = db.now_utc().astimezone(zone).strftime("%Y-%m-%dT%H:%M")
    return render(request, "portal/pa_request.html", {
        "active": "pa_requests", "r": row, "state": workflow.STATUSES[row["status"]],
        "colour": workflow.STATUS_COLOUR[row["status"]], "created": _when(row["created_at"], zone),
        "updated": _when(row["updated_at"], zone),
        "completed": _when(row["completed_at"], zone) if row["completed_at"] else "", "answers": answers,
        "timeline": timeline, "notices": notice_rows, "allowed": allowed, "problem": problem, "open_action": open_action,
        "typed": typed, "campaigns": campaigns, "inputs": forms.inputs(fields, current),
        "action_text": typed.get("action_text", "") if open_action == "amend" else (row["current_action"] or ""),
        "executed": workflow.execution_recorded(events), "access": workflow.has_access(None, row),
        "now_local": typed.get("performed_at") or now_local, "me": typed.get("performed_by") or _admin(request),
        "zone": zone.key, "login_note": row["manager_email"]}, status=status)


@admin_page
@require_safe
def request_detail(request, reference):
    return _request_page(request, reference)


def _link(request):
    def build(audience, reference):
        name = "pa_request" if audience == "admin" else "manager:request_detail"
        return request.build_absolute_uri(reverse(name, args=[reference]))
    return build


DONE = {"approve": "Approved. Now make the change, record it, then complete the request.", "decline": "Declined.",
        "need_info": "Question sent to the manager.", "amend": "Change saved.", "execute": "Work recorded.",
        "complete": "Completed.", "cancel": "Cancelled.", "reopen": "Opened again.", "respond": "Message saved.",
        "note": "Internal note saved."}


@admin_page
@require_POST
def request_action(request, reference, action):
    if action not in workflow.ALLOWED or not workflow.admin_row(reference):
        raise Http404("No such action")
    try:
        new, unreachable = workflow.admin_action(reference, action, _admin(request), request.POST, guard.Guard())
    except workflow.Problem as e:
        return _request_page(request, reference, 400, request.POST, f"{e}", action)
    notices.queue(new, _link(request))
    messages.success(request, DONE[action])
    if unreachable:
        messages.info(request, "The manager no longer has access to this request (login off or publisher not assigned), "
                               "so no notice or e-mail was made for the manager.")
    return _back("pa_request", reference)


@admin_page
@require_safe
def request_file(request, reference, file_id):
    row = workflow.admin_row(reference)
    found = workflow.file_data(row["id"], file_id) if row else None
    if not found:
        raise Http404("No such file")
    paudit.note("attachment_download", "admin", _admin(request), account_id=row["account_id"], target=reference,
                detail=found["file_name"])
    return attachments.download(found)


@admin_page
@require_POST
def request_retry(request, reference, notice_id):
    row = workflow.admin_row(reference)
    if not row or not store.q1("SELECT 1 AS x FROM manager_notifications WHERE id=:i AND request_id=:r",
                               i=notice_id, r=row["id"]):
        raise Http404("No such notice")
    if notices.retry(notice_id, _link(request)):
        paudit.note("email_requeued", "admin", _admin(request), account_id=row["account_id"], target=reference)
        messages.success(request, "Tried again. See the state in the list.")
    else:
        messages.info(request, "This e-mail is already in the queue. Use the Alert Log to retry a failed send.")
    return _back("pa_request", reference)


# ------------------------------------------------------------------ categories
@admin_page
@require_safe
def categories(request):
    checker = guard.Guard()
    rows = store.q("SELECT c.*, (SELECT COUNT(*) FROM manager_requests r WHERE r.category_id = c.id) AS used "
                   "FROM manager_request_categories c ORDER BY c.sort_order, LOWER(c.name), c.id")
    for c in rows:
        c["hidden"] = ", ".join(checker.found(workflow.category_words(c))[:5])
    return render(request, "portal/pa_categories.html", {"active": "pa_categories", "categories": rows})


RINGBA_NAME = "Ringba invitation"
RINGBA_FIELDS = [
    {"key": "person_name", "label": "Person's name", "type": "text", "required": True, "help": "Who should get the invitation.", "max_length": 100},
    {"key": "person_email", "label": "Person's e-mail address", "type": "email", "required": True, "help": "The address the Ringba invitation is sent to."},
    {"key": "who_is_it", "label": "Who is this person?", "type": "select", "required": True, "help": "",
     "options": ["Publisher team mate", "Publisher, other e-mail address", "Other"]},
    {"key": "reason", "label": "Reason", "type": "textarea", "required": True, "help": "Why does this person need access?", "max_length": 1000},
]


@admin_page
@require_POST
def category_add_ringba(request):
    """One click adds the ready-made 'Ringba invitation' category. Nothing happens if it already exists."""
    admin, now = _admin(request), db.now_utc()
    with store.tx() as t:
        if t.q1("SELECT id FROM manager_request_categories WHERE LOWER(name)=LOWER(:n)", n=RINGBA_NAME):
            messages.info(request, "The Ringba invitation category is already there.")
            return _back("pa_categories")
        fields, problems = forms.clean_definition([{**f, "order": i * 10, "existing": False, "options": "\n".join(f.get("options", [])),
                                                    "min": "", "max": "", "max_length": f.get("max_length", "")}
                                                   for i, f in enumerate(RINGBA_FIELDS, 1)])
        if problems:
            messages.error(request, "Could not build the category: " + " ".join(problems))
            return _back("pa_categories")
        pk = t.q1("INSERT INTO manager_request_categories (name, description, publisher_required, did_required, attachment, "
                  "audience, enabled, sort_order, fields, created_at, created_by, updated_at, updated_by) VALUES "
                  "(:n,:d,TRUE,FALSE,'none','all',TRUE,90,CAST(:f AS jsonb),:now,:by,:now,:by) RETURNING id",
                  n=RINGBA_NAME, d="Ask the admin to send a Ringba invitation to a publisher team mate or another e-mail address.",
                  f=json.dumps(fields, ensure_ascii=False), now=now, by=admin)["id"]
        paudit.write(t, "category_created", "admin", admin, target=f"category #{pk}", new=RINGBA_NAME, detail="ready-made Ringba invitation")
    audit.log("manager_category", "manager_request_category", pk, new=RINGBA_NAME, detail="affiliate portal")
    messages.success(request, "Added the Ringba invitation category. Managers can use it now.")
    return _back("pa_category", pk)


def _field_rows(fields, extra=NEW_ROWS):
    rows = []
    for number, f in enumerate(fields, 1):
        rows.append({**f, "order": number * 10, "options": "\n".join(f.get("options", [])), "min": f.get("min", ""),
                     "max": f.get("max", ""), "max_length": f.get("max_length", ""), "existing": True})
    for _ in range(min(extra, forms.MAX_FIELDS - len(rows))):
        rows.append({"key": "", "label": "", "type": "text", "required": False, "help": "", "options": "", "min": "",
                     "max": "", "max_length": "", "order": "", "existing": False})
    return rows


def _posted_rows(post):
    total = min(_int(post.get("rows")) or 0, forms.MAX_FIELDS)
    rows = []
    for i in range(total):
        get = lambda name: post.get(f"{name}_{i}", "")
        rows.append({"key": get("key"), "label": get("label"), "type": get("type"), "required": bool(get("required")),
                     "help": get("help"), "options": get("options"), "min": get("min"), "max": get("max"),
                     "max_length": get("max_length"), "order": get("order"), "remove": bool(get("remove")),
                     "existing": bool(get("existing"))})
    return rows


@admin_page
@require_http_methods(["GET", "HEAD", "POST"])
def category_edit(request, pk=None):
    row = store.q1("SELECT * FROM manager_request_categories WHERE id=:i", i=pk) if pk else None
    if pk and not row:
        raise Http404("No such category")
    accounts = maccounts.accounts()
    access = {r["account_id"] for r in store.q("SELECT account_id FROM manager_category_access WHERE category_id=:i",
                                               i=pk)} if pk else set()
    values = dict(row) if row else {"name": "", "description": "", "publisher_required": True, "did_required": False,
                                    "attachment": "optional", "audience": "all", "enabled": True, "sort_order": 100,
                                    "fields": [], "version": 0}
    rows = _field_rows(values["fields"])
    problems, code = [], 200
    if request.method == "POST":
        post = request.POST
        posted = _posted_rows(post)
        values.update(name=" ".join(forms.text_value(post.get("name")).split()),
                      description=forms.text_value(post.get("description")),
                      publisher_required=post.get("publisher_required") == "1", did_required=post.get("did_required") == "1",
                      attachment=post.get("attachment", ""), audience=post.get("audience", ""),
                      enabled=post.get("enabled") == "1")
        order = post.get("sort_order", "").strip()
        values["sort_order"] = _int(order) if order != "0" else 0
        access = _ints(post.getlist("account")) & {a["id"] for a in accounts}
        keep = sorted((r for r in posted if not r["remove"]),
                      key=lambda r: _int(r["order"]) if _int(r["order"]) is not None else 100000)
        fields, problems = forms.clean_definition(keep)
        if not values["name"] or len(values["name"]) > 80:
            problems.append("Write a name (at most 80 characters).")
        if len(values["description"]) > 500:
            problems.append("The description can have at most 500 characters.")
        if forms.unsafe(values["name"]) or forms.unsafe(values["description"]):
            problems.append("Name and description cannot contain < > {{ {%.")
        if values["attachment"] not in ("none", "optional", "required"):
            problems.append("Choose the rule for attachments.")
        if values["audience"] not in ("all", "selected"):
            problems.append("Choose who can use this category.")
        if values["sort_order"] is None or values["sort_order"] > 100000:
            problems.append("The order must be a number from 0 to 100000.")
        if values["did_required"]:
            values["publisher_required"] = True
        if not problems:
            found = guard.Guard().found(workflow.category_words({**values, "fields": fields}))
            if found:
                problems.append("Managers read these texts, and they contain the name of a buyer or target: "
                                + ", ".join(found[:5]) + ".")
        if not problems:
            try:
                saved = _save_category(request, pk, values, fields, access, _int(post.get("version")))
            except IntegrityError:
                problems.append("Another category already has this name.")
            else:
                if saved is None:
                    problems.append("Somebody else changed this category meanwhile. Open it again.")
                else:
                    messages.success(request, "Category saved.")
                    return _back("pa_category", saved)
        rows = posted + _field_rows([], max(0, NEW_ROWS - sum(1 for r in posted if not r["label"])))
        rows = rows[:forms.MAX_FIELDS]
        code = 400
    return render(request, "portal/pa_category.html", {
        "active": "pa_categories", "pk": pk, "c": values, "rows": rows, "types": forms.TYPES, "problems": problems,
        "accounts": [{**a, "on": a["id"] in access} for a in accounts], "max_fields": forms.MAX_FIELDS}, status=code)


def _save_category(request, pk, v, fields, access, version):
    admin, now = _admin(request), db.now_utc()
    params = {k: v[k] for k in ("name", "description", "publisher_required", "did_required", "attachment", "audience",
                                "enabled", "sort_order")}
    params.update(fields=json.dumps(fields, ensure_ascii=False), now=now, by=admin)
    with store.tx() as t:
        old = t.q1("SELECT * FROM manager_request_categories WHERE id=:i FOR UPDATE", i=pk) if pk else None
        if pk:
            if not old or old["version"] != version:
                return None
            t.x("UPDATE manager_request_categories SET name=:name, description=:description, "
                "publisher_required=:publisher_required, did_required=:did_required, attachment=:attachment, "
                "audience=:audience, enabled=:enabled, sort_order=:sort_order, fields=CAST(:fields AS jsonb), "
                "version=version+1, updated_at=:now, updated_by=:by WHERE id=:i", i=pk, **params)
        else:
            pk = t.q1("INSERT INTO manager_request_categories (name, description, publisher_required, did_required, "
                      "attachment, audience, enabled, sort_order, fields, created_at, created_by, updated_at, updated_by) "
                      "VALUES (:name,:description,:publisher_required,:did_required,:attachment,:audience,:enabled,"
                      ":sort_order,CAST(:fields AS jsonb),:now,:by,:now,:by) RETURNING id", **params)["id"]
        t.x("DELETE FROM manager_category_access WHERE category_id=:i", i=pk)
        for account_id in sorted(access):
            t.x("INSERT INTO manager_category_access (category_id, account_id) VALUES (:c,:a)", c=pk, a=account_id)

        def summary(c, f):
            return (f"{c['name']}; {'on' if c['enabled'] else 'off'}; audience {c['audience']}; "
                    f"publisher {'needed' if c['publisher_required'] else 'free'}; DID {'needed' if c['did_required'] else 'free'}; "
                    f"files {c['attachment']}; fields: {', '.join(x['key'] for x in f) or 'none'}")

        paudit.write(t, "category_saved" if old else "category_created", "admin", admin, target=f"category #{pk}",
                     old=summary(old, old["fields"]) if old else None, new=summary(v, fields),
                     detail=f"selected logins: {', '.join(map(str, sorted(access))) or 'none'}")
    audit.log("manager_category", "manager_request_category", pk, new=v["name"], detail="affiliate portal")
    return pk


# ------------------------------------------------------------------ settings and the buyer exposure check
@admin_page
@require_http_methods(["GET", "HEAD", "POST"])
def settings_page(request):
    recipients, zone_name, code = prefs.recipients_text(), prefs.own_zone_name(), 200
    if request.method == "POST":
        recipients = request.POST.get("recipients", "").replace("\x00", "").strip()
        zone_name = request.POST.get("zone", "")
        parts = [p for p in re.split(r"[,;\s]+", recipients) if p]
        good, bad = [], []
        for part in parts:
            try:
                good.append(maccounts.clean_email(part))
            except maccounts.Problem:
                bad.append(part[:80])
        good = list(dict.fromkeys(good))
        problem = ""
        if bad:
            problem = "Not valid: " + ", ".join(bad[:5]) + "."
        elif len(good) > MAX_RECIPIENTS:
            problem = f"At most {MAX_RECIPIENTS} addresses."
        elif zone_name and zone_name not in prefs.zone_choices():
            problem = "Choose a time zone from the list."
        if problem:
            messages.error(request, f"{problem} Nothing was saved.")
            code = 400
        else:
            new = ", ".join(good)
            for key, value in ((prefs.RECIPIENTS, new), (prefs.ZONE, zone_name)):
                old = prefs._setting(key)
                if old != value:
                    db.set_setting(key, value)
                    paudit.note("portal_setting", "admin", _admin(request), target=key, old=old, new=value)
                    audit.log("changed", "settings", key, old=old, new=value)
            messages.success(request, "Saved.")
            return _back("pa_settings")
    fallback = ", ".join(mainalerts.admin_to())
    return render(request, "portal/pa_settings.html", {
        "active": "pa_settings", "recipients": recipients, "zone": zone_name, "zones": prefs.zone_choices(),
        "app_zone": prefs.app_zone_name(), "fallback": fallback, "most": MAX_RECIPIENTS,
        "login_url": request.build_absolute_uri(reverse("manager:login"))}, status=code)


BUYER_TYPES = {"watchlist_buyer", "watchlist_target", "buyer_cap", "target_cap", "new_buyer", "lapsed_buyer"}


def exposure_rows():
    """Alert e-mails (outside the portal) that name buyers and can reach an affiliate manager. Read only."""
    everyone = store.q("SELECT name FROM affiliate_managers WHERE active AND all_alerts ORDER BY LOWER(name)")
    out = []
    for rule in store.q("SELECT * FROM alert_rules ORDER BY alert_type"):
        kind = rule["alert_type"]
        if kind in mainalerts.NO_MANAGER_COPY or not rule["enabled"]:
            continue
        try:
            subject, body = mailtemplates.get_template(kind, rule)
        except KeyError:
            continue
        text = f"{subject}\n{body}"
        what = []
        if "{buyer}" in text or (kind in BUYER_TYPES and any(m in text for m in ("{name}", "{target}"))):
            what.append("the buyer or target name")
        if "{campaign}" in text:
            what.append("the campaign name")
        if not what:
            continue
        ways = []
        if everyone:
            ways.append("“Gets ALL alerts”: " + ", ".join(m["name"] for m in everyone))
        if rule["cc_manager"] and kind not in BUYER_TYPES:
            ways.append("managers of the publisher get a copy")
        if ways:
            out.append({"label": rule["label"], "what": " and ".join(what), "ways": ways})
    return out


@admin_page
@require_safe
def exposure(request):
    checker = guard.Guard()
    names = [{"id": p["id"], "name": p["name"], "found": ", ".join(checker.found(p["name"])[:5])}
             for p in store.q("SELECT id, name FROM publishers ORDER BY LOWER(name), id")]
    legacy = store.q1("SELECT COUNT(*) AS n FROM publishers WHERE manager_id IS NOT NULL") if _has_column() else {"n": 0}
    return render(request, "portal/pa_exposure.html", {
        "active": "pa_settings", "mails": exposure_rows(), "publishers": [p for p in names if p["found"]],
        "legacy": legacy["n"], "terms": len(checker.terms)})


def _has_column():
    return bool(store.q1("SELECT 1 AS x FROM information_schema.columns WHERE table_schema = current_schema() "
                         "AND table_name='publishers' AND column_name='manager_id'"))


# ------------------------------------------------------------------ pending answers, and "log in as"
@admin_page
@require_safe
def pending_page(request):
    view = pending.admin_overview(force=True)
    rows = sorted(view["rows"], key=lambda r: (-r["total"], r["name"].lower()))
    return render(request, "portal/pa_pending.html", {
        "active": "pa_pending", "rows": rows, "total": view["total"], "managers": view["managers"],
        "for_admin": view["for_admin"], "days": pending.WINDOW_DAYS})


@admin_page
@require_POST
def manager_login_as(request, pk):
    account = sessions.account_row(pk)
    if not account:
        raise Http404("No such login")
    if not account["active"] or not account["manager_active"]:
        messages.error(request, "This login or this affiliate manager is switched off, so it cannot be opened.")
        return _back("pa_manager", pk)
    admin = _admin(request)
    from .. import views_security
    if views_security.needs_stepup(request):
        messages.info(request, "Type your code, then press “Log in as” again.")
        return views_security.stepup_redirect(request, reverse("pa_managers"))
    if not sessions.log_in_as(request, account):
        messages.error(request, "Could not switch. Sign in again and retry.")
        return _back("pa_managers")
    from .. import secnotice
    secnotice.send("login_as", admin, f"opened the manager portal as {account['email']}", _address(request))
    paudit.note("admin_login_as", "admin", admin, account_id=account["id"], target=account["email"],
                detail="admin looks at the portal as this manager (no password used)", address=_address(request))
    return HttpResponseRedirect(reverse("manager:home"))
