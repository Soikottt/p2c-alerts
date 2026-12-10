"""Every number and row a manager can see comes from this file (and followups_scoped.py).

Rules for anything added here:
1. Always limit to the publisher ids of the signed-in manager (`scope`). An empty scope gives nothing.
2. Select columns one by one. Never read who bought a call, what it was routed to, the marketing programme, Ringba's own ids,
   e-mail subjects or texts, recipient lists, notes, labels or free-text answers.
3. Leave a money column out of the SQL when the manager may not see it.
Tests check the SQL text of this file for forbidden column names.
"""
from datetime import timedelta

import db  # main project
import insights  # main project
from timeutil import tz  # main project

from . import store

SCOPE = "= ANY(CAST(:scope AS int[]))"

# (key, permission, title)
CALL_MONEY = (("revenue", "fin_revenue", "Revenue"), ("payout", "fin_payout", "Payout"),
              ("profit", "fin_profit", "Profit"), ("telco_cost", "fin_cost", "Call cost"))
OFFICIAL_MONEY = (("revenue", "fin_revenue", "Revenue"), ("payout", "fin_payout", "Payout"),
                  ("profit", "fin_profit", "Profit"), ("cost", "fin_cost", "Total cost"))


def money_for(manager, table=CALL_MONEY):
    return [(key, title) for key, permission, title in table if manager.has(permission)]


def _sums(money):
    parts = ["COUNT(c.publisher_id) AS calls", "COUNT(*) FILTER (WHERE c.connected) AS connected",
             "COUNT(*) FILTER (WHERE c.converted) AS converted", "COUNT(*) FILTER (WHERE c.paid) AS paid",
             "COUNT(*) FILTER (WHERE c.is_duplicate) AS duplicates", "COUNT(*) FILTER (WHERE c.blocked) AS blocked",
             "COALESCE(ROUND(AVG(c.connected_sec) FILTER (WHERE c.connected_sec > 0)),0) AS talk"]
    parts += [f"COALESCE(SUM(c.{key}),0) AS {key}" for key, _ in money]       # keys come from the tables above only
    return ", ".join(parts)


def _where(scope, start, end, publisher_id=None, did_id=None, caller=None):
    sql = f"c.publisher_id {SCOPE} AND c.call_at >= :s AND c.call_at < :e"
    values = {"scope": list(scope), "s": start, "e": end}
    if publisher_id:
        sql += " AND c.publisher_id = :p"
        values["p"] = publisher_id
    if did_id:
        sql += " AND c.did_id = :did"
        values["did"] = did_id
    digits = "".join(ch for ch in str(caller or "") if ch.isdigit())
    if digits:
        sql += " AND regexp_replace(COALESCE(c.caller_number,''), '[^0-9]', '', 'g') LIKE :caller"
        values["caller"] = f"%{digits[:20]}%"
    return sql, values


# ------------------------------------------------------------------ calls
def totals(manager, start, end, publisher_id=None, did_id=None):
    where, values = _where(manager.scope, start, end, publisher_id, did_id)
    return store.q1(f"SELECT {_sums(money_for(manager))}, MAX(c.call_at) AS latest FROM calls c WHERE {where}", **values)


def by_day(manager, start, end, publisher_id=None, did_id=None):
    where, values = _where(manager.scope, start, end, publisher_id, did_id)
    values["zone"] = getattr(tz(), "key", "America/New_York")
    return store.q(f"SELECT to_char(c.call_at AT TIME ZONE :zone, 'YYYY-MM-DD') AS day, {_sums(money_for(manager))} "
                   f"FROM calls c WHERE {where} GROUP BY 1 ORDER BY 1", **values)


def by_publisher(manager, start, end, publisher_id=None, did_id=None):
    where, values = _where(manager.scope, start, end, publisher_id, did_id)
    return store.q(f"SELECT c.publisher_id, {_sums(money_for(manager))} FROM calls c WHERE {where} "
                   f"GROUP BY c.publisher_id ORDER BY COUNT(*) DESC, c.publisher_id", **values)


def by_did(manager, start, end, publisher_id=None, did_id=None):
    where, values = _where(manager.scope, start, end, publisher_id, did_id)
    return store.q(f"SELECT c.did_id, d.number, {_sums(money_for(manager))} FROM calls c LEFT JOIN dids d ON d.id = c.did_id "
                   f"WHERE {where} GROUP BY c.did_id, d.number ORDER BY COUNT(*) DESC, d.number", **values)


