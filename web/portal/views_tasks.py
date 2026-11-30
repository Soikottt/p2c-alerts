"""My Tasks: your own to-do list with e-mail alerts. All the rules (repeats, follow-ups, e-mails) are the main project's
tasks.py, the same code the 5-minute engine uses."""
import hashlib
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

import db  # main project
import mailer  # main project
import tasks  # main project

from . import editing, mailguard, ringbajob, tables
from .editing import Field
from .middleware import EDITOR_CSP, PREVIEW_CSP
from .safe import scrub

MAX_TITLE = 300
MAX_CC = 1000
MAX_NOTE_INPUT = 60000
VIEWS = (("now", "Action needed and due now"), ("upcoming", "Upcoming"), ("all", "All open"))
TABS = (("done", "Done recently"), ("history", "History"), ("settings", "E-mail settings"))
STATE = {"action": ("Action needed", "bad"), "due": ("Due now", "warn"), "upcoming": ("Upcoming", "gray")}
RANK = {"action": 0, "due": 1, "upcoming": 2}


def _fmt(value, zone):
    value = db.to_dt(value) if value else None
    return value.astimezone(zone).strftime("%d %b %Y, %I:%M %p") if value else "-"


def _day(value):
    d = tasks.pdate(value)
    return d.strftime("%a %d %b %Y") if d else "-"


def _repeat_details(t):
    if t["repeat"] == "custom":
        return str(t.get("repeat_days") or "")
    return tasks.rule_text(t["repeat"], t.get("repeat_rule")) if t.get("repeat_rule") else ""


def _marker(t):
    """What the person saw, so a task that moved on in the meantime is not ticked twice."""
    return "|".join(str(t.get(k) or "") for k in ("work_date", "alert_date", "alert_time", "status"))


def _task(pk):
    row = db.q1("SELECT * FROM tasks WHERE id=:i", i=pk)
    if not row:
        raise Http404("No such task")
    return row


# ------------------------------------------------------------------ the list
def _open_rows(now):
    rows = tasks.open_tasks()
    for t in rows:
        t["state"] = tasks.state_of(t, now)
    far = datetime.max.replace(tzinfo=timezone.utc)
    return sorted(rows, key=lambda t: (RANK[t["state"]], tasks.alert_dt(t) or far, t["id"]))


