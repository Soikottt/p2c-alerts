"""DID follow-ups of the manager's own numbers: when the next alert e-mail is due.

The timing comes from chain.evaluate, the same code the engine and the admin page use. Unlike the admin page,
no answer text, name of a person, label, note or marketing programme is read here.
"""
from datetime import timedelta

import chain as chainlib  # main project
import db  # main project

from . import store

SCOPE = "= ANY(CAST(:scope AS int[]))"
_ALERTS = ("SELECT a.id, a.dedupe_key, a.status, a.created_at, a.sent_at, "
           "(COALESCE(a.response_label,'') <> '') AS response_label, a.responded_at, a.case_status, a.case_updated_at "
           "FROM alerts a WHERE a.alert_type = :kind AND a.status <> 'skipped' AND a.dedupe_key LIKE :prefix "
           "AND CASE WHEN a.dedupe_key ~ :pattern THEN CAST(split_part(a.dedupe_key, ':', 2) AS bigint) END "
           "= ANY(CAST(:ids AS int[])) ORDER BY a.id")

STATES = {
    "queued": "An e-mail is waiting to be sent", "reminder": "Reminder planned", "paused": "Paused for some days",
    "followup_due": "Pause ended: follow-up due", "answered": "Answered, nothing planned",
    "engaged": "Being worked on", "reminders_done": "All reminders were sent", "repeat": "Repeats until the first call",
    "new": "Nothing planned",
}


def _number(key, default):
    try:
        return max(int(float(db.get_setting(key, default) or 0)), 0)
    except (TypeError, ValueError):
        return int(default)


def _row(d, kind, state, next_at, sends, why, last_email, reminders, answered, paused_until):
    return {"did_id": d["id"], "did": d["number"], "publisher_id": d["publisher_id"], "kind": kind, "state": state,
            "next_at": next_at, "sends": sends, "why": why, "last_email": last_email, "reminders": reminders,
            "answered": answered, "paused_until": paused_until}


def rows(manager, now=None, publisher_id=None):
    now = now or db.now_utc()
    scope = [publisher_id] if publisher_id in manager.scope else manager.scope
    if publisher_id and publisher_id not in manager.scope:
        return []
    numbers = {d["id"]: d for d in store.q(
        f"SELECT id, number, status, never_alert, added_at, last_call_at, publisher_id FROM dids WHERE publisher_id {SCOPE}",
        scope=scope)}
    if not numbers:
        return []
    remind_days, remind_max = _number("did_reminder_days", "3"), _number("did_reminder_max", "3")
    rule = store.q1("SELECT param_days FROM alert_rules WHERE alert_type='did_inactive'") or {}
    rule_new = store.q1("SELECT param_days FROM alert_rules WHERE alert_type='did_new_no_calls'") or {}
    idle_days = int(rule.get("param_days") or 30)
    every = max(int(rule_new.get("param_days") or 3), 1)
    ids = sorted(numbers)
    pauses = {r["entity_key"]: db.to_dt(r["snooze_until"]) for r in store.q(
        "SELECT entity_key, snooze_until FROM snoozes WHERE entity_key = ANY(CAST(:keys AS text[]))",
        keys=[f"did:{i}" for i in ids])}
    out = []

    # ---- numbers without calls for a long time
    chains = {}
    for a in store.q(_ALERTS, kind="did_inactive", prefix="did:%", pattern="^did:[0-9]{1,9}:", ids=ids):
        parts = a["dedupe_key"].split(":")
        if len(parts) >= 4:
            chains.setdefault(":".join(parts[:4]), []).append(a)
    newest = {}
    for base, chain in chains.items():
        did = int(base.split(":")[1])
        if did not in newest or chain[0]["id"] > newest[did][1][0]["id"]:
            newest[did] = (base, chain)
    for did, (base, chain) in newest.items():
        d = numbers[did]
        until = pauses.get(f"did:{did}")
        ev = chainlib.evaluate(chain, now, until, remind_days, remind_max, base)
        if ev["state"] == "closed":
            continue
        last = chain[-1]
        sent = db.to_dt(last["sent_at"] or last["created_at"])
        reference = db.to_dt(d["last_call_at"]) or db.to_dt(d["added_at"])
        next_at, sends, why = ev["next_at"], True, ""
        if d["status"] != "active":
            sends, why = False, "The number is not active"
        elif d["never_alert"]:
            sends, why = False, "Alerts are switched off for this number"
        elif next_at is None:
            sends, why = False, "Nothing is planned"
        elif reference and (now - reference).days < idle_days:
            sends, why = False, "The number got a call, so it is not inactive any more"
        elif reference and (next_at - reference).days < idle_days and next_at > now:
            why = "Only if there are still no calls then"
        out.append(_row(d, "Inactive DID", ev["state"], next_at, sends, why, sent, ev["reminders"],
                        any(a["response_label"] for a in chain),
                        until if ev["state"] in ("paused", "followup_due") else None))

    # ---- new numbers still waiting for the first call
    groups = {}
    for a in store.q(_ALERTS, kind="did_new_no_calls", prefix="newdid:%", pattern="^newdid:[0-9]{1,9}:", ids=ids):
        groups.setdefault(int(a["dedupe_key"].split(":")[1]), []).append(a)
    for did, chain in groups.items():
        d = numbers[did]
        if d["last_call_at"] is not None or chainlib.closed_by_team(chain):
            continue
        last = chain[-1]
        sent = db.to_dt(last["sent_at"] or last["created_at"])
        until = pauses.get(f"did:{did}")
        next_at = sent + timedelta(days=every)
        if until and until > next_at:
            next_at = until
        sends, why = True, ""
        if d["status"] != "active":
            sends, why = False, "The number is not active"
        elif d["never_alert"]:
            sends, why = False, "Alerts are switched off for this number"
        out.append(_row(d, "New DID without calls", "repeat", next_at, sends, why, sent, 0,
                        any(a["response_label"] for a in chain), until if until and until > now else None))
    out.sort(key=lambda r: (r["next_at"] is None, not r["sends"], r["next_at"] or now, r["did"]))
    return out
