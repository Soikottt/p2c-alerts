"""The "Emails" page: who gets the alerts, who they come from, affiliate managers, and the switches of each alert type."""
import re

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

import alerts  # main project
import audit  # main project
import config  # main project
import db  # main project
import mailer  # main project

from . import editing, mailguard, ringbajob
from .editing import Field
from .safe import scrub

MAX_LIST = 3000
TOKENS = re.compile(r"[,;\s]+")

SENDER = (Field("from_name", "Sender name", max=100),
          Field("from_email", "From address (empty = the mail login)", "emails", max=300),
          Field("reply_to", "Reply-to address(es)", "emails", max=500,
                help="Leave empty if replies from affiliate managers should be saved as notes: a reply-to address sends them "
                     "to a mailbox this tool cannot read."))
MANAGER = (Field("name", "Manager name", required=True, max=150),
           Field("email", "E-mail", "emails", required=True, max=500),
           Field("active", "Active", "check"),
           Field("all_alerts", "Gets ALL alerts", "check",
                 help="Copied on every alert, no publisher needed (not on your own task and system e-mails)."))
RULE = (Field("enabled", "On", "check"),
        Field("param_days", "Days", "int", low=1, high=3650, help="Only used by alert types that count days."),
        Field("param_count", "Count", "int", low=1, high=100000, help="Only used by alert types that count calls or minutes."),
        Field("cc_manager", "CC affiliate managers", "check"),
        Field("cc_entity_email", "CC the publisher’s / buyer’s own e-mail", "check",
              help="Only if “CC the publisher/buyer” is also ticked on their page."),
        Field("cc_entity_extra", "CC their extra e-mails", "check"),
        Field("extra_cc", "Always CC these e-mails", "emails", max=2000))


def _home(anchor=""):
    return HttpResponseRedirect(reverse("emails") + anchor)


def _sender_row():
    return {f.name: db.get_setting(f.name, "") or "" for f in SENDER}


def _page(request, sender_items=None, admin_text=None, code=200):
    managers = db.q("SELECT m.id, m.name, m.email, m.active, m.all_alerts, (SELECT COUNT(*) FROM publisher_managers pm "
                    "WHERE pm.manager_id = m.id) AS publishers FROM affiliate_managers m ORDER BY LOWER(m.name), m.id")
    name, address = mailer.sender()
    return render(request, "portal/emails.html", {
        "active": "emails",
        "admin_text": admin_text if admin_text is not None else "\n".join(alerts.admin_to()),
        "items": sender_items or editing.current(SENDER, _sender_row()),
        "goes_out_as": f"{name + ' ' if name else ''}<{address or 'SMTP_USER not set in this web app'}>",
        "reply_set": bool((db.get_setting("reply_to", "") or "").strip()),
        "managers": managers,
        "silent": [m["name"] for m in managers if m["active"] and not m["all_alerts"] and not m["publishers"]],
        "rules": db.q("SELECT alert_type, label, description, enabled, param_days, param_count, cc_manager, cc_entity_email, "
                      "cc_entity_extra, extra_cc FROM alert_rules ORDER BY label"),
        "dry_run": mailer.is_dry_run(), "smtp": bool(config.SMTP_USER and config.SMTP_PASSWORD)}, status=code)


@require_safe
def emails(request):
    db.clear_settings_cache()
    return _page(request)


@require_POST
def save_admins(request):
    db.clear_settings_cache()
    text = str(request.POST.get("admins", "")).replace("\x00", "").strip()
    bad = [t for t in TOKENS.split(text) if t and not alerts.EMAIL_RE.match(t)]
    if len(text) > MAX_LIST or bad:
        problem = "This list is too long." if len(text) > MAX_LIST else "Not valid: " + ", ".join(b[:80] for b in bad[:5])
        messages.error(request, ringbajob.clip(f"{problem} Nothing was saved."))
        return _page(request, admin_text=text[:MAX_LIST], code=400)
    new = ", ".join(alerts.parse_emails(text))
    old = db.get_setting("admin_emails", "") or ""
    if new != old:
        db.set_setting("admin_emails", new)
        audit.log("changed", "settings", "admin_emails", old=old, new=new, detail="admin_emails")
    messages.success(request, "Saved." if new != old else "Nothing changed.")
    if not new:
        messages.warning(request, "The list is empty: no alert can be e-mailed until you add an address.")
    return _home()


