"""Follow-ups, DID lifecycle and the page of one DID."""
import logging

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import cases  # main project
import db  # main project
import followups  # main project
import retire_notes  # main project

from . import attention, display, filters as F, followctl, labels, tables, views_numbers
from .safe import local_next

log = logging.getLogger("portal")

TABS = (("upcoming", "Upcoming"), ("overdue", "Overdue"), ("completed", "Completed"), ("cancelled", "Cancelled"))
HISTORY = 500


def _page_links(base, params, page):
    from urllib.parse import urlencode

    def url(number):
        query = [(k, v) for k, v in params if v] + ([("page", number)] if number > 1 else [])
        return base + ("?" + urlencode(query) if query else "")

    return {"previous_url": url(page["page"] - 1) if page["page"] > 1 else "",
            "next_url": url(page["page"] + 1) if page["page"] < page["pages"] else ""}


def _matches(words, *values):
    if not words:
        return True
    text = " ".join(str(v or "") for v in values).lower()
    return all(part in text for part in words.lower().split())


def _did_url(did_id):
    return reverse("did_detail", args=[did_id]) if did_id else ""


# ------------------------------------------------------------------ follow-ups
def _follow_lists(now):
    """-> ({tab: [raw rows]}, [automatically cancelled], number of tracked DIDs, True if the list could not be built)"""
    lists = {name: [] for name, _ in TABS}
    automatic, tracked, broken = [], 0, False
    pauses = followctl.all_pauses()
    try:
        rows = followups.upcoming(now)
        tracked = len(rows)
        lists["upcoming"], lists["overdue"] = followctl.split(rows, pauses, now)
        history = followups.history(HISTORY)
        lists["completed"] = [h for h in history if "CANCELLED" not in h["kind"]]
        automatic = [h for h in history if "CANCELLED" in h["kind"]]
    except Exception as e:
        log.error("Follow-up list could not be built: %s", type(e).__name__)
        broken = True
    # cancelled by a person: read from the pauses themselves, so every cancelled number is listed and can be resumed
    cancelled = [d for d, until in pauses.items() if followctl.pause_kind(until, now) == "cancelled"]
    if cancelled:
        reasons = {r["entity_key"]: r["reason"] for r in db.q("SELECT entity_key, reason FROM snoozes WHERE entity_key LIKE 'did:%'")}
        for d in db.q_in("SELECT d.id, d.number, d.status, COALESCE(p.name, d.affiliate_name, '') AS pub FROM dids d "
                         "LEFT JOIN publishers p ON p.id=d.publisher_id WHERE d.id IN :i ORDER BY d.number", "i", cancelled):
            lists["cancelled"].append({"did_id": d["id"], "did": d["number"], "publisher": d["pub"],
                                       "reason": reasons.get(followctl.key(d["id"])) or "", "did_status": d["status"]})
    return lists, automatic, tracked, broken


def _scheduled_row(r, tz):
    text, colour = followctl.status_words(r)
    root = (r.get("extra") or {}).get("root_id")
    return {"code": r["code"], "alert_url": reverse("alert_detail", args=[int(root)]) if root else "",
            "did": r["did"], "url": _did_url(r["did_id"]), "publisher": r["publisher"] or "-", "kind": r["kind"],
            "next": display.short(r.get("next_followup"), tz), "status": text, "colour": colour,
            "will": r["will_send"], "answer": r.get("previous_response") or ""}


def _history_row(h, tz):
    return {"when": display.short(h.get("when"), tz), "code": h["code"],
            "alert_url": reverse("alert_detail", args=[int(h["alert_id"])]), "kind": h["kind"], "did": h["did"],
            "publisher": h["publisher"] or "-", "email": labels.email(h["email_status"]), "answer": h["response"] or "",
            "team": labels.team(h["case"]), "note": h.get("note") or ""}


def _tab(value):
    return value if value in dict(TABS) else "upcoming"


def _follow_filtered(request, now):
    tab = _tab(request.GET.get("tab"))
    words = F.clean_text(request.GET.get("q"), 100)
    lists, automatic, tracked, broken = _follow_lists(now)
    rows = [r for r in lists[tab] if _matches(words, r.get("code"), r.get("did"), r.get("publisher"))]
    automatic = [r for r in automatic if _matches(words, r.get("code"), r.get("did"), r.get("publisher"))]
    return tab, words, lists, rows, automatic, tracked, broken