def count_calls(manager, start, end, publisher_id=None, did_id=None, caller=None):
    where, values = _where(manager.scope, start, end, publisher_id, did_id, caller)
    return store.q1(f"SELECT COUNT(c.publisher_id) AS n, MAX(c.call_at) AS latest FROM calls c WHERE {where}", **values)


def calls(manager, start, end, publisher_id, did_id, limit, offset, caller=None):
    where, values = _where(manager.scope, start, end, publisher_id, did_id, caller)
    money = "".join(f", c.{key}" for key, _ in money_for(manager))
    # the stored call key is used for a steady order only; it is never selected
    return store.q(f"SELECT c.call_at, c.publisher_id, d.number AS did, c.caller_number AS caller, c.campaign_name AS campaign, c.connected, c.converted, "
                   f"c.paid, c.is_duplicate, c.blocked, c.duration_sec, c.connected_sec{money} "
                   f"FROM calls c LEFT JOIN dids d ON d.id = c.did_id WHERE {where} "
                   f"ORDER BY c.call_at DESC, c.call_id LIMIT :limit OFFSET :offset", limit=limit, offset=offset, **values)


def caller(number):
    """The caller's phone number as Ringba has it (the admin asked to show it in full)."""
    return str(number or "").strip()


def campaign(name, checker):
    """The campaign name exactly as it is. Decision of the owner (4 Dec 2026): campaign names are always shown to managers,
    even when a campaign name happens to contain a buyer name. (`checker` is kept so the callers do not change.)"""
    return str(name or "").strip()


# ------------------------------------------------------------------ official numbers (Ringba's daily report)
def official_names(manager, publisher_id=None):
    """The publisher names to add up, or None when official numbers cannot be used safely:
    every chosen publisher must have a name that no other publisher has (the daily report knows names only)."""
    chosen = [publisher_id] if publisher_id else manager.scope
    if not chosen:
        return None
    rows = store.q(f"SELECT p.id, LOWER(TRIM(p.name)) AS name, "
                   f"(SELECT COUNT(*) FROM publishers o WHERE LOWER(TRIM(o.name)) = LOWER(TRIM(p.name))) AS same "
                   f"FROM publishers p WHERE p.id {SCOPE}", scope=list(chosen))
    if len(rows) != len(set(chosen)) or any(r["same"] != 1 or not r["name"] for r in rows):
        return None
    return {r["name"]: r["id"] for r in rows}


def official(manager, first_day, last_day, publisher_id=None):
    """{'total': row, 'days': rows} from the daily report, or None when it does not cover the whole period."""
    names = official_names(manager, publisher_id)
    if not names or not insights.covered(first_day, last_day):
        return None
    money = money_for(manager, OFFICIAL_MONEY)
    sums = ", ".join(f"COALESCE(SUM({c}),0) AS {c}" for c in
                     ("calls", "connected", "paid", "converted", "duplicates", "blocked") + tuple(k for k, _ in money))
    where = "day >= :a AND day <= :b AND LOWER(TRIM(publisher)) = ANY(CAST(:names AS text[]))"
    values = {"a": first_day, "b": last_day, "names": sorted(names)}
    return {"total": store.q1(f"SELECT {sums} FROM daily_stats WHERE {where}", **values),
            "days": store.q(f"SELECT day, {sums} FROM daily_stats WHERE {where} GROUP BY day ORDER BY day", **values)}


# ------------------------------------------------------------------ freshness
def last_sync():
    """When the engine last read live calls successfully, or None (then the page says Unknown)."""
    row = store.q1("SELECT MAX(finished_at) AS t FROM sync_runs WHERE kind='live' AND status='ok'")
    return db.to_dt(row["t"]) if row and row["t"] else None


