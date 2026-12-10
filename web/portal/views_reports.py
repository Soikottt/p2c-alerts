"""Reports: the official Ringba numbers and the numbers of the stored calls, for any dates."""
from datetime import date, timedelta
from urllib.parse import urlencode

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import db  # main project
import ingest  # main project
import insights  # main project
import ringba_client as rc  # main project
from timeutil import tz  # main project

from . import display, jobs, reportdata as R, ringbajob, tables
from .safe import scrub

MAX_RANGE = 1100                 # days on one page
MAX_OFFICIAL_LOAD = 62
MAX_UPLOAD = 5 * 1024 * 1024
BIG_CSV = 100000
OFFICIAL = (("publisher", "By publisher"), ("campaign", "By campaign"), ("buyer", "By buyer"), ("day", "By day"))
STORED = (("day", "By day"), ("publisher", "By publisher"), ("buyer", "By buyer"), ("did", "By DID"),
          ("campaign", "By campaign"), ("calls", "All calls"))


def _day(text):
    try:
        d = date.fromisoformat(str(text or "")[:10]) if len(str(text or "")) == 10 else None
    except ValueError:
        return None
    return d if d and 2000 <= d.year <= 2100 else None


def _choice(data):
    """The dates, publisher and buyer asked for. -> dict (with 'problem' when the dates cannot be used)."""
    preset = data.get("preset", "")
    preset = preset if preset in R.PRESETS else "Today"
    today = R.today_local()
    problem = ""
    first, last = _day(data.get("from")), _day(data.get("to"))
    if preset == "Custom range":
        if not first or not last:
            problem = "Pick both a start date and an end date, then press Show report."
        else:
            first, last = min(first, last), max(first, last)
            if (last - first).days >= MAX_RANGE:
                problem = f"Choose at most {MAX_RANGE} days."
        if problem:
            first, last = first or today - timedelta(days=6), last or today
    else:
        first, last = R.preset_range(preset, today)
    publishers = db.q("SELECT id, name FROM publishers ORDER BY name, id")
    buyers = db.q("SELECT id, name FROM buyers ORDER BY name, id")

    def picked(name, rows):
        raw = str(data.get(name, ""))
        return next((r for r in rows if str(r["id"]) == raw), None)

    publisher, buyer = picked("pub", publishers), picked("buy", buyers)
    caller = " ".join(str(data.get("caller", "")).replace("\x00", "").split())[:30]
    pairs = [("preset", preset)]
    if preset == "Custom range":
        pairs += [("from", first.isoformat()), ("to", last.isoformat())]
    if publisher:
        pairs.append(("pub", publisher["id"]))
    if buyer:
        pairs.append(("buy", buyer["id"]))
    if caller:
        pairs.append(("caller", caller))
    return {"caller": caller, "preset": preset, "first": first, "last": last, "problem": problem, "publisher": publisher, "buyer": buyer,
            "publishers": publishers, "buyers": buyers, "pairs": pairs, "query": urlencode(pairs)}


def _money(value):
    value = float(value or 0)
    return f"-${-value:,.2f}" if value < 0 else f"${value:,.2f}"


def _cells(row):
    out = []
    for column, value in row.items():
        if column in ("Revenue", "Payout", "Profit", "Cost"):
            out.append(tables.cell(_money(value), num=True, csv=f"{float(value):.2f}"))
        elif column.endswith("%"):
            out.append(tables.cell("" if value is None else f"{value:g}%", num=True, csv="" if value is None else value))
        else:
            out.append(tables.cell(f"{value:,}", num=True, csv=value))
    return out


