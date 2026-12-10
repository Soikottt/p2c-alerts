"""The manager's read-only pages. Each view says which right opens it; every query is limited to the manager's publishers."""
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.views.decorators.http import require_safe

from .. import reportdata
from . import data, followups_scoped, gate, guard, pages, present, workflow
from .present import Column, Link, Report, listed

PUBLISHER_STATUS = {"active": "Active", "paused": "Paused", "inactive": "Inactive", "retired": "Retired"}
DID_STATUS = {"active": "Active", "paused": "Paused", "inactive": "Inactive", "retired": "Retired", "deleted": "Deleted"}
SEND_STATUS = {"pending": "Waiting to be sent", "sent": "Sent", "dry_run": "Test only (not sent)", "failed": "Failed to send"}
CASE_STATUS = {"open": "Open", "follow_up": "Follow-up", "in_progress": "In progress", "waiting": "Waiting",
               "pending": "Pending", "done": "Done", "no_action": "No action needed"}
CALL_COUNTS = (("calls", "Calls"), ("connected", "Connected"), ("converted", "Converted"), ("paid", "Paid"),
               ("duplicates", "Duplicates"), ("blocked", "Blocked"))
NO_PUBLISHERS = "No publisher is assigned to you yet. Ask your admin."
STORED_NOTE = "These numbers are counted from the stored calls of your publishers."


def _status(table, value):
    return table.get(str(value or "").strip().lower(), "Other")


def _name(manager, publisher_id):
    found = manager.publisher(publisher_id)
    return found.name if found else "-"


def _count_columns(manager, money, talk=True):
    out = [Column(title, "int") for _, title in CALL_COUNTS]
    if talk:
        out.append(Column("Average talk (sec)", "int"))
    return out + [Column(title, "money") for _, title in money]


def _count_values(row, money, talk=True):
    out = [row[key] for key, _ in CALL_COUNTS]
    if talk:
        out.append(row["talk"])
    return out + [row[key] for key, _ in money]


def _controls(request, manager, period=None, publisher=None, **more):
    """What the filter form shows."""
    out = {"publishers": manager.publishers, "publisher": publisher}
    if period:
        out.update(periods=reportdata.PRESETS, period=period.name,
                   first=request.GET.get("first", "") or str(period.first), last=request.GET.get("last", "") or str(period.last))
    out.update(more)
    return out


def _bad_publisher(request):
    return gate.plain_page(request, "Page not found", "This publisher does not exist or is not assigned to you.", 404)


def _report(key, title, manager, period=None, publisher=None, **kw):
    filters = [("Publisher", _name(manager, publisher) if publisher else "All your publishers")]
    return Report(key, title, filters=filters, period=period.words if period else "",
                  file_dates=f"{period.first}_{period.last}" if period else "", **kw)


@gate.signed_in
@require_safe
def home(request):
    for item in pages.menu(request.manager):
        return HttpResponseRedirect(item["url"])
    return HttpResponseRedirect(reverse("manager:account"))


# ------------------------------------------------------------------ totals
def _official_section(manager, period, publisher):
    found = data.official(manager, period.first, period.last, publisher)
    if not found:
        return None
    money = data.money_for(manager, data.OFFICIAL_MONEY)
    keys = [k for k, _ in CALL_COUNTS] + [k for k, _ in money]
    columns = [Column("Day", "day")] + [Column(t, "int") for _, t in CALL_COUNTS] + [Column(t, "money") for _, t in money]
    rows = [[r["day"]] + [r[k] for k in keys] for r in found["days"]]
    if rows:
        rows.append(["Total"] + [found["total"][k] for k in keys])
    return listed("Official daily numbers", columns, rows, "The official report has no calls for this period.")


def _totals_rows(manager, row):
    money = data.money_for(manager)
    columns = _count_columns(manager, money)
    return listed("Totals", columns, [_count_values(row, money)])


def _by_publisher(manager, period, publisher):
    money = data.money_for(manager)
    found = data.by_publisher(manager, period.start, period.end, publisher)
    rows = [[_name(manager, r["publisher_id"])] + _count_values(r, money) for r in found]
    return listed("By publisher", [Column("Publisher")] + _count_columns(manager, money), rows, "No calls in this period.")