# ------------------------------------------------------------------ publishers and numbers
def publisher_rows(manager):
    since = db.now_utc() - timedelta(days=30)
    return store.q(f"SELECT p.id, p.status, "
                   f"(SELECT COUNT(*) FROM dids d WHERE d.publisher_id = p.id) AS dids, "
                   f"(SELECT COUNT(*) FROM dids d WHERE d.publisher_id = p.id AND d.status = 'active') AS active_dids, "
                   f"(SELECT COUNT(*) FROM calls c WHERE c.publisher_id = p.id AND c.call_at >= :since) AS calls_30, "
                   f"(SELECT MAX(c.call_at) FROM calls c WHERE c.publisher_id = p.id) AS last_call "
                   f"FROM publishers p WHERE p.id {SCOPE}", scope=manager.scope, since=since)


def did_count(manager, publisher_id=None, status=None, words=""):
    where, values = _did_where(manager, publisher_id, status, words)
    return store.q1(f"SELECT COUNT(*) AS n FROM dids d WHERE {where}", **values)["n"]


def _did_where(manager, publisher_id, status, words):
    where, values = f"d.publisher_id {SCOPE}", {"scope": manager.scope}
    if publisher_id:
        where += " AND d.publisher_id = :p"
        values["p"] = publisher_id
    if status == "active":
        where += " AND d.status = 'active'"
    elif status == "other":
        where += " AND d.status <> 'active'"
    digits = "".join(c for c in str(words or "") if c.isdigit())
    if words:
        where += " AND regexp_replace(d.number, '[^0-9]', '', 'g') LIKE :digits"      # search by number only
        values["digits"] = f"%{digits}%" if digits else "no digits typed"
    return where, values


def dids(manager, start, end, publisher_id=None, status=None, words="", limit=100, offset=0):
    """The DID report. Only calls of the manager's own publishers are counted, also for a number that moved."""
    where, values = _did_where(manager, publisher_id, status, words)
    money = money_for(manager)
    monthly = ", d.monthly_cost" if manager.has("fin_cost") else ""
    sums = _sums(money)
    return store.q(
        f"SELECT d.id, d.number, d.publisher_id, d.status, d.added_at{monthly}, s.*, l.last_call, cp.campaign FROM dids d "
        f"LEFT JOIN LATERAL (SELECT {sums} FROM calls c WHERE c.did_id = d.id AND c.publisher_id {SCOPE} "
        f"AND c.call_at >= :s AND c.call_at < :e) s ON TRUE "
        f"LEFT JOIN LATERAL (SELECT MAX(c.call_at) AS last_call FROM calls c WHERE c.did_id = d.id "
        f"AND c.publisher_id {SCOPE}) l ON TRUE "
        f"LEFT JOIN LATERAL (SELECT c.campaign_name AS campaign FROM calls c WHERE c.did_id = d.id "
        f"AND c.publisher_id {SCOPE} AND c.campaign_name IS NOT NULL AND c.campaign_name <> '' "
        f"ORDER BY c.call_at DESC LIMIT 1) cp ON TRUE "
        f"WHERE {where} ORDER BY s.calls DESC, d.number, d.id LIMIT :limit OFFSET :offset",
        s=start, e=end, limit=limit, offset=offset, **values)


def did_choices(manager, publisher_id):
    """Numbers of ONE of the manager's publishers, for a request form."""
    if publisher_id not in manager.scope:
        return []
    return store.q("SELECT id, number, status FROM dids WHERE publisher_id=:p ORDER BY (status <> 'active'), number, id",
                   p=publisher_id)


# ------------------------------------------------------------------ alert e-mails about the manager's publishers
PUBLISHER_ALERTS = {"publisher_cap": "Publisher cap", "new_publisher": "New publisher",
                    "lapsed_publisher": "Publisher calling again"}
DID_ALERTS = {"did_inactive": "Inactive DID", "did_new_no_calls": "New DID without calls"}


def alert_types(manager):
    out = {}
    if manager.has("email_alerts"):
        out.update(PUBLISHER_ALERTS)
    if manager.has("did_alerts"):
        out.update(DID_ALERTS)
    return out


