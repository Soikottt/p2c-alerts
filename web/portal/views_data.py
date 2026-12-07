"""Publisher and buyer lists and profiles. Changing them is in views_edit.py."""
from datetime import timedelta

from django.http import Http404
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_safe

import db  # main project

from . import bossowner, display, filters as F, labels, tables
from .views_edit import manager_labels, owner_info

# the DID a DID alert is about is written in its snooze_key, for example "did:42"
DID_OF_ALERT = ("CASE WHEN split_part(COALESCE(a.snooze_key,''),':',1)='did' AND split_part(COALESCE(a.snooze_key,''),':',2) "
                "~ '^[0-9]{1,9}$' THEN split_part(a.snooze_key,':',2)::INTEGER ELSE NULL END")


def _count(sql, **values):
    return int((db.q1(sql, **values) or {}).get("n") or 0)


def money(value):
    return tables.cell("" if value is None else f"{float(value):,.2f}",
                       csv="" if value is None else round(float(value), 2), num=True)


def yes(value):
    return tables.cell("Yes" if value else "No")


def number(value):
    return tables.cell(value, num=True)


def _chip_cell(chip):
    return tables.cell(chip["label"], colour=chip["cls"])


# ------------------------------------------------------------------ lists
def _entity_list(request, kind):
    table = "publishers" if kind == "publisher" else "buyers"
    column = "publisher_id" if kind == "publisher" else "buyer_id"
    words = F.clean_text(request.GET.get("q"), 100)
    where, values = "TRUE", {}
    if words:
        where, values = f"(e.name ILIKE :l OR COALESCE(e.{kind}_email,'') ILIKE :l)", {"l": tables.like(words)}
    nobody_sql = ("NOT EXISTS (SELECT 1 FROM publisher_managers pm JOIN affiliate_managers am ON am.id = pm.manager_id "
                  "WHERE pm.publisher_id = e.id AND am.active = TRUE)")
    only_none = kind == "publisher" and request.GET.get("manager") == "none"
    if only_none:
        where += f" AND {nobody_sql}"
    nobody = _count(f"SELECT COUNT(*) AS n FROM publishers e WHERE {nobody_sql}") if kind == "publisher" else 0
    boss_ids = sorted(bossowner.boss_ids()) if kind == "publisher" else []
    only_boss = kind == "publisher" and request.GET.get("owner") == "boss"
    if only_boss:
        where += " AND e.id = ANY(CAST(:boss_ids AS int[]))"
        values = {**values, "boss_ids": boss_ids}
    other = ("(SELECT COUNT(*) FROM dids d WHERE d.publisher_id=e.id AND d.status='active')" if kind == "publisher"
             else "(SELECT COUNT(*) FROM targets t WHERE t.buyer_id=e.id)")
    since = db.now_utc() - timedelta(days=30)

    def fetch(limit, offset):
        return db.q(f"SELECT e.id, e.name, e.status, e.{kind}_email AS email, {other} AS other, "
                    f"(SELECT COUNT(*) FROM calls c WHERE c.{column}=e.id AND c.call_at >= :since) AS calls "
                    f"FROM {table} e WHERE {where} ORDER BY LOWER(e.name), e.id LIMIT :limit OFFSET :offset",
                    since=since, limit=limit, offset=offset, **values)

    info = owner_info() if kind == "publisher" else {}

    def make(r):
        out = [tables.cell(r["name"] or f"(no name, id {r['id']})", url=reverse(f"{kind}_detail", args=[r["id"]])),
               tables.cell(r["status"]), tables.cell(r["email"]), number(r["other"]), number(r["calls"])]
        if kind != "publisher":
            return out
        found = info.get(r["id"]) or {}
        who = found.get("managers")
        owner = found.get("owner")
        return out + [tables.cell("Boss", colour="warn") if found.get("boss") else (tables.cell(owner) if owner else tables.cell("NOBODY - urgent", colour="bad")),
                      tables.cell(who) if who else tables.cell("NOBODY - urgent", colour="bad"),
                      tables.cell("Change owner / manager" if who or found.get("boss") else "Assign now",
                                  url=reverse("publisher_managers") + f"?publisher={r['id']}")]

    title = "Publishers" if kind == "publisher" else "Buyers"
    listing = tables.Listing(
        table, ["Name", "Status", "E-mail", "Active DIDs" if kind == "publisher" else "Targets", "Calls (30 days)"]
        + (["Real owner", "Managed by", "Assign"] if kind == "publisher" else []),
        _count(f"SELECT COUNT(*) AS n FROM {table} e WHERE {where}", **values), fetch, make,
        f"No {table} match." if words else f"No {table} yet.")
    if tables.wants_csv(request):
        return listing.csv()
    return render(request, "portal/entities.html", {
        "active": table, "title": title, "words": words, "grid": listing.show(request), "kind": kind, "nobody": nobody, "only_none": only_none, "boss_count": len(boss_ids), "only_boss": only_boss,
        "add_url": reverse(f"{kind}_add")})


