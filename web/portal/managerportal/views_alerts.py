"""A manager answers an alert inside the portal. It is saved exactly like an answer clicked in the alert e-mail (the same
actions.respond), so the admin gets the same e-mail and the first answer wins, from either place."""
import re
import secrets

from django.views.decorators.http import require_http_methods

import actions  # main project
import db  # main project

from .. import actor, attention
from . import data, gate, pages, paudit

EFFECT_TEXT = {"record": "Only records your answer.", "snooze": "Pauses this alert for {days}.",
               "snooze_custom": "Pauses this alert for the number of days you type.", "retire_did": "Marks this DID as retired."}
NOTE_MAX = 2000


def _token(alert_id, option):
    """The secret of this option of this alert, the same one the e-mail button uses. Made now if the e-mail had none."""
    found = db.q1("SELECT token FROM alert_actions WHERE alert_id=:a AND label=:l ORDER BY created_at LIMIT 1", a=alert_id, l=option["label"])
    if found:
        return found["token"]
    token = secrets.token_urlsafe(16)
    db.x("INSERT INTO alert_actions (token, alert_id, label, effect, effect_days, created_at) VALUES (:t,:a,:l,:e,:d,:n)",
         t=token, a=alert_id, l=option["label"], e=option["effect"] or "record", d=option["effect_days"], n=db.now_utc())
    return token


def _days(text, fallback):
    text = (text or "").strip()
    if not text:
        return fallback
    if not re.fullmatch(r"[0-9]{1,3}", text) or not 1 <= int(text) <= 365:
        return None
    return int(text)


@gate.needs("email_alerts", "did_alerts")
@require_http_methods(["GET", "HEAD", "POST"])
def alert_answer(request, alert_id):
    manager = request.manager
    row = data.alert_one(manager, alert_id)
    if not row:
        return gate.plain_page(request, "Page not found", "This alert does not exist or is not about one of your publishers.", 404)
    types = data.alert_types(manager)
    options = [dict(o) for o in actions.defs_for(row["alert_type"])]
    for o in options:
        o["text"] = EFFECT_TEXT.get(o["effect"] or "record", "").format(days=f"{o['effect_days'] or 7} day" + ("" if (o["effect_days"] or 7) == 1 else "s"))
    who = f"{manager.name} <{manager.email}>"
    publisher = manager.publisher(row["publisher_id"])
    context = {"alert": row, "kind": types.get(row["alert_type"], "Alert"), "publisher_name": publisher.name if publisher else "-",
               "options": options, "has_custom": any(o["effect"] == "snooze_custom" for o in options), "answered": bool(row["response_label"]), "note": "", "days": 7}
    custom = next((o for o in options if o["effect"] == "snooze_custom"), None)
    if custom and custom["effect_days"]:
        context["days"] = custom["effect_days"]
    if request.method != "POST":
        return pages.show(request, "manager/alert_answer.html", "email_alerts", context)

    chosen = next((o for o in options if o["label"] == request.POST.get("option")), None)
    note = " ".join((request.POST.get("note") or "").replace("\x00", "").split())[:NOTE_MAX]
    context["note"] = note
    if row["response_label"]:
        same = (row["responded_by"] or "") == who and (row["response_label"] == (chosen or {}).get("label") or
                                                        row["response_label"].startswith(f"{(chosen or {}).get('label')} ("))
        context["info"] = ("Thank you. This answer is already saved." if same else
                           f"This alert was already answered: {row['response_label']}"
                           f"{' by ' + row['responded_by'] if row['responded_by'] else ''}.")
        return pages.show(request, "manager/alert_answer.html", "email_alerts", context)
    if not chosen:
        context["problem"] = "Choose one answer."
        return pages.show(request, "manager/alert_answer.html", "email_alerts", context, 400)
    days = None
    if chosen["effect"] == "snooze_custom":
        days = _days(request.POST.get("days"), chosen["effect_days"] or 7)
        context["days"] = request.POST.get("days", "")[:5]
        if days is None:
            context["problem"] = "Type a number of days from 1 to 365."
            return pages.show(request, "manager/alert_answer.html", "email_alerts", context, 400)

    marker = actor.set_actor(who)
    try:
        result = actions.respond(_token(alert_id, chosen), who, note, days)
    finally:
        actor.reset_actor(marker)
    attention.clear_cache()
    if result["ok"]:
        paudit.note("alert_answer", "manager", manager.email, account_id=manager.account_id, target=f"A{alert_id}",
                    detail=chosen["label"], address=pages.address(request))
        context.update(success="Thank you. Your answer was saved and the team was notified.", answered=True)
        context["alert"] = {**row, "response_label": chosen["label"], "responded_by": who}
    else:
        context["info"] = result["msg"]
    return pages.show(request, "manager/alert_answer.html", "email_alerts", context)
