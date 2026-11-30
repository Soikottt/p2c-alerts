"""Needs attention, the alert list with its slide-in panel, saved views and search."""
import re
from datetime import datetime, timedelta, timezone

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import cases  # main project
import db  # main project
import mailer  # main project
import v2_features  # main project
import workq  # main project

from . import attention, display, filters as F, labels, tables, timeline
from .safe import local_next

LIST_LIMIT = 1000
CSV_LIMIT = 5000
MAX_NOTE = 5000
MAX_VIEW_NAME = 60
DUE_PATTERN = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?$")
ALERT_CODE = re.compile(r"^\s*(?:#\s*A?|A)\s*(\d{1,10})\s*$", re.I)
MAX_ID = 2147483647


def _now():
    return datetime.now(timezone.utc)


def _closed(status):
    return (status or "open") in workq.CLOSED


def _overdue(row, now):
    due = db.to_dt(row.get("due_at"))
    return bool(due and due < now and not _closed(row.get("case_status")))


# ------------------------------------------------------------------ needs attention
@require_safe
def needs_attention(request):
    now = _now()
    tz = display.timezone()
    me = request.p2c_user["name"]
    failed_total, failed = attention.failed_emails(now)
    reply_total, replies = attention.new_replies(now)
    silent_total, silent = attention.unanswered_did_alerts()
    mine_total, mine = attention.assigned_to(me)
    overdue = attention.overdue_followups(now)
    context = {
        "active": "needs_attention",
        "health": attention.health(now),
        "kpis": [
            {"label": "Failed e-mails", "value": failed_total, "cls": "bad", "anchor": "failed"},
            {"label": "Replies to read", "value": reply_total, "cls": "info", "anchor": "replies"},
            {"label": "Overdue follow-ups", "value": "?" if overdue is None else len(overdue), "cls": "warn", "anchor": "followups"},
            {"label": "DIDs without answer", "value": silent_total, "cls": "warn", "anchor": "silent"},
        ],
        "failed_total": failed_total,
        "failed": [{"id": r["id"], "title": r["subject"],
                    "note": f"{display.short(db.to_dt(r['created_at']), tz)} · {str(r.get('last_error') or 'no error text')[:140]}"}
                   for r in failed],
        "failed_all": F.query(F.clean(workq.PRESETS["Failed e-mails"])),
        "reply_total": reply_total,
        "replies": [{"id": r["id"], "title": r["subject"],
                     "note": f"{display.short(db.to_dt(r['last_reply']), tz)} · {r.get('who') or 'someone'}"} for r in replies],
        "overdue_failed": overdue is None,
        "overdue_total": len(overdue or []),
        "overdue": [{"id": int(r["extra"]["root_id"]), "title": f"{r['did']} · {r['publisher'] or 'no publisher'}",
                     "code": r["code"], "note": f"was due {display.short(r['next_followup'], tz)}"}
                    for r in (overdue or [])[:attention.SHOWN]],
        "silent_total": silent_total,
        "silent": [{"id": r["id"], "title": r["subject"],
                    "note": f"{display.short(db.to_dt(r['created_at']), tz)} · {labels.team(r['case_status'])['label']}"} for r in silent],
        "mine_total": mine_total,
        "mine": [{"id": r["id"], "title": r["subject"], "overdue": _overdue(r, now),
                  "note": f"due {display.short(db.to_dt(r['due_at']), tz)}" if r.get("due_at") else "no due time"} for r in mine],
        "mine_all": F.query(F.clean(workq.PRESETS["My open"])),
        "shown": attention.SHOWN, "shown_mine": attention.SHOWN_MINE,
    }
    return render(request, "portal/needs_attention.html", context)


# ------------------------------------------------------------------ the list
def _search(request, filters, search, limit):
    return v2_features.search_alerts(search, limit, filters=filters, me=request.p2c_user["name"])