@require_safe
def task_list(request):
    db.clear_settings_cache()
    now = db.now_utc()
    zone = tasks.local_tz()
    tab = request.GET.get("tab", "")
    view = request.GET.get("view", "")
    view = view if view in dict(VIEWS) else "now"
    open_rows = _open_rows(now)
    midnight = datetime.combine(tasks.today(now), time.min, tzinfo=zone).astimezone(timezone.utc)
    done_today = db.q1("SELECT COUNT(*) AS n FROM task_log WHERE event='done' AND at >= :s", s=midnight)["n"]
    counts = {k: sum(1 for t in open_rows if t["state"] == k) for k in RANK}
    context = {
        "active": "tasks", "tab": tab if tab in dict(TABS) else "", "view": view, "tabs": TABS,
        "now_text": tasks.local_now(now).strftime("%a %d %b, %I:%M %p"), "zone": str(zone),
        "every": tasks.followup_minutes(),
        "kpis": [("Action needed", counts["action"], "bad-text"), ("Due now", counts["due"], "warn-text"),
                 ("Upcoming", counts["upcoming"], ""), ("Done today", done_today, "")],
    }
    if context["tab"] == "done":
        rows = db.q("SELECT id, title, work_date, done_at FROM tasks WHERE status='done' ORDER BY done_at DESC, id DESC LIMIT 100")
        context["done"] = [{"id": r["id"], "title": r["title"], "work": _day(r["work_date"]), "at": _fmt(r["done_at"], zone)}
                           for r in rows]
    elif context["tab"] == "history":
        total = db.q1("SELECT COUNT(*) AS n FROM task_log")["n"]

        def fetch(limit, offset):
            return db.q("SELECT at, task_title, event, detail FROM task_log ORDER BY id DESC LIMIT :l OFFSET :o", l=limit, o=offset)

        def make(r):
            return [tables.cell(_fmt(r["at"], zone), num=True), tables.cell(r["task_title"]), tables.cell(r["event"]),
                    tables.cell(r["detail"])]

        listing = tables.Listing("task_history", ["When", "Task", "What happened", "Details"], total, fetch, make, "Nothing yet.")
        if tables.wants_csv(request):
            return listing.csv()
        context["grid"] = listing.show(request)
    elif context["tab"] == "settings":
        context["items"] = editing.current(_settings_shape(), _settings_row())
    else:
        wanted = {"now": ("action", "due"), "upcoming": ("upcoming",), "all": tuple(RANK)}[view]
        shown = [t for t in open_rows if t["state"] in wanted]
        if request.GET.get("download") == "1":
            header = ["Status", "Created", "Task", "Details", "Work date", "Alert date", "Alert time", "Repeat", "Repeat details",
                      "Next e-mail", "CC"]
            return tables.csv_response("tasks.csv", header, (
                [STATE[t["state"]][0], _fmt(t["created_at"], zone), t["title"], " / ".join(tasks.note_text(t).split("\n")),
                 t["work_date"], t["alert_date"], tasks.fmt_time(t["alert_time"] or tasks.default_time()),
                 tasks.REPEAT_SHORT.get(t["repeat"], t["repeat"]), _repeat_details(t), tasks.next_alert_text(t, now),
                 t["cc_emails"] or ""] for t in shown))
        context["views"] = [{"key": k, "name": n, "on": k == view,
                             "count": sum(1 for t in open_rows if k == "all" or t["state"] in (("action", "due") if k == "now" else (k,)))}
                            for k, n in VIEWS]
        context["total_open"] = len(open_rows)
        context["rows"] = [{
            "id": t["id"], "marker": _marker(t), "state": STATE[t["state"]][0], "colour": STATE[t["state"]][1],
            "title": t["title"], "details": " / ".join(tasks.note_text(t).split("\n"))[:200],
            "created": _fmt(t["created_at"], zone), "work": _day(t["work_date"]),
            "alert": f"{_day(t['alert_date'] or t['work_date'])}, {tasks.fmt_time(t['alert_time'] or tasks.default_time())}",
            "repeat": tasks.repeat_label(t["repeat"], t.get("repeat_days"), t.get("repeat_rule")) if t["repeat"] != "none" else "",
            "next": tasks.next_alert_text(t, now), "cc": t["cc_emails"] or ""} for t in shown[:500]]
        context["cut"] = len(shown) > 500
    return render(request, "portal/tasks.html", context)


def _back(view=""):
    return HttpResponseRedirect(reverse("tasks") + (f"?view={view}" if view in dict(VIEWS) else ""))


@require_POST
def task_apply(request):
    """Tick tasks as done, or remove them."""
    what = request.POST.get("do", "")
    ids = [int(v) for v in request.POST.getlist("id") if v.isascii() and v.isdigit() and len(v) <= 9][:500]
    view = request.POST.get("view", "")
    if what not in ("done", "remove"):
        messages.error(request, "Choose what to do.")
        return _back(view)
    if not ids:
        messages.error(request, "Tick at least one task first.")
        return _back(view)
    changed = skipped = 0
    for pk in dict.fromkeys(ids):
        row = db.q1("SELECT * FROM tasks WHERE id=:i", i=pk)
        if not row:
            skipped += 1
            continue
        if what == "remove":
            tasks.delete_task(pk)
        else:
            shown = request.POST.get(f"was_{pk}")
            if row["status"] != "open" or (shown is not None and shown != _marker(row)):
                skipped += 1
                continue
            tasks.mark_done(pk)
        changed += 1
    word = "Done" if what == "done" else "Removed"
    note = f" {skipped} had already changed, so nothing was done to them." if skipped else ""
    (messages.success if changed else messages.info)(request, f"{word}: {changed}.{note}")
    next_url = request.POST.get("next", "")
    return _back(view) if next_url != "edit" else HttpResponseRedirect(reverse("tasks"))


