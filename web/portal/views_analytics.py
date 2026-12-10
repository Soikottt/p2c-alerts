"""Analytics: the same ten reports as the Streamlit page, each with a CSV download."""
from datetime import timedelta

from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe

import db  # main project

from . import display, labels, reportdata, tables
from .views_alerts import MAX_ID
from .views_data import DID_OF_ALERT, money, number

PERIODS = (("month", "This month", 0), ("7", "7 days", 7), ("30", "30 days", 30), ("90", "90 days", 90), ("365", "365 days", 365), ("all", "All time", 36500))
TABS = (("overview", "Overview"), ("publishers", "Publishers"), ("buyers", "Buyers"), ("dids", "DIDs"), ("alerts", "Alerts"),
        ("managers", "Managers"), ("followups", "Follow-ups"), ("delivery", "E-mail delivery"), ("recovery", "DID recovery"),
        ("cost", "DID cost"))
USES_PUBLISHER = {"publishers", "buyers", "dids", "recovery"}
USES_PERIOD = {k for k, _ in TABS} - {"cost"}
DID_TYPES = ("did_inactive", "did_new_no_calls")


def _one(sql, **values):
    return (db.q1(sql, **values) or {}).get("n") or 0


def _percent(part, whole):
    return round(100 * (part or 0) / whole, 1) if whole else 0


def _hours(start, end):
    start, end = db.to_dt(start), db.to_dt(end)
    return (end - start).total_seconds() / 3600 if start and end and end >= start else None


def _average(values):
    return round(sum(values) / len(values), 1) if values else None


def _text(value):
    return tables.cell(value)


def _alert_rows(since):
    return db.q("SELECT id, alert_type, status, created_at, sent_at, responded_at, responded_by, response_label, case_status "
                "FROM alerts WHERE status <> 'skipped' AND created_at >= :s ORDER BY id DESC LIMIT 20000", s=since)


def _calls_by(kind, since, publisher, money_column):
    table, column = ("publishers", "publisher_id") if kind == "publisher" else ("buyers", "buyer_id")
    extra = "AND c.publisher_id=:pid" if publisher else ""
    values = {"pid": publisher} if publisher else {}
    rows = db.q(f"SELECT COALESCE(e.name,'(none)') AS name, COUNT(*) AS calls, SUM(CASE WHEN c.connected THEN 1 ELSE 0 END) AS connected, "
                f"SUM(CASE WHEN c.converted THEN 1 ELSE 0 END) AS converted, COALESCE(SUM(c.{money_column}),0) AS money, "
                f"COALESCE(SUM(c.profit),0) AS profit FROM calls c LEFT JOIN {table} e ON e.id=c.{column} "
                f"WHERE c.call_at >= :s {extra} GROUP BY COALESCE(e.name,'(none)') ORDER BY calls DESC, name LIMIT 500",
                s=since, **values)

    def make(r):
        return [_text(r["name"]), number(r["calls"]), number(r["connected"]), number(r["converted"]),
                number(_percent(r["connected"], r["calls"])), number(_percent(r["converted"], r["calls"])),
                money(r["money"]), money(r["profit"])]

    return tables.Listing.of(f"{kind}_performance", [kind.capitalize(), "Calls", "Connected", "Converted", "Connect %",
                                                     "Convert %", money_column.capitalize(), "Profit"],
                             rows, make, "No calls in this period.")


