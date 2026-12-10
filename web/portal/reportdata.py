"""The numbers of the Reports page, worked out by the database.

Same date ranges, columns and rules as the Streamlit app (reports.py). reports.py needs the large "pandas" package,
which this web app does not install, so the same sums are done here in SQL.
"""
import csv
import io
from datetime import date, datetime, time, timedelta, timezone

from dateutil.relativedelta import relativedelta

import db  # main project
from timeutil import tz  # main project

PRESETS = ["Today", "Yesterday", "Last 7 days", "This week", "Last week", "Last 30 days", "This month", "Last month",
           "Last 3 months", "Last 6 months", "This year", "Last year", "Custom range"]

PRESET_HELP = {
    "Today": "From midnight until now",
    "Yesterday": "The full previous day",
    "Last 7 days": "Today and the 6 days before it",
    "This week": "Monday until today",
    "Last week": "Monday to Sunday of the previous week",
    "Last 30 days": "Today and the 29 days before it",
    "This month": "1st of this month until today",
    "Last month": "The full previous calendar month",
    "Last 3 months": "Same day 3 months ago until today",
    "Last 6 months": "Same day 6 months ago until today",
    "This year": "1 January until today",
    "Last year": "The full previous calendar year",
}


def today_local():
    return datetime.now(tz()).date()


def preset_range(name, today=None):
    """(first day, last day), both included, in your timezone."""
    t = today or today_local()
    monday = t - timedelta(days=t.weekday())
    first_this = t.replace(day=1)
    ranges = {
        "Today": (t, t),
        "Yesterday": (t - timedelta(days=1), t - timedelta(days=1)),
        "Last 7 days": (t - timedelta(days=6), t),
        "This week": (monday, t),
        "Last week": (monday - timedelta(days=7), monday - timedelta(days=1)),
        "Last 30 days": (t - timedelta(days=29), t),
        "This month": (first_this, t),
        "Last month": (first_this - relativedelta(months=1), first_this - timedelta(days=1)),
        "Last 3 months": (t - relativedelta(months=3), t),
        "Last 6 months": (t - relativedelta(months=6), t),
        "This year": (date(t.year, 1, 1), t),
        "Last year": (date(t.year - 1, 1, 1), date(t.year - 1, 12, 31)),
    }
    return ranges[name]


def utc_bounds(first_day, last_day):
    """[start, end) in UTC for whole days of your timezone."""
    zone = tz()
    start = datetime.combine(first_day, time.min, tzinfo=zone).astimezone(timezone.utc)
    end = datetime.combine(last_day + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc)
    return start, end


def zone_name():
    return getattr(tz(), "key", "America/New_York")


def coverage():
    r = db.q1("SELECT MIN(call_at) AS first, MAX(call_at) AS last, COUNT(*) AS n FROM calls")
    return (db.to_dt(r["first"]), db.to_dt(r["last"]), r["n"]) if r and r["n"] else (None, None, 0)


# ------------------------------------------------------------------ stored calls
FROM = ("FROM calls c LEFT JOIN publishers p ON p.id = c.publisher_id LEFT JOIN buyers b ON b.id = c.buyer_id "
        "LEFT JOIN dids d ON d.id = c.did_id")


def where(start, end, publisher_id=None, buyer_id=None, caller=None):
    sql, values = "c.call_at >= :s AND c.call_at < :e", {"s": start, "e": end}
    digits = "".join(ch for ch in str(caller or "") if ch.isdigit())
    if digits:                       # the caller number as written in Ringba (+1...), found by its digits
        sql += " AND regexp_replace(COALESCE(c.caller_number,''), '[^0-9]', '', 'g') LIKE :caller"
        values["caller"] = f"%{digits[:20]}%"
    if publisher_id:
        sql += " AND c.publisher_id = :p"
        values["p"] = publisher_id
    if buyer_id:
        sql += " AND c.buyer_id = :b"
        values["b"] = buyer_id
    return sql, values


SUMS = ("COUNT(*) AS calls, COUNT(*) FILTER (WHERE c.connected) AS connected, COUNT(*) FILTER (WHERE c.converted) AS converted, "
        "COUNT(*) FILTER (WHERE c.paid) AS paid, COUNT(*) FILTER (WHERE c.blocked) AS blocked, "
        "COUNT(*) FILTER (WHERE c.is_duplicate) AS duplicates, COALESCE(SUM(c.revenue),0) AS revenue, "
        "COALESCE(SUM(c.payout),0) AS payout, COALESCE(SUM(c.profit),0) AS profit")