@gate.needs("dashboard")
@require_safe
def dashboard(request):
    manager = request.manager
    publisher, wrong = pages.publisher_choice(request, manager)
    if wrong:
        return _bad_publisher(request)
    period, problem = present.read_period(request.GET)
    totals = data.totals(manager, period.start, period.end, publisher)
    report = _report("dashboard", "Dashboard", manager, period, publisher, latest_call=totals["latest"])
    report.sections = [_totals_rows(manager, totals), _by_publisher(manager, period, publisher)]
    official = _official_section(manager, period, publisher)
    if official:
        report.sections.append(official)
        report.notes.append("“Official daily numbers” come from Ringba's daily report. They can differ a little from the "
                            "totals counted from stored calls.")
    else:
        report.notes.append(STORED_NOTE)
    if not manager.publishers:
        report.notes.append(NO_PUBLISHERS)
    cards = [{"label": "Your publishers", "value": len(manager.publishers),
              "url": reverse("manager:publishers") if manager.has("publishers") else ""}]
    if manager.has("dids"):
        cards.append({"label": "Active numbers", "value": data.did_count(manager, publisher, "active"),
                      "url": reverse("manager:dids") + "?status=active"})
    if manager.has("followups"):
        coming = sum(1 for r in followups_scoped.rows(manager, publisher_id=publisher) if r["sends"])
        cards.append({"label": "Follow-up e-mails planned", "value": coming, "url": reverse("manager:follow_ups")})
    if manager.has_any("email_alerts", "did_alerts"):
        recent, _ = present.read_period({"period": "Last 30 days"})
        waiting = data.count_alerts(manager, recent.start, recent.end, publisher)["waiting"]
        cards.append({"label": "Alerts without an answer (30 days)", "value": waiting,
                      "url": reverse("manager:email_alerts") + "?period=Last+30+days"})
    if manager.has("requests_view"):
        counts = workflow.manager_counts(manager)
        cards.append({"label": "Open requests", "value": counts["open"], "url": reverse("manager:requests")})
        cards.append({"label": "Requests waiting for your answer", "value": counts["needs_info"],
                      "url": reverse("manager:requests") + "?status=needs_info"})
    return pages.respond(request, report, "dashboard", _controls(request, manager, period, publisher),
                         extra={"cards": cards, "problem": problem})


@gate.needs("analytics")
@require_safe
def reports(request):
    manager = request.manager
    publisher, wrong = pages.publisher_choice(request, manager)
    if wrong:
        return _bad_publisher(request)
    period, problem = present.read_period(request.GET, "Last 30 days")
    totals = data.totals(manager, period.start, period.end, publisher)
    money = data.money_for(manager)
    report = _report("report", "Reports", manager, period, publisher, latest_call=totals["latest"])
    days = data.by_day(manager, period.start, period.end, publisher)
    numbers = data.by_did(manager, period.start, period.end, publisher)
    report.sections = [
        _totals_rows(manager, totals),
        listed("By day", [Column("Day", "day")] + _count_columns(manager, money),
               [[r["day"]] + _count_values(r, money) for r in days], "No calls in this period."),
        _by_publisher(manager, period, publisher),
        listed("By DID", [Column("DID")] + _count_columns(manager, money),
               [[r["number"] or "(no number)"] + _count_values(r, money) for r in numbers], "No calls in this period."),
    ]
    official = _official_section(manager, period, publisher)
    if official:
        report.sections.append(official)
    report.notes.append(STORED_NOTE)
    if not manager.publishers:
        report.notes.append(NO_PUBLISHERS)
    top = max((r["calls"] for r in days), default=0)
    chart = [{"day": r["day"], "calls": r["calls"], "percent": str(round(r["calls"] * 100 / top)) if top else "0"}
             for r in days][-62:]
    return pages.respond(request, report, "reports", _controls(request, manager, period, publisher),
                         extra={"chart": chart, "problem": problem})


# ------------------------------------------------------------------ lists
OWNER_TEXT = {"own": "Yours (you own it)", "managed": "Owned by the boss (you look after it)"}


@gate.needs("publishers")
@require_safe
def publishers(request):
    manager = request.manager
    found = {r["id"]: r for r in data.publisher_rows(manager)}
    columns = [Column("Publisher"), Column("Who owns it"), Column("Status"), Column("Numbers", "int"), Column("Active numbers", "int"),
               Column("Calls (30 days)", "int"), Column("Last stored call", "time")]
    rows = []
    for p in manager.publishers:
        r = found.get(p.id)
        if r:
            name = Link(p.name, reverse("manager:calls") + f"?publisher={p.id}") if manager.has("calls") else p.name
            rows.append([name, OWNER_TEXT.get(p.relation, "Yours"), _status(PUBLISHER_STATUS, r["status"]), r["dids"], r["active_dids"], r["calls_30"], r["last_call"]])
    report = Report("publishers", "Publishers", [listed("Publishers", columns, rows, NO_PUBLISHERS)], latest_call=False)
    return pages.respond(request, report, "publishers")


