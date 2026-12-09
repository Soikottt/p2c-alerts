"""Turns the main project's conversation history (v2_features.conversation) into what the page shows.

E-mails are shown as plain text on purpose: nothing inside an e-mail can ever run in your browser.
"""
import re
from html import unescape

from django.utils.html import strip_tags

import db  # main project
import v2_features  # main project

from . import display, labels

FIRST = 40                 # newest entries shown at first
MAX_BODY = 20000
_STATUS_TAIL = re.compile(r"\s*\[status: (\w+)\]\s*$")

KINDS = {"Email": ("out", "Sent e-mail"), "Reply": ("in", "Reply"), "Answer": ("in", "Answer"),
         "Note": ("note", "Team note"), "Cancelled": ("stat", "Cancelled"), "Status": ("stat", "Change")}


def _cut(value):
    text = str(value or "").replace("\r\n", "\n").strip()
    return text[:MAX_BODY] + ("\n\n… (shortened)" if len(text) > MAX_BODY else "")


def _made_by_the_archive(text, html):
    """True when the stored text is only the HTML with its tags cut out (that loses the line breaks)."""
    rough = re.sub(r"\s+\n", "\n", re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", "", html)))
    return text == re.sub(r"[ \t]+", " ", rough).strip()


def _plain(row):
    """The readable text of an archived e-mail."""
    text = (row.get("body_text") or "").replace("\r\n", "\n").strip()
    html = str(row.get("body_html") or "").replace("\r\n", "\n")
    # For an HTML-only e-mail the text is worked out again here, so paragraphs and entities (&amp; ...) read correctly.
    if html and (not text or "\n" not in text or _made_by_the_archive(text, html)):
        html = re.sub(r"(?is)<(script|style|head|title)\b.*?</\1\s*>", " ", html)
        html = re.sub(r"\s*\n\s*", " ", html)
        html = re.sub(r"(?i)<br\s*/?>|</(div|li|tr)>", "\n", html)
        html = re.sub(r"(?i)</(p|h[1-6]|ul|ol|table|blockquote)>", "\n\n", html)
        text = re.sub(r"[ \t\xa0]+", " ", unescape(strip_tags(html)))
        text = "\n".join(line.strip() for line in text.split("\n"))
        text = re.sub(r"\n{3,}", "\n\n", text)
    return _cut(text)


def _sent_mail(alert, tz):
    facts = [("To", display.text(alert.get("to_emails"))), ("CC", display.text(alert.get("cc_emails"))),
             ("Subject", display.text(alert.get("subject")))]
    if alert.get("sent_at"):
        facts.append(("Sent", display.when(db.to_dt(alert["sent_at"]), tz)))
    return {"facts": facts, "body": _cut(alert.get("body")), "error": alert.get("last_error") or ""}


def _received_mail(row, tz):
    facts = [("From", display.text(row.get("from_email"))), ("To", display.text(row.get("to_emails"))),
             ("CC", display.text(row.get("cc_emails"))), ("Subject", display.text(row.get("subject")))]
    return {"facts": facts, "body": _plain(row), "error": ""}


def _label(event, kind, counters):
    """(tone, big label, short note) of one entry. Entries are given oldest first so that 'First alert' and 'Reminder 2' count right."""
    what = event.get("event") or ""
    if what == "Email":
        if kind == "New alert":
            counters["alerts"] += 1
            return ("first", "FIRST E-MAIL", "the alert e-mail") if counters["alerts"] == 1 else ("first", "NEW ALERT E-MAIL", "a new alert in the same conversation")
        if "reminder" in kind:
            counters["reminders"] += 1
            return "reminder", f"REMINDER {counters['reminders']}", "nobody answered, so the app sent a reminder"
        if "pause ended" in kind:
            return "followup", "FOLLOW-UP", "the waiting time ended, so the app followed up"
        if "repeat" in kind:
            return "reminder", "REPEAT ALERT", "still no calls, so the app sent it again"
        return "first", kind.upper() or "E-MAIL", ""
    if what == "Answer":
        return "answer", "MANAGER ANSWERED", "chose an answer (button or portal)"
    if what == "Reply":
        return "reply", "MANAGER REPLIED BY E-MAIL", "replied to the alert e-mail"
    if what == "Note":
        return "note", "TEAM NOTE", "written by your team, no e-mail sent"
    if what == "Cancelled":
        return "stat", "CANCELLED", ""
    return "stat", (kind or "CHANGE").upper(), ""


def build(alert_id, tz, show_all=False):
    root, alerts, events = v2_features.conversation(alert_id)
    by_id = {int(a["id"]): a for a in alerts}
    shown = events if show_all else events[:FIRST]
    # number every entry from the oldest (1) to the newest, and name it, before the list is turned around for the page
    counters, labelled = {"alerts": 0, "reminders": 0}, {}
    for number, event in enumerate(reversed(events), 1):
        labelled[id(event)] = (number,) + _label(event, event.get("kind") or "", counters)
    totals = {"first": 0, "reminder": 0, "answer": 0, "reply": 0, "note": 0}
    for value in labelled.values():
        if value[1] in totals:
            totals[value[1]] += 1
    items = []
    for event in shown:
        kind = event.get("event") or ""
        css, fallback = KINDS.get(kind, ("stat", kind or "Activity"))
        text = str(event.get("text") or "").strip()
        status = None
        found = _STATUS_TAIL.search(text)
        if found:
            status = labels.team(found.group(1))
            text = text[:found.start()].rstrip()
        mail = None
        record = by_id.get(int(event.get("alert_id") or 0))
        if event.get("email"):
            mail = _received_mail(event["email"], tz)
            if event.get("kind") == "Incoming email":
                text = ""                       # the same words are in the full e-mail below
        elif kind == "Email" and record:
            mail = _sent_mail(record, tz)
            if record.get("status") == "failed":
                css = "failed"
        elif event.get("kind") == "Status change":          # "open → waiting" becomes "Open → Waiting"
            text = " → ".join(labels.team(part.strip())["label"] for part in text.split("→") if part.strip())
        step, tone, label, note = labelled[id(event)]
        sub = ""
        if mail and kind == "Email":
            sub = "To: " + display.text(by_id[int(event["alert_id"])].get("to_emails")) if record else ""
        items.append({
            "step": step, "tone": tone, "label": label, "note": note, "sub": sub,
            "css": css, "title": event.get("kind") or fallback, "who": event.get("who") or "",
            "when": display.when(event.get("when"), tz), "alert_id": event.get("alert_id"), "text": _cut(text),
            "status": status, "mail": mail, "open": False,
        })
    if items:                                   # the newest reply is the thing people came to read
        for item in items:
            if item["css"] == "in" and item["mail"]:
                item["open"] = True
                break
    emails = sum(1 for a in alerts if a.get("alert_type") != "alert_response")
    return {"root": root, "items": items, "total": len(events), "hidden": len(events) - len(shown), "emails": emails,
            "summary": [("first", totals["first"], "alert e-mail"), ("reminder", totals["reminder"], "reminder"),
                        ("answer", totals["answer"], "manager answer"), ("reply", totals["reply"], "manager e-mail reply"),
                        ("note", totals["note"], "team note")]}
