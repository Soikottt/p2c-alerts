"""What every portal page needs: the menu, the unread count, showing and downloading reports."""
from django.shortcuts import render
from django.urls import reverse

from ..views import _address
from . import data, exports, notices, paudit, pending, prefs, present

# (url name, title, rights: any of them; empty = every manager)
MENU = (
    ("dashboard", "Dashboard", ("dashboard",)),
    ("publishers", "Publishers", ("publishers",)),
    ("calls", "Calls", ("calls",)),
    ("dids", "DID report", ("dids",)),
    ("blacklist", "Blacklisted publishers", ()),
    ("follow_ups", "Follow-up alerts", ("followups",)),
    ("email_alerts", "E-mail alerts", ("email_alerts", "did_alerts")),
    ("reports", "Reports", ("analytics",)),
    ("requests", "My requests", ("requests_view",)),
    ("request_new", "New request", ("requests_submit",)),
    ("notifications", "Notifications", ()),
    ("account", "My account", ()),
)


def menu(manager):
    return [{"key": key, "title": title, "url": reverse(f"manager:{key}")}
            for key, title, rights in MENU if not rights or manager.has_any(*rights)]


def show(request, template, active, context=None, status=200):
    manager = request.manager
    unread = notices.unread_for_manager(manager)
    waiting = pending.for_manager_page(manager)
    notes = []
    if waiting["alerts"] and manager.has_any("email_alerts", "did_alerts"):
        notes.append({"text": f"{waiting['alerts']} alert(s) waiting for your answer", "url": reverse("manager:email_alerts")})
    if waiting["info"]:
        notes.append({"text": f"{waiting['info']} request(s) need more information from you",
                      "url": reverse("manager:requests") + "?status=needs_info"})
    full = {"manager": manager, "menu": menu(manager), "active": active, "unread": unread, "pending": waiting,
            "pending_notes": notes,
            "bell": {"count": unread + waiting["alerts"], "url": reverse("manager:notifications"),
                     "title": f"{unread} new notification(s), {waiting['alerts']} alert(s) waiting for you"}}
    full.update(context or {})
    return render(request, template, full, status=status)


def address(request):
    return _address(request)


def publisher_choice(request, manager, name="publisher"):
    """(publisher id or None, True when the asked publisher is not one of this manager's)."""
    value = request.GET.get(name, "")
    if not value:
        return None, False
    if value.isascii() and value.isdigit() and len(value) <= 10 and manager.publisher(int(value)):
        return int(value), False
    return None, True


def respond(request, report, active, controls=None, status=200, template="manager/report.html", extra=None):
    """Shows a report, or sends it as a file for ?download=csv / ?download=xlsx (only with that right)."""
    manager = request.manager
    zone = prefs.zone()
    facts = present.facts(report, zone, data.last_sync())
    wanted = request.GET.get("download")
    if wanted:
        right = {"csv": "export_csv", "xlsx": "export_xlsx"}.get(wanted)
        if not right or not manager.has(right):
            from .gate import plain_page
            return plain_page(request, "Not allowed", "Your login does not include this download.", 403)
        make = exports.csv_file if wanted == "csv" else exports.xlsx_file
        response, count = make(report, facts, zone)
        paudit.note("export", "manager", manager.email, account_id=manager.account_id, target=report.key,
                    detail=f"{wanted}; {report.period or 'current state'}; "
                           f"{'; '.join(f'{k}: {v}' for k, v in report.filters) or 'no filters'}; {count} rows",
                    address=address(request))
        return response
    paudit.note("report_view", "manager", manager.email, account_id=manager.account_id, target=report.key,
                address=address(request))
    try:
        number = int(request.GET.get("page"))
    except (TypeError, ValueError):
        number = 1
    tables = [present.build(s, zone, request, number) for s in report.sections]
    query = request.GET.copy()
    query.pop("page", None)
    downloads = []
    for kind, right, title in (("csv", "export_csv", "Download CSV"), ("xlsx", "export_xlsx", "Download Excel")):
        if manager.has(right):
            query["download"] = kind
            downloads.append({"title": title, "url": request.path + "?" + query.urlencode()})
    context = {"report": report, "facts": [f for f in facts if f[0] != "Report"], "tables": tables,
               "downloads": downloads, "controls": controls or {}}
    context.update(extra or {})
    return show(request, template, active, context, status)