def percent(part, whole):
    return round(part / whole * 100, 1) if whole else 0.0


def summary(start, end, publisher_id=None, buyer_id=None, caller=None):
    sql, values = where(start, end, publisher_id, buyer_id, caller)
    r = db.q1(f"SELECT {SUMS}, AVG(c.connected_sec) FILTER (WHERE c.connected_sec > 0) AS talk FROM calls c WHERE {sql}", **values)
    return {"Calls": r["calls"], "Connected": r["connected"], "Converted": r["converted"], "Paid": r["paid"],
            "Blocked": r["blocked"], "Duplicates": r["duplicates"], "Connect %": percent(r["connected"], r["calls"]),
            "Revenue": float(r["revenue"]), "Payout": float(r["payout"]), "Profit": float(r["profit"]),
            "Avg talk (sec)": int(r["talk"] or 0)}


GROUPS = {"day": "to_char(c.call_at AT TIME ZONE :zone, 'YYYY-MM-DD')", "publisher": "COALESCE(p.name, '(none)')",
          "buyer": "COALESCE(b.name, '(none)')", "did": "COALESCE(d.number, '(none)')",
          "campaign": "COALESCE(c.campaign_name, '(none)')"}
BREAKDOWN_COLUMNS = ["Calls", "Connected", "Converted", "Paid", "Blocked", "Revenue", "Payout", "Profit", "Connect %"]


def breakdown(by, start, end, publisher_id=None, buyer_id=None, caller=None):
    """[(name, {column: number})] — days oldest first, everything else with the most calls first."""
    sql, values = where(start, end, publisher_id, buyer_id, caller)
    if by == "day":
        values["zone"] = zone_name()
    order = "1" if by == "day" else "2 DESC, 1"
    rows = db.q(f"SELECT {GROUPS[by]} AS name, {SUMS} {FROM} WHERE {sql} GROUP BY 1 ORDER BY {order}", **values)
    return [(r["name"], {"Calls": r["calls"], "Connected": r["connected"], "Converted": r["converted"], "Paid": r["paid"],
                         "Blocked": r["blocked"], "Revenue": round(float(r["revenue"]), 2), "Payout": round(float(r["payout"]), 2),
                         "Profit": round(float(r["profit"]), 2), "Connect %": percent(r["connected"], r["calls"])}) for r in rows]


CALL_COLUMNS = ["Call id", "Time", "Publisher", "Buyer", "DID", "Campaign", "Target", "Caller", "Connected", "Converted", "Paid",
                "Duplicate", "Blocked", "Duration (sec)", "Talk (sec)", "Revenue", "Payout", "Profit"]


def calls(start, end, publisher_id, buyer_id, limit, offset, caller=None):
    sql, values = where(start, end, publisher_id, buyer_id, caller)
    return db.q(f"SELECT c.call_id, c.call_at, p.name AS publisher, b.name AS buyer, d.number AS did, c.campaign_name AS campaign, "
                f"c.target_name AS target, c.caller_number AS caller, c.connected, c.converted, c.paid, c.is_duplicate, c.blocked, "
                f"c.duration_sec, c.connected_sec, c.revenue, c.payout, c.profit {FROM} WHERE {sql} "
                f"ORDER BY c.call_at, c.call_id LIMIT :limit OFFSET :offset", limit=limit, offset=offset, **values)


def count_calls(start, end, publisher_id=None, buyer_id=None, caller=None):
    sql, values = where(start, end, publisher_id, buyer_id, caller)
    return db.q1(f"SELECT COUNT(*) AS n FROM calls c WHERE {sql}", **values)["n"]


# ------------------------------------------------------------------ days that look incomplete
def day_counts(first_day, last_day):
    """{day: stored calls} for every day of the range (a day without calls counts as 0)."""
    start, end = utc_bounds(first_day, last_day)
    rows = db.q("SELECT to_char(call_at AT TIME ZONE :zone, 'YYYY-MM-DD') AS day, COUNT(*) AS n FROM calls "
                "WHERE call_at >= :s AND call_at < :e GROUP BY 1", zone=zone_name(), s=start, e=end)
    out = {first_day + timedelta(days=i): 0 for i in range((last_day - first_day).days + 1)}
    for r in rows:
        out[date.fromisoformat(r["day"])] = int(r["n"])
    return out