@require_POST
def task_reopen(request, pk):
    row = _task(pk)
    if row["status"] != "done":
        messages.info(request, "That task is already open.")
    else:
        tasks.reopen(pk)
        messages.success(request, f"“{row['title'][:80]}” is open again.")
    return HttpResponseRedirect(reverse("tasks") + "?tab=done")


# ------------------------------------------------------------------ one task: the form
KEYS = ("title", "cc_emails", "work_date", "alert_date", "alert_time", "repeat", "slots", "every", "weekdays", "monthdays", "dates")
SCHEDULE = ("repeat", "slots", "every", "weekdays", "monthdays", "dates")
RULE_FIELD = {"slots": "slots", "pick_weekdays": "weekdays", "pick_monthdays": "monthdays", "pick_dates": "dates"}


def _clean(value, limit):
    return str(value or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()[:limit]


def _read(post):
    """The form fields as plain texts."""
    out = {k: _clean(post.get(k), 3000) for k in KEYS if k not in ("weekdays", "monthdays")}
    out["weekdays"] = ",".join(d for d in tasks.WD_NAMES if d in post.getlist("weekdays"))
    out["monthdays"] = ",".join(d for d in tasks.MONTH_DAY_CHOICES if d in post.getlist("monthdays"))
    out["notes"] = _clean(post.get("notes"), MAX_NOTE_INPUT + 1)
    return out


def _new_values(now):
    day = tasks.today(now).isoformat()
    return {"title": "", "notes": "", "cc_emails": "", "work_date": day, "alert_date": day,
            "alert_time": tasks.default_time(), "repeat": "none", "slots": "Mon 10:00 AM\nFri 03:00 PM", "every": "7",
            "weekdays": "Mon", "monthdays": "15", "dates": ""}


def _task_values(t):
    out = {**_new_values(db.now_utc()), "title": t["title"] or "", "notes": _clean(t["notes"], 10 ** 6),
           "cc_emails": t["cc_emails"] or "", "work_date": str(t["work_date"] or "")[:10],
           "alert_date": str(t["alert_date"] or t["work_date"] or "")[:10],
           "alert_time": tasks.parse_time(t["alert_time"]) or tasks.default_time(), "repeat": t["repeat"] or "none"}
    if t["repeat"] == "custom":
        out["every"] = str(t["repeat_days"] or 1)
    if t.get("repeat_rule") and t["repeat"] in RULE_FIELD:
        words = tasks.rule_text(t["repeat"], t["repeat_rule"])
        if t["repeat"] == "slots":
            out["slots"] = words.replace(", ", "\n")
        elif t["repeat"] == "pick_dates":
            out["dates"] = words
        else:
            out[RULE_FIELD[t["repeat"]]] = words.replace(" ", "")
    return out


def _hash(text):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:32]


def _check(values, changed):
    """Plain checks on the changed fields. -> {field: message}"""
    errors = {}
    if "title" in changed and not values["title"]:
        errors["title"] = "Please write what the task is."
    elif "title" in changed and (len(values["title"]) > MAX_TITLE or "\n" in values["title"]):
        errors["title"] = f"Use one line, at most {MAX_TITLE} characters."
    if "notes" in changed and len(values["notes"]) > MAX_NOTE_INPUT:
        errors["notes"] = "The details are too long. Make them shorter."
    if "cc_emails" in changed:
        if len(values["cc_emails"]) > MAX_CC:
            errors["cc_emails"] = "This is too long."
        else:
            try:
                tasks.clean_cc(values["cc_emails"])
            except ValueError as e:
                errors["cc_emails"] = str(e)
    for key in ("work_date", "alert_date"):
        if key in changed:
            day = tasks.pdate(values[key]) if len(values[key]) == 10 else None
            if not day or not 2000 <= day.year <= 2100:
                errors[key] = "Choose a date."
    if "alert_time" in changed and not tasks.parse_time(values["alert_time"]):
        errors["alert_time"] = "Choose a time."
    if changed & set(SCHEDULE):
        repeat = values["repeat"]
        if repeat not in tasks.REPEATS:
            errors["repeat"] = "Choose one from the list."
        elif repeat == "custom":
            every = values["every"]
            if not (every.isascii() and every.isdigit() and len(every) <= 4 and 1 <= int(every) <= 3650):
                errors["every"] = "Type how many days, like 4."
        elif repeat in RULE_FIELD:
            key = RULE_FIELD[repeat]
            try:
                if repeat == "slots":
                    tasks.parse_slots(values[key])
                else:
                    rule = tasks.parse_rule(repeat, values[key])
                    if repeat == "pick_dates" and len(rule) > 2000:
                        raise ValueError("Please use fewer dates.")
            except (ValueError, TypeError, OverflowError) as e:
                errors[key] = str(e) or "This is not valid."
    return errors