@require_safe
def follow_ups(request):
    now = db.now_utc()
    tz = display.timezone()
    tab, words, lists, rows, automatic, tracked, broken = _follow_filtered(request, now)
    page = tables.paginate(rows, request.GET.get("page"))
    make = {"upcoming": _scheduled_row, "overdue": _scheduled_row, "completed": _history_row}.get(tab)
    if tab == "cancelled":
        shown = [{**r, "url": _did_url(r["did_id"])} for r in page["rows"]]
    else:
        shown = [make(r, tz) for r in page["rows"]]
    base = reverse("follow_ups")
    from urllib.parse import urlencode
    csv_query = urlencode([(k, v) for k, v in (("tab", tab), ("q", words)) if v])
    context = {
        "active": "follow_ups", "tab": tab, "words": words, "rows": shown, "page": page, "broken": broken,
        "tabs": [{"key": k, "name": n, "count": len(lists[k]), "on": k == tab, "url": f"{base}?tab={k}"} for k, n in TABS],
        "kpis": [{"label": "Upcoming", "value": "?" if broken else len(lists["upcoming"]), "cls": "info", "url": f"{base}?tab=upcoming"},
                 {"label": "Overdue", "value": "?" if broken else len(lists["overdue"]), "cls": "bad", "url": f"{base}?tab=overdue"},
                 {"label": "Cancelled", "value": len(lists["cancelled"]), "cls": "", "url": f"{base}?tab=cancelled"},
                 {"label": "All tracked DIDs", "value": "?" if broken else tracked, "cls": "", "url": reverse("dids")}],
        "automatic": [_history_row(r, tz) for r in automatic[:100]] if tab == "cancelled" else [],
        "automatic_total": len(automatic) if tab == "cancelled" else 0,
        "csv_url": reverse("follow_ups_csv") + ("?" + csv_query if csv_query else ""),
        **_page_links(base, [("tab", tab), ("q", words)], page),
    }
    return render(request, "portal/follow_ups.html", context)


@require_safe
def follow_ups_csv(request):
    now = db.now_utc()
    tz = display.timezone()
    tab, _, _, rows, automatic, _, broken = _follow_filtered(request, now)
    if broken and tab != "cancelled":
        raise Http404("The follow-up list could not be built")

    def stamp(value):
        return value.astimezone(tz).strftime("%Y-%m-%d %H:%M") if value else ""

    if tab == "completed":
        return tables.csv_response(
            "followups_completed.csv", ["When", "Code", "Kind", "DID", "Publisher", "E-mail", "Answer", "Team status"],
            ([stamp(h["when"]), h["code"], h["kind"], h["did"], h["publisher"], labels.email(h["email_status"])["label"],
              h["response"], labels.team(h["case"])["label"]] for h in rows))
    if tab == "cancelled":
        everything = [["", r["did"], r["publisher"], r["reason"]] for r in rows]
        everything += [[stamp(h["when"]), h["did"], h["publisher"], h.get("note") or "Cancelled automatically"] for h in automatic]
        return tables.csv_response("followups_cancelled.csv", ["When", "DID", "Publisher", "Why"], everything)
    return tables.csv_response(
        f"followups_{tab}.csv", ["Code", "DID", "Publisher", "Kind", "Next follow-up", "Will send", "Status", "Last answer"],
        ([r["code"], r["did"], r["publisher"], r["kind"], stamp(r.get("next_followup")), r["will_send"],
          followctl.status_words(r)[0], r.get("previous_response")] for r in rows))


# ------------------------------------------------------------------ DID lifecycle
def _lifecycle_filtered(request, now):
    everything = followctl.lifecycle(now)
    state = request.GET.get("state", "")
    state = state if state in followctl.STATES else ""
    words = F.clean_text(request.GET.get("q"), 100)
    rows = [d for d in everything if (not state or d["state"] == state)
            and _matches(words, d["number"], d["pub"], d.get("label"))]
    return everything, state, words, rows


def _deleted():
    return db.q("SELECT at, actor, entity_id, detail FROM audit_log WHERE entity_type='did' AND action ILIKE '%delet%' "
                "ORDER BY id DESC LIMIT 200")


