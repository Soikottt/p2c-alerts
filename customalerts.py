"""Custom alerts: "tell me when THIS reaches THAT number".

Each rule = what to watch (any mix of publisher, buyer, DID, campaign, target; nothing chosen = everything) + what to count
(calls, connected, converted = billable, revenue, payout, profit) + a number + a period (today, this week, this month, since a date).
When the count reaches the number, one e-mail goes to the admin address(es) (and to the CC addresses written on the rule).
An optional heads-up e-mail comes earlier (for example at 18 of 21).

'Today' / 'week' / 'month' follow the Settings 'Timezone' (America/New_York) and 'Day starts at'.
Each rule fires once per period (the key of the period is stored on the rule). 'Switch off after it fires' and an 'ends on' date are optional.
The engine checks the rules at the end of each run (rules.rule_custom_alerts), so an alert comes at the next run (5 minutes in
office hours, once an hour outside).

The table is created the first time it is used (CREATE TABLE IF NOT EXISTS). It only counts calls: it reads one number per rule.
"""
import logging
import re
from datetime import date, datetime, time, timedelta, timezone

import db
import timeutil

log = logging.getLogger("customalerts")
MAX_RULES = 100
MAX_TEXT = 300
_ready = False

METRICS = {
    "calls": ("calls", "COUNT(*)"),
    "connected": ("connected calls", "COUNT(*) FILTER (WHERE c.connected)"),
    "converted": ("converted (billable) calls", "COUNT(*) FILTER (WHERE c.converted)"),
    "revenue": ("revenue ($)", "COALESCE(SUM(c.revenue), 0)"),
    "payout": ("payout ($)", "COALESCE(SUM(c.payout), 0)"),
    "profit": ("profit ($)", "COALESCE(SUM(c.profit), 0)"),
}
MONEY = {"revenue", "payout", "profit"}
PERIODS = {"today": "today", "week": "this week (Monday start)", "month": "this month", "since": "since a date"}
WORDS = {"today": "today", "week": "this week", "month": "this month", "since": "since {since}"}


def ensure():
    global _ready
    if _ready:
        return
    db.x("""CREATE TABLE IF NOT EXISTS custom_alerts (
              id SERIAL PRIMARY KEY,
              name TEXT NOT NULL,
              note TEXT NOT NULL DEFAULT '',
              active BOOLEAN NOT NULL DEFAULT TRUE,
              publisher_id INTEGER,
              buyer_id INTEGER,
              did_id INTEGER,
              campaign_name TEXT,
              target_name TEXT,
              metric TEXT NOT NULL DEFAULT 'converted',
              threshold NUMERIC(14,2) NOT NULL,
              headsup NUMERIC(14,2),
              period TEXT NOT NULL DEFAULT 'today',
              since_date DATE,
              cc_emails TEXT NOT NULL DEFAULT '',
              off_after BOOLEAN NOT NULL DEFAULT FALSE,
              ends_on DATE,
              created_by TEXT,
              created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              last_fired_at TIMESTAMPTZ,
              fired_key TEXT,
              headsup_key TEXT,
              rev INTEGER NOT NULL DEFAULT 0,
              telegram BOOLEAN NOT NULL DEFAULT FALSE)""")
    db.x("ALTER TABLE custom_alerts ADD COLUMN IF NOT EXISTS telegram BOOLEAN NOT NULL DEFAULT FALSE")      # tables made by update 18
    _ready = True


def _again(fn):
    """If the table vanished (tests drop tables), create it again and retry once."""
    def run(*a, **k):
        global _ready
        try:
            ensure()
            return fn(*a, **k)
        except Exception as e:
            if "custom_alerts" in str(e) and ("does not exist" in str(e) or "UndefinedTable" in type(e).__name__ or "UndefinedTable" in str(e)):
                _ready = False
                ensure()
                return fn(*a, **k)
            raise
    run.__name__ = fn.__name__
    return run


def clean(text, limit=MAX_TEXT):
    return " ".join(str(text or "").replace("\x00", "").split())[:limit]


# ------------------------------------------------------------------ the period
def window(period, now, since=None):
    """(start in UTC, key). 'today' / 'month' use the same window as the caps; 'week' starts Monday at 'Day starts at'."""
    if period == "today":
        return timeutil.window_start("daily", now)
    if period == "month":
        return timeutil.window_start("monthly", now)
    z = timeutil.tz()
    if period == "week":
        h, m = timeutil._day_start_hm()
        local = now.astimezone(z)
        boundary = local.replace(hour=h, minute=m, second=0, microsecond=0) - timedelta(days=local.weekday())
        if local < boundary:
            boundary -= timedelta(days=7)
        return boundary.astimezone(timezone.utc), "w" + boundary.date().isoformat()
    since = since or now.astimezone(z).date()
    start = datetime.combine(since, time.min, tzinfo=z).astimezone(timezone.utc)
    return start, "since"


