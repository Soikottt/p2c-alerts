"""Audit log (everybody) and the settings (admin only)."""
import logging
import os
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import audit  # main project
import config  # main project
import db  # main project
import mailer  # main project
import notify  # main project
import ringba_client as rc  # main project
from timeutil import fmt  # main project

from . import attention, display, editing, filters as F, ringbajob, tables
from .editing import Field
from .views_alerts import MAX_ID

log = logging.getLogger("portal")

FLAGS = (("tg_on_failed", "Failed e-mails"), ("tg_on_reply", "New replies"), ("tg_on_engine", "Engine or Ringba problems"),
         ("tg_on_due", "Overdue assigned work"), ("tg_on_requests", "New requests from affiliate managers"),
         ("tg_on_pending", "Pending manager answers (new ones + one reminder a day)"), ("tg_on_summary", "Also send the daily summary"))
MAX_RECIPIENTS = 10


# ------------------------------------------------------------------ audit log
def _alert_cell(alert_id):
    return tables.cell(f"A{alert_id}", url=reverse("alert_detail", args=[alert_id])) if alert_id and 0 < alert_id <= MAX_ID else tables.cell("")


def _changes(words, tz):
    where, values = "TRUE", {}
    text = words.lstrip("#")
    marked = text[:1] in ("A", "a")
    digits = text[1:] if marked else text
    if words and digits.isascii() and digits.isdigit() and len(digits) <= 9:
        # "A325" or "#325" means the alert; a plain number can also be the id of a DID
        values = {"n": int(digits)}
        where = "l.alert_id=:n" if marked or words.startswith("#") else "(l.alert_id=:n OR l.did_id=:n)"
    elif words:
        where = "(" + " OR ".join(f"COALESCE(l.{c},'') ILIKE :l" for c in
                                  ("actor", "action", "entity_type", "entity_id", "detail", "old_value", "new_value")) + " OR d.number ILIKE :l)"
        values = {"l": tables.like(words)}
    source = f"FROM audit_log l LEFT JOIN dids d ON d.id=l.did_id WHERE {where}"
    total = int(db.q1(f"SELECT COUNT(*) AS n {source}", **values)["n"])

    def fetch(limit, offset):
        return db.q(f"SELECT l.at, l.actor, l.action, l.entity_type, l.entity_id, l.alert_id, l.did_id, l.old_value, l.new_value, "
                    f"l.detail, d.number {source} ORDER BY l.id DESC LIMIT :limit OFFSET :offset", limit=limit, offset=offset, **values)

    def make(r):
        what = ":".join(str(x) for x in (r["entity_type"], r["entity_id"]) if x not in (None, ""))
        did = (tables.cell(r["number"], url=reverse("did_detail", args=[r["did_id"]])) if r["number"]
               else tables.cell(r["did_id"]))
        return [tables.date_cell(db.to_dt(r["at"]), tz, display.short), tables.cell(r["actor"] or "system"),
                tables.cell(str(r["action"] or "").replace("_", " ")), tables.cell(what), _alert_cell(r["alert_id"]), did,
                tables.cell(r["old_value"]), tables.cell(r["new_value"]), tables.cell(r["detail"])]

    return tables.Listing("audit_log", ["When", "Who", "Action", "What", "Alert", "DID", "Before", "After", "Details"],
                          total, fetch, make, "No entry matches." if words else "The audit log is empty.")


def _older(words, tz):
    where, values = "TRUE", {}
    if words:
        where = "(" + " OR ".join(f"COALESCE({c},'') ILIKE :l" for c in ("actor", "event_type", "summary", "details")) + ")"
        values = {"l": tables.like(words)}
    total = int(db.q1(f"SELECT COUNT(*) AS n FROM audit_events WHERE {where}", **values)["n"])

    def fetch(limit, offset):
        return db.q(f"SELECT created_at, event_type, alert_id, actor, summary, details FROM audit_events WHERE {where} "
                    f"ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset", limit=limit, offset=offset, **values)

    def make(r):
        return [tables.date_cell(db.to_dt(r["created_at"]), tz, display.short), tables.cell(r["event_type"]), _alert_cell(r["alert_id"]),
                tables.cell(r["actor"] or "System"), tables.cell(r["summary"]), tables.cell(str(r["details"] or "")[:500])]

    return tables.Listing("audit_events_old", ["When", "Event", "Alert", "Who", "Summary", "Details"], total, fetch, make,
                          "No older events.")