@require_safe
def publishers(request):
    return _entity_list(request, "publisher")


@require_safe
def buyers(request):
    return _entity_list(request, "buyer")


# ------------------------------------------------------------------ one profile
def _calls_listing(column, pk, name, tz, money_column):
    def fetch(limit, offset):
        return db.q(f"SELECT call_at, campaign_name, connected, converted, paid, duration_sec, {money_column} AS money, profit "
                    f"FROM calls WHERE {column}=:i ORDER BY call_at DESC, call_id LIMIT :limit OFFSET :offset",
                    i=pk, limit=limit, offset=offset)

    def make(r):
        return [tables.date_cell(db.to_dt(r["call_at"]), tz, display.short), tables.cell(r["campaign_name"]), yes(r["connected"]),
                yes(r["converted"]), yes(r["paid"]), number(r["duration_sec"]), money(r["money"]), money(r["profit"])]

    return tables.Listing(f"{name}_calls", ["Call", "Campaign", "Connected", "Converted", "Paid", "Seconds",
                                            money_column.capitalize(), "Profit"],
                          _count(f"SELECT COUNT(*) AS n FROM calls WHERE {column}=:i", i=pk), fetch, make, "No calls.")


def _alerts_listing(source, values, name, tz):
    def fetch(limit, offset):
        return db.q(f"SELECT a.id, a.created_at, a.subject, a.status, a.case_status, a.response_label {source} "
                    f"ORDER BY a.id DESC LIMIT :limit OFFSET :offset", limit=limit, offset=offset, **values)

    def make(r):
        return [tables.cell(f"A{r['id']}", url=reverse("alert_detail", args=[r["id"]])), tables.cell(r["subject"]),
                tables.date_cell(db.to_dt(r["created_at"]), tz, display.short), _chip_cell(labels.email(r["status"])),
                _chip_cell(labels.team(r["case_status"])), tables.cell(r["response_label"])]

    return tables.Listing(f"{name}_alerts", ["Alert", "Subject", "Date", "E-mail", "Team", "Answer"],
                          _count(f"SELECT COUNT(*) AS n {source}", **values), fetch, make, "No matching alerts.")


def _dids_listing(pk, name, tz):
    def fetch(limit, offset):
        return db.q("SELECT id, number, label, status, last_call_at, monthly_cost FROM dids WHERE publisher_id=:i "
                    "ORDER BY status, number LIMIT :limit OFFSET :offset", i=pk, limit=limit, offset=offset)

    def make(r):
        return [tables.cell(r["number"], url=reverse("did_detail", args=[r["id"]])), tables.cell(r["label"]),
                tables.cell(r["status"]), tables.date_cell(db.to_dt(r["last_call_at"]), tz, display.short), money(r["monthly_cost"])]

    return tables.Listing(f"{name}_dids", ["DID", "Label", "Status", "Last call", "Monthly cost"],
                          _count("SELECT COUNT(*) AS n FROM dids WHERE publisher_id=:i", i=pk), fetch, make, "No DIDs.")


