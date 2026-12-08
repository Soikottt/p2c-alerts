"""The DID table: look, change many at once, change one, add or import, read from Ringba, write a note."""
import csv
import logging

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

import audit  # main project
import cases  # main project
import db  # main project
import dids as didtools  # main project
import retire_notes  # main project
from timeutil import fmt  # main project

from . import attention, display, editing, filters as F, ringbajob, tables
from .editing import Field
from .safe import local_next

log = logging.getLogger("portal")

ALERT_TYPES = ("did_inactive", "did_new_no_calls")
MAX_BULK = 200
MAX_IMPORT = 5000
MAX_FILE = 2 * 1024 * 1024
SHOW = (("active", "Active"), ("retired", "Retired"), ("never", "Never alert"), ("all", "All"))
BULK = {"never_on": ("never_alert", True, "set to “Never alert”"), "never_off": ("never_alert", False, "can alert again"),
        "retire": ("status", "retired", "marked retired"), "activate": ("status", "active", "set to active")}


def fields(row=None):
    statuses = ["active", "retired"]
    if row and row.get("status") and row["status"] not in statuses:
        statuses.append(row["status"])
    return [Field("number", "DID (phone number)", "phone", required=True, max=40),
            Field("label", "Label"),
            Field("status", "Status", "select", choices=tuple((s, s) for s in statuses), required=True,
                  help="A retired DID never alerts."),
            Field("never_alert", "Never alert", "check",
                  help="This DID never gets any alert, also not for its calls. It stays ticked through every Ringba read."),
            Field("monthly_cost", "Monthly cost $", "money", max=12),
            Field("notes", "Team notes", "area", max=5000)]


# ------------------------------------------------------------------ the table
def _rows(now, tz):
    publishers = {p["id"]: p["name"] for p in db.q("SELECT id, name FROM publishers")}
    rows = db.q("""SELECT id, number, label, status, monthly_cost, notes, added_at, last_call_at, publisher_id, affiliate_name,
                          next_charge_at, campaign_id, never_alert FROM dids ORDER BY number""")
    campaigns = didtools.campaign_names(rows) if rows else {}
    calls, connected = didtools.calls_last_30d(now), didtools.connected_last_30d(now)
    notes, states = cases.latest_by_did(), cases.status_by_did()
    reasons = retire_notes.latest_map()
    retired_times = retire_notes.retired_map()
    out = []
    for r in rows:
        last = db.to_dt(r["last_call_at"]) if r["last_call_at"] else None
        added = db.to_dt(r["added_at"]) if r["added_at"] else None
        since = last or added
        out.append({**r, "campaign": campaigns.get(r["id"], ""),
                    "publisher": publishers.get(r["publisher_id"]) or r["affiliate_name"] or "",
                    "added": added, "last": last, "next": db.to_dt(r["next_charge_at"]) if r["next_charge_at"] else None,
                    "calls": calls.get(r["id"], 0), "connected": connected.get(r["id"], 0),
                    "note": cases.one_line(notes.get(r["id"]), fmt) or "",
                    "reason": ((reasons.get(r["id"]) or {}).get("note") or "") if r["status"] == "retired" else "",
                    "reason_known": r["status"] == "retired",
                    "retired_text": display.when(db.to_dt(retired_times[r["id"]]), tz) if r["status"] == "retired" and r["id"] in retired_times else "",
                    "case": cases.label(states[r["id"]]) if r["id"] in states else "",
                    "idle": (now - since).days if since else None})
    out.sort(key=lambda d: (d["status"] == "retired", d["idle"] is None, -(d["idle"] or 0), d["number"]))
    return out


def _filtered(request, rows):
    show = request.GET.get("show", "")
    show = show if show in dict(SHOW) else "active"
    words = F.clean_text(request.GET.get("q"), 100)
    tests = {"active": lambda d: d["status"] != "retired", "retired": lambda d: d["status"] == "retired",
             "never": lambda d: bool(d["never_alert"]), "all": lambda d: True}
    counts = {key: sum(1 for d in rows if test(d)) for key, test in tests.items()}
    found = [d for d in rows if tests[show](d)]
    if words:
        low = words.lower()
        digits = "".join(c for c in words if c.isdigit())
        found = [d for d in found
                 if any(low in str(d.get(k) or "").lower() for k in ("number", "label", "publisher", "campaign", "notes", "note"))
                 or (len(digits) >= 4 and digits in d["number"])]
    return show, words, counts, found