def _filters(a):
    where, params = [], {}
    for col, key in (("publisher_id", "p"), ("buyer_id", "b"), ("did_id", "d")):
        if a.get(col):
            where.append(f"c.{col} = :{key}")
            params[key] = int(a[col])
    if a.get("campaign_name"):
        where.append("c.campaign_name = :camp")
        params["camp"] = a["campaign_name"]
    if a.get("target_name"):
        where.append("c.target_name = :tgt")
        params["tgt"] = a["target_name"]
    return where, params


def measure(a, now):
    """Current value of the rule -> (value as float, window start, period key). One small query: it returns a single number."""
    metric = a["metric"] if a["metric"] in METRICS else "converted"
    start, key = window(a["period"], now, a.get("since_date"))
    where, params = _filters(a)
    sql = f"SELECT {METRICS[metric][1]} AS v FROM calls c WHERE c.call_at >= :s AND c.call_at <= :n" + "".join(f" AND {w}" for w in where)
    row = db.q1(sql, s=start, n=now, **params)
    return float((row or {}).get("v") or 0), start, key


# ------------------------------------------------------------------ the list
@_again
def rows():
    return db.q("""SELECT a.*, p.name AS publisher, b.name AS buyer, d.number AS did
                   FROM custom_alerts a
                   LEFT JOIN publishers p ON p.id = a.publisher_id
                   LEFT JOIN buyers b ON b.id = a.buyer_id
                   LEFT JOIN dids d ON d.id = a.did_id
                   ORDER BY a.active DESC, a.id DESC""")


@_again
def get(rule_id):
    return db.q1("SELECT * FROM custom_alerts WHERE id=:i", i=int(rule_id))


def scope_text(a):
    parts = []
    if a.get("publisher_id"):
        parts.append(f"publisher {a.get('publisher') or '#' + str(a['publisher_id'])}")
    if a.get("buyer_id"):
        parts.append(f"buyer {a.get('buyer') or '#' + str(a['buyer_id'])}")
    if a.get("did_id"):
        parts.append(f"DID {a.get('did') or '#' + str(a['did_id'])}")
    if a.get("campaign_name"):
        parts.append(f"campaign {a['campaign_name']}")
    if a.get("target_name"):
        parts.append(f"target {a['target_name']}")
    return " + ".join(parts) or "all calls"


def what_text(a):
    metric = a["metric"] if a["metric"] in METRICS else "converted"
    return METRICS[metric][0]


def period_text(a):
    since = a.get("since_date")
    return WORDS.get(a["period"], "today").format(since=since.isoformat() if hasattr(since, "isoformat") else since)


def number(value, metric):
    value = float(value or 0)
    if metric in MONEY:
        return f"${value:,.2f}"
    return f"{value:,.0f}"