def suspicious_days(counts, today=None):
    """Zero calls, 25 or fewer, or under a quarter of a normal day. Today is never listed: it is still going."""
    today = today or today_local()
    past = {d: n for d, n in counts.items() if d < today}
    values = sorted(n for n in past.values() if n > 0)
    middle = values[len(values) // 2] if values else 0
    return sorted(d for d, n in past.items() if n == 0 or n <= 25 or (middle >= 100 and n < 0.25 * middle))


def incomplete_days():
    first = coverage()[0]
    if not first:
        return [], {}
    counts = day_counts(first.astimezone(tz()).date(), today_local())
    return suspicious_days(counts), counts


# ------------------------------------------------------------------ compare with a Ringba report
METRICS = (("Incoming", "calls", "Calls"), ("Connected", "connected", "Connected"), ("Paid", "paid", "Paid"),
           ("Converted", "converted", "Converted"), ("Duplicate", "duplicates", "Duplicates"), ("Blocked", "blocked", "Blocked"))
TOTAL_NAMES = ("", "nan", "total", "totals", "grand total")


def _key(name):
    return " ".join(str(name).lower().split())


def _number(text):
    try:
        return int(float(str(text or "").replace(",", "").strip() or 0))
    except (ValueError, OverflowError):
        return 0


def parse_ringba_summary(text):
    """A Ringba "report by publisher" CSV -> (rows, totals of the unnamed total row, the metrics in the file)."""
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
        names = reader.fieldnames or []
        if "Publisher" not in names or "Incoming" not in names:
            raise ValueError("This does not look like a Ringba report by publisher. I need the columns 'Publisher' and 'Incoming'.")
        present = [m for m in METRICS if m[0] in names]
        rows, totals = [], {key: 0 for _, key, _ in present}
        for n, line in enumerate(reader):
            if n >= 20000:
                raise ValueError("This file has too many rows for a report by publisher.")
            publisher = str(line.get("Publisher") or "").strip()
            numbers = {key: _number(line.get(column)) for column, key, _ in present}
            if publisher.lower() in TOTAL_NAMES:
                for key, value in numbers.items():
                    totals[key] += value
            else:
                rows.append({"name": publisher, **numbers})
    except csv.Error:
        raise ValueError("This file is not a readable CSV file.") from None
    return rows, totals, present


def tool_by_publisher(start, end):
    return db.q(f"SELECT COALESCE(p.name, '(none)') AS name, {SUMS} FROM calls c LEFT JOIN publishers p ON p.id = c.publisher_id "
                "WHERE c.call_at >= :s AND c.call_at < :e GROUP BY 1", s=start, e=end)


def reconcile(rows, present, tool_rows):
    """Publisher by publisher: Ringba against the stored calls. Difference = stored minus Ringba."""
    ring, tool = {}, {}
    for r in rows:                                             # a publisher listed twice is added together
        entry = ring.setdefault(_key(r["name"]), {"name": r["name"], **{key: 0 for _, key, _ in present}})
        for _, key, _ in present:
            entry[key] += r[key]
    for r in tool_rows:
        entry = tool.setdefault(_key(r["name"]), {"name": r["name"], **{key: 0 for _, key, _ in METRICS}})
        for _, key, _ in METRICS:
            entry[key] += int(r[key])
    out = []
    for k in sorted(set(ring) | set(tool), key=lambda k: (-ring.get(k, {}).get("calls", 0), k)):
        a, b = ring.get(k, {}), tool.get(k, {})
        row = {"Publisher": a.get("name") or b.get("name")}
        differs = False
        for _, key, label in present:
            theirs, ours = int(a.get(key, 0)), int(b.get(key, 0))
            row[f"Ringba {label}"], row[f"Tool {label}"], row[f"Diff {label}"] = theirs, ours, ours - theirs
            differs = differs or theirs != ours
        row["Result"] = ("match" if not differs else "missing in tool" if k not in tool
                         else "not in Ringba report" if k not in ring else "differs")
        out.append(row)
    return out