@require_safe
def numbers(request):
    now, tz = db.now_utc(), display.timezone()
    show, words, counts, found = _filtered(request, _rows(now, tz))
    if tables.wants_csv(request):
        def stamp(value):
            return value.astimezone(tz).strftime("%Y-%m-%d %H:%M") if value else ""
        return tables.csv_response(
            "dids.csv", ["DID", "Label", "Publisher", "Campaign", "Status", "Never alert", "Created", "Next charge", "Last call",
                         "Idle days", "Calls 30d", "Connected 30d", "Monthly cost", "Case", "AM note", "Team notes"],
            ([d["number"], d["label"], d["publisher"], d["campaign"], d["status"], "Yes" if d["never_alert"] else "No",
              stamp(d["added"]), stamp(d["next"]), stamp(d["last"]), d["idle"], d["calls"], d["connected"], d["monthly_cost"],
              d["case"], d["note"], d["notes"]] for d in found))
    page = tables.paginate(found, request.GET.get("page"))
    query = request.GET.copy()
    for key in ("page", "download"):
        query.pop(key, None)

    def url(**changes):
        q = query.copy()
        for key, value in changes.items():
            q[key] = value
        return reverse("numbers") + ("?" + q.urlencode() if q else "")

    shown = [{**d, "added_text": display.short(d["added"], tz), "next_text": d["next"].astimezone(tz).strftime("%d %b %Y") if d["next"] else "-",
              "last_text": display.short(d["last"], tz) if d["last"] else "never",
              "cost": f"{float(d['monthly_cost']):,.2f}" if d["monthly_cost"] is not None else "-"} for d in page["rows"]]
    ok, problem = db.get_setting("numbers_last_ok", ""), db.get_setting("numbers_last_error", "")
    return render(request, "portal/numbers.html", {
        "active": "numbers", "rows": shown, "page": page, "words": words, "show": show,
        "chips": [{"name": name, "count": counts[key], "on": key == show, "url": url(show=key)} for key, name in SHOW],
        "previous_url": url(page=page["page"] - 1) if page["page"] > 1 else "",
        "next_url": url(page=page["page"] + 1) if page["page"] < page["pages"] else "",
        "csv_url": url(download="1"), "here": request.get_full_path(), "ringba": ringbajob.ready(),
        "last_ok": display.when(db.to_dt(ok), tz) if ok else "", "last_error": ringbajob.safe_error(problem) if problem else ""})


@require_POST
def numbers_bulk(request):
    back = HttpResponseRedirect(local_next(request, reverse("numbers")))
    action = request.POST.get("action", "")
    ids = sorted({int(v) for v in request.POST.getlist("id") if v.isascii() and v.isdigit() and len(v) <= 9})
    if action not in BULK or not ids:
        messages.error(request, "Tick at least one number and choose what to do. Nothing was changed.")
        return back
    if len(ids) > MAX_BULK:
        messages.error(request, f"Change at most {MAX_BULK} numbers at once. Nothing was changed.")
        return back
    column, value, words = BULK[action]
    changed = 0
    reason = F.clean_text(request.POST.get("retire_reason"), retire_notes.MAX_NOTE)
    for pk in ids:
        row = db.q1(f"SELECT {column} AS v FROM dids WHERE id=:i", i=pk)
        if row is None or row["v"] == value:
            continue
        db.x(f"UPDATE dids SET {column}=:v WHERE id=:i", v=value, i=pk)
        audit.log("changed", "dids", pk, did_id=pk, old=str(row["v"]), new=str(value), detail=column)
        if column == "status" and value == "retired":          # only a DID that is retired NOW gets a reason line
            retire_notes.record(pk, reason, request.p2c_user["name"], "admin")
        changed += 1
    attention.clear_cache()
    same = len(ids) - changed
    messages.success(request, f"{changed} number(s) {words}." + (f" {same} were already like that." if same else ""))
    return back


# ------------------------------------------------------------------ one number
def _row(pk):
    row = db.q1("SELECT * FROM dids WHERE id=:i", i=pk)
    if not row:
        raise Http404("No such DID")
    return row


@require_http_methods(["GET", "HEAD", "POST"])
def did_edit(request, pk):
    row = _row(pk)
    shape = fields(row)
    here = reverse("did_detail", args=[pk])
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_changes(shape, row, request.POST)
        reason_text = F.clean_text(request.POST.get("retire_reason"), retire_notes.MAX_NOTE)
        if ok and editing.update("dids", pk, values, row, items, did_id=pk):
            if values.get("status") == "retired" and row["status"] != "retired":
                retire_notes.record(pk, reason_text, request.p2c_user["name"], "admin")
            attention.clear_cache()
            messages.success(request, "Saved." if values else "Nothing changed.")
            return HttpResponseRedirect(here)
        code = 400
    else:
        items, reason_text = editing.current(shape, row), ""
    return render(request, "portal/edit.html", {
        "active": "numbers", "title": f"Edit {row['number']}", "back_url": here, "back_title": row["number"],
        "items": items, "button": "Save changes",
        "reason_box": row["status"] != "retired", "reason_text": reason_text, "reason_max": retire_notes.MAX_NOTE,
        "sub": "The publisher and campaign come from Ringba, so they are not changed here."}, status=code)


@require_POST
def did_note(request, pk):
    _row(pk)
    back = HttpResponseRedirect(reverse("did_detail", args=[pk]) + "#note")
    text = F.clean_text(request.POST.get("text"), 5000)
    status = request.POST.get("status", "")
    if not text or status not in cases.STATUSES:
        messages.error(request, "Write a note and choose a status. Nothing was saved.")
        return back
    newest = newest_alert(pk)
    if not newest:
        messages.error(request, "This number has no inactive-DID alert yet, so there is nothing to add the note to.")
        return back
    cases.add_note(newest["id"], "team", request.p2c_user["name"], text, status)
    attention.clear_cache()
    messages.success(request, f"Note saved on alert A{newest['id']}.")
    return back