def _row(r, tz, now, selected, suffix):
    aid = int(r["id"])
    return {
        "id": aid, "subject": r.get("subject") or "(no subject)", "did": r.get("did") or "-",
        "publisher": r.get("publisher") or "-", "type": labels.alert_type(r.get("alert_type")),
        "email": labels.email(r.get("status")), "team": labels.team(r.get("case_status")),
        "assigned": r.get("assigned_to") or "", "overdue": _overdue(r, now),
        "due": display.short(db.to_dt(r["due_at"]), tz) if r.get("due_at") else "",
        "created": display.short(db.to_dt(r.get("created_at")), tz),
        "url": reverse("alert_detail", args=[aid]) + suffix,
        "selected": aid == selected,
    }


def _saved_views(user):
    out = []
    for r in workq.views_list(user["name"]):
        shared = not r["owner"]
        out.append({"id": r["id"], "name": r["name"], "shared": shared, "filters": F.from_view(r["filters"]),
                    "can_delete": not shared or user["role"] == "admin"})
    return out


def filter_context(request, filters, search, base):
    """The view chips and the search / filter form (used by the alert list and the work queue)."""
    views = _saved_views(request.p2c_user)
    current_view = next((v for v in views if str(v["id"]) == request.GET.get("view") and v["filters"] == filters), None)
    default = F.clean({})
    plain = not search and current_view is None
    chips = [{"name": "All", "url": base, "on": plain and filters == default}]
    for name, preset in workq.PRESETS.items():
        chips.append({"name": name, "url": base + F.query(F.clean(preset)), "on": plain and filters == F.clean(preset)})
    for v in views:
        chips.append({"name": v["name"], "url": base + F.query(v["filters"], view=v["id"]), "on": v is current_view,
                      "saved": True, "shared": v["shared"]})

    people = list(F.SPECIAL_PEOPLE) + [p for p in workq.people() if p not in F.SPECIAL_PEOPLE]
    if filters["asg"] not in people:
        people.append(filters["asg"])
    return {
        "list_base": base, "search": search, "filters": filters, "filtered": filters != default,
        "filter_count": len([1 for key in default if filters[key] != default[key]]),
        "chips": chips, "current_view": current_view,
        "team_options": labels.team_options(),
        "email_options": [(e, labels.email(e)["label"]) for e in F.EMAIL_CHOICES],
        "people": people,
        "day_options": [(d, f"Last {d} day{'s' if d != 1 else ''}") for d in
                        sorted(set(F.DAY_CHOICES) | ({filters["days"]} if filters["days"] else set()))],
        "view_fields": F.pairs(filters),
        "current_view_id": current_view["id"] if current_view else None,
    }


def _list_context(request, selected=None):
    filters, search = F.from_query(request.GET)
    now = _now()
    tz = display.timezone()
    base = reverse("alerts")
    context = filter_context(request, filters, search, base)
    rows = _search(request, filters, search, LIST_LIMIT + 1)
    too_many = len(rows) > LIST_LIMIT
    page = tables.paginate(rows[:LIST_LIMIT], request.GET.get("page"))
    view_id = context["current_view_id"]
    suffix = F.query(filters, search, view_id, page["page"])
    context.update({
        "active": "alerts",
        "rows": [_row(r, tz, now, selected, suffix) for r in page["rows"]],
        "page": page, "too_many": too_many, "limit": LIST_LIMIT,
        "previous_url": base + F.query(filters, search, view_id, page["page"] - 1) if page["page"] > 1 else "",
        "next_url": base + F.query(filters, search, view_id, page["page"] + 1) if page["page"] < page["pages"] else "",
        "csv_url": reverse("alerts_csv") + F.query(filters, search),
        "list_url": base + suffix, "list_query": suffix,
    })
    return context


@require_safe
def alerts(request):
    return render(request, "portal/alerts.html", _list_context(request))