def _official(c):
    """-> (tiles, {by: Listing}) or None when the official numbers do not cover the dates yet."""
    if not insights.covered(c["first"], c["last"], db.now_utc()):
        return None
    publisher = c["publisher"]["name"] if c["publisher"] else None
    buyer = c["buyer"]["name"] if c["buyer"] else None
    t = insights.totals(c["first"], c["last"], publisher=publisher, buyer=buyer)
    calls, connected, revenue = int(t["calls"]), int(t["connected"]), float(t["revenue"])
    tiles = [("Calls", f"{calls:,}"), ("Connected", f"{connected:,}"), ("Converted", f"{int(t['converted']):,}"),
             ("Paid", f"{int(t['paid']):,}"), ("Blocked", f"{int(t['blocked']):,}"), ("Duplicates", f"{int(t['duplicates']):,}"),
             ("Connect %", f"{R.percent(connected, calls)}%"), ("Revenue", _money(revenue)), ("Payout", _money(t["payout"])),
             ("Profit", _money(t["profit"])), ("Total cost", _money(t["cost"])),
             ("Avg talk (sec)", str(int(t["seconds"] / connected) if connected else 0)),
             ("Margin", f"{float(t['profit']) / revenue * 100:.1f}%" if revenue else "-"),
             ("Revenue / call", _money(revenue / calls) if calls else "-")]
    return tiles


def _official_listing(c, by, name):
    rows = insights.breakdown(c["first"], c["last"], by)
    columns = [name, "Calls", "Connected", "Converted", "Paid", "Blocked", "Duplicates", "Connect %", "Revenue", "Payout",
               "Profit", "Margin %", "Cost"]

    def make(r):
        revenue, profit = float(r["revenue"]), float(r["profit"])
        row = {k: int(r[k.lower()]) for k in ("Calls", "Connected", "Converted", "Paid", "Blocked", "Duplicates")}
        row["Connect %"] = R.percent(int(r["connected"]), int(r["calls"])) if int(r["calls"]) else None
        row.update({"Revenue": revenue, "Payout": float(r["payout"]), "Profit": profit,
                    "Margin %": round(profit / revenue * 100, 1) if revenue > 0 else None, "Cost": float(r["cost"])})
        return [tables.cell(str(r["name"]) if r["name"] not in (None, "") else "(none)")] + _cells(row)

    return tables.Listing.of(f"official_{by}_{c['first']}_{c['last']}", columns, rows, make, "No calls.")


def _stored_listing(c, by, name, start, end):
    ids = (c["publisher"]["id"] if c["publisher"] else None, c["buyer"]["id"] if c["buyer"] else None)
    caller = c.get("caller")
    if by == "calls":
        zone = tz()
        total = R.count_calls(start, end, *ids, caller)

        def make(r):
            yes = lambda v: tables.cell("Yes" if v else "No")
            money = lambda v: tables.cell("" if v is None else _money(v), num=True, csv="" if v is None else f"{float(v):.2f}")
            when = db.to_dt(r["call_at"])
            return [tables.cell(r["call_id"]), tables.cell(display.short(when, zone), num=True,
                                                           csv=when.astimezone(zone).strftime("%Y-%m-%d %H:%M:%S")),
                    tables.cell(r["publisher"]), tables.cell(r["buyer"]), tables.cell(r["did"]), tables.cell(r["campaign"]),
                    tables.cell(r["target"]), tables.cell(r["caller"]), yes(r["connected"]), yes(r["converted"]), yes(r["paid"]),
                    yes(r["is_duplicate"]), yes(r["blocked"]), tables.cell(r["duration_sec"], num=True),
                    tables.cell(r["connected_sec"], num=True), money(r["revenue"]), money(r["payout"]), money(r["profit"])]

        return tables.Listing(f"calls_{c['first']}_{c['last']}", R.CALL_COLUMNS, total,
                              lambda limit, offset: R.calls(start, end, *ids, limit, offset, caller), make, "No calls in this range.")
    rows = R.breakdown(by, start, end, *ids, caller)
    return tables.Listing.of(f"by_{by}_{c['first']}_{c['last']}", [name] + R.BREAKDOWN_COLUMNS, rows,
                             lambda r: [tables.cell(r[0])] + _cells(r[1]), "No calls in this range.")