@require_safe
def audit_log(request):
    tab = "older" if request.GET.get("tab") == "older" else "changes"
    words = F.clean_text(request.GET.get("q"), 100)
    listing = (_older if tab == "older" else _changes)(words, display.timezone())
    if tables.wants_csv(request):
        return listing.csv()
    base = reverse("audit_log")
    return render(request, "portal/audit.html", {
        "active": "audit_log", "tab": tab, "words": words, "grid": listing.show(request),
        "tabs": [{"name": "Changes", "on": tab == "changes", "url": base},
                 {"name": "Older events (read only)", "on": tab == "older", "url": base + "?tab=older"}]})


# ------------------------------------------------------------------ settings
def admins_only(request):
    if request.p2c_user["role"] != "admin":
        return render(request, "portal/message.html", {"title": "Admins only", "message": "This page is only for an admin."}, status=403)
    return None


def _on(key, default):
    return str(db.get_setting(key, default)).strip().lower() == "true"


def _hour():
    try:
        return min(max(int(float(db.get_setting("summary_hour", "9") or 9)), 0), 23)
    except (TypeError, ValueError, OverflowError):
        return 9


def parse_recipients(value):
    """-> (clean text, error). Empty is allowed: the admin e-mails are used then."""
    parts = [p.strip() for p in str(value or "").replace(";", ",").split(",") if p.strip()]
    if len(parts) > MAX_RECIPIENTS:
        return "", f"Use at most {MAX_RECIPIENTS} addresses."
    for part in parts:
        local, at, domain = part.partition("@")
        if (not at or not local or "." not in domain or "@" in domain or len(part) > 200
                or any(c.isspace() or c in '<>()[]"\\' or not c.isprintable() for c in part)):
            return "", f"“{' '.join(part.split())[:80]}” is not an e-mail address."
    return ", ".join(parts), ""


# ------------------------------------------------------------------ general settings (the same keys as in Streamlit)
GENERAL = (
    Field("timezone", "Timezone", help="For example America/New_York or Asia/Dhaka.", required=True, max=60),
    Field("day_start", "Day starts at (HH:MM)", required=True, max=5,
          help="00:00 means a daily cap starts again at midnight."),
    Field("live_lookback_hours", "Read the last N hours again on every run", "int", required=True, low=1, high=48, max=4),
    Field("subject_prefix", "E-mail subject prefix", max=100),
    Field("engine_quiet_minutes", "Engine offline alert, outside office hours: wait N minutes", "int", required=True, low=65, high=1440,
          max=4, help="The engine runs once an hour outside office hours, so this must be more than 60. In office hours the number "
                      "on the Alert Rules page is used."),
    Field("numbers_sync_minutes", "Read the DID list from Ringba every N minutes", "int", required=True, low=5, high=1440, max=5),
    Field("numbers_auto_retire", "Mark DIDs that disappear from Ringba as retired", "check"),
    Field("read_replies", "Read e-mail replies from affiliate managers", "check",
          help="Reads the mailbox the alerts are sent from (IMAP must be on)."),
    Field("imap_host", "Mailbox server (IMAP). Empty = automatic", max=200),
    Field("backup_email_days", "E-mail me a backup every N days (0 = never)", "int", required=True, low=0, high=365, max=4),
    Field("did_reminder_days", "Inactive DID, nobody answered: remind again after N days (0 = never)", "int", required=True,
          low=0, high=60, max=3),
    Field("did_reminder_max", "Inactive DID: send at most N reminders", "int", required=True, low=0, high=20, max=3),
    Field("app_url", "Your app link (used for the answer buttons in e-mails)", max=300,
          help="For example https://your-app.onrender.com. Old e-mails keep the old link."),
)
DEFAULTS = {"timezone": "America/New_York", "day_start": "00:00", "live_lookback_hours": "6", "subject_prefix": "[P2C Alert]",
            "engine_quiet_minutes": "90", "numbers_sync_minutes": "60", "numbers_auto_retire": "true", "read_replies": "true", "imap_host": "",
            "backup_email_days": "7", "did_reminder_days": "3", "did_reminder_max": "3", "app_url": ""}
REAL = Field("real_emails", "Send REAL e-mails (not ticked = test mode, nothing is sent)", "check")