def _form(request, values, errors, was, row=None, code=200):
    options = [tasks.parse_time(o) for o in tasks.time_options()]
    if values["alert_time"] and values["alert_time"] not in options and tasks.parse_time(values["alert_time"]):
        options = sorted(options + [values["alert_time"]])
    shown = tasks.note_html({"notes": values["notes"]})          # always safe HTML: this is what the editor shows
    context = {
        "active": "tasks", "task": row, "v": values, "errors": errors, "was": was, "shown": shown,
        "times": [(o, tasks.fmt_time(o)) for o in options],
        "repeats": [(r, tasks.REPEAT_LABEL.get(r, r)) for r in tasks.REPEATS],
        "weekdays": [(d, d in values["weekdays"].split(",")) for d in tasks.WD_NAMES],
        "monthdays": [(d, d in values["monthdays"].split(",")) for d in tasks.MONTH_DAY_CHOICES],
    }
    if row:
        zone = tasks.local_tz()
        context["marker"] = _marker(row)
        context["created"] = _fmt(row["created_at"], zone)
        context["next"] = tasks.next_alert_text(row) if row["status"] == "open" else ""
        context["history"] = [{"at": _fmt(r["at"], zone), "event": r["event"], "detail": r["detail"]} for r in db.q(
            "SELECT at, event, detail FROM task_log WHERE task_id=:i ORDER BY id DESC LIMIT 20", i=row["id"])]
    response = render(request, "portal/task_form.html", context, status=code)
    response["Content-Security-Policy"] = EDITOR_CSP
    return response


@require_http_methods(["GET", "HEAD", "POST"])
def task_new(request):
    db.clear_settings_cache()
    now = db.now_utc()
    if request.method != "POST":
        return _form(request, _new_values(now), {}, {})
    values = _read(request.POST)
    errors = _check(values, set(KEYS) | {"notes"})
    if not errors:
        repeat = values["repeat"]
        rule = values[RULE_FIELD[repeat]] if repeat in RULE_FIELD else None
        # the same task sent twice (Back button, slow connection) is added only once
        twin = db.q1("SELECT id FROM tasks WHERE title=:t AND status='open' AND created_at > :s ORDER BY id DESC LIMIT 1",
                     t=values["title"], s=datetime.fromtimestamp(now.timestamp() - 20, timezone.utc))
        if twin:
            messages.info(request, "This task was already added.")
            return HttpResponseRedirect(reverse("task_edit", args=[twin["id"]]))
        try:
            pk = tasks.add_task(values["title"], values["notes"], values["work_date"], values["alert_date"], repeat,
                                values["alert_time"], int(values["every"]) if repeat == "custom" else None, rule,
                                cc_emails=values["cc_emails"])
        except ValueError as e:
            errors["repeat" if repeat in RULE_FIELD else "title"] = str(e)
        else:
            row = _task(pk)
            when = tasks.alert_dt(row)
            first = ("The alert time has already passed, so the e-mail goes out within 5 minutes." if when and when <= db.now_utc()
                     else f"First e-mail: {when.strftime('%a %d %b, %I:%M %p')}." if when else "")
            messages.success(request, f"Task added. {first} Repeat: "
                                      f"{tasks.repeat_label(row['repeat'], row['repeat_days'], row['repeat_rule'])}.")
            if not tasks.note_text(row):
                messages.info(request, "The details are empty, so the e-mail has only the subject.")
            return HttpResponseRedirect(reverse("tasks") + "?view=all")
    return _form(request, values, errors, {}, code=400)


