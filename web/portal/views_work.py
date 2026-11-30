"""Work queue: tick alerts and change many at once. The same five actions as the Streamlit page."""
import logging
from datetime import timedelta

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

import audit  # main project
import cases  # main project
import db  # main project
import v2_features  # main project
import workq  # main project

from . import attention, display, filters as F, labels
from .views_alerts import MAX_ID, MAX_NOTE, _overdue, filter_context, parse_due, reply_list

log = logging.getLogger("portal")

LIMIT = 200
CONFIRM_ABOVE = 20
ACTIONS = (("status", "Set team status"), ("assign", "Assign to a person"), ("due", "Set due time only"),
           ("note", "Add a note"), ("template", "Use a reply template"))
DUE_MODES = (("keep", "Keep as it is"), ("set", "Set this time"), ("remove", "Remove the due time"))


def _ids(values):
    out = []
    for value in values:
        value = str(value)
        if value.isascii() and value.isdigit() and len(value) <= 10 and 0 < int(value) <= MAX_ID and int(value) not in out:
            out.append(int(value))
    return out


def _form(data):
    action = data.get("action", "")
    return {"action": action if action in dict(ACTIONS) else "status",
            "status": data.get("status", ""), "person": F.clean_text(data.get("person"), 200),
            "due_mode": data.get("due_mode", "keep"), "due": str(data.get("due", ""))[:25],
            "note": str(data.get("note", "")).replace("\x00", "").replace("\r\n", "\n").strip(),
            "template": str(data.get("template", ""))[:200], "sure": data.get("sure") == "1"}


def _just_saved(alert_id, who, text):
    return bool(db.q1("SELECT 1 AS x FROM alert_notes WHERE alert_id=:a AND source='team' AND author=:w AND text=:t "
                      "AND created_at > :since LIMIT 1", a=alert_id, w=who, t=text.strip(),
                      since=db.now_utc() - timedelta(seconds=20)))


def _plan(form, chosen, who):
    """Check the form. -> (error text, function that changes ONE alert and returns True if it changed it)"""
    if not chosen:
        return "Tick at least one alert first. Nothing was changed.", None
    if len(chosen) > LIMIT:
        return f"Choose at most {LIMIT} alerts at a time. Nothing was changed.", None
    if len(chosen) > CONFIRM_ABOVE and not form["sure"]:
        return f"You chose {len(chosen)} alerts. Tick “Yes, apply to all selected” and press Apply again.", None
    if len(form["note"]) > MAX_NOTE:
        return f"The note is too long. Use at most {MAX_NOTE} characters.", None
    action = form["action"]

    if action == "status":
        status = form["status"]
        if status not in cases.STATUSES:
            return "Choose the new team status. Nothing was changed.", None
        text = form["note"] or f"Status set to {cases.label(status)} (bulk)"

        def apply(alert):
            if (alert.get("case_status") or "open") == status and _just_saved(alert["id"], who, text):
                return False
            workq.bulk_status([alert["id"]], status, who, form["note"] or None)
            return True

    elif action in ("assign", "due"):
        mode = form["due_mode"]
        if mode not in dict(DUE_MODES) or (action == "due" and mode == "keep"):
            return "Choose “Set this time” or “Remove the due time”. Nothing was changed.", None
        due = None
        if mode == "set":
            due, ok = parse_due(form["due"], display.timezone())
            if not ok or due is None:
                return "Write a valid due date and time. Nothing was changed.", None
        person = form["person"]
        if action == "assign" and person and person not in workq.people():
            return "That person is not in the list any more. Choose again. Nothing was changed.", None

        def apply(alert):
            new_person = person if action == "assign" else (alert.get("assigned_to") or "")
            new_due = db.to_dt(alert.get("due_at")) if mode == "keep" else due
            if new_person == (alert.get("assigned_to") or "") and new_due == db.to_dt(alert.get("due_at")):
                return False
            return bool(workq.assign([alert["id"]], new_person, new_due, who))

    elif action == "note":
        if not form["note"]:
            return "Write the note first. Nothing was changed.", None

        def apply(alert):
            if _just_saved(alert["id"], who, form["note"]):
                return False
            workq.bulk_note([alert["id"]], who, form["note"])
            return True

    else:
        template = next((r for r in reply_list() if r["name"] == form["template"]), None)
        if not template:
            return "Choose a reply template. Nothing was changed.", None

        def apply(alert):
            text = workq.reply_render(template["body"], alert.get("did"), alert.get("publisher_name"), alert["id"])
            if _just_saved(alert["id"], who, text):
                return False
            status = template["set_status"] if template["set_status"] in cases.STATUSES else None
            cases.add_note(alert["id"], "team", who, text, status)
            return True

    return "", apply