@gate.needs("calls")
@require_safe
def calls(request):
    manager = request.manager
    publisher, wrong = pages.publisher_choice(request, manager)
    if wrong:
        return _bad_publisher(request)
    period, problem = present.read_period(request.GET, "Today")
    caller = " ".join(request.GET.get("caller", "").replace("\x00", "").split())[:30]
    found = data.count_calls(manager, period.start, period.end, publisher, None, caller)
    money = data.money_for(manager)
    columns = [Column("Time", "time"), Column("Publisher"), Column("DID"), Column("Caller"), Column("Campaign"),
               Column("Connected", "bool"), Column("Converted", "bool"), Column("Paid", "bool"), Column("Duplicate", "bool"),
               Column("Blocked", "bool"), Column("Length (sec)", "int"), Column("Talk (sec)", "int")]
    columns += [Column(title, "money") for _, title in money]

    checker = guard.buyer_only()

    def fetch(limit, offset):
        return [[r["call_at"], _name(manager, r["publisher_id"]), r["did"], data.caller(r["caller"]), data.campaign(r["campaign"], checker), r["connected"],
                 r["converted"], r["paid"], r["is_duplicate"], r["blocked"], r["duration_sec"], r["connected_sec"]]
                + [r[key] for key, _ in money]
                for r in data.calls(manager, period.start, period.end, publisher, None, limit, offset, caller)]

    report = _report("calls", "Calls", manager, period, publisher, latest_call=found["latest"])
    report.sections = [present.Section("Calls", columns, found["n"], fetch, True,
                                       "No calls in this period." if manager.publishers else NO_PUBLISHERS)]
    return pages.respond(request, report, "calls", _controls(request, manager, period, publisher, caller=caller, has_caller=True),
                         extra={"problem": problem})


@gate.needs("dids")
@require_safe
def dids(request):
    manager = request.manager
    publisher, wrong = pages.publisher_choice(request, manager)
    if wrong:
        return _bad_publisher(request)
    period, problem = present.read_period(request.GET, "Last 30 days")
    status = request.GET.get("status", "")
    status = status if status in ("active", "other") else ""
    words = request.GET.get("number", "").replace("\x00", "").strip()[:30]
    total = data.did_count(manager, publisher, status, words)
    money = data.money_for(manager)
    monthly = manager.has("fin_cost")
    columns = [Column("DID"), Column("Campaign"), Column("Publisher"), Column("Status"), Column("Added", "time"),
               Column("Last stored call", "time")]
    columns += _count_columns(manager, money, talk=False)
    if monthly:
        columns.append(Column("Monthly DID cost", "money"))

    checker = guard.buyer_only()

    def fetch(limit, offset):
        out = []
        for r in data.dids(manager, period.start, period.end, publisher, status, words, limit, offset):
            row = [r["number"], data.campaign(r["campaign"], checker), _name(manager, r["publisher_id"]),
                   _status(DID_STATUS, r["status"]), r["added_at"], r["last_call"]]
            row += _count_values(r, money, talk=False)
            if monthly:
                row.append(r["monthly_cost"])
            out.append(row)
        return out

    latest = data.totals(manager, period.start, period.end, publisher)["latest"]
    report = _report("dids", "DID report", manager, period, publisher, latest_call=latest)
    if status:
        report.filters.append(("Status", "Active" if status == "active" else "Not active"))
    if words:
        report.filters.append(("Number contains", words))
    report.sections = [present.Section("DIDs", columns, total, fetch, True,
                                       "No number matches." if manager.publishers else NO_PUBLISHERS)]
    report.notes.append("Calls are counted for the DIDs that are assigned to your publishers now. Only calls of your "
                        "publishers are counted.")
    return pages.respond(request, report, "dids", _controls(request, manager, period, publisher, status=status,
                                                            statuses=(("active", "Active"), ("other", "Not active")),
                                                            number=words, has_number=True),
                         extra={"problem": problem})