@require_POST
def did_retire_reason(request, pk):
    """Write (or change) the reason of any DID that is retired now, also one retired long ago."""
    row = _row(pk)
    back = HttpResponseRedirect(reverse("did_detail", args=[pk]) + "#retired")
    if row["status"] != "retired":
        messages.error(request, "This number is not retired, so there is no reason to write. Nothing was saved.")
        return back
    text = F.clean_text(request.POST.get("text"), retire_notes.MAX_NOTE)
    if not text:
        messages.error(request, "Write the reason. Nothing was saved.")
        return back
    retire_notes.record(pk, text, request.p2c_user["name"], "edit")
    audit.log("changed", "dids", pk, did_id=pk, old="", new=text[:200], detail="retire reason")
    messages.success(request, "The reason was saved.")
    return back


def newest_alert(pk):
    return db.q1("SELECT id, subject, case_status FROM alerts WHERE alert_type IN ('did_inactive','did_new_no_calls') "
                 "AND snooze_key=:k AND status<>'skipped' ORDER BY id DESC LIMIT 1", k=f"did:{int(pk)}")


# ------------------------------------------------------------------ add / import / read from Ringba
def _usable(items):
    """Leaves out things that only look like a number."""
    good = [i for i in items if 7 <= len(i["number"]) - 1 <= 15]
    return good, len(items) - len(good)


def _save_import(request, items, bad, where):
    result = didtools.upsert_dids(items)
    audit.log("dids_imported", "dids", where, detail=f"added {result['added']}, updated {result['updated']}, "
                                                    f"unchanged {result['skipped']}, not valid {bad}")
    attention.clear_cache()
    messages.success(request, f"Added {result['added']}, updated {result['updated']}, unchanged {result['skipped']}; "
                              f"{bad} line(s) were not valid numbers.")


@require_http_methods(["GET", "HEAD", "POST"])
def numbers_import(request):
    text, code = "", 200
    if request.method == "POST":
        kind = request.POST.get("kind")
        problem = ""
        if kind == "paste":
            text = F.clean_text(request.POST.get("numbers"), 400000)
            if not text:
                problem = "Paste at least one number."
            elif len(text.splitlines()) > MAX_IMPORT:
                problem = f"Paste at most {MAX_IMPORT} lines at once."
            else:
                items, bad = didtools.parse_lines(text)
                items, more = _usable(items)
                if not items:
                    problem = "No line has a valid phone number."
                else:
                    _save_import(request, items, bad + more, "pasted")
        elif kind == "file":
            upload = request.FILES.get("file")
            if not upload:
                problem = "Choose a CSV file first."
            elif upload.size > MAX_FILE:
                problem = "The file is too big (at most 2 MB)."
            else:
                try:
                    content = upload.read().decode("utf-8-sig", errors="replace").replace("\x00", "")
                    items, bad, info = didtools.parse_export(content)
                except csv.Error:
                    items, bad, info = [], 0, {"error": "This file could not be read as a CSV file.", "headers": []}
                if info.get("error"):
                    columns = ", ".join(str(h)[:40] for h in (info.get("headers") or [])[:20])
                    problem = info["error"] + (f" Columns found: {columns}" if columns else "")
                elif len(items) > MAX_IMPORT:
                    problem = f"The file has more than {MAX_IMPORT} numbers. Split it and import the parts."
                else:
                    items, more = _usable(items)
                    if not items:
                        problem = "No row has a valid phone number."
                    else:
                        _save_import(request, items, bad + more, "file")
        else:
            problem = "Choose what to import."
        if not problem:
            return HttpResponseRedirect(reverse("numbers"))
        messages.error(request, f"{problem} Nothing was imported.")
        code = 400
    return render(request, "portal/numbers_import.html", {"active": "numbers", "text": text, "limit": MAX_IMPORT}, status=code)


@require_POST
def numbers_sync(request):
    def work():
        result = didtools.sync_if_due(force=True)
        report = result["report"]
        used = ", ".join(f"{k}='{v}'" for k, v in report["mapped"].items())
        message = (f"Ringba has {result['in_ringba']} numbers: {result['added']} new, {result['updated']} updated, "
                   f"{result['retired']} marked retired, {result['reactivated']} re-activated. "
                   f"{report['with_created_date']} had a creation date, {report['with_publisher']} are assigned to a publisher"
                   + (f", {report['released']} already released by Ringba (ignored)" if report.get("released") else "")
                   + f". Fields used: {used}.")
        if result["retire_skipped"]:
            message += (f" NOT retired: {result['retire_skipped']} DIDs are missing from Ringba’s list, which looks too many, "
                        "so they were left alone.")
        return True, message

    ringbajob.run(request, "DID sync", work, seconds=90)
    attention.clear_cache()
    return HttpResponseRedirect(reverse("numbers"))