def _targets_listing(pk, name, tz):
    def fetch(limit, offset):
        return db.q("SELECT name, active, daily_cap, monthly_cap, all_time_cap, count_day, count_month, count_total, alerts_on, counts_at "
                    "FROM targets WHERE buyer_id=:i ORDER BY active DESC, LOWER(COALESCE(name,'')), id LIMIT :limit OFFSET :offset",
                    i=pk, limit=limit, offset=offset)

    def make(r):
        def used(count, cap):
            return tables.cell(f"{'-' if count is None else count} / {'-' if cap is None else cap}", num=True)
        return [tables.cell(r["name"]), yes(r["active"]), used(r["count_day"], r["daily_cap"]),
                used(r["count_month"], r["monthly_cap"]), used(r["count_total"], r["all_time_cap"]), yes(r["alerts_on"]),
                tables.date_cell(db.to_dt(r["counts_at"]), tz, display.short)]

    return tables.Listing(f"{name}_targets", ["Target", "Active", "Today (used / cap)", "Month (used / cap)",
                                              "All time (used / cap)", "Cap alerts", "Counted at"],
                          _count("SELECT COUNT(*) AS n FROM targets WHERE buyer_id=:i", i=pk), fetch, make, "No targets.")


def _file_name(kind, pk):
    return f"{kind}_{pk}"          # never the person's name: it goes into a download header


def _profile(request, kind, pk):
    table = "publishers" if kind == "publisher" else "buyers"
    row = db.q1(f"SELECT * FROM {table} WHERE id=:i", i=pk)
    if not row:
        raise Http404(f"No such {kind}")
    tz = display.timezone()
    name = _file_name(kind, pk)
    if kind == "publisher":
        source = f"FROM alerts a JOIN dids d ON d.id = {DID_OF_ALERT} WHERE d.publisher_id=:i"
        listings = {"dids": ("DIDs", _dids_listing(pk, name, tz)),
                    "calls": ("Calls", _calls_listing("publisher_id", pk, name, tz, "payout")),
                    "alerts": ("Alerts", _alerts_listing(source, {"i": pk}, name, tz))}
        tiles = [("Active DIDs", _count("SELECT COUNT(*) AS n FROM dids WHERE publisher_id=:i AND status='active'", i=pk)),
                 ("Calls", listings["calls"][1].total), ("Alerts", listings["alerts"][1].total)]
    else:
        words = (row["name"] or "").strip()
        source = "FROM alerts a WHERE (a.subject ILIKE :l OR a.body ILIKE :l)" if words else "FROM alerts a WHERE FALSE"
        listings = {"calls": ("Calls", _calls_listing("buyer_id", pk, name, tz, "revenue")),
                    "targets": ("Targets", _targets_listing(pk, name, tz)),
                    "alerts": ("Alerts", _alerts_listing(source, {"l": tables.like(words)} if words else {}, name, tz))}
        tiles = [("Calls", listings["calls"][1].total),
                 ("Connected calls", _count("SELECT COUNT(*) AS n FROM calls WHERE buyer_id=:i AND connected=TRUE", i=pk)),
                 ("Targets", listings["targets"][1].total)]
    tab = request.GET.get("tab", "")
    tab = tab if tab in listings else next(iter(listings))
    listing = listings[tab][1]
    if tables.wants_csv(request):
        return listing.csv()
    facts = [("Status", row["status"] or "-"), ("Ringba ID", row.get(f"ringba_{kind}_id") or "-"),
             ("E-mail", row[f"{kind}_email"] or "Not set"), (f"CC the {kind}", "Yes" if row.get(f"cc_{kind}") else "No"),
             ("Extra CC", row.get("extra_cc") or "-"), ("Notes", row.get("notes") or "-")]
    if kind == "buyer":
        facts.insert(2, ("Watchlist", "Yes" if row.get("watchlist") else "No"))
    else:
        found = owner_info().get(pk) or {}
        facts.insert(2, ("Real owner", "Boss" if found.get("boss") else (found.get("owner") or "NOBODY - assign one")))
        facts.insert(3, ("Managed by", found.get("managers") or "NOBODY - assign one"))
    return render(request, "portal/profile.html", {
        "active": table, "back_title": table.capitalize(), "back_url": reverse(table),
        "title": row["name"] or f"(no name, id {pk})", "facts": facts, "tiles": tiles, "kind": kind,
        "edit_url": reverse(f"{kind}_edit", args=[pk]),
        "managers_url": reverse("publisher_managers") + f"?publisher={pk}" if kind == "publisher" else "",
        "tabs": [{"name": title, "count": item.total, "on": key == tab, "url": f"{request.path}?tab={key}"}
                 for key, (title, item) in listings.items()],
        "grid": listing.show(request)})


@require_safe
def publisher_detail(request, pk):
    return _profile(request, "publisher", pk)


@require_safe
def buyer_detail(request, pk):
    return _profile(request, "buyer", pk)
