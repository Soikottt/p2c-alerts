"""Caps: the target caps read from Ringba, publisher caps per campaign and manual buyer caps.

Usage numbers are worked out by the same code the 5-minute engine uses for its cap alerts (rules.cap_usage).
"""
import json
from datetime import timedelta

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

import audit  # main project
import db  # main project
import dids as didtools  # main project
import insights  # main project
import pubcaps  # main project
import rules  # main project
import targets as tg  # main project
from timeutil import window_start  # main project

from . import display, editing, ringbajob, tables
from .editing import Field
from .safe import local_next

ALL = "(all campaigns)"
PERIODS = (("daily", "daily"), ("monthly", "monthly"))
METRICS = (("paid", "Paid calls"), ("converted", "Converted calls"), ("connected", "Connected calls"), ("all", "All calls"))
TABS = (("targets", "Buyer target caps"), ("publishers", "Publisher caps"), ("buyers", "Buyer caps"))


def _url(tab, **more):
    query = "".join(f"&{k}={v}" for k, v in more.items())
    return f"{reverse('caps')}?tab={tab}{query}"


def _when(value, tz):
    return display.short(db.to_dt(value), tz) if value else "never"


# ------------------------------------------------------------------ the lists
def _target_rows():
    names = {b["id"]: b["name"] for b in db.q("SELECT id, name FROM buyers")}
    rows = db.q("SELECT * FROM targets WHERE active = TRUE AND (daily_cap IS NOT NULL OR monthly_cap IS NOT NULL "
                "OR all_time_cap IS NOT NULL) ORDER BY buyer_name, name, id")
    for r in rows:
        r["buyer"] = r["buyer_name"] or names.get(r["buyer_id"]) or ""
    return rows


def _used(count, cap):
    """'40 / 50 (80%)' and how full it is"""
    if not cap:
        return "-", None
    percent = round((count or 0) / cap * 100, 1)
    return f"{count if count is not None else 0} / {cap} ({percent:g}%)", percent


def _colour(percent):
    if percent is None:
        return ""
    return "bad" if percent >= 100 else "warn" if percent >= 80 else ""


def _targets_listing(tz):
    rows = _target_rows()

    def make(r):
        cells = [tables.cell(r["name"] or f"(target {r['id']})", url=reverse("target_cap", args=[r["id"]])), tables.cell(r["buyer"])]
        for count, cap in (("count_day", "daily_cap"), ("count_month", "monthly_cap"), ("count_total", "all_time_cap")):
            text, percent = _used(r.get(count), r.get(cap))
            cells.append(tables.cell(text, colour=_colour(percent), num=True))
        cells += [tables.cell("On" if r["alerts_on"] else "Off"), tables.cell(r["thresholds"]),
                  tables.cell(_when(r["counts_at"], tz), num=True)]
        return cells

    return tables.Listing.of("target_caps", ["Target", "Buyer", "Today (used / cap)", "Month (used / cap)", "Global (used / cap)",
                                             "Alerts", "Alert at %", "Usage read"], rows, make,
                             "No target with a cap yet. Ringba must have a daily, monthly or global cap on the target.")


def _cap_rows(kind, show_all):
    """-> (rows, number hidden because the publisher has no active DID there)"""
    table = "publishers" if kind == "publisher" else "buyers"
    rows = db.q(f"SELECT c.*, e.name AS name FROM caps c JOIN {table} e ON e.id = c.entity_id WHERE c.entity_type = :t "
                "ORDER BY e.name, c.campaign_name, c.period, c.id", t=kind)
    if kind != "publisher" or show_all:
        return rows, 0
    links = didtools.active_links()
    kept = [r for r in rows if didtools.cap_has_active_did(r, links)]
    return kept, len(rows) - len(kept)


def _caps_listing(kind, rows):
    now = db.now_utc()
    numbers = insights.Usage(now)

    def make(r):
        try:
            used = rules.cap_usage(r, now, ent_name=r["name"], ins=numbers)
            usage, percent = used["usage"], round(used["pct"], 1)
        except Exception:
            usage, percent = None, None
        out = [tables.cell(r["name"] or f"(id {r['entity_id']})", url=reverse("cap_edit", args=[r["id"]]))]
        if kind == "publisher":
            out.append(tables.cell(r["campaign_name"] or ALL))
        out += [tables.cell(r["period"]), tables.cell(dict(METRICS).get(r["metric"], r["metric"])),
                tables.cell(r["cap_value"], num=True), tables.cell(usage, num=True),
                tables.cell("" if percent is None else f"{percent:g}%", colour=_colour(percent), num=True,
                            csv="" if percent is None else percent),
                tables.cell(r["thresholds"]), tables.cell("Yes" if r["active"] else "No")]
        if kind == "publisher":
            out.append(tables.cell("Ringba" if r.get("source") == "ringba" else "typed by you"))
        out.append(tables.cell(r["notes"]))
        return out

    columns = [kind.capitalize()] + (["Campaign"] if kind == "publisher" else []) + \
              ["Period", "Counts", "Cap", "Used now", "% now", "Alert at %", "Active"] + \
              (["Cap from"] if kind == "publisher" else []) + ["Notes"]
    return tables.Listing.of(f"{kind}_caps", columns, rows, make, f"No {kind} cap yet.")


