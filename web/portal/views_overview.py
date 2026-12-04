"""Dashboard, Cap overview, Follow-up schedule and Schedule: the same numbers as the Streamlit pages, to look at.

All sums and rules come from the main project (rules, insights, capview, followups, tasks), so both apps agree.
"""
import json
import logging
import re
from datetime import timedelta

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

import capview  # main project
import cases  # main project
import db  # main project
import dids as didtools  # main project
import followups  # main project
import insights  # main project
import ringba_client as rc  # main project
import rules  # main project
import tasks  # main project
from timeutil import fmt, tz as call_timezone  # main project

from . import attention, display, labels, ringbajob, tables
from .safe import scrub

log = logging.getLogger("portal")


def _one(sql, **values):
    return int((db.q1(sql, **values) or {}).get("n") or 0)


def _ago(value, now):
    if not value:
        return "never"
    minutes = max(0, int((now - db.to_dt(value)).total_seconds() // 60))
    if minutes < 90:
        return f"{minutes} min ago"
    if minutes < 48 * 60:
        return f"{minutes // 60} h ago"
    return f"{minutes // 1440} days ago"


def _usage_cell(percent):
    """A bar with the number; red from 100%, orange from 80%."""
    if percent is None:
        return tables.cell(None, num=True)
    colour = "bad" if percent >= 100 else "warn" if percent >= 80 else ""
    return tables.cell(f"{percent:g}%", colour=colour, csv=percent, num=True, bar=min(max(percent, 0), 100))


def _words(value):
    return tables.cell(value)


def _num(value):
    return tables.cell(value, num=True)


# ------------------------------------------------------------------ Dashboard
def _call_tiles(now):
    """Today / Yesterday / Last 7 days: the official Ringba numbers when all are loaded, else the stored calls."""
    today = insights.today(now)
    ranges = (("Today", today, today), ("Yesterday", today - timedelta(days=1), today - timedelta(days=1)),
              ("Last 7 days", today - timedelta(days=6), today))
    official = all(insights.covered(a, b, now) for _, a, b in ranges)
    out = []
    zone = call_timezone()
    for label, first, last in ranges:
        if official:
            total = insights.totals(first, last)
            extra = (f"Connected {int(total['connected'])} · Converted {int(total['converted'])} · "
                     f"Paid {int(total['paid'])} · Profit ${float(total['profit']):,.2f}")
        else:
            from datetime import datetime, time, timezone as utc
            start = datetime.combine(first, time.min, tzinfo=zone).astimezone(utc.utc)
            end = datetime.combine(last + timedelta(days=1), time.min, tzinfo=zone).astimezone(utc.utc)
            total = db.q1("SELECT COUNT(*) AS calls, COUNT(*) FILTER (WHERE connected) AS connected, "
                          "COUNT(*) FILTER (WHERE converted) AS converted, COUNT(*) FILTER (WHERE paid) AS paid "
                          "FROM calls WHERE call_at >= :s AND call_at < :e", s=start, e=end)
            extra = f"Connected {total['connected']} · Converted {total['converted']} · Paid {total['paid']}"
        out.append({"label": label, "calls": f"{int(total['calls']):,}", "extra": extra})
    return official, out


def _dashboard_caps(now):
    links = didtools.active_links()
    numbers = insights.Usage(now)
    names = {kind: {r["id"]: r["name"] for r in db.q(f"SELECT id, name FROM {kind}s")} for kind in ("publisher", "buyer")}
    rows = []
    for cap in db.q("SELECT * FROM caps WHERE active = TRUE"):
        if cap["entity_type"] not in names or not didtools.cap_has_active_did(cap, links):
            continue
        used = rules.cap_usage(cap, now, ent_name=names[cap["entity_type"]].get(cap["entity_id"]), ins=numbers)
        rows.append({**cap, "label": used["name"], "used": used["usage"], "pct": round(used["pct"], 1)})
    rows.sort(key=lambda r: -r["pct"])
    return tables.Listing.of("caps_now", ["Name", "Type", "Period", "Counts", "Used", "Cap", "Used %"], rows,
                             lambda r: [_words(r["label"]), _words(r["entity_type"]), _words(r["period"]), _words(r["metric"]),
                                        _num(r["used"]), _num(r["cap_value"]), _usage_cell(r["pct"])],
                             "No active cap to show. Add caps on the Caps page.")


def _dashboard_targets():
    names = {b["id"]: b["name"] for b in db.q("SELECT id, name FROM buyers")}
    rows = []
    for t in db.q("SELECT * FROM targets WHERE active = TRUE AND counts_at IS NOT NULL AND (daily_cap IS NOT NULL "
                  "OR monthly_cap IS NOT NULL OR all_time_cap IS NOT NULL)"):
        for period, cap, used in (("daily", t["daily_cap"], t["count_day"]), ("monthly", t["monthly_cap"], t["count_month"]),
                                  ("global", t.get("all_time_cap"), t.get("count_total"))):
            if cap:
                rows.append({"target": t["name"], "buyer": t["buyer_name"] or names.get(t["buyer_id"]) or "", "period": period,
                             "used": used or 0, "cap": cap, "pct": round((used or 0) / cap * 100, 1)})
    rows.sort(key=lambda r: -r["pct"])
    return tables.Listing.of("target_caps_now", ["Target", "Buyer", "Period", "Used", "Cap", "Used %"], rows,
                             lambda r: [_words(r["target"]), _words(r["buyer"]), _words(r["period"]), _num(r["used"]),
                                        _num(r["cap"]), _usage_cell(r["pct"])],
                             "No buyer target cap with usage yet.")


def _latest_alerts(tz):
    rows = db.q("SELECT id, created_at, alert_type, subject, status, response_label FROM alerts WHERE status<>'skipped' "
                "ORDER BY id DESC LIMIT 15")

    def make(r):
        chip = labels.email(r["status"])
        return [tables.cell(f"A{r['id']}", url=reverse("alert_detail", args=[r["id"]])), _words(r["subject"]),
                tables.date_cell(db.to_dt(r["created_at"]), tz, display.short),
                tables.cell(chip["label"], colour=chip["cls"]), _words(r["response_label"])]

    return tables.Listing.of("latest_alerts", ["Alert", "Subject", "Date", "E-mail", "Answer"], rows, make, "No alerts yet.")


@require_safe
def dashboard(request):
    now, tz = db.now_utc(), display.timezone()
    grids = {"caps": lambda: _dashboard_caps(now), "targets": _dashboard_targets, "alerts": lambda: _latest_alerts(tz)}
    wanted = request.GET.get("download", "")
    if wanted in grids:
        return grids[wanted]().csv()
    tiles = [
        ("Needs attention", _one("SELECT COUNT(*) AS n FROM alerts WHERE alert_type <> 'alert_response' AND "
                                 "(status='failed' OR case_status IN ('follow_up','pending','in_progress'))"), reverse("work_queue")),
        ("Waiting for update", _one("SELECT COUNT(*) AS n FROM alerts WHERE alert_type <> 'alert_response' AND case_status='waiting'"),
         reverse("work_queue")),
        ("Failed e-mails (7 days)", _one("SELECT COUNT(*) AS n FROM alerts WHERE status='failed' AND created_at > :t",
                                         t=now - timedelta(days=7)), reverse("email_center") + "?tab=failed"),
        ("Active DIDs", _one("SELECT COUNT(*) AS n FROM dids WHERE status='active'"), reverse("numbers")),
    ]
    good = db.q1("SELECT MAX(finished_at) AS t FROM sync_runs WHERE kind='live' AND status='ok'")
    good = db.to_dt(good["t"]) if good and good["t"] else None
    newest = db.q1("SELECT status, error FROM sync_runs WHERE kind='live' ORDER BY id DESC LIMIT 1")
    nobody = _one("SELECT COUNT(*) AS n FROM publishers p WHERE NOT EXISTS (SELECT 1 FROM publisher_managers pm JOIN affiliate_managers m "
                  "ON m.id = pm.manager_id WHERE pm.publisher_id = p.id AND m.active = TRUE)")
    calls = db.q1("SELECT MIN(call_at) AS first, COUNT(*) AS n FROM calls")
    problems = []
    if nobody:
        problems.append(("bad", f"{nobody} publisher(s) have no affiliate manager. Open Publishers and assign them."))
    if good is None:
        problems.append(("warn", "The live engine has not run yet. GitHub Actions runs it every 5 minutes."))
    elif now - good > timedelta(minutes=30):
        problems.append(("bad", f"No successful sync for {int((now - good).total_seconds() // 60)} minutes. Check GitHub Actions."))
    if newest and newest["status"] == "error":
        problems.append(("bad", f"Last sync error: {scrub(newest['error'])}"))
    for key, text in (("numbers_last_error", "DID list sync problem"), ("inbox_last_error", "Could not read e-mail replies")):
        if db.get_setting(key, ""):
            problems.append(("warn", f"{text}: {scrub(db.get_setting(key))}"))
    official, call_tiles = _call_tiles(now)
    return render(request, "portal/dashboard.html", {
        "active": "dashboard", "tiles": tiles, "health": attention.health(now), "problems": problems,
        "last_sync": _ago(good, now), "stored": f"{int(calls['n']):,}",
        "since": db.to_dt(calls["first"]).astimezone(tz).strftime("%d %b %Y") if calls["first"] else "-",
        "call_tiles": call_tiles, "official": official,
        "sections": [{"title": title, "grid": grids[key]().show_all(request, key)}
                     for key, title in (("caps", "Caps right now"), ("targets", "Buyer target caps right now (from Ringba)"),
                                        ("alerts", "Latest alerts"))]})


# ------------------------------------------------------------------ Cap overview
def _publisher_listings(now, include_all):
    rows, detail = capview.publisher_caps(now)
    with_cap = [r for r in rows if r["has_cap"]]
    kpis = [("Publishers with an active DID", len(rows)), ("…of them with a cap", len(with_cap)),
            ("Without any cap", len(rows) - len(with_cap))]

    def pair(used, cap):
        return tables.cell(None if cap is None else f"{used if used is not None else 0} / {cap}", num=True)

    def make(r):
        return [_words(r["publisher"]), _num(r["active_dids"]), _num(r["campaigns_with_cap"]),
                pair(r["used_today"], r["daily_cap_total"]), _usage_cell(r["today_pct"]),
                pair(r["used_month"], r["monthly_cap_total"]), _usage_cell(r["month_pct"]),
                pair(r["all_campaigns_daily_used"], r["all_campaigns_daily_cap"]),
                pair(r["all_campaigns_monthly_used"], r["all_campaigns_monthly_cap"])]

    summary = tables.Listing.of(
        "publisher_totals", ["Publisher", "Active DIDs", "Campaigns with a cap", "Today (used / cap)", "Today %",
                             "Month (used / cap)", "Month %", "All campaigns, today", "All campaigns, month"],
        rows if include_all else with_cap, make,
        "No publisher cap yet. Read them on the Caps page." if rows else "No publisher has an active DID yet.")
    by_campaign = tables.Listing.of(
        "publisher_caps_by_campaign", ["Publisher", "Campaign", "Period", "Counts", "Cap", "Used", "Used %", "Cap from"], detail,
        lambda d: [_words(d["publisher"]), _words(d["campaign"]), _words(d["period"]), _words(d["counts"]), _num(d["cap"]),
                   _num(d["used"]), _usage_cell(d["pct"]), _words(d["source"])], "No caps.")
    return kpis, summary, by_campaign, len(detail)


def _target_listings(now, include_all, include_off, tz):
    every = capview.target_caps(include_disabled=True)
    enabled = [r for r in every if r["enabled"]]
    with_cap = [r for r in enabled if r["has_cap"]]
    kpis = [("Targets saved", len(every)), ("Active targets", len(enabled)), ("…with a cap", len(with_cap)),
            ("Disabled in Ringba", len(every) - len(enabled))]
    base = every if include_off else enabled
    shown = base if include_all else [r for r in base if r["has_cap"]]

    def highest(r):                                  # biggest percentage first; targets without any number last
        return tuple((r[k] is None, -(r[k] or 0)) for k in ("today_pct", "month_pct", "global_pct"))

    def pair(used, cap):
        return tables.cell(None if cap is None else f"{used} / {cap}", num=True)

    def make(r):
        return [_words(r["target"]), _words(r["buyer"]), pair(r["used_today"], r["daily_cap"]), _usage_cell(r["today_pct"]),
                pair(r["used_month"], r["monthly_cap"]), _usage_cell(r["month_pct"]), pair(r["used_global"], r["global_cap"]),
                _usage_cell(r["global_pct"]), _words("Yes" if r["enabled"] else "No"), _words("On" if r["alerts_on"] else "Off"),
                _words(_ago(r["usage_read"], now)), _words(r["target_id"])]

    targets = tables.Listing.of(
        "targets_overview", ["Target", "Buyer", "Today (used / cap)", "Today %", "Month (used / cap)", "Month %",
                             "Global (used / cap)", "Global %", "Enabled in Ringba", "Alerts", "Usage read", "Target ID"],
        sorted(shown, key=highest), make,
        "None of these targets has a cap saved." if every else "No target is saved yet. The engine reads them from Ringba.")
    buyers = tables.Listing.of(
        "buyer_totals", ["Buyer", "Active targets", "Targets with a cap", "Today (used / cap)", "Today %", "Month (used / cap)", "Month %"],
        capview.buyer_totals(enabled),
        lambda r: [_words(r["buyer"]), _num(r["active_targets"]), _num(r["targets_with_cap"]),
                   pair(r["used_today"], r["daily_cap_total"]), _usage_cell(r["today_pct"]),
                   pair(r["used_month"], r["monthly_cap_total"]), _usage_cell(r["month_pct"])], "No active targets.")
    return kpis, targets, buyers


def _check_target(target_id):
    """What Ringba itself returns for one target -> (text to show, problem)"""
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,80}", target_id):
        return "", "Paste the target ID only (letters and numbers, for example TAcad4568899b34ccca7bace74eca7b3f4)."
    if not ringbajob.ready():
        return "", ringbajob.MISSING
    if not ringbajob.busy.acquire(blocking=False):
        return "", "Ringba is already being read. Wait a minute, then try again."
    try:
        rc.set_deadline(45)
        return scrub(json.dumps(rc.target_cap_debug(target_id), indent=2, default=str), limit=20000), ""
    except Exception as e:
        log.error("Target check failed: %s", type(e).__name__)
        return "", f"Could not read it: {ringbajob.safe_error(e)}"
    finally:
        rc.set_deadline(None)
        ringbajob.busy.release()


@require_http_methods(["GET", "HEAD", "POST"])
def cap_overview(request):
    now, tz = db.now_utc(), display.timezone()
    tab = "targets" if request.GET.get("tab") == "targets" or request.method == "POST" else "publishers"
    include_all, include_off = request.GET.get("nocap") == "1", request.GET.get("off") == "1"
    wanted = request.GET.get("download", "")
    context = {"active": "cap_overview", "tab": tab, "include_all": include_all, "include_off": include_off}
    if tab == "publishers":
        kpis, main, extra, extra_count = _publisher_listings(now, include_all)
        files = {"main": main, "detail": extra}
        context.update(extra_title=f"Every publisher cap by campaign ({extra_count})", main_title="Total cap per publisher")
    else:
        kpis, main, extra = _target_listings(now, include_all, include_off, tz)
        files = {"main": main, "detail": extra}
        ok, problem = db.get_setting("targets_last_ok", ""), db.get_setting("targets_last_error", "")
        context.update(extra_title="Total per buyer (sum of its target caps)", main_title="Cap of each target",
                       last_ok=_ago(ok, now) if ok else "", last_error=ringbajob.safe_error(problem) if problem else "",
                       ringba=ringbajob.ready(), here=reverse("cap_overview") + "?tab=targets")
        if request.method == "POST":
            target_id = request.POST.get("target_id", "").strip()[:100]
            result, problem = _check_target(target_id)
            context.update(check_id=target_id, check_result=result, check_problem=problem)
    if wanted in files and request.method != "POST":
        return files[wanted].csv()
    context.update(kpis=kpis, grid=main.show_all(request, "main", limit=500),
                   extra=extra.show_all(request, "detail", limit=500))
    return render(request, "portal/cap_overview.html", context)


# ------------------------------------------------------------------ Follow-up schedule
def _sends(row):
    return row["will_send"] == "Yes" or row["will_send"].startswith("Only if")


FOLLOW_COLUMNS = ("What is happening", "Next e-mail", "DID", "Label", "Publisher", "Campaign", "What happens", "Previous answer",
                  "Answered by", "Answered at", "Note", "Paused for (days)", "Last e-mail sent", "Follow-ups so far", "Alert code",
                  "Alert type", "DID status")


def _follow_values(r):
    return [r["status"], fmt(r["next_followup"]) if r["next_followup"] else "", r["did"], r["label"], r["publisher"], r["campaign"],
            r["why"], r["previous_response"], r["responded_by"], fmt(r["responded_at"]) if r["responded_at"] else "",
            r["response_note"], r["snoozed_days"], fmt(r["last_email"]) if r["last_email"] else "", r["followups_sent"], r["code"],
            r["kind"], r["did_status"]]


def _history_listing(tz):
    rows = followups.history()
    return tables.Listing.of(
        "followups_history", ["Alert", "When", "What", "DID", "Label", "Publisher", "E-mail", "Answer", "Team", "DID now", "Note"], rows,
        lambda r: [tables.cell(r["code"], url=reverse("alert_detail", args=[r["alert_id"]])),
                   tables.date_cell(r["when"], tz, display.short), _words(r["kind"]), _words(r["did"]), _words(r["label"]),
                   _words(r["publisher"]), _words(r["email_status"]), _words(r["response"]), _words(cases.label(r["case"])),
                   _words(r["did_now"]), _words(scrub(r["note"]))], "No reminder or follow-up has been made yet.")


@require_safe
def followup_schedule(request):
    now, tz = db.now_utc(), display.timezone()
    context = {"active": "followup_schedule"}
    if request.GET.get("tab") == "history":
        listing = _history_listing(tz)
        if tables.wants_csv(request):
            return listing.csv()
        context.update(tab="history", grid=listing.show(request))
        return render(request, "portal/followup_schedule.html", context)

    rows = followups.upcoming(now)
    sending = [r for r in rows if _sends(r)]
    paused = [r for r in sending if r.get("paused_until")]
    due = [r for r in sending if r["next_followup"] and r["next_followup"] <= now + timedelta(days=1) and not r.get("paused_until")]
    not_sent = [r for r in rows if not _sends(r)]
    views = (("due", "Due in 24 hours", due), ("paused", "Paused by a manager", paused), ("all", "Everything", rows),
             ("no", "Will not be sent", not_sent))
    view = request.GET.get("view", "")
    if view not in [key for key, _, _ in views]:
        view = "due" if due else "all"
    shown = sorted(next(v for key, _, v in views if key == view),
                   key=lambda r: (r["next_followup"] is None, r["next_followup"] or now))
    if tables.wants_csv(request):
        return tables.csv_response("followups.csv", list(FOLLOW_COLUMNS), (_follow_values(r) for r in shown))

    preview = None
    asked_did, asked_type = request.GET.get("did", ""), request.GET.get("type", "")
    if asked_did:
        row = next((r for r in rows if str(r["did_id"]) == asked_did and r["alert_type"] == asked_type), None)
        if row is None:
            preview = {"problem": "That follow-up is not in the list any more."}
        else:
            try:
                subject, text, _ = followups.preview(row, now)
                preview = {"subject": subject, "body": text, "status": row["status"], "did": row["did"],
                           "root": (row["extra"] or {}).get("root_id")}
                if not subject:
                    preview = {"problem": "No preview: this alert type has no template."}
            except Exception as e:
                log.error("Preview failed: %s", type(e).__name__)
                preview = {"problem": "Could not build the preview."}
    try:
        checks = followups.health(now)
    except Exception as e:
        log.error("Follow-up checks failed: %s", type(e).__name__)
        checks = [{"level": "bad", "title": "The checks could not run", "detail": ""}]
    checks = [{**c, "detail": scrub(c["detail"])} for c in checks]
    bad, warn = sum(c["level"] == "bad" for c in checks), sum(c["level"] == "warn" for c in checks)
    page = tables.paginate(shown, request.GET.get("page"))
    base = reverse("followup_schedule") + f"?view={view}"

    def card(r):
        return {**r, "next_text": fmt(r["next_followup"]) if r["next_followup"] else "no date",
                "last_text": fmt(r["last_email"]) if r["last_email"] else "-",
                "answered_text": fmt(r["responded_at"]) if r["responded_at"] else "",
                "root": (r["extra"] or {}).get("root_id"),
                "preview_url": f"{base}&page={page['page']}&did={r['did_id']}&type={r['alert_type']}#preview"}

    live = db.get_setting("numbers_live_checked_at") or db.get_setting("numbers_last_ok")
    context.update(
        tab="upcoming", view=view, rows=[card(r) for r in page["rows"]], page=page, preview=preview, checks=checks,
        bad=bad, warn=warn, live=_ago(live, now) if live else "never", zone=now.astimezone(call_timezone()).strftime("%Z"),
        previous_url=f"{base}&page={page['page'] - 1}" if page["page"] > 1 else "",
        next_url=f"{base}&page={page['page'] + 1}" if page["page"] < page["pages"] else "", csv_url=base + "&download=1",
        kpis=[("Due in the next 24 hours", len(due)), ("Paused by a manager", len(paused)),
              ("Scheduled later", len(sending) - len(due) - len(paused)), ("Will not be sent / nothing scheduled", len(not_sent))],
        views=[{"key": key, "name": name, "count": len(v), "on": key == view} for key, name, v in views])
    return render(request, "portal/followup_schedule.html", context)


# ------------------------------------------------------------------ Schedule
LOOK_AHEAD = (1, 3, 7, 14, 30)


def _coming_in(when, now):
    minutes = int((when - now).total_seconds() // 60)
    if minutes <= 0:
        return "now / next run"
    return ((f"{minutes // 1440}d " if minutes >= 1440 else "") + (f"{(minutes % 1440) // 60}h " if minutes >= 60 else "")
            + f"{minutes % 60}m")


@require_safe
def schedule(request):
    now = db.now_utc()
    local = tasks.local_now(now)
    zone_name = db.get_setting("tasks_timezone", "Asia/Dhaka")
    try:
        days = int(request.GET.get("days", 7))
    except ValueError:
        days = 7
    days = days if days in LOOK_AHEAD else 7
    context = {"active": "schedule", "days": days, "choices": LOOK_AHEAD, "zone": zone_name,
               "now_text": local.strftime("%A %d %b %Y, %I:%M %p"), "every": tasks.followup_minutes()}

    if request.GET.get("tab") == "previous":
        done = tasks.history(300)
        try:
            for r in followups.history(100):
                done.append({"when": r["when"], "task": f"{r['did']}", "event": "DID e-mail: " + r["kind"],
                             "detail": f"{r['code']} - {r.get('response') or r.get('email_status') or ''}", "task_id": ""})
        except Exception as e:
            log.error("DID history failed: %s", type(e).__name__)
            context["problem"] = "The DID follow-ups could not be loaded now."
        done.sort(key=lambda r: r["when"] or now, reverse=True)
        listing = tables.Listing.of(
            "schedule_previous", ["Task / DID", "When (your time)", "What happened", "Details"], done,
            lambda r: [_words(r["task"]), tables.cell(tasks.fmt_dt(r["when"]), num=True), _words(r["event"]), _words(r["detail"])],
            "Nothing yet.")
        if tables.wants_csv(request):
            return listing.csv()
        context.update(tab="previous", grid=listing.show(request))
        return render(request, "portal/schedule.html", context)

    rows = [{"when": r["when"], "type": r["kind"], "what": r["title"], "details": r["detail"], "code": f"task #{r['task_id']}"}
            for r in tasks.upcoming_alerts(now, days=days)]
    try:
        for r in followups.upcoming(now):
            if r.get("scheduled") and r["next_followup"] and r["will_send"] == "Yes" and r["next_followup"] <= now + timedelta(days=days):
                rows.append({"when": r["next_followup"].astimezone(tasks.local_tz()), "type": "DID follow-up: " + r["kind"],
                             "what": f"{r['did']} - {r['publisher']}", "details": r["why"], "code": r.get("code", "")})
    except Exception as e:
        log.error("DID follow-ups failed: %s", type(e).__name__)
        context["problem"] = "The DID follow-ups could not be loaded now."
    rows.sort(key=lambda r: r["when"])
    end_today = local.replace(hour=23, minute=59, second=59)
    listing = tables.Listing.of(
        "schedule_upcoming", ["What", "When (your time)", "Comes in", "Type", "Details", "Task / alert code"], rows,
        lambda r: [_words(r["what"]), tables.cell(r["when"].strftime("%a %d %b %Y, %I:%M %p"), num=True),
                   tables.cell(_coming_in(r["when"], local), num=True), _words(r["type"]), _words(r["details"]), _words(r["code"])],
        "Nothing is scheduled in this time.")
    if tables.wants_csv(request):
        return listing.csv()
    context.update(
        tab="upcoming", grid=listing.show(request),
        kpis=[("In the next hour", sum(1 for r in rows if r["when"] <= local + timedelta(hours=1))),
              ("Today", sum(1 for r in rows if r["when"] <= end_today)),
              ("Next 24 hours", sum(1 for r in rows if r["when"] <= local + timedelta(hours=24))),
              (f"Next {days} day(s)", len(rows))])
    return render(request, "portal/schedule.html", context)