@gate.needs("followups")
@require_safe
def follow_ups(request):
    manager = request.manager
    publisher, wrong = pages.publisher_choice(request, manager)
    if wrong:
        return _bad_publisher(request)
    columns = [Column("DID"), Column("Publisher"), Column("Alert"), Column("State"), Column("Next e-mail", "time"),
               Column("Will it be sent?"), Column("Paused until", "time"), Column("Last e-mail", "time"),
               Column("Reminders sent", "int"), Column("Somebody answered", "bool")]
    rows = []
    for r in followups_scoped.rows(manager, publisher_id=publisher):
        sends = "No: " + r["why"] if not r["sends"] else (r["why"] or "Yes")
        rows.append([r["did"], _name(manager, r["publisher_id"]), r["kind"], followups_scoped.STATES.get(r["state"], "Other"),
                     r["next_at"], sends, r["paused_until"], r["last_email"], r["reminders"], r["answered"]])
    report = _report("follow-ups", "DID follow-up alerts", manager, None, publisher, latest_call=False)
    report.sections = [listed("Follow-ups", columns, rows, "No follow-up is planned." if manager.publishers else NO_PUBLISHERS,
                              paged=True)]
    return pages.respond(request, report, "follow_ups", _controls(request, manager, None, publisher))


def _waiting(row):
    """An alert nobody has answered and that is still open: shown in red."""
    return row["responded_at"] is None and (row["case_status"] or "open") not in ("done", "no_action")


@gate.needs("email_alerts", "did_alerts")
@require_safe
def email_alerts(request):
    manager = request.manager
    publisher, wrong = pages.publisher_choice(request, manager)
    if wrong:
        return _bad_publisher(request)
    period, problem = present.read_period(request.GET, "Last 30 days")
    types = data.alert_types(manager)
    kind = request.GET.get("type", "")
    kind = kind if kind in types else ""
    total = data.count_alerts(manager, period.start, period.end, publisher, kind)["n"]
    columns = [Column("Alert"), Column("Type"), Column("Publisher"), Column("DID"), Column("Created", "time"),
               Column("E-mail"), Column("Sent", "time"), Column("Sent to you", "bool"), Column("Answered", "bool"),
               Column("Work state"), Column("Answer")]

    def fetch(limit, offset):
        return [[f"A{r['id']}", types.get(r["alert_type"], "Other"), _name(manager, r["publisher_id"]), r["did"],
                 r["created_at"], _status(SEND_STATUS, r["status"]), r["sent_at"], r["mine"], r["responded_at"] is not None,
                 _status(CASE_STATUS, r["case_status"] or "open"),
                 Link("View" if r["responded_at"] else ("Answer now" if _waiting(r) else "Answer"),
                      reverse("manager:alert_answer", args=[r["id"]]), urgent=_waiting(r))]
                for r in data.alerts(manager, period.start, period.end, publisher, kind, limit, offset)]

    report = _report("email-alerts", "E-mail alerts", manager, period, publisher, latest_call=False)
    if kind:
        report.filters.append(("Type", types[kind]))
    report.sections = [present.Section("Alerts", columns, total, fetch, True,
                                       "No alert in this period." if manager.publishers else NO_PUBLISHERS)]
    report.notes.append("This list shows alert e-mails about your publishers and their DIDs. The text of an e-mail is not shown here.")
    return pages.respond(request, report, "email_alerts",
                         _controls(request, manager, period, publisher, kinds=sorted(types.items(), key=lambda x: x[1]), kind=kind),
                         extra={"problem": problem})


@gate.signed_in
@require_safe
def blacklist(request):
    """Every blacklisted publisher with its owner, whoever the owner is. The reason is shown unless it names a buyer or target."""
    import blacklist as store_list  # main project
    from ..views_blacklist import owners_of
    manager = request.manager
    rows = store_list.rows()
    owners = owners_of([r["publisher_id"] for r in rows])
    checker = guard.Guard()
    shown = [[r["name"], owners[r["publisher_id"]], "Yours" if manager.publisher(r["publisher_id"]) else "Other manager",
              checker.clean(r["note"], "(reason not shown here)"), r["added_at"], r["last_call"]] for r in rows]
    report = Report("blacklist", "Blacklisted publishers", filters=[])
    report.sections = [listed("Blacklisted publishers",
                              [Column("Publisher"), Column("Owner"), Column("Whose"), Column("Reason"), Column("Blacklisted", "time"), Column("Last call", "time")],
                              shown, "No publisher is blacklisted.")]
    report.notes.append("Do not send calls from these publishers. The admin decides if one is allowed again.")
    return pages.respond(request, report, "blacklist", {})
