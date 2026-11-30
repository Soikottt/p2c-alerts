"""Follow-ups of a DID: pause / move / resume / cancel, and the one word that says where a number is in its life.

Same table (snoozes), same wording and same audit entries as the Streamlit app, so the 5-minute engine treats a pause
made here exactly like a pause made there.
"""
import re
from datetime import date, datetime, timedelta, timezone

import audit  # main project
import db  # main project
import followups  # main project
from timeutil import fmt  # main project

PERMANENT = timedelta(days=3650)          # "cancel" = a pause of ten years (as in Streamlit)
CANCEL_AFTER = timedelta(days=1000)       # a pause longer than this is shown as "cancelled"
MAX_DAYS = 365
MAX_AHEAD = timedelta(days=730)
DATE_PATTERN = re.compile(r"^\d{4}-\d\d-\d\d$")

STATES = ("Active", "Inactive", "Paused", "Recovered", "New (no calls yet)", "Follow-ups cancelled", "Never alert",
          "Retired", "Deleted")
STATE_COLOURS = {"Active": "ok", "Recovered": "ok", "Inactive": "bad", "Paused": "warn", "New (no calls yet)": "info",
                 "Follow-ups cancelled": "gray", "Never alert": "gray", "Retired": "gray", "Deleted": "gray"}


def key(did_id):
    return f"did:{int(did_id)}"


# ------------------------------------------------------------------ the saved pause
def current(did_id):
    row = db.q1("SELECT snooze_until, reason FROM snoozes WHERE entity_key=:k", k=key(did_id))
    return {"until": db.to_dt(row["snooze_until"]), "reason": row["reason"] or ""} if row else None


def all_pauses():
    """{did id: time the pause ends}"""
    out = {}
    for r in db.q("SELECT entity_key, snooze_until FROM snoozes WHERE entity_key LIKE 'did:%'"):
        number = r["entity_key"][4:]
        if number.isascii() and number.isdigit():
            out[int(number)] = db.to_dt(r["snooze_until"])
    return out


def pause_kind(until, now):
    """'' (not paused), 'paused' or 'cancelled'"""
    if not until or until <= now:
        return ""
    return "cancelled" if until > now + CANCEL_AFTER else "paused"


def _describe(saved):
    return f"{fmt(saved['until'])} ({saved['reason']})" if saved else "not paused"


def _save(did_id, until, reason):
    db.x("INSERT INTO snoozes (entity_key, snooze_until, reason) VALUES (:k,:u,:r) "
         "ON CONFLICT (entity_key) DO UPDATE SET snooze_until=EXCLUDED.snooze_until, reason=EXCLUDED.reason",
         k=key(did_id), u=until, r=reason)


def _log(action, did_id, old, new, detail, who):
    audit.log(action, "did", did_id, did_id=int(did_id), old=old, new=new, detail=detail, who=who)


def pause(did, days, who):
    old = _describe(current(did["id"]))
    until = db.now_utc() + timedelta(days=int(days))
    _save(did["id"], until, f"Paused by {who}")
    _log("followup_paused", did["id"], old, fmt(until), f"DID {did['number']} paused {int(days)} days", who)
    return until


def parse_date(value, now):
    """'2026-12-24' -> 09:00 UTC that day, if it is in the future and not more than two years away. Else None."""
    value = str(value or "").strip()
    if not DATE_PATTERN.match(value):
        return None
    try:
        day = date.fromisoformat(value)
        until = datetime(day.year, day.month, day.day, 9, 0, tzinfo=timezone.utc)
    except ValueError:
        return None
    return until if now < until <= now + MAX_AHEAD else None


def move(did, until, who):
    old = _describe(current(did["id"]))
    _save(did["id"], until, f"Rescheduled by {who}")
    _log("followup_rescheduled", did["id"], old, fmt(until), f"DID {did['number']} follow-up moved", who)