@require_safe
def alerts_csv(request):
    filters, search = F.from_query(request.GET)
    tz = display.timezone()
    rows = _search(request, filters, search, CSV_LIMIT)

    def stamp(value):
        return db.to_dt(value).astimezone(tz).strftime("%Y-%m-%d %H:%M") if value else ""

    return tables.csv_response(
        "alerts.csv",
        ["Alert", "Subject", "DID", "Publisher", "Type", "E-mail status", "Team status", "Assigned to", "Due",
         "Created", "Sent", "To", "CC", "E-mail error"],
        ([f"A{r['id']}", r.get("subject"), r.get("did"), r.get("publisher"), labels.alert_type(r.get("alert_type")),
          labels.email(r.get("status"))["label"], labels.team(r.get("case_status"))["label"], r.get("assigned_to"),
          stamp(r.get("due_at")), stamp(r.get("created_at")), stamp(r.get("sent_at")), r.get("to_emails"),
          r.get("cc_emails"), r.get("last_error")] for r in rows))


# ------------------------------------------------------------------ one alert (the slide-in panel)
def _alert_or_404(pk):
    alert = v2_features.alert_details(pk)
    if not alert:
        raise Http404("No such alert")
    return alert


def reply_list():
    """The reply templates. Opening a page never writes to the database."""
    rows = db.q("SELECT name, body, set_status FROM reply_templates ORDER BY name")
    return rows or [{"name": n, "body": b, "set_status": s} for n, b, s in sorted(workq.DEFAULT_REPLIES)]


def _replies(alert):
    """The reply templates, filled in for this alert."""
    return [{"name": r["name"],
             "body": workq.reply_render(r["body"], alert.get("did"), alert.get("publisher_name"), alert["id"]),
             "status": r["set_status"] if r["set_status"] in cases.STATUSES else ""} for r in reply_list()]


def _panel_context(request, pk, list_query):
    alert = _alert_or_404(pk)
    now = _now()
    tz = display.timezone()
    history = timeline.build(pk, tz, show_all=request.GET.get("all") == "1")
    people = workq.people()
    assigned = alert.get("assigned_to") or ""
    if assigned and assigned not in people:
        people.append(assigned)
    status = alert.get("case_status") or "open"
    if status not in cases.STATUSES:
        status = "open"
    due = db.to_dt(alert.get("due_at"))
    here = reverse("alert_detail", args=[pk]) + list_query
    joiner = "&" if list_query else "?"
    facts = [
        ("Subject", display.text(alert.get("subject"))),
        ("Type", labels.alert_type(alert.get("alert_type"))),
        ("DID", display.text(alert.get("did"))),
        ("DID status", display.text(alert.get("did_status"))),
        ("To", display.text(alert.get("to_emails"))),
        ("CC", display.text(alert.get("cc_emails"))),
        ("Created", display.when(db.to_dt(alert.get("created_at")), tz)),
        ("Sent", display.when(db.to_dt(alert.get("sent_at")), tz)),
    ]
    kind, _, number = str(alert.get("snooze_key") or "").partition(":")
    follow_url = ""
    if alert.get("alert_type") in ("did_inactive", "did_new_no_calls") and kind == "did" and alert.get("did"):
        follow_url = reverse("did_detail", args=[int(number)])
    return {
        "follow_url": follow_url,
        "alert": {
            "id": pk, "name": alert.get("publisher_name") or labels.alert_type(alert.get("alert_type")),
            "subject": alert.get("subject") or "(no subject)", "did": alert.get("did") or "",
            "email": labels.email(alert.get("status")), "team": labels.team(alert.get("case_status")),
            "assigned": assigned, "due": display.when(due, tz) if due else "",
            "overdue": _overdue(alert, now), "failed": alert.get("status") == "failed",
            "error": alert.get("last_error") or "",
        },
        "facts": facts, "history": history, "people": people,
        "due_value": due.astimezone(tz).strftime("%Y-%m-%dT%H:%M") if due else "",
        "zone": getattr(tz, "key", "your time zone"),
        "status_value": status, "team_options": labels.team_options(), "replies": _replies(alert),
        "here": here, "close_url": reverse("alerts") + list_query, "all_url": here + joiner + "all=1",
        "max_note": MAX_NOTE,
    }