def report(tab, since, publisher, tz):
    """-> (number tiles, Listing or None)"""
    if tab == "overview":
        def alerts(condition):
            return _one(f"SELECT COUNT(*) AS n FROM alerts WHERE {condition} AND created_at >= :s", s=since)
        tiles = [("Alerts", alerts("status <> 'skipped'")), ("Sent", alerts("status='sent'")), ("Failed", alerts("status='failed'")),
                 ("Active DIDs (now)", _one("SELECT COUNT(*) AS n FROM dids WHERE status='active'")),
                 ("Retired or deleted DIDs (now)", _one("SELECT COUNT(*) AS n FROM dids WHERE status<>'active'"))]
        listing = tables.Listing.of("overview", ["Number", "Value"], tiles, lambda t: [_text(t[0]), number(t[1])])
        return tiles, listing
    if tab == "publishers":
        return [], _calls_by("publisher", since, publisher, "payout")
    if tab == "buyers":
        return [], _calls_by("buyer", since, publisher, "revenue")
    if tab == "dids":
        extra = "WHERE d.publisher_id=:pid" if publisher else ""
        rows = db.q(f"SELECT d.id, d.number, COALESCE(p.name,d.affiliate_name,'') AS pub, d.status, COUNT(c.call_id) AS calls, "
                    f"SUM(CASE WHEN c.converted THEN 1 ELSE 0 END) AS converted FROM dids d "
                    f"LEFT JOIN publishers p ON p.id=d.publisher_id LEFT JOIN calls c ON c.did_id=d.id AND c.call_at >= :s {extra} "
                    f"GROUP BY d.id, d.number, COALESCE(p.name,d.affiliate_name,''), d.status ORDER BY calls DESC, d.number LIMIT 2000",
                    s=since, **({"pid": publisher} if publisher else {}))
        return [], tables.Listing.of("did_performance", ["DID", "Publisher", "Status", "Calls", "Converted"], rows, lambda r: [
            tables.cell(r["number"], url=reverse("did_detail", args=[r["id"]])), _text(r["pub"]), _text(r["status"]),
            number(r["calls"]), number(r["converted"] or 0)], "No DIDs.")
    if tab == "alerts":
        groups = {}
        for a in _alert_rows(since):
            g = groups.setdefault(a["alert_type"], {"n": 0, "sent": 0, "failed": 0, "answered": 0, "hours": []})
            g["n"] += 1
            g["sent"] += a["status"] == "sent"
            g["failed"] += a["status"] == "failed"
            g["answered"] += bool(a["response_label"])
            hours = _hours(a["sent_at"] or a["created_at"], a["responded_at"])
            if hours is not None:
                g["hours"].append(hours)
        rows = sorted(groups.items(), key=lambda kv: (-kv[1]["n"], str(kv[0])))
        return [], tables.Listing.of(
            "alert_performance", ["Alert type", "Alerts", "Sent", "Failed", "Answered", "Answer %", "Average hours to answer"], rows,
            lambda kv: [_text(labels.alert_type(kv[0])), number(kv[1]["n"]), number(kv[1]["sent"]), number(kv[1]["failed"]),
                        number(kv[1]["answered"]), number(_percent(kv[1]["answered"], kv[1]["n"])),
                        number(_average(kv[1]["hours"]))], "No alerts in this period.")
    if tab == "managers":
        groups = {}
        for a in _alert_rows(since):
            if not a["responded_by"]:
                continue
            g = groups.setdefault(a["responded_by"], {"answers": 0, "hours": []})
            g["answers"] += 1
            hours = _hours(a["sent_at"] or a["created_at"], a["responded_at"])
            if hours is not None:
                g["hours"].append(hours)
        rows = sorted(groups.items(), key=lambda kv: (-kv[1]["answers"], str(kv[0])))

        def make(kv):
            hours = kv[1]["hours"]
            return [_text(kv[0]), number(kv[1]["answers"]), number(_average(hours)),
                    number(round(min(hours), 1) if hours else None), number(round(max(hours), 1) if hours else None)]
        return [], tables.Listing.of("manager_response_time", ["Manager", "Answers", "Average hours to respond", "Fastest (hours)",
                                                               "Slowest (hours)"], rows, make, "No answered alerts in this period.")
    if tab == "followups":
        did_alerts = [a for a in _alert_rows(since) if a["alert_type"] in DID_TYPES]
        threads = db.q("SELECT thread_id, COUNT(*) AS n FROM alerts WHERE thread_id IS NOT NULL AND created_at >= :s GROUP BY thread_id", s=since)
        tiles = [("DID alerts", len(did_alerts)),
                 ("Closed by the team", sum(a["case_status"] in ("done", "no_action") for a in did_alerts)),
                 ("Average e-mails per thread", f"{sum(t['n'] for t in threads) / len(threads):.1f}" if threads else "0")]
        return tiles, tables.Listing.of("follow_up_numbers", ["Number", "Value"], tiles, lambda t: [_text(t[0]), number(t[1])])
    if tab == "delivery":
        rows = db.q("SELECT status, COUNT(*) AS n FROM alerts WHERE created_at >= :s GROUP BY status ORDER BY n DESC, status", s=since)
        replies = _one("SELECT COUNT(*) AS n FROM email_archive WHERE direction IN ('inbound','in') AND received_at >= :s", s=since)
        return [("Replies received", replies)], tables.Listing.of(
            "email_delivery", ["Status", "E-mails"], rows,
            lambda r: [_text(labels.email(r["status"])["label"]), number(r["n"])], "No e-mails in this period.")
    if tab == "recovery":
        extra = "AND d.publisher_id=:pid" if publisher else ""
        rows = db.q(f"SELECT a.id, a.created_at, d.id AS did_id, d.number, COALESCE(p.name,d.affiliate_name,'') AS pub, "
                    f"EXISTS(SELECT 1 FROM calls c WHERE c.did_id=d.id AND c.call_at > a.created_at) AS recovered "
                    f"FROM alerts a JOIN dids d ON d.id = {DID_OF_ALERT} LEFT JOIN publishers p ON p.id=d.publisher_id "
                    f"WHERE a.alert_type IN ('did_inactive','did_new_no_calls') AND a.status <> 'skipped' AND a.created_at >= :s {extra} "
                    f"ORDER BY a.created_at DESC, a.id DESC LIMIT 5000", s=since, **({"pid": publisher} if publisher else {}))
        recovered = sum(bool(r["recovered"]) for r in rows)
        tiles = [("Recovery rate", f"{_percent(recovered, len(rows))}%"), ("Alerts with a later call", recovered), ("DID alerts", len(rows))]
        return tiles if rows else [], tables.Listing.of(
            "did_recovery", ["Alert", "DID", "Publisher", "Alert date", "Later call"], rows, lambda r: [
                tables.cell(f"A{r['id']}", url=reverse("alert_detail", args=[r["id"]])),
                tables.cell(r["number"], url=reverse("did_detail", args=[r["did_id"]])), _text(r["pub"]),
                tables.date_cell(db.to_dt(r["created_at"]), tz, display.short), _text("Yes" if r["recovered"] else "No")],
            "No DID alerts in this period.")
    rows = db.q("SELECT COALESCE(p.name,d.affiliate_name,'(none)') AS pub, COUNT(*) AS n, COALESCE(SUM(d.monthly_cost),0) AS cost "
                "FROM dids d LEFT JOIN publishers p ON p.id=d.publisher_id WHERE d.status='active' "
                "GROUP BY COALESCE(p.name,d.affiliate_name,'(none)') ORDER BY cost DESC, pub")
    idle = _one("SELECT COALESCE(SUM(monthly_cost),0) AS n FROM dids WHERE status='active' AND last_call_at IS NOT NULL AND last_call_at < :t",
                t=db.now_utc() - timedelta(days=30))
    tiles = [("Monthly DID cost (active)", f"{sum(float(r['cost'] or 0) for r in rows):,.2f}"),
             ("Cost of DIDs with no call for 30+ days", f"{float(idle):,.2f}")]
    return tiles, tables.Listing.of("did_cost", ["Publisher", "Active DIDs", "Monthly cost"], rows,
                                    lambda r: [_text(r["pub"]), number(r["n"]), money(r["cost"])], "No active DIDs.")


