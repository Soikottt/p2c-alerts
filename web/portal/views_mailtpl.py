"""Email templates: the wording of every alert e-mail, and the answer buttons inside it."""
import hashlib

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

import actions  # main project
import audit  # main project
import db  # main project
import tasks  # main project
import templates  # main project

from . import editing
from .editing import Field
from .middleware import EDITOR_CSP
from .views_tasks import preview_page

MAX_NAME = 100
MAX_SUBJECT = 300
MAX_BODY = tasks.MAX_NOTE
DID_TYPES = ("did_inactive", "did_new_no_calls")


def _rule(kind):
    row = db.q1("SELECT alert_type, label, description, template_id FROM alert_rules WHERE alert_type=:t", t=kind)
    if not row or kind not in templates.DEFAULTS:
        raise Http404("No such alert type")
    return row


def _templates(kind):
    return db.q("SELECT id, alert_type, name, subject, body FROM email_templates WHERE alert_type=:t ORDER BY id", t=kind)


def _template(pk):
    row = db.q1("SELECT id, alert_type, name, subject, body FROM email_templates WHERE id=:i", i=pk)
    if not row:
        raise Http404("No such template")
    return row


def _text(value, limit=None):
    out = str(value or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return out if limit is None else out[:limit]


def _hash(text):
    return hashlib.sha256(_text(text).encode("utf-8", "replace")).hexdigest()[:32]


def _url(kind, template=None, anchor=""):
    return reverse("email_templates") + f"?type={kind}" + (f"&t={template}" if template else "") + anchor


def _used(rule, rows):
    """The template the engine takes: the chosen one, else the first."""
    chosen = next((t for t in rows if t["id"] == rule["template_id"]), None)
    return chosen or (rows[0] if rows else None)


def _page(request, rule, shown, form=None, errors=None, was=None, code=200):
    kind = rule["alert_type"]
    rows = _templates(kind)
    used = _used(rule, rows)
    context = {
        "active": "email_templates", "rule": rule, "template": shown,
        "types": [r for r in db.q("SELECT alert_type, label FROM alert_rules ORDER BY label") if r["alert_type"] in templates.DEFAULTS],
        "list": [{"id": t["id"], "name": t["name"], "on": shown and t["id"] == shown["id"], "used": used and t["id"] == used["id"]}
                 for t in rows],
        "no_link": not actions.app_url(),
        "placeholders": [("{" + k + "}", text) for k, text in templates.PLACEHOLDERS.get(kind, [])],
        "errors": errors or {},
        "buttons": [{**r, "effect_text": actions.EFFECTS.get(r["effect"], r["effect"])} for r in db.q(
            "SELECT id, label, effect, effect_days, active, sort_order FROM alert_action_defs WHERE alert_type=:t "
            "ORDER BY sort_order, id", t=kind)],
    }
    if shown:
        form = form or {"name": shown["name"], "subject": shown["subject"], "body": _text(shown["body"])}
        context["v"] = form
        context["was"] = was or {"name": _text(shown["name"]), "subject": _text(shown["subject"]), "body": _hash(shown["body"])}
        context["editor_html"] = tasks.clean_html(templates.to_editor_html(form["body"]))      # only safe HTML reaches the editor
        context["is_used"] = bool(used and used["id"] == shown["id"])
        context["can_delete"] = len(rows) > 1 and not context["is_used"]
    response = render(request, "portal/email_templates.html", context, status=code)
    response["Content-Security-Policy"] = EDITOR_CSP
    return response


@require_safe
def email_templates(request):
    db.clear_settings_cache()
    db._memo.clear()
    kinds = [r["alert_type"] for r in db.q("SELECT alert_type FROM alert_rules ORDER BY label") if r["alert_type"] in templates.DEFAULTS]
    kind = request.GET.get("type", "")
    if kind not in kinds:
        if not kinds:
            return render(request, "portal/email_templates.html", {"active": "email_templates", "types": []})
        kind = kinds[0]
    rule = _rule(kind)
    rows = _templates(kind)
    wanted = request.GET.get("t", "")
    shown = next((t for t in rows if str(t["id"]) == wanted), None) or _used(rule, rows)
    return _page(request, rule, shown)


@require_POST
def create_standard(request):
    rule = _rule(request.POST.get("type", ""))
    kind = rule["alert_type"]
    if not _templates(kind):
        subject, body = templates.DEFAULTS[kind]
        now = db.now_utc()
        db.x("INSERT INTO email_templates (alert_type, name, subject, body, created_at, updated_at) VALUES (:t,'Default',:s,:b,:n,:n)",
             t=kind, s=subject, b=body, n=now)
        audit.log("added", "email_templates", "Default", detail=kind)
        messages.success(request, "The standard template was created. You can change it now.")
    return HttpResponseRedirect(_url(kind))


@require_POST
def save(request, pk):
    db.clear_settings_cache()
    row = _template(pk)
    kind = row["alert_type"]
    rule = _rule(kind)
    form = {k: _text(request.POST.get(k)) for k in ("name", "subject", "body")}
    was = {"name": _text(request.POST.get("was_name")), "subject": _text(request.POST.get("was_subject")),
           "body": _text(request.POST.get("was_body"), 64)}
    as_new = request.POST.get("do") == "new"
    stored = {"name": _text(row["name"]), "subject": _text(row["subject"]), "body": _text(row["body"])}
    body_changed = _hash(form["body"]) != was["body"] and form["body"] != stored["body"]
    changed = {k for k in ("name", "subject") if form[k] != was[k] and form[k] != stored[k]}
    if body_changed:
        changed.add("body")
    errors = {}
    if as_new:                                           # a new template: exactly what is on the screen
        body = tasks.clean_note(form["body"]) if len(form["body"]) <= MAX_BODY else form["body"]
    else:
        for k in changed:
            moved = _hash(stored["body"]) != was["body"] if k == "body" else stored[k] != was[k]
            if moved:
                errors[k] = "Somebody else changed this while the page was open. Check it and save again."
                was[k] = _hash(stored["body"]) if k == "body" else stored[k]
        body = (tasks.clean_note(form["body"]) if len(form["body"]) <= MAX_BODY else form["body"]) if "body" in changed else row["body"]
    if len(form["body"]) > MAX_BODY:
        errors["body"] = "The message is too long. Make it shorter."
    elif (as_new or "body" in changed) and not str(body or "").strip():
        errors["body"] = "The message cannot be empty."
    if (as_new or "subject" in changed) and not form["subject"]:
        errors["subject"] = "The subject cannot be empty."
    if len(form["subject"]) > MAX_SUBJECT or "\n" in form["subject"]:
        errors["subject"] = f"Use one line, at most {MAX_SUBJECT} characters."
    if len(form["name"]) > MAX_NAME or "\n" in form["name"]:
        errors["name"] = f"Use one line, at most {MAX_NAME} characters."
    if errors:
        keep = {k: (form[k] if (as_new or k in changed) else stored[k]) for k in ("name", "subject", "body")}
        return _page(request, rule, row, keep, errors, was, code=400)
    now = db.now_utc()
    if as_new:
        names = {t["name"] for t in _templates(kind)}
        name = form["name"] or "New template"
        base, n = name, 1
        while name in names:
            n += 1
            name = f"{base} (copy)" if n == 2 else f"{base} (copy {n - 1})"
        twin = db.q1("SELECT id FROM email_templates WHERE alert_type=:t AND subject=:s AND body=:b AND created_at > :c",
                     t=kind, s=form["subject"], b=body, c=now.fromtimestamp(now.timestamp() - 20, now.tzinfo))
        if twin:
            messages.info(request, "This template was already saved.")
            return HttpResponseRedirect(_url(kind, twin["id"]))
        new_id = db.q("INSERT INTO email_templates (alert_type, name, subject, body, created_at, updated_at) "
                      "VALUES (:t,:n,:s,:b,:u,:u) RETURNING id", t=kind, n=name, s=form["subject"], b=body, u=now)[0]["id"]
        audit.log("added", "email_templates", name, detail=kind)
        db._memo.clear()
        messages.success(request, f"Saved as the new template “{name}”. It is not used yet: press “Use this template”.")
        return HttpResponseRedirect(_url(kind, new_id))
    new = {}
    if "name" in changed and form["name"]:
        new["name"] = form["name"]
    if "subject" in changed:
        new["subject"] = form["subject"]
    if "body" in changed and body != row["body"]:
        new["body"] = body
    if new:
        sets = ", ".join(f"{k}=:v_{k}" for k in new)          # the names are the three fixed ones above
        db.x(f"UPDATE email_templates SET {sets}, updated_at=:u WHERE id=:i", u=now, i=pk,
             **{f"v_{k}": v for k, v in new.items()})
        for k, v in new.items():
            audit.log("changed", "email_templates", pk, old=str(row[k])[:200], new=str(v)[:200], detail=k)
        db._memo.clear()
        messages.success(request, "Template saved." + (" It is used for the next alerts." if _used(rule, _templates(kind))["id"] == pk else ""))
    else:
        messages.info(request, "Nothing changed.")
    return HttpResponseRedirect(_url(kind, pk))


@require_POST
def preview(request, pk):
    """The e-mail as it would look, with example data. Nothing is saved."""
    db.clear_settings_cache()
    db._memo.clear()
    row = _template(pk)
    kind = row["alert_type"]
    _rule(kind)
    sample = templates.SAMPLE[kind]
    body = tasks.clean_note(_text(request.POST.get("body"), MAX_BODY))
    plain, html = templates.render_body(body, sample)
    subject = f"{db.get_setting('subject_prefix', '') or ''} {templates.render(_text(request.POST.get('subject'), MAX_SUBJECT), sample)}".strip()
    notes = ["This is a preview with example data."]
    buttons = actions.defs_for(kind)
    if buttons:
        notes.append("Under the message the e-mail asks: Please choose one: " + "   ".join(f"[ {b['label']} ]" for b in buttons))
    return preview_page(request, subject, html, plain, notes)


@require_POST
def use(request, pk):
    row = _template(pk)
    kind = row["alert_type"]
    rule = _rule(kind)
    if rule["template_id"] != pk:
        db.x("UPDATE alert_rules SET template_id=:t WHERE alert_type=:a", t=pk, a=kind)
        audit.log("changed", "alert_rules", kind, old=rule["template_id"], new=pk, detail="template_id")
        db._memo.clear()
    messages.success(request, f"“{row['name']}” is used for the next “{rule['label']}” alerts.")
    return HttpResponseRedirect(_url(kind, pk))


@require_POST
def delete(request, pk):
    row = _template(pk)
    kind = row["alert_type"]
    rule = _rule(kind)
    rows = _templates(kind)
    if len(rows) <= 1 or _used(rule, rows)["id"] == pk:
        messages.error(request, "You cannot delete the template in use (or the only one). Choose another one first.")
        return HttpResponseRedirect(_url(kind, pk))
    db.x("DELETE FROM email_templates WHERE id=:i", i=pk)
    audit.log("deleted", "email_templates", pk, old=f"{row['name']}: {row['subject']}"[:500], detail=kind)
    db._memo.clear()
    messages.success(request, "Template deleted.")
    return HttpResponseRedirect(_url(kind))


# ------------------------------------------------------------------ answer buttons
def _button_fields():
    return (Field("label", "Button text", required=True, max=150),
            Field("effect", "What happens", "select", choices=tuple(actions.EFFECTS.items()), required=True),
            Field("effect_days", "Days", "int", low=1, high=3650, help="Needed for the two “pause” choices."),
            Field("active", "Shown in the e-mail", "check"),
            Field("sort_order", "Order (small numbers first)", "int", low=0, high=100000))


def _button_check(kind, values, items, row=None):
    """The rules between the fields. Marks the wrong one and returns False."""
    effect = values.get("effect", (row or {}).get("effect"))
    days = values.get("effect_days", (row or {}).get("effect_days"))
    problems = {}
    if effect in ("snooze", "snooze_custom") and not days and ({"effect", "effect_days"} & set(values) or row is None):
        problems["effect_days"] = "This choice needs a number of days."
    if effect == "retire_did" and kind not in DID_TYPES and ("effect" in values or row is None):
        problems["effect"] = "“Retire the DID” only works for DID alerts."
    for item in items:
        if item["f"].name in problems:
            item["error"] = problems[item["f"].name]
    return not problems


def _button_page(request, rule, title, items, button, code, **more):
    return render(request, "portal/edit.html", {
        "active": "email_templates", "title": title, "back_url": _url(rule["alert_type"], anchor="#buttons"),
        "back_title": "Email templates", "items": items, "button": button, "sub": f"Alert type: {rule['label']}", **more},
        status=code)


@require_http_methods(["GET", "HEAD", "POST"])
def button_add(request, kind):
    rule = _rule(kind)
    shape = _button_fields()
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_new(shape, request.POST)
        if ok and _button_check(kind, values, items):
            values["sort_order"] = values["sort_order"] or 0
            twin = db.q1("SELECT id FROM alert_action_defs WHERE alert_type=:t AND LOWER(label)=LOWER(:l)", t=kind, l=values["label"])
            if twin:
                messages.info(request, "A button with this text is already there.")
                return HttpResponseRedirect(_url(kind, anchor="#buttons"))
            if editing.insert("alert_action_defs", values, items, values["label"], {"alert_type": kind}):
                db._memo.clear()
                messages.success(request, "Button added.")
                return HttpResponseRedirect(_url(kind, anchor="#buttons"))
        code = 400
    else:
        items = editing.blank(shape, {"effect": "record", "active": "1", "sort_order": "10"})
    return _button_page(request, rule, "Add an answer button", items, "Add button", code)


def _button(pk):
    row = db.q1("SELECT * FROM alert_action_defs WHERE id=:i", i=pk)
    if not row:
        raise Http404("No such button")
    return row


@require_http_methods(["GET", "HEAD", "POST"])
def button_edit(request, pk):
    row = _button(pk)
    kind = row["alert_type"]
    rule = _rule(kind)
    shape = _button_fields()
    if row["effect"] not in actions.EFFECTS:
        shape = tuple(Field(f.name, f.label, f.kind, choices=f.choices + ((row["effect"], row["effect"]),), required=True)
                      if f.name == "effect" else f for f in shape)
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_changes(shape, row, request.POST)
        if "sort_order" in values and values["sort_order"] is None:
            values["sort_order"] = 0
        if ok and _button_check(kind, values, items, row) and editing.update("alert_action_defs", pk, values, row, items):
            db._memo.clear()
            messages.success(request, "Saved." if values else "Nothing changed.")
            return HttpResponseRedirect(_url(kind, anchor="#buttons"))
        code = 400
    else:
        items = editing.current(shape, row)
    return _button_page(request, rule, "Change an answer button", items, "Save changes", code,
                        delete_url=reverse("button_delete", args=[pk]),
                        delete_question=f"Delete the button “{row['label']}”?")


@require_POST
def button_delete(request, pk):
    row = _button(pk)
    db.x("DELETE FROM alert_action_defs WHERE id=:i", i=pk)
    old = {k: row.get(k) for k in ("alert_type", "label", "effect", "effect_days", "active", "sort_order")}
    audit.log("deleted", "alert_action_defs", pk, old=str(old)[:500])
    db._memo.clear()
    messages.success(request, "Button deleted.")
    return HttpResponseRedirect(_url(row["alert_type"], anchor="#buttons"))