@require_safe
def reports(request):
    db.clear_settings_cache()
    db._memo.clear()
    c = _choice(request.GET)
    tab = request.GET.get("tab", "")
    tab = tab if tab in dict(STORED) else "day"
    official = request.GET.get("official", "")
    official = official if official in dict(OFFICIAL) else "publisher"
    start, end = R.utc_bounds(c["first"], c["last"])
    context = {
        "active": "reports", "c": c, "presets": R.PRESETS, "help": R.PRESET_HELP.get(c["preset"], ""),
        "job": jobs.current(), "ringba": ringbajob.ready(), "tab": tab, "official": official,
        "max_official": MAX_OFFICIAL_LOAD,
    }
    if c["problem"]:
        return render(request, "portal/reports.html", context)
    download = request.GET.get("download", "")
    if download == "stored":
        listing = _stored_listing(c, tab, dict(STORED)[tab].replace("By ", "").capitalize(), start, end)
        if tab == "calls":
            return tables.csv_response(f"{listing.name}.csv", listing.columns,
                                       ([cell["csv"] for cell in listing.make(r)] for r in listing.fetch(BIG_CSV, 0)))
        return listing.csv()
    tiles = _official(c)
    context["official_tiles"] = tiles
    if tiles is not None:
        listing = _official_listing(c, official, dict(OFFICIAL)[official].replace("By ", "").capitalize())
        if download == "official":
            return listing.csv()
        context["official_grid"] = listing.show_all(request, "official", limit=1200)
    else:
        context["days"] = (c["last"] - c["first"]).days + 1

    first_stored, _, stored = R.coverage()
    if stored == 0 or start < first_stored - timedelta(days=1):
        context["missing"] = (f"Your stored history starts {first_stored.astimezone(tz()):%d %b %Y}." if first_stored
                              else "No calls are stored yet.")
    summary = R.summary(start, end, c["publisher"] and c["publisher"]["id"], c["buyer"] and c["buyer"]["id"], c["caller"])
    context["stored_tiles"] = [
        (k, _money(v) if k in ("Revenue", "Payout", "Profit") else f"{v}%" if k == "Connect %" else f"{v:,}")
        for k, v in summary.items()]
    base = request.path + "?" + c["query"] + f"&official={official}"
    context["tabs"] = [{"name": n, "on": k == tab, "url": f"{base}&tab={k}#stored"} for k, n in STORED]
    context["official_tabs"] = [{"name": n, "on": k == official, "url": f"{request.path}?{c['query']}&tab={tab}&official={k}"}
                                for k, n in OFFICIAL]
    listing = _stored_listing(c, tab, dict(STORED)[tab].replace("By ", "").capitalize(), start, end)
    if tab == "calls":
        grid = listing.show(request)
        grid["csv_url"] = f"{base}&tab=calls&download=stored"
        grid["csv_cut"], grid["csv_limit"] = listing.total > BIG_CSV, BIG_CSV
    else:
        grid = listing.show_all(request, "stored", limit=1200)
    context["stored_grid"] = grid
    if request.GET.get("check") == "1":
        bad, counts = R.incomplete_days()
        context["checked"] = True
        context["bad_days"] = [(d, counts.get(d, 0)) for d in bad]
    return render(request, "portal/reports.html", context)


def _back(c, extra=""):
    return HttpResponseRedirect(reverse("reports") + "?" + c["query"] + extra)


def _start(request, c, title, work):
    if not ringbajob.ready():
        messages.error(request, ringbajob.MISSING)
    elif jobs.start(title, work, request.p2c_user["name"]):
        messages.success(request, f"{title}: started. This page shows how far it is.")
    else:
        messages.info(request, "Ringba is already being read. Wait until that is finished.")
    return _back(c)


@require_POST
def load_official(request):
    """The official Ringba numbers of the chosen dates, one day at a time."""
    db.clear_settings_cache()
    c = _choice(request.POST)
    days = (c["last"] - c["first"]).days + 1
    if c["problem"] or days > MAX_OFFICIAL_LOAD:
        messages.error(request, c["problem"] or f"Choose at most {MAX_OFFICIAL_LOAD} days for this button.")
        return _back(c)
    first = c["first"]
    last = min(c["last"], insights.today(db.now_utc()))
    if last < first:
        messages.info(request, "These dates are in the future.")
        return _back(c)
    total = (last - first).days + 1

    def work(say):
        loaded = 0
        for i in range(total):
            day = first + timedelta(days=i)
            say(f"Reading {day:%d %b %Y} ({i + 1} of {total})", i * 100 / total)
            try:
                rc.set_deadline(120)
                insights.sync_day(day, db.now_utc())
            except Exception as e:
                return False, f"Loaded {loaded} day(s). Problem on {day}: {scrub(e, 200)}"
            loaded += 1
        return True, f"Loaded {loaded} day(s) of official numbers."

    return _start(request, c, "Official Ringba numbers", work)