@require_safe
def analytics(request):
    tab = request.GET.get("tab", "")
    tab = tab if tab in dict(TABS) else "overview"
    period = request.GET.get("period", "")
    period = period if period in {p[0] for p in PERIODS} else "30"
    if period == "month":
        since = reportdata.utc_bounds(reportdata.preset_range("This month")[0], reportdata.today_local())[0]
    else:
        since = db.now_utc() - timedelta(days=next(p[2] for p in PERIODS if p[0] == period))
    publishers = db.q("SELECT id, name FROM publishers ORDER BY LOWER(name), id")
    raw = request.GET.get("publisher", "")
    publisher = int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 10 and 0 < int(raw) <= MAX_ID else None
    if publisher not in {p["id"] for p in publishers}:
        publisher = None
    tiles, listing = report(tab, since, publisher, display.timezone())
    if tables.wants_csv(request):
        return listing.csv()
    base = reverse("analytics")

    def url(key):
        extra = f"&publisher={publisher}" if publisher else ""
        return f"{base}?tab={key}&period={period}{extra}"

    return render(request, "portal/analytics.html", {
        "active": "analytics", "tab": tab, "period": period, "publisher": publisher, "publishers": publishers,
        "periods": [(p[0], p[1]) for p in PERIODS], "tabs": [{"name": n, "on": k == tab, "url": url(k)} for k, n in TABS],
        "uses_period": tab in USES_PERIOD, "ignored": bool(publisher) and tab not in USES_PUBLISHER,
        "tiles": tiles, "grid": listing.show(request)})
