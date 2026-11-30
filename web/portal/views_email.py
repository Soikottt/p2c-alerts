"""Email center: waiting, sent, failed, replies, reply templates and delivery history."""
from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

import cases  # main project
import db  # main project
import mailer  # main project
import workq  # main project

from . import display, filters as F, labels, tables
from .views_alerts import ALERT_CODE, MAX_ID

TABS = (("outbox", "Outbox"), ("sent", "Sent"), ("failed", "Failed"), ("replies", "Replies"),
        ("templates", "Templates"), ("history", "Delivery history"))
STATUSES = {"outbox": ("pending", "retrying"), "sent": ("sent", "dry_run"), "failed": ("failed",)}
MAX_TEMPLATE_NAME = 100
MAX_TEMPLATE_BODY = 5000


def _alert_cell(alert_id, text=None):
    if not alert_id:
        return tables.cell("")
    return tables.cell(text or f"A{alert_id}", url=reverse("alert_detail", args=[int(alert_id)]))


def _search(words, columns, id_column):
    """-> (SQL piece starting with AND, values)"""
    if not words:
        return "", {}
    code = ALERT_CODE.match(words)
    if code and int(code.group(1)) <= MAX_ID:
        return f" AND {id_column} = :n", {"n": int(code.group(1))}
    return " AND (" + " OR ".join(f"COALESCE({c},'') ILIKE :l" for c in columns) + ")", {"l": tables.like(words)}


def _count(sql, **values):
    return int((db.q1(sql, **values) or {}).get("n") or 0)


def _outgoing(tab, words, tz):
    extra, values = _search(words, ("subject", "to_emails", "cc_emails"), "id")
    where = f"alert_type <> 'alert_response' AND status IN :s{extra}"
    states = list(STATUSES[tab])
    total = int(db.q_in(f"SELECT COUNT(*) AS n FROM alerts WHERE {where}", "s", states, **values)[0]["n"])
    order = "COALESCE(sent_at, created_at)" if tab == "sent" else "created_at"

    def fetch(limit, offset):
        return db.q_in(f"SELECT id, subject, to_emails, cc_emails, status, created_at, sent_at, last_error FROM alerts "
                       f"WHERE {where} ORDER BY {order} DESC, id DESC LIMIT :limit OFFSET :offset", "s", states,
                       limit=limit, offset=offset, **values)

    def make(r):
        chip = labels.email(r["status"])
        when = r["sent_at"] or r["created_at"] if tab == "sent" else r["created_at"]
        row = [_alert_cell(r["id"], f"A{r['id']}"), tables.cell(r["subject"]),
               tables.date_cell(db.to_dt(when), tz, display.short), tables.cell(r["to_emails"]), tables.cell(r["cc_emails"])]
        if tab == "failed":
            row.append(tables.cell((r["last_error"] or "")[:300]))
        else:
            row.append(tables.cell(chip["label"], colour=chip["cls"]))
        return row

    columns = ["Alert", "Subject", "Sent" if tab == "sent" else "Created", "To", "CC", "Error" if tab == "failed" else "Status"]
    empty = {"outbox": "Nothing is waiting to be sent.", "sent": "No sent e-mails.", "failed": "No failed e-mails."}[tab]
    return tables.Listing(f"email_{tab}", columns, total, fetch, make, empty if not words else "No e-mail matches.")


def _archive(tab, words, tz):
    extra, values = _search(words, ("subject", "to_emails", "from_email", "cc_emails"), "alert_id")
    where = ("direction IN ('inbound','in')" if tab == "replies" else "TRUE") + extra
    total = _count(f"SELECT COUNT(*) AS n FROM email_archive WHERE {where}", **values)

    def fetch(limit, offset):
        return db.q(f"SELECT alert_id, direction, delivery_status, error, subject, to_emails, from_email, outcome, received_at "
                    f"FROM email_archive WHERE {where} ORDER BY received_at DESC NULLS LAST, id DESC LIMIT :limit OFFSET :offset",
                    limit=limit, offset=offset, **values)

    if tab == "replies":
        def make(r):
            return [_alert_cell(r["alert_id"]), tables.cell(r["subject"]), tables.date_cell(db.to_dt(r["received_at"]), tz, display.short),
                    tables.cell(r["from_email"]), tables.cell(r["outcome"])]
        return tables.Listing("email_replies", ["Alert", "Subject", "Received", "From", "Result"], total, fetch, make,
                              "No archived replies." if not words else "No reply matches.")

    def make(r):
        incoming = r["direction"] in ("in", "inbound")
        return [_alert_cell(r["alert_id"]), tables.cell(r["subject"]), tables.date_cell(db.to_dt(r["received_at"]), tz, display.short),
                tables.cell("Received" if incoming else "Sent out"), tables.cell(r["delivery_status"]),
                tables.cell(r["from_email"] if incoming else r["to_emails"]), tables.cell((r["error"] or "")[:300])]
    return tables.Listing("delivery_history", ["Alert", "Subject", "Date", "Direction", "Delivery", "Address", "Error"],
                          total, fetch, make, "No delivery history." if not words else "Nothing matches.")