def _general_row():
    """The saved settings in the shape the form needs."""
    row = {}
    for field in GENERAL:
        value = db.get_setting(field.name, None)
        value = DEFAULTS[field.name] if value is None else str(value)
        if field.kind == "check":
            row[field.name] = value.strip().lower() == "true"
        elif field.kind == "int":
            try:
                row[field.name] = int(float(value or DEFAULTS[field.name]))
            except (ValueError, OverflowError):
                row[field.name] = value
        else:
            row[field.name] = value
    row[REAL.name] = not mailer.is_dry_run()
    return row


def _general_shape():
    real = REAL
    if config.DRY_RUN_ENV:
        real = Field(REAL.name, REAL.label, "check", readonly=True,
                     help="Test mode is forced on here by the DRY_RUN=true secret.")
    return GENERAL + (real,)


def _check_general(values):
    """Extra rules. -> {field name: message}"""
    problems = {}
    if "timezone" in values:
        try:
            ZoneInfo(values["timezone"])
        except Exception:
            problems["timezone"] = "This timezone does not exist. Write it like America/New_York."
    if "day_start" in values:
        found = re.fullmatch(r"([0-9]{1,2}):([0-9]{2})", values["day_start"] or "")
        if not found or int(found.group(1)) > 23 or int(found.group(2)) > 59:
            problems["day_start"] = "Write the time like 00:00."
        else:
            values["day_start"] = f"{int(found.group(1)):02d}:{found.group(2)}"
    link = values.get("app_url")
    if link:
        try:
            parts = urlsplit(link)
            good = parts.scheme in ("http", "https") and parts.netloc and not parts.query and not parts.fragment
        except ValueError:
            good = False
        if not good or any(c.isspace() or c in '<>"\\' for c in link):
            problems["app_url"] = "Write a web address that starts with https:// (no spaces, nothing after “?”)."
        else:
            values["app_url"] = link.rstrip("/")
    host = values.get("imap_host")
    if host and not re.fullmatch(r"[A-Za-z0-9.\-]+(:[0-9]{1,5})?", host):
        problems["imap_host"] = "Write only the server name, for example imap.gmail.com."
    return problems


@require_POST
def general_save(request):
    denied = admins_only(request)
    if denied:
        return denied
    db.clear_settings_cache()
    row = _general_row()
    values, items, ok = editing.read_changes(_general_shape(), row, request.POST)
    problems = _check_general(values) if ok else {}
    going_live = values.get(REAL.name) is True
    if going_live and request.POST.get("confirm_real") != "1":
        problems[REAL.name] = "To start sending real e-mails, also tick the “Yes” box below."
    for item in items:
        if item["f"].name in problems:
            item["error"], ok = problems[item["f"].name], False
    if not ok:
        messages.error(request, "Nothing was saved. Check the marked fields.")
        return _settings(request, items, 400)
    changed = []
    for name, value in values.items():
        key, text = name, "" if value is None else str(value)
        if name == REAL.name:
            key, text = "dry_run", "false" if value else "true"
        elif isinstance(value, bool):
            text = "true" if value else "false"
        db.set_setting(key, text)
        changed.append(f"{key}={text}")
    if changed:
        audit.log("settings_changed", "settings", "general", detail=", ".join(sorted(changed))[:1000], who=request.p2c_user["name"])
        attention.clear_cache()
    messages.success(request, "Saved." if changed else "Nothing changed.")
    return _to_settings()


@require_POST
def ringba_test(request):
    denied = admins_only(request)
    if denied:
        return denied

    def work():
        result = rc.test_connection()
        report = result["report"]
        if report["missing"]:
            return False, ("Connected, but Ringba’s answer is missing: " + ", ".join(report["missing"]) +
                           ". Fields returned: " + ", ".join(str(k) for k in report.get("first_row_keys", [])[:30]))
        if not result["records"]:
            return False, "Connected, but there were no calls in the last 3 hours. Try again later."
        first = (result["sample"] or [{}])[0]
        return True, (f"Ringba works. Read {result['records']} calls from the last 3 hours. First call: DID {first.get('did') or '-'}, "
                      f"publisher {first.get('publisher_name') or '-'}, buyer {first.get('buyer_name') or '-'}, "
                      f"time {fmt(first['call_at']) if first.get('call_at') else '-'}.")

    ringbajob.run(request, "Ringba test", work, seconds=60)
    return _to_settings()