@require_safe
def caps(request):
    tz = display.timezone()
    tab = request.GET.get("tab", "")
    tab = tab if tab in dict(TABS) else "targets"
    show_all = request.GET.get("all") == "1"
    hidden = 0
    if tab == "targets":
        listing = _targets_listing(tz)
        status, every = "targets", "targets_sync_minutes"
    else:
        kind = "publisher" if tab == "publishers" else "buyer"
        rows, hidden = _cap_rows(kind, show_all)
        listing = _caps_listing(kind, rows)
        status, every = ("pubcaps", "pubcaps_sync_minutes") if kind == "publisher" else ("", "")
    if tables.wants_csv(request):
        return listing.csv()
    sync = None
    if status:
        ok, problem = db.get_setting(f"{status}_last_ok", ""), db.get_setting(f"{status}_last_error", "")
        try:
            minutes = int(float(db.get_setting(every) or 60))
        except (TypeError, ValueError):
            minutes = 60
        sync = {"url": reverse("targets_sync" if status == "targets" else "pubcaps_sync"), "minutes": minutes,
                "last_ok": display.when(db.to_dt(ok), tz) if ok else "", "last_error": ringbajob.safe_error(problem) if problem else ""}
    start, _ = window_start("daily", db.now_utc())
    return render(request, "portal/caps.html", {
        "active": "caps", "tab": tab, "grid": listing.show(request), "sync": sync, "ringba": ringbajob.ready(),
        "tabs": [{"name": name, "on": key == tab, "url": _url(key)} for key, name in TABS],
        "show_all": show_all, "hidden": hidden, "day_start": display.when(start, tz),
        "add_url": reverse("cap_add", args=[tab[:-1]]) if tab != "targets" else ""})


# ------------------------------------------------------------------ one cap
def _campaigns(current=""):
    names = [r["campaign_name"] for r in db.q(
        "SELECT DISTINCT campaign_name FROM calls WHERE campaign_name IS NOT NULL AND call_at >= :s ORDER BY campaign_name",
        s=db.now_utc() - timedelta(days=120))]
    names += [r["campaign_name"] for r in db.q("SELECT DISTINCT campaign_name FROM caps WHERE campaign_name IS NOT NULL ORDER BY 1")]
    if current:
        names.append(current)
    out, seen = [], set()
    for name in names:
        clean = editing.norm(name)
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _fields(kind, row=None):
    table = "publishers" if kind == "publisher" else "buyers"
    entities = db.q(f"SELECT id, name FROM {table} ORDER BY LOWER(name), id")
    locked = bool(row) and row.get("source") == "ringba"
    out = [Field("entity_id", kind.capitalize(), "select", required=True, readonly=locked, max=20,
                 choices=(("", "Choose one"),) + tuple((str(e["id"]), e["name"] or f"(id {e['id']})") for e in entities))]
    if kind == "publisher":
        campaigns = _campaigns((row or {}).get("campaign_name"))
        out.append(Field("campaign_name", "Campaign", "select", readonly=locked, max=500,
                         choices=(("", ALL),) + tuple((c, c) for c in campaigns),
                         help="The cap counts only calls of this campaign."))
    metrics = METRICS
    out += [Field("period", "Period", "select", choices=PERIODS, required=True, readonly=locked),
            Field("metric", "Counts", "select", choices=metrics, required=True, readonly=locked, help="Which calls use up the cap."),
            Field("cap_value", "Cap (number of calls)", "int", required=True, readonly=locked, high=2000000000, max=12),
            Field("thresholds", "Alert at % (comma separated)", "levels", help="For example 80,100.", max=100),
            Field("active", "Active", "check"),
            Field("notes", "Notes", "area", max=2000)]
    return out


def _back(kind):
    return _url("publishers" if kind == "publisher" else "buyers", **({"all": 1} if kind == "publisher" else {}))


def _fix_types(values):
    if "entity_id" in values:
        values["entity_id"] = int(values["entity_id"])
    return values


@require_http_methods(["GET", "HEAD", "POST"])
def cap_add(request, kind):
    if kind not in ("publisher", "buyer"):
        raise Http404("No such cap")
    shape = _fields(kind)
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_new(shape, request.POST)
        if ok:
            values = _fix_types(values)
            label = dict(shape[0].choices).get(str(values["entity_id"]), "cap")
            if editing.insert("caps", values, items, label, {"entity_type": kind}):
                messages.success(request, "Cap added.")
                return HttpResponseRedirect(_back(kind))
        code = 400
    else:
        items = editing.blank(shape, {"period": "daily", "metric": "paid", "thresholds": "80,100", "active": "1"})
    return render(request, "portal/edit.html", {
        "active": "caps", "title": f"Add a {kind} cap", "back_url": _back(kind), "back_title": "Caps", "items": items,
        "button": "Add cap"}, status=code)