# ------------------------------------------------------------------ checking the input (used by the web page)
def check(form, names):
    """form: plain dict of strings. names: lookups -> (clean values dict, {field: message}).
    names = {"publishers": set(ids), "buyers": set(ids), "dids": set(ids)}"""
    values, problems = {}, {}
    values["name"] = clean(form.get("name"), 120)
    if not values["name"]:
        problems["name"] = "Give the alert a name."
    values["note"] = clean(form.get("note"), 500)

    def pick(field, allowed):
        raw = str(form.get(field) or "").strip()
        if not raw:
            return None
        if not (raw.isascii() and raw.isdigit() and len(raw) <= 9 and int(raw) in allowed):
            problems[field] = "Choose one from the list."
            return None
        return int(raw)
    values["publisher_id"] = pick("publisher_id", names.get("publishers", set()))
    values["buyer_id"] = pick("buyer_id", names.get("buyers", set()))
    values["did_id"] = pick("did_id", names.get("dids", set()))
    values["campaign_name"] = clean(form.get("campaign_name"), 200) or None
    values["target_name"] = clean(form.get("target_name"), 200) or None
    values["metric"] = form.get("metric") if form.get("metric") in METRICS else None
    if not values["metric"]:
        problems["metric"] = "Choose what to count."
        values["metric"] = "converted"
    values["period"] = form.get("period") if form.get("period") in PERIODS else None
    if not values["period"]:
        problems["period"] = "Choose the period."
        values["period"] = "today"

    def num(field, required):
        raw = str(form.get(field) or "").strip().replace(",", "")
        if not raw:
            if required:
                problems[field] = "Write a number."
            return None
        if not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{1,2})?", raw):
            problems[field] = "Write a plain number like 21."
            return None
        value = float(raw)
        if required and value <= 0:
            problems[field] = "The number must be more than 0."
            return None
        return value
    values["threshold"] = num("threshold", True)
    values["headsup"] = num("headsup", False)
    if values["headsup"] is not None and values["threshold"] is not None and values["headsup"] >= values["threshold"]:
        problems["headsup"] = "The heads-up number must be lower than the alert number."
    if values["headsup"] is not None and values["headsup"] <= 0:
        problems["headsup"] = "The heads-up number must be more than 0 (or leave it empty)."

    def day(field):
        raw = str(form.get(field) or "").strip()
        if not raw:
            return None
        try:
            return date.fromisoformat(raw)
        except ValueError:
            problems[field] = "Write the date like 2026-12-31."
            return None
    values["since_date"] = day("since_date")
    if values["period"] == "since" and not values["since_date"] and "since_date" not in problems:
        problems["since_date"] = "Choose the start date."
    if values["period"] != "since":
        values["since_date"] = None
    values["ends_on"] = day("ends_on")

    cc = []
    for part in re.split(r"[,;\s]+", str(form.get("cc_emails") or "").strip()):
        if not part:
            continue
        local, at, domain = part.partition("@")
        if (not at or not local or "." not in domain or "@" in domain or len(part) > 200
                or any(c in '<>()[]"\\' or not c.isprintable() for c in part)):
            problems["cc_emails"] = f"“{part[:60]}” is not an e-mail address."
            break
        cc.append(part)
    values["cc_emails"] = ", ".join(cc[:10])
    if len(cc) > 10:
        problems["cc_emails"] = "At most 10 CC addresses."
    values["off_after"] = str(form.get("off_after") or "") in ("on", "1", "true")
    values["telegram"] = str(form.get("telegram") or "") in ("on", "1", "true")
    return values, problems


COLS = ("name", "note", "publisher_id", "buyer_id", "did_id", "campaign_name", "target_name", "metric", "threshold", "headsup",
        "period", "since_date", "cc_emails", "off_after", "ends_on", "telegram")


@_again
def add(values, who):
    if db.q1("SELECT COUNT(*) AS n FROM custom_alerts")["n"] >= MAX_RULES:
        return None, f"The limit is {MAX_RULES} alerts. Remove an old one first."
    row = db.q1(f"INSERT INTO custom_alerts ({', '.join(COLS)}, created_by) VALUES ({', '.join(':' + c for c in COLS)}, :who) RETURNING id",
                who=who, **_vals(values))
    _audit("custom_alert_add", row["id"], who, new=f"{values['name']} | {values['metric']} >= {values['threshold']} {values['period']}")
    return row["id"], ""


@_again
def update(rule_id, values, who):
    old = get(rule_id)
    if not old:
        return False
    sets = ", ".join(f"{c}=:{c}" for c in COLS)
    # a changed rule starts fresh: it may fire again in the current period
    db.x(f"UPDATE custom_alerts SET {sets}, fired_key=NULL, headsup_key=NULL, rev=rev+1 WHERE id=:i", i=int(rule_id), **_vals(values))
    _audit("custom_alert_edit", rule_id, who, old=f"{old['name']} | {old['metric']} >= {old['threshold']}",
           new=f"{values['name']} | {values['metric']} >= {values['threshold']}")
    return True


@_again
def set_active(rule_id, active, who):
    old = get(rule_id)
    if not old:
        return False
    db.x("UPDATE custom_alerts SET active=:a, fired_key=CASE WHEN :a THEN NULL ELSE fired_key END, "
         "headsup_key=CASE WHEN :a THEN NULL ELSE headsup_key END, rev=CASE WHEN :a THEN rev+1 ELSE rev END WHERE id=:i", a=bool(active), i=int(rule_id))
    _audit("custom_alert_on" if active else "custom_alert_off", rule_id, who, new=old["name"])
    return True


@_again
def remove(rule_id, who):
    old = get(rule_id)
    if not old:
        return False
    db.x("DELETE FROM custom_alerts WHERE id=:i", i=int(rule_id))
    _audit("custom_alert_remove", rule_id, who, old=old["name"])
    return True


def _vals(values):
    out = {c: values.get(c) for c in COLS}
    out["telegram"] = bool(out["telegram"])
    out["off_after"] = bool(out["off_after"])
    return out