@require_safe
def alert_detail(request, pk):
    """The alert list with this alert's panel already open (a normal page, so links and Reload work)."""
    panel = _panel_context(request, pk, _clean_query(request))
    context = _list_context(request, selected=pk)
    context.update(panel)
    context["panel_open"] = True
    return render(request, "portal/alerts.html", context)


def _clean_query(request):
    filters, search = F.from_query(request.GET)
    view = request.GET.get("view", "")
    page = request.GET.get("page", "")
    return F.query(filters, search, int(view) if view.isascii() and view.isdigit() and len(view) < 10 else None,
                   int(page) if page.isascii() and page.isdigit() and len(page) < 7 else 1)


@require_safe
def alert_panel(request, pk):
    """Only the panel, for the script that slides it in."""
    response = render(request, "portal/_panel.html", _panel_context(request, pk, _clean_query(request)))
    response["X-P2C-Panel"] = "1"
    return response


# ------------------------------------------------------------------ changes
def _back(request, pk):
    return HttpResponseRedirect(local_next(request, reverse("alert_detail", args=[pk])))


@require_POST
def alert_note(request, pk):
    alert = _alert_or_404(pk)
    who = request.p2c_user["name"]
    text = str(request.POST.get("text", "")).replace("\x00", "").replace("\r\n", "\n").strip()
    if len(text) > MAX_NOTE:
        messages.error(request, f"The note is too long. Use at most {MAX_NOTE} characters.")
        return _back(request, pk)
    current = alert.get("case_status") or "open"
    chosen = request.POST.get("status", "")
    shown = request.POST.get("was", "")
    # The status is changed only if the person changed the box (a colleague may have changed it in the meantime).
    new_status = chosen if chosen in cases.STATUSES and chosen != shown and chosen != current else None
    if not text and not new_status:
        messages.error(request, "Write a note or change the status first.")
        return _back(request, pk)
    note = text or f"Status changed to {cases.label(new_status)}"
    repeat = db.q1("SELECT 1 AS x FROM alert_notes WHERE alert_id=:a AND source='team' AND author=:w AND text=:t "
                   "AND created_at > :since LIMIT 1", a=pk, w=who, t=note, since=_now() - timedelta(seconds=20))
    if repeat and not new_status:
        messages.info(request, "This note was already saved.", extra_tags=f"draft-{pk}")
        return _back(request, pk)
    cases.add_note(pk, "team", who, note, new_status)
    attention.clear_cache()
    messages.success(request, "Saved." if not new_status else f"Saved. Team status: {labels.team(new_status)['label']}.",
                     extra_tags=f"draft-{pk}")
    return _back(request, pk)


def parse_due(value, tz):
    """'2026-12-01T09:30' in your time zone -> (UTC time, ok). Empty means 'no due time'."""
    value = str(value or "").strip()
    if not value:
        return None, True
    if not DUE_PATTERN.match(value):
        return None, False
    try:
        local = datetime.fromisoformat(value)
    except ValueError:
        return None, False
    if not 2000 <= local.year <= 2100:
        return None, False
    return local.replace(tzinfo=tz, second=0, microsecond=0).astimezone(timezone.utc), True


@require_POST
def alert_assign(request, pk):
    alert = _alert_or_404(pk)
    person = str(request.POST.get("person", "")).replace("\x00", "").strip()
    old_person = alert.get("assigned_to") or ""
    if person and person != old_person and person not in workq.people():
        messages.error(request, "That person is not in the list any more. Choose again.")
        return _back(request, pk)
    tz = display.timezone()
    due, ok = parse_due(request.POST.get("due"), tz)
    if not ok:
        messages.error(request, "The due date is not valid.")
        return _back(request, pk)
    old_due = db.to_dt(alert.get("due_at"))
    if old_due and due and old_due.replace(second=0, microsecond=0) == due:
        due = old_due                                  # not changed: keep it exactly
    if person == old_person and due == old_due:
        messages.info(request, "Nothing was changed.")
        return _back(request, pk)
    workq.assign([pk], person, due, request.p2c_user["name"])
    attention.clear_cache()
    messages.success(request, "Assignment saved.")
    return _back(request, pk)