def resume(did, who):
    """False = there was no pause to remove."""
    saved = current(did["id"])
    if not saved:
        return False
    db.x("DELETE FROM snoozes WHERE entity_key=:k", k=key(did["id"]))
    _log("followup_resumed", did["id"], _describe(saved), "not paused", f"DID {did['number']} resumed", who)
    return True


def cancel(did, who):
    old = _describe(current(did["id"]))
    _save(did["id"], db.now_utc() + PERMANENT, f"Cancelled follow-ups by {who}")
    _log("followup_cancelled", did["id"], old, "cancelled", f"DID {did['number']} follow-ups cancelled", who)


# ------------------------------------------------------------------ the follow-up list
def split(rows, pauses, now):
    """The rows of followups.upcoming() sorted into upcoming and overdue (cancelled and retired numbers left out)."""
    active = [r for r in rows if pause_kind(pauses.get(r["did_id"]), now) != "cancelled"
              and "retired" not in str(r.get("will_send")).lower()]
    dated = [r for r in active if r.get("scheduled") and r.get("next_followup")]
    upcoming = [r for r in dated if r["next_followup"] >= now]
    overdue = [r for r in dated if r["next_followup"] < now and not (r.get("paused_until") and r["paused_until"] > now)]
    return upcoming, overdue


def status_words(row):
    """The status sentence of followups.status_text without the symbol in front, plus a colour for it."""
    text = str(row.get("status") or "")
    first, _, rest = text.partition(" ")
    colour = "gray"
    if rest and not first.isascii():
        colour = {"\U0001F534": "bad", "\U0001F7E1": "warn", "\U0001F7E2": "ok"}.get(first[0], "info" if first[0] == "⏸" else "gray")
        text = rest
    return text.replace(" - see the Checks box", ""), colour


# ------------------------------------------------------------------ DID lifecycle (the same rules as v2_ui.lifecycle_state)
def lifecycle_state(d, pause_until, last_alert_at, now, idle_days=30):
    status = str(d.get("status") or "active").lower()
    if status == "deleted":
        return "Deleted"
    if status != "active":
        return "Retired"
    if d.get("never_alert"):
        return "Never alert"
    if pause_until and pause_until > now + CANCEL_AFTER:
        return "Follow-ups cancelled"
    if pause_until and pause_until > now:
        return "Paused"
    last_call = db.to_dt(d.get("last_call_at"))
    if last_call is None:
        return "New (no calls yet)"
    if last_alert_at and last_call > last_alert_at:
        return "Recovered"
    if (now - last_call).days >= idle_days:
        return "Inactive"
    return "Active"


def idle_days():
    rule = db.q1("SELECT param_days FROM alert_rules WHERE alert_type='did_inactive'") or {}
    return int(rule.get("param_days") or 30)


def lifecycle(now, did_id=None):
    """Every DID (or one) with its state, publisher and last alert."""
    where = " WHERE d.id=:i" if did_id else ""
    one = {"i": int(did_id)} if did_id else {}
    dids = db.q("SELECT d.*, COALESCE(p.name, d.affiliate_name, '') AS pub FROM dids d "
                f"LEFT JOIN publishers p ON p.id=d.publisher_id{where} ORDER BY d.number", **one)
    only = " AND snooze_key=:k" if did_id else " AND snooze_key LIKE 'did:%'"
    last = {r["snooze_key"]: db.to_dt(r["m"]) for r in db.q(
        "SELECT snooze_key, MAX(created_at) AS m FROM alerts WHERE alert_type IN ('did_inactive','did_new_no_calls') "
        f"AND status <> 'skipped'{only} GROUP BY snooze_key", **({"k": key(did_id)} if did_id else {}))}
    pauses = all_pauses()
    idle = idle_days()
    out = []
    for d in dids:
        alerted = last.get(key(d["id"]))
        out.append({**d, "state": lifecycle_state(d, pauses.get(d["id"]), alerted, now, idle), "last_alert": alerted})
    return out


def upcoming_for(did_id, now):
    """The follow-up rows of one DID (usually none or one)."""
    return [r for r in followups.upcoming(now) if r["did_id"] == int(did_id)]