def _counts():
    counts = {k: 0 for k in STATUSES}
    for r in db.q("SELECT status, COUNT(*) AS n FROM alerts WHERE alert_type <> 'alert_response' GROUP BY status"):
        for tab, states in STATUSES.items():
            if r["status"] in states:
                counts[tab] += int(r["n"])
    counts["replies"] = _count("SELECT COUNT(*) AS n FROM email_archive WHERE direction IN ('inbound','in')")
    counts["history"] = _count("SELECT COUNT(*) AS n FROM email_archive")
    counts["templates"] = _count("SELECT COUNT(*) AS n FROM reply_templates")
    return counts


@require_safe
def email_center(request):
    tab = request.GET.get("tab", "")
    tab = tab if tab in dict(TABS) else "outbox"
    words = F.clean_text(request.GET.get("q"), 100)
    tz = display.timezone()
    listing = None
    if tab != "templates":
        listing = _outgoing(tab, words, tz) if tab in STATUSES else _archive(tab, words, tz)
        if tables.wants_csv(request):
            return listing.csv()
    counts = _counts()
    base = reverse("email_center")
    context = {
        "active": "email_center", "tab": tab, "words": words, "dry_run": mailer.is_dry_run(),
        "tabs": [{"name": n, "count": counts[k], "on": k == tab, "url": f"{base}?tab={k}"} for k, n in TABS],
        "grid": listing.show(request) if listing else None, "retry": tab == "failed",
    }
    if tab == "templates":
        context["templates"] = db.q("SELECT id, name, body, set_status FROM reply_templates ORDER BY name, id")
        context["statuses"] = labels.team_options()
        context["standard"] = [name for name, _, _ in workq.DEFAULT_REPLIES]
    return render(request, "portal/email.html", context)


def _to_templates():
    return HttpResponseRedirect(reverse("email_center") + "?tab=templates")


@require_POST
def template_save(request):
    who = request.p2c_user["name"]
    name = F.clean_text(request.POST.get("name"), 10_000)
    body = str(request.POST.get("body", "")).replace("\x00", "").replace("\r\n", "\n").strip()
    status = request.POST.get("status", "")
    raw = str(request.POST.get("id", ""))
    template_id = int(raw) if raw.isascii() and raw.isdigit() and 0 < int(raw) <= MAX_ID else None
    if not name or not body:
        messages.error(request, "A name and a text are needed. Nothing was saved.")
    elif len(name) > MAX_TEMPLATE_NAME or len(body) > MAX_TEMPLATE_BODY:
        messages.error(request, f"Too long (name {MAX_TEMPLATE_NAME}, text {MAX_TEMPLATE_BODY} characters). Nothing was saved.")
    elif status and status not in cases.STATUSES:
        messages.error(request, "That team status does not exist. Nothing was saved.")
    elif raw and not (template_id and db.q1("SELECT 1 AS x FROM reply_templates WHERE id=:i", i=template_id)):
        messages.error(request, "That template does not exist any more. Nothing was saved.")
    elif db.q1("SELECT 1 AS x FROM reply_templates WHERE LOWER(name)=LOWER(:n) AND id <> :i", n=name, i=template_id or 0):
        messages.error(request, "Another template already has this name. Nothing was saved.")
    else:
        workq.replies_list()          # an empty table first gets the standard templates, exactly as Streamlit does
        if not template_id and db.q1("SELECT 1 AS x FROM reply_templates WHERE LOWER(name)=LOWER(:n)", n=name):
            messages.error(request, "Another template already has this name. Nothing was saved.")
        else:
            workq.reply_save(name, body, status, who, template_id)
            messages.success(request, f"Template “{name}” saved.")
    return _to_templates()


@require_POST
def template_delete(request, pk):
    row = db.q1("SELECT name FROM reply_templates WHERE id=:i", i=pk)
    if not row:
        messages.info(request, "That template is already gone.")
    else:
        workq.reply_delete(pk, request.p2c_user["name"])
        messages.success(request, f"Template “{row['name']}” deleted.")
    return _to_templates()


@require_POST
def template_standard(request):
    workq.replies_list()
    messages.success(request, "The standard templates are ready.")
    return _to_templates()
