"""Custom alerts (admin only): 'tell me when this reaches that number'. The engine part is customalerts.py in the main folder."""
from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import customalerts  # main project
import db  # main project
import timeutil  # main project

from . import display
from .views_admin import admins_only

SHOWN = ("name", "note", "publisher_id", "buyer_id", "did_id", "campaign_name", "target_name", "metric", "threshold", "headsup",
         "period", "since_date", "cc_emails", "off_after", "ends_on", "telegram")


def _tg_ready():
    try:
        import notify
        return notify.telegram_configured()
    except Exception:
        return False


def _choices():
    since = db.now_utc().replace(microsecond=0) - __import__("datetime").timedelta(days=90)
    return {"publishers": db.q("SELECT id, name FROM publishers ORDER BY LOWER(name), id"),
            "buyers": db.q("SELECT id, name FROM buyers ORDER BY LOWER(name), id"),
            "dids": db.q("SELECT id, number, label FROM dids ORDER BY number"),
            "campaigns": [r["campaign_name"] for r in db.q(
                "SELECT DISTINCT campaign_name FROM calls WHERE campaign_name IS NOT NULL AND call_at >= :s ORDER BY 1 LIMIT 300", s=since)],
            "targets": [r["name"] for r in db.q("SELECT DISTINCT name FROM targets WHERE name IS NOT NULL ORDER BY 1 LIMIT 300")]}


def _allowed(choices):
    return {"publishers": {r["id"] for r in choices["publishers"]}, "buyers": {r["id"] for r in choices["buyers"]},
            "dids": {r["id"] for r in choices["dids"]}}


def _form_values(rule):
    """A saved rule in the shape the form needs (all text)."""
    out = {}
    for key in SHOWN:
        value = rule.get(key)
        if key in ("off_after", "telegram"):
            out[key] = "on" if value else ""
        elif key in ("threshold", "headsup") and value is not None:
            out[key] = f"{float(value):g}"
        else:
            out[key] = "" if value is None else str(value)
    return out


def _rows(now):
    tz = display.timezone()
    shown = []
    for a in customalerts.rows():
        value, start, key = None, None, None
        if a["active"]:
            try:
                value, start, key = customalerts.measure(a, now)
            except Exception:
                value = None
        thr = float(a["threshold"])
        shown.append({
            "id": a["id"], "name": a["name"], "note": a["note"], "active": a["active"], "scope": customalerts.scope_text(a),
            "what": customalerts.what_text(a), "period": customalerts.period_text(a), "limit": customalerts.number(thr, a["metric"]),
            "headsup": customalerts.number(a["headsup"], a["metric"]) if a["headsup"] is not None else "",
            "now": customalerts.number(value, a["metric"]) if value is not None else "-",
            "pct": min(100, round((value or 0) / thr * 100)) if value is not None and thr else 0,
            "state": ("Paused" if not a["active"] else "Reached" if a["fired_key"] and a["fired_key"] == key else
                      "Heads-up sent" if a["headsup_key"] and a["headsup_key"] == key else "Watching"),
            "cc": a["cc_emails"], "telegram": a["telegram"], "ends_on": a["ends_on"].isoformat() if a["ends_on"] else "", "off_after": a["off_after"],
            "last": display.when(db.to_dt(a["last_fired_at"]), tz) if a["last_fired_at"] else "never", "by": a["created_by"] or "-"})
    return shown


def _render(request, form, errors=None, editing=None, code=200):
    now = db.now_utc()
    return render(request, "portal/custom_alerts.html", {
        "active": "custom_alerts", "rows": _rows(now), "form": form, "errors": errors or {}, "editing": editing,
        "choices": _choices(), "metrics": [(k, v[0]) for k, v in customalerts.METRICS.items()],
        "periods": list(customalerts.PERIODS.items()), "tg_ready": _tg_ready(), "tzname": str(timeutil.tz()), "max_rules": customalerts.MAX_RULES}, status=code)


def _blank():
    return {"name": "", "note": "", "publisher_id": "", "buyer_id": "", "did_id": "", "campaign_name": "", "target_name": "",
            "metric": "converted", "threshold": "", "headsup": "", "period": "today", "since_date": "", "cc_emails": "",
            "off_after": "", "ends_on": "", "telegram": ""}


@require_safe
def page(request):
    denied = admins_only(request)
    if denied:
        return denied
    return _render(request, _blank())


@require_safe
def edit_page(request, pk):
    denied = admins_only(request)
    if denied:
        return denied
    rule = customalerts.get(pk)
    if not rule:
        raise Http404()
    return _render(request, _form_values(rule), editing=pk)


def _back():
    return HttpResponseRedirect(reverse("custom_alerts"))


@require_POST
def save(request):
    denied = admins_only(request)
    if denied:
        return denied
    raw_id = request.POST.get("id", "")
    editing = int(raw_id) if raw_id.isascii() and raw_id.isdigit() and len(raw_id) <= 9 else None
    if editing is not None and not customalerts.get(editing):
        messages.error(request, "This alert does not exist any more.")
        return _back()
    form = {k: request.POST.get(k, "") for k in SHOWN}
    values, problems = customalerts.check(form, _allowed(_choices()))
    if problems:
        messages.error(request, "Please fix the marked fields.")
        return _render(request, form, problems, editing, 400)
    who = request.p2c_user["name"]
    if editing is not None:
        customalerts.update(editing, values, who)
        rule_id = editing
        messages.success(request, "Saved. It can fire again today if the number is reached.")
    else:
        rule_id, why = customalerts.add(values, who)
        if not rule_id:
            messages.error(request, why)
            return _render(request, form, {}, None, 400)
    try:
        rule = [r for r in customalerts.rows() if r["id"] == rule_id][0]
        value, _start, _key = customalerts.measure(rule, db.now_utc())
        messages.info(request, f"Right now: {customalerts.number(value, rule['metric'])} of {customalerts.number(rule['threshold'], rule['metric'])} "
                               f"({customalerts.what_text(rule)}, {customalerts.period_text(rule)}).")
    except Exception:
        pass
    return _back()


@require_POST
def toggle(request, pk):
    denied = admins_only(request)
    if denied:
        return denied
    rule = customalerts.get(pk)
    if not rule:
        messages.error(request, "This alert does not exist any more.")
    else:
        customalerts.set_active(pk, not rule["active"], request.p2c_user["name"])
        messages.success(request, "Switched on again." if not rule["active"] else "Paused.")
    return _back()


@require_POST
def remove(request, pk):
    denied = admins_only(request)
    if denied:
        return denied
    messages.success(request, "Removed.") if customalerts.remove(pk, request.p2c_user["name"]) else messages.error(request, "This alert does not exist any more.")
    return _back()