def _audit(action, rule_id, who, old=None, new=None):
    try:
        import audit
        audit.log(action, "custom_alert", rule_id, old=old, new=new, who=who)
    except Exception:
        pass


# ------------------------------------------------------------------ the engine part
def _ctx(a, now, value, start, kind):
    import actions
    from timeutil import fmt
    metric = a["metric"]
    thr = number(a["threshold"], metric)
    if kind == "headsup":
        headline = f"Heads-up: {a['name']} is at {number(value, metric)} of {thr}"
    else:
        headline = f"ALERT: {a['name']} reached {number(value, metric)} (limit {thr})"
    return {"headline": headline, "name": a["name"], "note": a["note"] or "(no note)", "what": what_text(a),
            "scope": scope_text(a), "period": period_text(a), "value": number(value, metric), "limit": thr,
            "headsup_at": number(a["headsup"], metric) if a.get("headsup") else "-",
            "since": fmt(start), "now": fmt(now), "kind": "HEAD-UP (the limit is not reached yet)" if kind == "headsup" else "LIMIT REACHED",
            "app_url": actions.app_url() or "(open your P2C app)"}


def _telegram(a, ctx, kind):
    """A short Telegram message for a rule with the tick box. Never raises: a Telegram problem must not stop the e-mail alerts."""
    if not a.get("telegram"):
        return
    try:
        import notify
        if not notify.telegram_configured():
            log.warning("custom alert %s: Telegram is ticked but not set up", a["id"])
            return
        icon = "🔔" if kind == "hit" else "⏳"
        text = (f"{icon} {ctx['headline']}\n{ctx['scope']} | {ctx['what']} {ctx['period']}\nNow: {ctx['value']} (alert number {ctx['limit']})"
                + (f"\n{a['note']}" if a.get("note") else ""))
        ok, why = notify.send_telegram(text)
        if not ok:
            log.warning("custom alert %s: Telegram failed: %s", a["id"], why)
    except Exception as e:
        log.warning("custom alert %s: Telegram failed: %s", a["id"], type(e).__name__)


@_again
def run(now=None):
    """Check every active rule once. Returns the number of e-mails queued."""
    import alerts
    now = now or db.now_utc()
    if not alerts.rule_enabled("custom_alert"):
        return 0
    made = 0
    today = now.astimezone(timeutil.tz()).date()
    for a in db.q("SELECT a.*, p.name AS publisher, b.name AS buyer, d.number AS did FROM custom_alerts a "
                  "LEFT JOIN publishers p ON p.id=a.publisher_id LEFT JOIN buyers b ON b.id=a.buyer_id LEFT JOIN dids d ON d.id=a.did_id "
                  "WHERE a.active = TRUE ORDER BY a.id"):
        if a["ends_on"] and today > a["ends_on"]:
            db.x("UPDATE custom_alerts SET active=FALSE WHERE id=:i", i=a["id"])
            continue
        try:
            value, start, key = measure(a, now)
        except Exception as e:
            log.error("custom alert %s could not be counted: %s", a["id"], type(e).__name__)
            continue
        thr = float(a["threshold"])
        cc = [c.strip() for c in (a["cc_emails"] or "").split(",") if c.strip()]
        if value >= thr and a["fired_key"] != key:
            ctx = _ctx(a, now, value, start, "hit")
            created = alerts.create_alert("custom_alert", f"custom:{a['id']}:{a['rev']}:{key}:hit", ctx, cc_extra=cc)
            if not created and alerts.over_budget():
                break                                    # not saved: the next run creates it
            made += 1 if created else 0
            if created:
                _telegram(a, ctx, "hit")
            db.x("UPDATE custom_alerts SET fired_key=:k, last_fired_at=:t, headsup_key=:k WHERE id=:i", k=key, t=now, i=a["id"])
            if a["off_after"]:
                db.x("UPDATE custom_alerts SET active=FALSE WHERE id=:i", i=a["id"])
        elif a["headsup"] is not None and value >= float(a["headsup"]) and value < thr and a["headsup_key"] != key:
            ctx = _ctx(a, now, value, start, "headsup")
            created = alerts.create_alert("custom_alert", f"custom:{a['id']}:{a['rev']}:{key}:headsup", ctx, cc_extra=cc)
            if not created and alerts.over_budget():
                break
            made += 1 if created else 0
            if created:
                _telegram(a, ctx, "headsup")
            db.x("UPDATE custom_alerts SET headsup_key=:k WHERE id=:i", k=key, i=a["id"])
    return made