@require_safe
def dids(request):
    now = db.now_utc()
    tz = display.timezone()
    everything, state, words, rows = _lifecycle_filtered(request, now)
    counts = {}
    for d in everything:
        counts[d["state"]] = counts.get(d["state"], 0) + 1
    page = tables.paginate(rows, request.GET.get("page"))
    base = reverse("dids")
    from urllib.parse import urlencode
    query = urlencode([(k, v) for k, v in (("state", state), ("q", words)) if v])
    chips = [{"name": "All", "count": len(everything), "url": base, "on": not state}]
    chips += [{"name": s, "count": counts[s], "url": base + "?" + urlencode({"state": s}), "on": s == state}
              for s in followctl.STATES if counts.get(s) or s == state]
    return render(request, "portal/dids.html", {
        "active": "dids", "chips": chips, "state": state, "words": words, "page": page,
        "rows": [{"url": _did_url(d["id"]), "number": d["number"], "label": d.get("label") or "", "publisher": d["pub"] or "-",
                  "state": d["state"], "colour": followctl.STATE_COLOURS[d["state"]],
                  "last_call": display.short(db.to_dt(d.get("last_call_at")), tz),
                  "last_alert": display.short(d["last_alert"], tz)} for d in page["rows"]],
        "deleted": [{"when": display.short(db.to_dt(r["at"]), tz), "who": r["actor"] or "system", "id": r["entity_id"],
                     "detail": r["detail"] or ""} for r in _deleted()],
        "csv_url": reverse("dids_csv") + ("?" + query if query else ""),
        **_page_links(base, [("state", state), ("q", words)], page),
    })


@require_safe
def dids_csv(request):
    tz = display.timezone()
    _, _, _, rows = _lifecycle_filtered(request, db.now_utc())

    def stamp(value):
        return db.to_dt(value).astimezone(tz).strftime("%Y-%m-%d %H:%M") if value else ""

    return tables.csv_response(
        "did_lifecycle.csv",
        ["DID", "Label", "Publisher", "State", "DID status", "Last call", "Last alert", "Monthly cost"],
        ([d["number"], d.get("label"), d["pub"], d["state"], d.get("status"), stamp(d.get("last_call_at")),
          stamp(d["last_alert"]), d.get("monthly_cost")] for d in rows))


# ------------------------------------------------------------------ one DID
def _did_or_404(pk, now):
    found = followctl.lifecycle(now, pk)
    if not found:
        raise Http404("No such DID")
    return found[0]


def _did_alerts(pk, limit):
    return db.q("SELECT id, alert_type, subject, status, created_at, case_status FROM alerts WHERE snooze_key=:k "
                "ORDER BY id DESC LIMIT :n", k=followctl.key(pk), n=limit)


def _did_history(pk, limit):
    return db.q("SELECT at, actor, action, old_value, new_value, detail FROM audit_log "
                "WHERE did_id=:i OR (entity_type='did' AND entity_id=:s) ORDER BY id DESC LIMIT :n",
                i=int(pk), s=str(int(pk)), n=limit)


@require_safe
def did_detail(request, pk):
    now = db.now_utc()
    tz = display.timezone()
    d = _did_or_404(pk, now)
    saved = followctl.current(pk)
    kind = followctl.pause_kind(saved["until"], now) if saved else ""
    try:
        found = followctl.upcoming_for(pk, now)
        broken = False
    except Exception as e:
        log.error("Follow-up list could not be built: %s", type(e).__name__)
        found, broken = [], True
    schedule, previews = [], []
    for r in found:
        row = _scheduled_row(r, tz)
        row.update(why=r.get("why") or "", sent=r.get("followups_sent") or 0)
        schedule.append(row)
        if request.GET.get("preview") == "1" and r.get("scheduled"):
            try:
                subject, text, _ = followups.preview(r, now)
                previews.append({"kind": r["kind"], "subject": subject, "text": text})
            except Exception as e:
                log.error("Preview could not be built: %s", type(e).__name__)
                previews.append({"kind": r["kind"], "subject": "", "text": "The preview could not be built."})
    queued = db.q("SELECT id FROM alerts WHERE snooze_key=:k AND status='pending' AND alert_type IN ('did_inactive','did_new_no_calls') "
                  "ORDER BY id", k=followctl.key(pk))
    alerts_ = _did_alerts(pk, 100)
    history = _did_history(pk, 100)
    here = reverse("did_detail", args=[pk])
    retired = d.get("status") == "retired"
    retired_line = retire_notes.latest(pk) if retired else None
    retired_when, retired_how = retire_notes.retired_at(pk, d.get("notes")) if retired else (None, "")
    from datetime import timedelta
    return render(request, "portal/did.html", {
        "active": "dids", "did": d, "title": f"DID {d['number']}",
        "state": {"label": d["state"], "cls": followctl.STATE_COLOURS[d["state"]]},
        "facts": [("Label", display.text(d.get("label"))), ("Publisher", display.text(d["pub"])),
                  ("DID status", display.text(d.get("status")) + (f" (found retired {display.when(db.to_dt(retired_when), tz)})" if retired_when else "")), ("Added", display.when(db.to_dt(d.get("added_at")), tz)),
                  ("Last call", display.when(db.to_dt(d.get("last_call_at")), tz)),
                  ("Last alert", display.when(d["last_alert"], tz)),
                  ("Next charge", display.when(db.to_dt(d.get("next_charge_at")), tz)),
                  ("Never alert", display.yes_no(d.get("never_alert")))],
        "retired_line": ({"note": (retired_line or {}).get("note") or "", "who": (retired_line or {}).get("noted_by") or "-",
                          "when": display.when(db.to_dt(retired_line["noted_at"]), tz) if retired_line else "",
                          "retired_when": display.when(db.to_dt(retired_when), tz) if retired_when else "",
                          "retired_how": retired_how} if retired else None),
        "pause": {"kind": kind, "until": display.when(saved["until"], tz), "reason": saved["reason"]} if saved else None,
        "schedule": schedule, "broken": broken, "previews": previews,
        "preview_asked": request.GET.get("preview") == "1",
        "queued": [{"id": r["id"], "url": reverse("alert_detail", args=[r["id"]])} for r in queued],
        "default_date": (now + timedelta(days=3)).date().isoformat(),
        "min_date": (now + timedelta(days=1)).date().isoformat(),
        "max_date": (now + followctl.MAX_AHEAD - timedelta(days=1)).date().isoformat(),
        "here": here, "max_days": followctl.MAX_DAYS,
        "note_alert": views_numbers.newest_alert(pk), "statuses": [(s, cases.label(s)) for s in cases.STATUSES],
        "alerts": [{"id": a["id"], "url": reverse("alert_detail", args=[a["id"]]), "subject": a["subject"] or "(no subject)",
                    "type": labels.alert_type(a["alert_type"]), "created": display.short(db.to_dt(a["created_at"]), tz),
                    "email": labels.email(a["status"]), "team": labels.team(a["case_status"])} for a in alerts_],
        "history": [{"when": display.short(db.to_dt(r["at"]), tz), "who": r["actor"] or "system",
                     "action": labels.alert_type(r["action"]), "before": r["old_value"] or "", "after": r["new_value"] or "",
                     "detail": r["detail"] or ""} for r in history],
    })


