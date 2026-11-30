"""Words and colours shown for the values stored in the database."""
import cases  # main project

TEAM = {
    "open": ("Open", "gray"), "follow_up": ("Answered", "info"), "pending": ("Pending", "warn"),
    "in_progress": ("In progress", "info"), "waiting": ("Waiting", "warn"), "done": ("Done", "ok"),
    "no_action": ("No action", "gray"),
}
EMAIL = {
    "sent": ("Sent", "ok"), "failed": ("Failed", "bad"), "pending": ("Waiting to send", "warn"),
    "retrying": ("Retrying", "warn"), "dry_run": ("Test only", "info"), "skipped": ("Not sent", "gray"),
}


def chip(label, colour="gray"):
    return {"label": label, "cls": colour}


def team(status):
    status = status or "open"
    label, colour = TEAM.get(status, (str(status).replace("_", " ").capitalize(), "gray"))
    return chip(label, colour)


def team_long(status):
    """The full wording of the Streamlit app, without the emoji in front."""
    text = cases.label(status)
    first, _, rest = text.partition(" ")
    return rest if rest and not first.isascii() else text


def team_options():
    return [(status, team_long(status)) for status in cases.STATUSES]


def email(status):
    label, colour = EMAIL.get(status or "", (str(status or "unknown").replace("_", " ").capitalize(), "gray"))
    return chip(label, colour)


def alert_type(value):
    text = str(value or "").replace("_", " ").strip()
    return (text[:1].upper() + text[1:]).replace("Did ", "DID ") if text else "-"
