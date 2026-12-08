"""The manager's side of the Change Request & Approval Center."""
from django.contrib import messages
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_safe

import db  # main project

from .. import impersonate
from . import attachments, data, forms, gate, notices, pages, prefs, present, workflow


def _link(request):
    """Full web addresses for the e-mails."""
    def build(audience, reference):
        name = "pa_request" if audience == "admin" else "manager:request_detail"
        return request.build_absolute_uri(reverse(name, args=[reference]))
    return build


def _int(value):
    value = str(value or "")
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 10 else None


@gate.needs("requests_view")
@require_safe
def request_list(request):
    manager = request.manager
    status = request.GET.get("status", "")
    status = status if status in workflow.STATUSES or status == "open" else ""
    page = min(max(_int(request.GET.get("page")) or 1, 1), 100000)
    total, rows = workflow.manager_list(manager, status, workflow.PER_PAGE, (page - 1) * workflow.PER_PAGE)
    zone = prefs.zone()

    def url(number):
        parts = ([f"status={status}"] if status else []) + ([f"page={number}"] if number > 1 else [])
        return reverse("manager:requests") + ("?" + "&".join(parts) if parts else "")

    shown = [{"reference": r["reference"], "url": reverse("manager:request_detail", args=[r["reference"]]),
              "category": manager.guard.clean(r["category_name"], f"Category #{r['category_id']}"),
              "publisher": manager.guard.publisher(r["publisher_id"], r["publisher_name"]) if r["publisher_id"] else "-",
              "did": r["did_number"] or "-", "status": workflow.STATUSES[r["status"]],
              "colour": workflow.STATUS_COLOUR[r["status"]], "created": present.when(r["created_at"], zone),
              "updated": present.when(r["updated_at"], zone)} for r in rows]
    return pages.show(request, "manager/requests.html", "requests", {
        "rows": shown, "status": status, "tabs": [("", "All"), ("open", "Open")] + list(workflow.STATUSES.items()),
        "total": total, "page": {"page": page, "pages": max(1, (total + workflow.PER_PAGE - 1) // workflow.PER_PAGE)},
        "previous_url": url(page - 1) if page > 1 else "", "next_url": url(page + 1) if page * workflow.PER_PAGE < total else ""})


@gate.needs("requests_submit")
@require_http_methods(["GET", "HEAD", "POST"])
def request_new(request):
    """Step 1: kind and publisher. Step 2: the fields. Step 3: look it over, add files, send."""
    manager = request.manager
    source = request.POST if request.method == "POST" else request.GET
    categories = workflow.categories_for(manager)
    category = next((c for c in categories if c["id"] == _int(source.get("category"))), None)
    publisher_id = _int(source.get("publisher"))
    if source.get("publisher") and not (publisher_id and manager.publisher(publisher_id)):
        return gate.plain_page(request, "Page not found", "This publisher does not exist or is not assigned to you.", 404)

    context = {"categories": categories, "publishers": manager.publishers, "category": category,
               "publisher": publisher_id, "step": "choose"}
    if not category:
        if source.get("category"):
            context["problem"] = "This kind of request is not available."
        return pages.show(request, "manager/request_new.html", "request_new", context,
                          400 if request.method == "POST" else 200)
    if category["publisher_required"] and not publisher_id:
        if source.get("category") and "publisher" in source:
            context["problem"] = "Choose a publisher."
        return pages.show(request, "manager/request_new.html", "request_new", context)

    numbers = data.did_choices(manager, publisher_id) if publisher_id else []
    did_id = _int(source.get("did"))
    step = request.POST.get("step", "") if request.method == "POST" else ""
    rule = workflow.attachment_rule(manager, category["attachment"])
    note = forms.text_value(request.POST.get("note"))
    texts = {f["key"]: request.POST.get(forms.PREFIX + f["key"], "") for f in category["fields"]}
    problems, problem, code = {}, "", 200
    values = {}
    if step in ("review", "submit"):
        values, problems, problem = forms.parse(category["fields"], request.POST)
        if did_id and not any(n["id"] == did_id for n in numbers):
            problem = "This DID does not belong to the chosen publisher."
            did_id = None
        elif category["did_required"] and not did_id:
            problems["__did"] = "Choose a DID."
        if not note:
            problems["__note"] = "Write a short note that explains your request."
        elif len(note) > workflow.NOTE_MAX:
            problems["__note"] = f"At most {workflow.NOTE_MAX} characters."
        if category["version"] != _int(request.POST.get("version")):
            problem = "This form was changed by the admin. Please check your answers again."
            step = "edit"
    if step == "submit" and not problems and not problem:
        try:
            files = attachments.read(request.FILES.getlist("files"))
            reference, new = workflow.submit(manager, category, publisher_id, did_id, values, note, files,
                                             request.POST.get("token", ""), pages.address(request))
        except (workflow.Problem, attachments.Problem) as e:
            problem = str(e)
        else:
            notices.queue(new, _link(request))
            messages.success(request, f"Request {reference} was sent.")
            return HttpResponseRedirect(reverse("manager:request_detail", args=[reference]))
    if problems or problem:
        code = 400

    reviewing = step in ("review", "submit") and not problems and (step == "submit" or not problem)
    number = next((n for n in numbers if n["id"] == did_id), None)
    context.update(
        step="review" if reviewing else "fill", numbers=numbers, did=did_id, did_number=number["number"] if number else "-",
        publisher_name=manager.publisher(publisher_id).name if publisher_id else "-", note=note, problem=problem,
        problems=problems, did_problem=problems.get("__did"), note_problem=problems.get("__note"),
        fields=forms.inputs(category["fields"], texts, problems), rule=rule, max_note=workflow.NOTE_MAX,
        files_words=attachments.ALLOWED_WORDS, max_files=attachments.MAX_FILES)
    if reviewing:
        context["answers"] = [(f["label"], forms.shown(f, values[f["key"]])) for f in category["fields"]]
        token = request.POST.get("token", "") if step == "submit" else ""
        context["token"] = token or workflow.new_token()
    return pages.show(request, "manager/request_new.html", "request_new", context, code)


def _detail_context(manager, row, zone):
    """Everything a manager may read about one request. Admin wording is checked once more before it is shown."""
    checker = manager.guard
    fields = row["category_snapshot"]["fields"]
    original, current = row["original_values"], row["current_values"]
    answers = []
    for f in fields:
        sent = forms.shown(f, original.get(f["key"]))
        now = forms.shown(f, current.get(f["key"]))
        answers.append({"label": checker.clean(f["label"]), "sent": sent,
                        "now": "" if now == sent else checker.clean(now)})
    files = {}
    for f in workflow.files_of(row["id"]):
        files.setdefault(f["event_id"], []).append({
            "name": f["file_name"], "size": f"{max(1, f['size_bytes'] // 1024)} KB",
            "url": reverse("manager:attachment", args=[row["reference"], f["id"]])})
    timeline = []
    for e in workflow.events(row["id"], managers_view=True):
        own = e["actor_type"] == "manager"
        changes = []
        for c in (e["data"] or {}).get("changes", []):
            old = c["old"]
            mine = c["key"] and old == next((forms.shown(f, original.get(f["key"])) for f in fields if f["key"] == c["key"]), None)
            changes.append({"label": checker.clean(c["label"]), "old": old if mine else checker.clean(old),
                            "new": checker.clean(c["new"])})
        timeline.append({
            "title": workflow.EVENTS.get(e["event_type"], "Update"),
            "who": "You" if own and e["actor_account_id"] == manager.account_id else "Admin team",
            "when": present.when(e["created_at"], zone),
            "message": (e["message"] if own else checker.clean(e["message"])) or "",
            "changes": changes, "files": files.get(e["id"], []), "own": own})
    action = row["current_action"] or ""
    return {
        "reference": row["reference"], "status": workflow.STATUSES[row["status"]],
        "colour": workflow.STATUS_COLOUR[row["status"]], "state": row["status"], "version": row["version"],
        "category": checker.clean(row["category_name"], f"Category #{row['category_id']}"),
        "publisher": checker.publisher(row["publisher_id"], row["publisher_name"]) if row["publisher_id"] else "-",
        "did": row["did_number"] or "-", "created": present.when(row["created_at"], zone),
        "updated": present.when(row["updated_at"], zone),
        "completed": present.when(row["completed_at"], zone) if row["completed_at"] else "",
        "note": row["original_note"], "answers": answers, "action": checker.clean(action), "timeline": timeline}


@gate.needs("requests_view")
@require_http_methods(["GET", "HEAD", "POST"])
def request_detail(request, reference):
    manager = request.manager
    row = workflow.visible(manager, reference)
    if not row:
        return gate.plain_page(request, "Page not found", "This request does not exist or is not available to you.", 404)
    problem, code, typed = "", 200, ""
    if request.method == "POST":
        if not manager.has("requests_submit"):
            return gate.plain_page(request, "Not allowed", "Your login cannot answer requests.", 403)
        typed = forms.text_value(request.POST.get("message"))
        try:
            files = attachments.read(request.FILES.getlist("files"))
            new = workflow.reply(manager, reference, request.POST.get("version"), typed, files, pages.address(request))
        except (workflow.Problem, attachments.Problem) as e:
            problem, code = str(e), 400
        else:
            notices.queue(new, _link(request))
            messages.success(request, "Your answer was sent.")
            return HttpResponseRedirect(reverse("manager:request_detail", args=[reference]))
        row = workflow.visible(manager, reference)
        if not row:
            return gate.plain_page(request, "Page not found", "This request is not available to you.", 404)
    elif request.method == "GET" and not impersonate.by(request):
        notices.mark_read_by_manager(manager, row["id"])
    context = _detail_context(manager, row, prefs.zone())
    context.update(problem=problem, typed=typed, can_reply=row["status"] == "needs_info" and manager.has("requests_submit"),
                   can_attach=manager.has("requests_attach"), files_words=attachments.ALLOWED_WORDS,
                   max_files=attachments.MAX_FILES, zone=prefs.zone().key,
                   generated=present.when(db.now_utc(), prefs.zone()))
    return pages.show(request, "manager/request_detail.html", "requests", context, code)


@gate.needs("requests_view")
@require_safe
def attachment(request, reference, file_id):
    manager = request.manager
    row = workflow.visible(manager, reference)
    found = workflow.file_data(row["id"], file_id) if row else None
    if not found:
        return gate.plain_page(request, "Page not found", "This file does not exist or is not available to you.", 404)
    return attachments.download(found)