def _cap(pk):
    row = db.q1("SELECT * FROM caps WHERE id=:i", i=pk)
    if not row or row["entity_type"] not in ("publisher", "buyer"):
        raise Http404("No such cap")
    return row


@require_http_methods(["GET", "HEAD", "POST"])
def cap_edit(request, pk):
    row = _cap(pk)
    kind = row["entity_type"]
    shape = _fields(kind, row)
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_changes(shape, row, request.POST)
        if ok and editing.update("caps", pk, _fix_types(values), row, items):
            messages.success(request, "Saved." if values else "Nothing changed.")
            return HttpResponseRedirect(_back(kind))
        code = 400
    else:
        items = editing.current(shape, row)
    ringba = row.get("source") == "ringba"
    return render(request, "portal/edit.html", {
        "active": "caps", "title": f"Edit {kind} cap", "back_url": _back(kind), "back_title": "Caps", "items": items,
        "button": "Save changes", "delete_url": reverse("cap_delete", args=[pk]),
        "delete_question": "Delete this cap?" + (" Ringba still has it, so the next read adds it again. To stop its alerts, "
                                                 "untick Active instead." if ringba else ""),
        "sub": ("This cap comes from Ringba: its size follows Ringba. You can change the alert levels, the Active tick and the notes."
                if ringba else "")}, status=code)


@require_POST
def cap_delete(request, pk):
    row = _cap(pk)
    if db.x("DELETE FROM caps WHERE id=:i", i=pk):
        old = {k: row.get(k) for k in ("entity_type", "entity_id", "campaign_name", "period", "metric", "cap_value",
                                       "thresholds", "active", "notes", "source")}
        audit.log("deleted", "caps", pk, old=json.dumps(old, default=str)[:500])
        messages.success(request, "Cap deleted.")
    return HttpResponseRedirect(_back(row["entity_type"]))


@require_http_methods(["GET", "HEAD", "POST"])
def target_cap(request, pk):
    row = db.q1("SELECT * FROM targets WHERE id=:i", i=pk)
    if not row:
        raise Http404("No such target")
    shape = [Field("alerts_on", "Send cap alerts for this target", "check"),
             Field("thresholds", "Alert at % (comma separated)", "levels", max=100,
                   help="For the daily, the monthly and the global cap. For example 80,100.")]
    back = _url("targets")
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_changes(shape, row, request.POST)
        if ok and editing.update("targets", pk, values, row, items):
            messages.success(request, "Saved." if values else "Nothing changed.")
            return HttpResponseRedirect(back)
        code = 400
    else:
        items = editing.current(shape, row)
    facts = [("Buyer", row.get("buyer_name") or "-")]
    for label, count, cap in (("Today", "count_day", "daily_cap"), ("This month", "count_month", "monthly_cap"),
                              ("Global", "count_total", "all_time_cap")):
        facts.append((f"{label} (used / cap)", _used(row.get(count), row.get(cap))[0]))
    return render(request, "portal/edit.html", {
        "active": "caps", "title": f"Target {row['name'] or pk}", "back_url": back, "back_title": "Caps", "items": items,
        "button": "Save changes", "facts": facts, "sub": "The cap sizes come from Ringba."}, status=code)


# ------------------------------------------------------------------ read from Ringba now
@require_POST
def targets_sync(request):
    def work():
        result = tg.run(force=True)
        found, usage = result["definitions"], result["usage"]
        report = found["report"]
        message = (f"Ringba has {found['in_ringba']} targets: {report['with_daily_cap']} with a daily cap, "
                   f"{report['with_monthly_cap']} with a monthly cap, {report.get('with_global_cap', 0)} with a global cap. "
                   f"Usage read for {usage['polled']} of {usage['total']}.")
        if found.get("partial"):
            message += (f" {found['unchecked']} targets are still waiting (Ringba is slow right now). Nothing was lost: they are "
                        "read on the next 5-minute run, or press the button again.")
        return True, message

    ringbajob.run(request, "Reading targets", work, seconds=240)
    return HttpResponseRedirect(local_next(request, _url("targets")))


@require_POST
def pubcaps_sync(request):
    def work():
        result = pubcaps.run(force=True)
        message = (f"Ringba has {result['campaigns']} campaigns with {result['with_caps']} publisher caps: {result['added']} new, "
                   f"{result['updated']} changed, {result['removed']} removed, {result['skipped_manual']} skipped (you typed your own).")
        if result["unmatched"]:
            message += (" Publishers not in this tool yet (they appear after their first call): "
                        + ", ".join(str(n) for n in result["unmatched"][:15]))
        if not result["with_caps"]:
            message += (f" No cap found. Campaign fields Ringba returned: {', '.join(result['report']['campaign_keys'])}. "
                        f"Publisher fields: {', '.join(result['report']['affiliate_keys'])}.")
        return bool(result["with_caps"]), message

    ringbajob.run(request, "Reading publisher caps", work, seconds=120)
    return HttpResponseRedirect(_url("publishers"))