@require_POST
def alert_retry(request, pk):
    alert = _alert_or_404(pk)
    if alert.get("status") == "failed" and mailer.retry_failed(pk):
        attention.clear_cache()
        messages.success(request, f"A{pk} is back in the queue. The engine sends it within 5 minutes.")
    else:
        messages.info(request, f"A{pk} is not in the failed state, so nothing was changed.")
    return _back(request, pk)


# ------------------------------------------------------------------ saved views
@require_POST
def view_save(request):
    user = request.p2c_user
    filters, _ = F.from_query(request.POST)
    name = F.clean_text(request.POST.get("name"), MAX_VIEW_NAME)
    shared = request.POST.get("shared") == "1"
    fallback = reverse("alerts") + F.query(filters)
    if not name:
        messages.error(request, "Give the view a name first.")
        return HttpResponseRedirect(local_next(request, fallback))
    if name in workq.PRESETS or name == "All":
        messages.error(request, "That name is already used by a built-in view. Choose another name.")
        return HttpResponseRedirect(local_next(request, fallback))
    if shared and user["role"] != "admin" and db.q1("SELECT 1 AS x FROM saved_views WHERE owner='' AND name=:n", n=name):
        messages.error(request, "A shared view with this name exists. Only an admin can replace it.")
        return HttpResponseRedirect(local_next(request, fallback))
    workq.view_save(user["name"], name, filters, shared)
    row = db.q1("SELECT id FROM saved_views WHERE owner=:o AND name=:n ORDER BY id DESC LIMIT 1",
                o="" if shared else user["name"], n=name)
    messages.success(request, f"View “{name}” saved." + (" The words in the search box are not part of a view." if request.POST.get("q") else ""))
    return HttpResponseRedirect(reverse("alerts") + F.query(filters, view=row["id"] if row else None))


@require_POST
def view_delete(request, pk):
    user = request.p2c_user
    row = db.q1("SELECT id, owner, name FROM saved_views WHERE id=:i", i=pk)
    if not row or row["owner"] not in ("", user["name"]):
        messages.error(request, "That view does not exist any more.")
    elif row["owner"] == "" and user["role"] != "admin":
        messages.error(request, "Only an admin can delete a shared view.")
    else:
        workq.view_delete(pk, user["name"])
        messages.success(request, f"View “{row['name']}” deleted.")
    return HttpResponseRedirect(reverse("alerts"))


# ------------------------------------------------------------------ search everything
@require_safe
def search(request):
    words = F.clean_text(request.GET.get("q"), 200)
    code = ALERT_CODE.match(words)
    if code and int(code.group(1)) <= MAX_ID and db.q1("SELECT 1 AS x FROM alerts WHERE id=:i", i=int(code.group(1))):
        return HttpResponseRedirect(reverse("alert_detail", args=[int(code.group(1))]))
    found = v2_features.global_search(words, per_kind=20) if words else []
    routes = {"alert": ("Alerts", "alert_detail"), "did": ("DIDs", "did_detail"),
              "publisher": ("Publishers", "publisher_detail"), "buyer": ("Buyers", "buyer_detail")}
    groups = []
    for kind, (title, route) in routes.items():
        items = [{"title": r["title"], "sub": r["sub"], "url": reverse(route, args=[r["id"]])} for r in found if r["kind"] == kind]
        if items:
            groups.append({"title": title, "items": items, "more": kind == "alert" and len(items) == 20,
                           "more_url": reverse("alerts") + F.query(F.clean({}), words)})
    return render(request, "portal/search.html", {
        "active": "", "words": words, "groups": groups, "short": bool(words) and len(words) < 2})