# Which publisher an alert belongs to, worked out from its internal key. Alerts of any other kind are never listed.
_ALERT_SOURCE = f"""
  SELECT a.id, a.alert_type, a.created_at, a.sent_at, a.status, a.case_status, a.responded_at, a.to_emails, a.cc_emails,
         d.publisher_id, d.number AS did
    FROM alerts a JOIN dids d ON d.id = CASE WHEN a.dedupe_key ~ '^(did|newdid):[0-9]{{1,9}}:'
                                             THEN CAST(split_part(a.dedupe_key, ':', 2) AS bigint) END
   WHERE a.alert_type IN ('did_inactive','did_new_no_calls') AND a.status <> 'skipped' AND d.publisher_id {SCOPE}
  UNION ALL
  SELECT a.id, a.alert_type, a.created_at, a.sent_at, a.status, a.case_status, a.responded_at, a.to_emails, a.cc_emails,
         CASE WHEN a.dedupe_key ~ '^(newpub|lapsed):[0-9]{{1,9}}:'
              THEN CAST(split_part(a.dedupe_key, ':', 2) AS bigint) END AS publisher_id, NULL AS did
    FROM alerts a
   WHERE a.alert_type IN ('new_publisher','lapsed_publisher') AND a.status <> 'skipped'
     AND CASE WHEN a.dedupe_key ~ '^(newpub|lapsed):[0-9]{{1,9}}:'
              THEN CAST(split_part(a.dedupe_key, ':', 2) AS bigint) END {SCOPE}
  UNION ALL
  SELECT a.id, a.alert_type, a.created_at, a.sent_at, a.status, a.case_status, a.responded_at, a.to_emails, a.cc_emails,
         k.entity_id AS publisher_id, NULL AS did
    FROM alerts a JOIN caps k ON k.entity_type = 'publisher' AND k.id = CASE WHEN a.snooze_key ~ '^cap:[0-9]{{1,9}}$'
                                             THEN CAST(split_part(a.snooze_key, ':', 2) AS bigint) END
   WHERE a.alert_type = 'publisher_cap' AND a.status <> 'skipped' AND k.entity_id {SCOPE}
"""


def _alert_where(manager, start, end, publisher_id, kind):
    types = alert_types(manager)
    if kind:
        types = {kind: types[kind]} if kind in types else {}
    where = "x.alert_type = ANY(CAST(:types AS text[])) AND x.created_at >= :s AND x.created_at < :e"
    values = {"scope": manager.scope, "types": sorted(types), "s": start, "e": end}
    if publisher_id:
        where += " AND x.publisher_id = :p"
        values["p"] = publisher_id
    return where, values


def count_alerts(manager, start, end, publisher_id=None, kind=None):
    where, values = _alert_where(manager, start, end, publisher_id, kind)
    return store.q1(f"SELECT COUNT(*) AS n, COUNT(*) FILTER (WHERE x.responded_at IS NULL "
                    f"AND COALESCE(x.case_status,'open') NOT IN ('done','no_action')) AS waiting "
                    f"FROM ({_ALERT_SOURCE}) x WHERE {where}", **values)


def alerts(manager, start, end, publisher_id=None, kind=None, limit=100, offset=0):
    where, values = _alert_where(manager, start, end, publisher_id, kind)
    # the address lists are only compared with the manager's own address; they are never selected
    return store.q(
        f"SELECT x.id, x.alert_type, x.publisher_id, x.did, x.created_at, x.sent_at, x.status, x.case_status, "
        f"x.responded_at, :me = ANY(regexp_split_to_array(LOWER(COALESCE(x.to_emails,'') || ',' || COALESCE(x.cc_emails,'')), "
        f"'[,;[:space:]]+')) AS mine "
        f"FROM ({_ALERT_SOURCE}) x WHERE {where} ORDER BY x.id DESC LIMIT :limit OFFSET :offset",
        me=manager_email(manager), limit=limit, offset=offset, **values)


def alert_one(manager, alert_id):
    """One alert of this manager's scope (only the kinds the manager may see), with its answer. None if it is not theirs."""
    return store.q1(
        f"SELECT x.id, x.alert_type, x.publisher_id, x.did, x.created_at, al.response_label, al.responded_by, al.responded_at "
        f"FROM ({_ALERT_SOURCE}) x JOIN alerts al ON al.id = x.id WHERE x.id = :id AND x.alert_type = ANY(CAST(:types AS text[]))",
        scope=manager.scope, types=sorted(alert_types(manager)), id=alert_id)


def manager_email(manager):
    """The address alert e-mails go to: the one stored for the affiliate manager."""
    row = store.q1("SELECT LOWER(TRIM(email)) AS e FROM affiliate_managers WHERE id=:i", i=manager.manager_id)
    return (row or {}).get("e") or "-"