@require_POST
def load_missing(request):
    """Calls of the chosen dates that are older than the stored history."""
    db.clear_settings_cache()
    c = _choice(request.POST)
    if c["problem"]:
        messages.error(request, c["problem"])
        return _back(c)
    start, end = R.utc_bounds(c["first"], c["last"])
    first_stored = R.coverage()[0]
    end = min(end, db.now_utc())
    if first_stored:
        end = min(end, first_stored)
    if end <= start:
        messages.info(request, "Nothing is missing before your stored history.")
        return _back(c)

    def work(say):
        result = ingest.backfill_range(start, end, lambda i, n, label, total: say(f"Loading {label} ({i} of {n})", i * 100 / n))
        return _backfill_words(result)

    return _start(request, c, "Loading older calls", work)


def _backfill_words(result):
    message = f"Added {result['inserted']} new calls, refreshed {result['updated']}."
    if result["failures"]:
        message += " Some days failed (press the button again for them): " + "; ".join(scrub(f, 160) for f in result["failures"][:5])
    return not result["failures"], message


@require_POST
def reload_days(request):
    """Read the days that look incomplete once more."""
    db.clear_settings_cache()
    c = _choice(request.POST)
    bad = R.incomplete_days()[0]
    if not bad:
        messages.info(request, "Every stored day looks complete.")
        return _back(c)

    def work(say):
        total = {"inserted": 0, "updated": 0, "failures": []}
        for i, day in enumerate(bad):
            say(f"Reloading {day:%d %b %Y} ({i + 1} of {len(bad)})", i * 100 / len(bad))
            result = ingest.backfill_range(*R.utc_bounds(day, day))
            total["inserted"] += result["inserted"]
            total["updated"] += result["updated"]
            total["failures"] += result["failures"]
        return _backfill_words(total)

    return _start(request, c, "Reloading incomplete days", work)


@require_POST
def compare(request):
    """A Ringba "report by publisher" CSV against the stored calls of the chosen dates."""
    db.clear_settings_cache()
    c = _choice(request.POST)
    upload = request.FILES.get("file")
    if c["problem"]:
        messages.error(request, c["problem"])
        return _back(c)
    if not upload:
        messages.error(request, "Choose the CSV file first.")
        return _back(c, "#compare")
    if upload.size > MAX_UPLOAD:
        messages.error(request, "This file is too big. A report by publisher is a small file.")
        return _back(c, "#compare")
    try:
        rows, totals, present = R.parse_ringba_summary(upload.read().decode("utf-8-sig", errors="replace"))
    except ValueError as e:
        messages.error(request, f"Could not read that file: {e}")
        return _back(c, "#compare")
    result = R.reconcile(rows, present, R.tool_by_publisher(*R.utc_bounds(c["first"], c["last"])))
    header = list(result[0].keys()) if result else ["Publisher", "Result"]
    if request.POST.get("do") == "csv":
        return tables.csv_response("comparison.csv", header, ([r[k] for k in header] for r in result))
    ours = sum(r.get("Tool Calls", 0) for r in result)
    theirs = totals.get("calls") or sum(r["calls"] for r in rows)
    differ = sum(1 for r in result if r["Result"] != "match")
    listing = tables.Listing.of("comparison", header, result,
                                lambda r: [tables.cell(r[k], colour="" if k != "Result" else "ok" if r[k] == "match" else "warn",
                                                       num=k not in ("Publisher", "Result")) for k in header], "The file has no rows.")
    grid = listing.show_all(request, "x", limit=2000)
    grid["no_csv"] = True
    return render(request, "portal/compare.html", {
        "active": "reports", "c": c, "grid": grid, "ours": ours, "theirs": theirs, "difference": ours - theirs,
        "same": ours == theirs and not differ, "matching": len(result) - differ, "differing": differ})