@require_http_methods(["GET", "HEAD", "POST"])
def task_edit(request, pk):
    db.clear_settings_cache()
    row = _task(pk)
    stored = _task_values(row)
    if request.method != "POST":
        was = {**{k: stored[k] for k in KEYS}, "notes": _hash(stored["notes"])}
        return _form(request, stored, {}, was, row)
    values = _read(request.POST)
    was = {k: _clean(request.POST.get("was_" + k), 3000) for k in KEYS}
    was["notes"] = _clean(request.POST.get("was_notes"), 64)
    changed = {k for k in KEYS if "was_" + k in request.POST and values[k] != was[k] and values[k] != stored[k]}
    if "was_notes" in request.POST and _hash(values["notes"]) != was["notes"] and values["notes"] != stored["notes"]:
        changed.add("notes")
    errors = {}
    for k in changed:
        moved = _hash(stored["notes"]) != was["notes"] if k == "notes" else stored[k] != was[k]
        if moved:
            errors[k] = "Somebody else (or the engine) changed this while the page was open. Check it and save again."
            was[k] = _hash(stored["notes"]) if k == "notes" else stored[k]
    if not errors:
        errors = _check(values, changed)
    if not errors:
        new = {k: values[k] for k in ("title", "notes", "cc_emails", "work_date", "alert_date", "alert_time") if k in changed}
        repeat = values["repeat"]
        if changed & set(SCHEDULE) and (("repeat" in changed) or RULE_FIELD.get(repeat) in changed
                                        or (repeat == "custom" and "every" in changed)):
            new["repeat"] = repeat
            if repeat == "custom":
                new["repeat_days"] = int(values["every"])
            elif repeat in RULE_FIELD:
                new["repeat_rule"] = values[RULE_FIELD[repeat]]
        try:
            done = tasks.update_task(pk, **new) if new else []
        except ValueError as e:
            errors[RULE_FIELD.get(values["repeat"], "repeat")] = str(e)
        else:
            messages.success(request, "Saved." if done else "Nothing changed.")
            return HttpResponseRedirect(reverse("task_edit", args=[pk]))
    keep = {k: (values[k] if k in changed else stored[k]) for k in (*KEYS, "notes")}
    return _form(request, keep, errors, was, row, code=400)


@require_POST
def task_preview(request):
    """What the e-mail of this (not yet saved) task will look like."""
    db.clear_settings_cache()
    values = _read(request.POST)
    draft = {"title": values["title"][:MAX_TITLE], "notes": values["notes"][:MAX_NOTE_INPUT], "repeat": values["repeat"],
             "work_date": values["work_date"], "alert_date": values["alert_date"], "alert_time": values["alert_time"],
             "cc_emails": values["cc_emails"][:MAX_CC]}
    subject, html, plain = tasks.preview_email([draft])
    return preview_page(request, subject, html, plain,
                        [] if tasks.note_text(draft["notes"]) else ["The details are empty, so the e-mail has only the subject."])


def preview_page(request, subject, html, plain, notes=()):
    response = render(request, "portal/mail_preview.html", {"subject": subject, "html": html, "plain": plain, "notes": notes})
    response["Content-Security-Policy"] = PREVIEW_CSP
    return response


# ------------------------------------------------------------------ e-mail settings
def _settings_shape():
    times = tuple((tasks.parse_time(o), o) for o in tasks.time_options())

    def pick(name, label, default):
        current = tasks.parse_time(db.get_setting(name, default)) or default
        extra = () if current in dict(times) else ((current, tasks.fmt_time(current)),)
        return Field(name, label, "select", choices=tuple(sorted(times + extra)), required=True)

    return (pick("tasks_default_time", "Default alert time", "09:00"),
            Field("tasks_followup_minutes", "Follow-up every N minutes (0 = never)", "int", low=0, high=1440, required=True),
            Field("tasks_followup_max", "Follow-ups per alert (0 = no limit)", "int", low=0, high=200, required=True),
            pick("tasks_quiet_from", "No follow-ups from", "23:00"),
            pick("tasks_quiet_to", "… until", "06:00"),
            Field("tasks_timezone", "Your time zone", required=True, max=64, help="Like Asia/Dhaka."),
            Field("tasks_digest_on", "Send the morning summary (one extra e-mail with your whole list)", "check"),
            pick("tasks_send_time", "Summary time", "08:00"),
            Field("tasks_weekends", "Send the summary on Saturday and Sunday too", "check"))