def _sizes():
    tables_ = ("calls", "publishers", "buyers", "dids", "caps", "alerts", "sync_runs")          # fixed names only
    return [(name, db.q1(f"SELECT COUNT(*) AS n FROM {name}")["n"]) for name in tables_]


def _connections():
    return [("Ringba token", bool(config.RINGBA_TOKEN)), ("Ringba account ID", bool(config.RINGBA_ACCOUNT_ID)),
            ("Mail login (SMTP_USER)", bool(config.SMTP_USER)), ("Mail password (SMTP_PASSWORD)", bool(config.SMTP_PASSWORD))]


@require_safe
def settings_page(request):
    denied = admins_only(request)
    if denied:
        return denied
    db.clear_settings_cache()          # show what is in the database now, also after a change in Streamlit
    return _settings(request, editing.current(_general_shape(), _general_row()), 200)


def _settings(request, general, code):
    try:
        preview = notify.summary_text(db.now_utc())
    except Exception as e:
        log.error("Summary preview failed: %s", type(e).__name__)
        preview = ""
    return render(request, "portal/settings.html", {
        "active": "settings", "telegram": notify.telegram_configured(), "preview": preview, "dry_run": mailer.is_dry_run(),
        "on_render": bool(os.getenv("RENDER_EXTERNAL_HOSTNAME")),
        "flags": [{"key": k, "name": n, "on": _on(k, "true")} for k, n in FLAGS],
        "summary_on": _on("summary_on", "false"), "hour": _hour(), "hours": range(24),
        "recipients": db.get_setting("summary_to", "") or "", "timezone": display.timezone().key,
        "general": general, "connections": _connections(), "sizes": _sizes(), "ringba": ringbajob.ready()}, status=code)


def _to_settings():
    return HttpResponseRedirect(reverse("settings"))


@require_POST
def settings_save(request):
    denied = admins_only(request)
    if denied:
        return denied
    recipients, error = parse_recipients(request.POST.get("summary_to"))
    hour = request.POST.get("summary_hour", "")
    if not (hour.isascii() and hour.isdigit() and len(hour) <= 2 and int(hour) <= 23):
        error = error or "Choose an hour from 0 to 23."
    if error:
        messages.error(request, f"{error} Nothing was saved.")
        return _to_settings()
    new = {key: "true" if request.POST.get(key) == "1" else "false" for key, _ in FLAGS}
    new.update(summary_on="true" if request.POST.get("summary_on") == "1" else "false",
               summary_hour=str(int(hour)), summary_to=recipients)
    db.clear_settings_cache()
    changed = {k: v for k, v in new.items() if str(db.get_setting(k, "")) != v}
    for key, value in changed.items():
        db.set_setting(key, value)
    if changed:
        audit.log("settings_changed", "settings", "notifications", detail=", ".join(f"{k}={v}" for k, v in sorted(changed.items())),
                  who=request.p2c_user["name"])
    messages.success(request, "Saved." if changed else "Nothing changed.")
    return _to_settings()


def _safe_error(error):
    text = f"{type(error).__name__}: {error}"
    for secret in (config.get_secret("SMTP_PASSWORD"), config.get_secret("TELEGRAM_BOT_TOKEN")):
        if secret:
            text = text.replace(str(secret), "***")
    return text[:300]


@require_POST
def telegram_test(request):
    denied = admins_only(request)
    if denied:
        return denied
    ok, text = notify.send_telegram("P2C Alert Center: test message")
    if ok:
        messages.success(request, "Sent. Check Telegram.")
    else:
        messages.error(request, f"Telegram test failed. {text}")
    return _to_settings()


@require_POST
def summary_now(request):
    denied = admins_only(request)
    if denied:
        return denied
    db.clear_settings_cache()
    try:
        ok, text = notify.send_summary(db.now_utc(), log=lambda *_: None)
    except Exception as e:
        log.error("Sending the summary failed: %s", type(e).__name__)
        messages.error(request, f"Could not send. {_safe_error(e)}")
        return _to_settings()
    if ok:
        audit.log("summary_sent", "settings", "notifications", detail=text, who=request.p2c_user["name"])
        messages.success(request, text)
    else:
        messages.error(request, text)
    return _to_settings()