def _run(request, form, chosen):
    """Apply one action to the chosen alerts, one by one. -> True when the selection can be forgotten."""
    who = request.p2c_user["name"]
    error, apply = _plan(form, chosen, who)
    if error:
        messages.error(request, error)
        return False
    done = skipped = missing = 0
    broke = False
    try:
        for alert_id in chosen:
            alert = v2_features.alert_details(alert_id)
            if not alert or alert.get("alert_type") == "alert_response":
                missing += 1
            elif apply(alert):
                done += 1
            else:
                skipped += 1
    except Exception as e:
        log.error("Bulk action stopped: %s", type(e).__name__)
        broke = True
    title = dict(ACTIONS)[form["action"]]
    if done:
        audit.log("bulk_action", "alert", f"{done} alerts", detail=f"{title}: {done} alerts", who=who)
        attention.clear_cache()
    if broke:
        messages.error(request, f"Stopped after {done} of {len(chosen)} alerts because of a database problem. "
                                "Check the list, then try again for the rest.")
        return False
    words = [f"Done: {done} alert{'s' if done != 1 else ''} updated."]
    if skipped:
        words.append(f"{skipped} already had this, so nothing changed there.")
    if missing:
        words.append(f"{missing} no longer exist.")
    (messages.success if done else messages.info)(request, " ".join(words))
    return True


@require_http_methods(["GET", "HEAD", "POST"])
def work_queue(request):
    filters, search = F.from_query(request.GET)
    base = reverse("work_queue")
    query = F.query(filters, search)
    form, chosen = _form({}), []
    if request.method == "POST":
        form = _form(request.POST)
        chosen = _ids(request.POST.getlist("id"))
        if _run(request, form, chosen):
            view = request.GET.get("view", "")
            return HttpResponseRedirect(base + F.query(filters, search, int(view) if view.isascii() and view.isdigit()
                                                       and len(view) < 10 else None))
    now = db.now_utc()
    tz = display.timezone()
    rows = v2_features.search_alerts(search, LIMIT + 1, filters=filters, me=request.p2c_user["name"])
    more = len(rows) > LIMIT
    rows = rows[:LIMIT]
    shown = {int(r["id"]) for r in rows}
    hidden = [i for i in chosen if i not in shown]       # ticked, but no longer in this list (after an error)
    if request.method == "POST" and hidden:
        chosen = [i for i in chosen if i in shown]
    context = filter_context(request, filters, search, base)
    context.update({
        "active": "work_queue", "no_save": True, "action_url": base + query, "csv_url": reverse("alerts_csv") + query,
        "rows": [{"id": int(r["id"]), "subject": r.get("subject") or "(no subject)", "did": r.get("did") or "-",
                  "publisher": r.get("publisher") or "-", "type": labels.alert_type(r.get("alert_type")),
                  "created": display.short(db.to_dt(r.get("created_at")), tz), "team": labels.team(r.get("case_status")),
                  "email": labels.email(r.get("status")), "assigned": r.get("assigned_to") or "",
                  "due": display.short(db.to_dt(r["due_at"]), tz) if r.get("due_at") else "",
                  "overdue": _overdue(r, now), "checked": int(r["id"]) in chosen} for r in rows],
        "more": more, "limit": LIMIT, "confirm_above": CONFIRM_ABOVE, "form": form, "actions": ACTIONS,
        "due_modes": DUE_MODES, "assignees": workq.people(), "replies": reply_list(), "max_note": MAX_NOTE,
        "zone": getattr(tz, "key", "your time zone"),
    })
    return render(request, "portal/work_queue.html", context)