def _settings_row():
    def number(name, default):
        try:
            return int(float(db.get_setting(name, default) or default))
        except (ValueError, OverflowError):
            return default

    def at(name, default):
        return tasks.parse_time(db.get_setting(name, default)) or default

    return {"tasks_default_time": at("tasks_default_time", "09:00"),
            "tasks_followup_minutes": max(tasks.followup_minutes(), 0), "tasks_followup_max": number("tasks_followup_max", 10),
            "tasks_quiet_from": at("tasks_quiet_from", "23:00"), "tasks_quiet_to": at("tasks_quiet_to", "06:00"),
            "tasks_timezone": db.get_setting("tasks_timezone", "Asia/Dhaka") or "Asia/Dhaka",
            "tasks_digest_on": str(db.get_setting("tasks_digest_on", "false")).lower() == "true",
            "tasks_send_time": at("tasks_send_time", "08:00"),
            "tasks_weekends": str(db.get_setting("tasks_weekends", "false")).lower() == "true"}


@require_POST
def task_settings(request):
    db.clear_settings_cache()
    row = _settings_row()
    values, items, ok = editing.read_changes(_settings_shape(), row, request.POST)
    if ok and "tasks_timezone" in values:
        try:
            ZoneInfo(values["tasks_timezone"])
        except Exception:
            ok = False
            for item in items:
                if item["f"].name == "tasks_timezone":
                    item["error"] = "Time zone must look like Asia/Dhaka."
    if ok:
        import audit  # main project
        for key, value in values.items():
            text = ("true" if value else "false") if isinstance(value, bool) else str(value)
            db.set_setting(key, text)
            audit.log("changed", "settings", key, old=str(row[key]), new=text, detail=key)
        messages.success(request, "Saved." if values else "Nothing changed.")
        return HttpResponseRedirect(reverse("tasks") + "?tab=settings")
    return render(request, "portal/tasks.html", {
        "active": "tasks", "tab": "settings", "tabs": TABS, "items": items, "kpis": [],
        "now_text": tasks.local_now().strftime("%a %d %b, %I:%M %p"), "zone": str(tasks.local_tz()),
        "every": tasks.followup_minutes()}, status=400)


@require_POST
def task_send(request):
    """Look for due tasks now, and send their e-mails if this web app can send."""
    db.clear_settings_cache()
    back = HttpResponseRedirect(reverse("tasks") + "?tab=settings")
    if not ringbajob.sending.acquire(blocking=False):
        messages.info(request, "E-mails are already being sent. Wait a minute.")
        return back
    try:
        alerted, followed = tasks.run_alerts()
        found = f"{alerted} task(s) alerted, {followed} follow-up(s)."
        if not (alerted or followed):
            messages.info(request, "Nothing is due right now.")
            return back
        problem = mailguard.problem()
        if problem:
            messages.warning(request, f"{found} The e-mail is queued. {problem} The engine sends it on its next run.")
        else:
            result = mailer.process_outbox(max_seconds=40)
            messages.success(request, f"{found} {outbox_words(result)}")
    except Exception as e:
        messages.error(request, ringbajob.clip(f"Could not finish: {scrub(e)}"))
    finally:
        ringbajob.sending.release()
    return back


def outbox_words(result):
    names = (("sent", "sent"), ("dry_run", "test mode (not really sent)"), ("failed", "failed"), ("waiting", "waiting"),
             ("cancelled", "cancelled"), ("left", "left for later"), ("busy", "taken by another sender"))
    parts = [f"{result.get(key, 0)} {word}" for key, word in names if result.get(key)]
    return "E-mails: " + (", ".join(parts) if parts else "nothing to send") + "."