@require_safe
def did_alerts_csv(request, pk):
    _did_or_404(pk, db.now_utc())
    tz = display.timezone()
    return tables.csv_response(
        f"did_{pk}_alerts.csv", ["Alert", "Date", "Type", "Subject", "E-mail", "Team"],
        ([f"A{a['id']}", db.to_dt(a["created_at"]).astimezone(tz).strftime("%Y-%m-%d %H:%M"),
          labels.alert_type(a["alert_type"]), a["subject"], labels.email(a["status"])["label"],
          labels.team(a["case_status"])["label"]] for a in _did_alerts(pk, 5000)))


@require_safe
def did_history_csv(request, pk):
    _did_or_404(pk, db.now_utc())
    tz = display.timezone()
    return tables.csv_response(
        f"did_{pk}_history.csv", ["When", "Who", "Action", "Before", "After", "Details"],
        ([db.to_dt(r["at"]).astimezone(tz).strftime("%Y-%m-%d %H:%M"), r["actor"] or "system", r["action"], r["old_value"],
          r["new_value"], r["detail"]] for r in _did_history(pk, 5000)))


@require_POST
def did_follow_up(request, pk, action):
    now = db.now_utc()
    did = _did_or_404(pk, now)
    who = request.p2c_user["name"]
    back = HttpResponseRedirect(local_next(request, reverse("did_detail", args=[pk])))
    if action == "pause":
        days = str(request.POST.get("days", "")).strip()
        if not (days.isascii() and days.isdigit() and len(days) < 5 and 1 <= int(days) <= followctl.MAX_DAYS):
            messages.error(request, f"Write the number of days, from 1 to {followctl.MAX_DAYS}. Nothing was changed.")
            return back
        until = followctl.pause(did, int(days), who)
        messages.success(request, f"Follow-ups paused until {display.when(until, display.timezone())}.")
    elif action == "move":
        until = followctl.parse_date(request.POST.get("date"), now)
        if not until:
            messages.error(request, "Pick a date in the future (at most two years away). Nothing was changed.")
            return back
        followctl.move(did, until, who)
        messages.success(request, f"Follow-up moved. Nothing is sent before {display.when(until, display.timezone())}.")
    elif action == "resume":
        if followctl.resume(did, who):
            messages.success(request, "Pause removed. Check “Next follow-up” to see what happens now.")
        else:
            messages.info(request, "This number is not paused, so nothing was changed.")
    elif action == "cancel":
        followctl.cancel(did, who)
        messages.success(request, "Follow-ups cancelled. Nothing is sent for this number until you press Resume.")
    else:
        raise Http404("No such action")
    attention.clear_cache()
    return back
