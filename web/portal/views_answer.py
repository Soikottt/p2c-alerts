"""The page behind the answer buttons in alert e-mails: https://your-app/?a=SECRET

No login is needed (the manager clicks a link in an e-mail). Opening the page changes nothing, because mail programs
open links by themselves to check them. Only the "Confirm" button saves. The saving itself is the main project's
actions.py, the same code the Streamlit page uses.
"""
import logging
import re

from django.shortcuts import render
from django.views.decorators.debug import sensitive_post_parameters

import actions  # main project
import alerts  # main project

from . import actor, attention

log = logging.getLogger("portal")

_TOKEN = re.compile(r"[A-Za-z0-9_-]{1,100}")
_PERSON = re.compile(r"[A-Za-z0-9_-]{1,600}")
_SIGNATURE = re.compile(r"[0-9a-f]{1,64}")
# Characters that would break the "Name <email>" form (the copy e-mail to the person is addressed from it)
_NOT_IN_NAMES = re.compile(r"[<>()\[\]{}\",;:\\@\x00-\x1f\x7f]+")

MAX_NAME, MAX_EMAIL, MAX_NOTE = 100, 200, 2000

NOT_VALID = "This link is not valid or has expired."
NOT_READY = "The system is not ready yet. Please try again in a minute."


def _page(request, status=200, **context):
    context["again"] = request.get_full_path()
    return render(request, "portal/answer.html", context, status=status)


def _known(token, request):
    """'Name <email>' from a personal link, else None (then the page asks)."""
    r, s = request.GET.get("r", ""), request.GET.get("s", "")
    if not (_PERSON.fullmatch(r) and _SIGNATURE.fullmatch(s)):
        return None
    return actions.identity(token, r, s)


def _already(row):
    by = f" by {row['responded_by']}" if row["responded_by"] else ""
    return f"This alert was already answered: {row['response_label']}{by}. Nothing more to do."


def _is_mine(row, who):
    """True if the saved answer is the one this person just sent (double click, or the page was sent twice)."""
    saved, wanted = row["response_label"] or "", row["label"] or ""
    same = saved == wanted or (row["effect"] == "snooze_custom" and saved.startswith(f"{wanted} ("))
    return same and (row["responded_by"] or "") == who


def _clean(value, limit):
    return (value or "").replace("\x00", "").strip()[:limit]


def _days(value, fallback):
    """The typed number of days (1-365), None if it is not such a number."""
    value = (value or "").strip()
    if not value:
        return fallback
    if not re.fullmatch(r"[0-9]{1,3}", value):
        return None
    number = int(value)
    return number if 1 <= number <= 365 else None


@sensitive_post_parameters()
def answer(request):
    token = request.GET.get("a", "")
    if not _TOKEN.fullmatch(token):
        return _page(request, 404, error=NOT_VALID)
    try:
        row = actions.lookup(token)
        if not row:
            return _page(request, 404, error=NOT_VALID)
        known = _known(token, request)
    except Exception as e:
        log.error("Answer page could not read the database: %s", type(e).__name__)
        return _page(request, 503, error=NOT_READY, retry=True)

    if request.method != "POST":
        if row["response_label"]:
            return _page(request, info=_already(row))
        return _form(request, row, known)

    name = " ".join(_NOT_IN_NAMES.sub(" ", _clean(request.POST.get("name"), MAX_NAME)).split())
    mail = _clean(request.POST.get("email"), MAX_EMAIL).lower()
    note = _clean(request.POST.get("note"), MAX_NOTE).replace("\r\n", "\n")
    typed = {"name": _clean(request.POST.get("name"), MAX_NAME), "email": _clean(request.POST.get("email"), MAX_EMAIL),
             "note": note, "days": request.POST.get("days", "")[:10]}
    if known:
        who = known
    elif name and alerts.EMAIL_RE.match(mail) and not re.search(r"[<>\"]", mail):
        who = f"{name} <{mail}>"
    else:
        if row["response_label"]:
            return _page(request, info=_already(row))
        return _form(request, row, known, typed, "Please type your name and a valid e-mail address, then confirm again.")

    if row["response_label"]:
        if _is_mine(row, who):
            return _page(request, success=_thanks(row["response_label"]))
        return _page(request, info=_already(row))

    days = None
    if row["effect"] == "snooze_custom":
        days = _days(request.POST.get("days"), _suggested(row))
        if days is None:
            return _form(request, row, known, typed, "Type a number of days from 1 to 365.")

    marker = actor.set_actor(who)                      # the audit trail shows who answered
    try:
        result = actions.respond(token, who, note, days)
    except Exception as e:
        log.error("Answer page could not save: %s", type(e).__name__)
        return _after_failure(request, token, who)
    finally:
        actor.reset_actor(marker)
        attention.clear_cache()

    if result["ok"]:
        return _page(request, success=result["msg"])
    try:
        row = actions.lookup(token)
    except Exception:
        row = None
    if row and row["response_label"] and _is_mine(row, who):          # two clicks arrived at the same moment
        return _page(request, success=_thanks(row["response_label"]))
    return _page(request, info=result["msg"])


def _thanks(label):
    return f"Thank you. Your answer '{label}' is saved."


def _after_failure(request, token, who):
    """Saving broke part of the way. Say truthfully whether the answer is in the database."""
    try:
        row = actions.lookup(token)
    except Exception:
        return _page(request, 503, error="The connection broke while saving. Open the link in the e-mail again "
                                         "in a minute: it will show whether your answer was saved.", retry=True)
    if row and row["response_label"] and (row["responded_by"] or "") == who:
        return _page(request, 503, error=f"Your answer '{row['response_label']}' was saved, but the app could not finish "
                                         "every step after it. Please tell your team.")
    return _page(request, 503, error=NOT_READY, retry=True)


def _suggested(row):
    return min(max(int(row["effect_days"] or 7), 1), 365)


def _form(request, row, known, typed=None, problem=""):
    typed = typed or {}
    custom = row["effect"] == "snooze_custom"
    return _page(request, 400 if problem else 200, form=True, row=row, known=known, problem=problem, typed=typed,
                 custom=custom, days=typed.get("days") or (_suggested(row) if custom else ""))
