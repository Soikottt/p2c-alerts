"""Sync & Import: load call history from Ringba, import a Ringba CSV, and see what the engine did."""
from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import db  # main project
import ingest  # main project
from timeutil import tz  # main project

from . import display, jobs, reportdata as R, ringbajob, tables
from .safe import scrub
from .views_reports import _backfill_words

MAX_DAYS = 400
MAX_UPLOAD = 20 * 1024 * 1024
KINDS = {"live": "Engine run", "backfill": "History load", "csv_import": "CSV import"}


@require_safe
def sync(request):
    db.clear_settings_cache()
    zone = tz()
    first, last, stored = R.coverage()
    total = db.q1("SELECT COUNT(*) AS n FROM sync_runs")["n"]

    def fetch(limit, offset):
        return db.q("SELECT id, kind, started_at, status, rows_fetched, rows_inserted, rows_updated, error FROM sync_runs "
                    "ORDER BY id DESC LIMIT :l OFFSET :o", l=limit, o=offset)

    def make(r):
        colour = {"ok": "ok", "error": "bad", "partial": "warn", "running": "info"}.get(r["status"], "gray")
        return [tables.date_cell(db.to_dt(r["started_at"]), zone, display.short), tables.cell(KINDS.get(r["kind"], r["kind"])),
                tables.cell(r["status"], colour=colour), tables.cell(r["rows_fetched"], num=True),
                tables.cell(r["rows_inserted"], num=True), tables.cell(r["rows_updated"], num=True),
                tables.cell(scrub(r["error"] or "", 300))]

    listing = tables.Listing("sync_runs", ["Started", "What", "Result", "Read", "New", "Updated", "Problem"], total, fetch, make,
                             "No run yet.")
    if tables.wants_csv(request):
        return listing.csv()
    return render(request, "portal/sync.html", {
        "active": "sync", "stored": f"{stored:,}",
        "first": first.astimezone(zone).strftime("%d %b %Y") if first else "",
        "last": display.short(last, zone) if last else "",
        "job": jobs.current(), "ringba": ringbajob.ready(), "max_days": MAX_DAYS, "grid": listing.show(request)})


def _home():
    return HttpResponseRedirect(reverse("sync"))


@require_POST
def load_history(request):
    raw = request.POST.get("days", "").strip()
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 3 and 1 <= int(raw) <= MAX_DAYS):
        messages.error(request, f"Write how many days, from 1 to {MAX_DAYS}.")
        return _home()
    days = int(raw)
    if not ringbajob.ready():
        messages.error(request, ringbajob.MISSING)
        return _home()

    def work(say):
        result = ingest.backfill_days(days, lambda i, n, label, total: say(f"Loading {label} ({i} of {n} days)", i * 100 / n))
        return _backfill_words(result)

    if jobs.start(f"Loading {days} days of history", work, request.p2c_user["name"]):
        messages.success(request, "Started. This page shows how far it is.")
    else:
        messages.info(request, "Ringba is already being read. Wait until that is finished.")
    return _home()


@require_POST
def import_csv(request):
    upload = request.FILES.get("file")
    if not upload:
        messages.error(request, "Choose the CSV file first.")
        return _home()
    if upload.size > MAX_UPLOAD:
        messages.error(request, "This file is bigger than 20 MB. Export a shorter date range from Ringba and import the parts.")
        return _home()
    text = upload.read().decode("utf-8-sig", errors="replace")

    def work(say):
        say("Reading the file and saving the calls …", 10)
        stats, report = ingest.import_csv_text(text)
        if stats is None:
            return False, "This file is missing: " + ", ".join(str(m) for m in report["missing"])
        return True, f"Imported: {stats['inserted']} new calls, {stats['updated']} already there."

    if jobs.start("Importing a CSV file", work, request.p2c_user["name"]):
        messages.success(request, "Started. This page shows how far it is.")
    else:
        messages.info(request, "Another job (or a Ringba button) is running. Try again when it is finished.")
    return _home()