@require_POST
def test_email(request):
    db.clear_settings_cache()
    to = alerts.admin_to()
    if not to:
        messages.error(request, "Save at least one admin e-mail first.")
        return _home()
    if not ringbajob.sending.acquire(blocking=False):
        messages.info(request, "E-mails are already being sent. Wait a minute.")
        return _home()
    try:
        problem = mailguard.problem(even_in_test_mode=True)
        if problem:
            messages.error(request, f"{problem} The engine sends the alerts by itself; this test is only for the web app.")
        else:
            mailer.send_test(to)
            audit.log("test_email", "settings", "email", detail=", ".join(to)[:500])
            messages.success(request, ringbajob.clip("Test e-mail sent to " + ", ".join(to) + ". Check your inbox (and spam)."))
    except Exception as e:
        messages.error(request, ringbajob.clip(f"Could not send: {scrub(e)}"))
    finally:
        ringbajob.sending.release()
    return _home()


@require_POST
def save_sender(request):
    db.clear_settings_cache()
    row = _sender_row()
    values, items, ok = editing.read_changes(SENDER, row, request.POST)
    if not ok:
        return _page(request, sender_items=items, code=400)
    for key, value in values.items():
        db.set_setting(key, value or "")
        audit.log("changed", "settings", key, old=row[key], new=value or "", detail=key)
    messages.success(request, "Sender saved." if values else "Nothing changed.")
    return _home("#sender")


# ------------------------------------------------------------------ affiliate managers
def _manager(pk):
    row = db.q1("SELECT * FROM affiliate_managers WHERE id=:i", i=pk)
    if not row:
        raise Http404("No such manager")
    return row


def _form(request, title, items, button, code, **more):
    return render(request, "portal/edit.html", {
        "active": "emails", "title": title, "back_url": reverse("emails") + "#managers", "back_title": "Emails",
        "items": items, "button": button, **more}, status=code)


@require_http_methods(["GET", "HEAD", "POST"])
def manager_add(request):
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_new(MANAGER, request.POST)
        if ok:
            twin = db.q1("SELECT id FROM affiliate_managers WHERE LOWER(name)=LOWER(:n) AND LOWER(email)=LOWER(:e)",
                         n=values["name"], e=values["email"])
            if twin:
                messages.info(request, "This manager is already in the list.")
                return _home("#managers")
            if editing.insert("affiliate_managers", values, items, values["name"]):
                messages.success(request, "Manager added. Tick “Gets ALL alerts”, or give publishers to the manager "
                                          "(Publishers → Affiliate managers).")
                return _home("#managers")
        code = 400
    else:
        items = editing.blank(MANAGER, {"active": "1", "all_alerts": "0"})
    return _form(request, "Add an affiliate manager", items, "Add manager", code)


@require_http_methods(["GET", "HEAD", "POST"])
def manager_edit(request, pk):
    row = _manager(pk)
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_changes(MANAGER, row, request.POST)
        if ok and editing.update("affiliate_managers", pk, values, row, items):
            messages.success(request, "Saved." if values else "Nothing changed.")
            return _home("#managers")
        code = 400
    else:
        items = editing.current(MANAGER, row)
    return _form(request, f"Edit {row['name']}", items, "Save changes", code, delete_url=reverse("manager_delete", args=[pk]),
                 delete_question=f"Delete the manager “{row['name']}”? Publishers lose this manager.")


@require_POST
def manager_delete(request, pk):
    row = _manager(pk)
    if db.x("DELETE FROM affiliate_managers WHERE id=:i", i=pk):
        old = {k: row.get(k) for k in ("name", "email", "active", "all_alerts")}
        audit.log("deleted", "affiliate_managers", pk, old=str(old)[:500])
        messages.success(request, f"Manager “{row['name']}” deleted.")
    return _home("#managers")


# ------------------------------------------------------------------ alert types
@require_http_methods(["GET", "HEAD", "POST"])
def rule_edit(request, kind):
    row = db.q1("SELECT * FROM alert_rules WHERE alert_type=:t", t=kind)
    if not row:
        raise Http404("No such alert type")
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_changes(RULE, row, request.POST)
        if ok and editing.update("alert_rules", kind, values, row, items, key="alert_type"):
            messages.success(request, "Saved. It counts for alerts made from now on." if values else "Nothing changed.")
            return _home("#types")
        code = 400
    else:
        items = editing.current(RULE, row)
    return render(request, "portal/edit.html", {
        "active": "emails", "title": row["label"], "back_url": reverse("emails") + "#types", "back_title": "Emails",
        "items": items, "button": "Save changes", "sub": row.get("description") or ""}, status=code)
