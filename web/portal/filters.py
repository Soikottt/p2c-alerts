"""The alert filters. They live in the web address (so a filtered list can be bookmarked) and have the same shape
as the saved views of the Streamlit app, so a view saved in one app works in the other."""
import json
from urllib.parse import urlencode

import cases  # main project
import workq  # main project

EMAIL_CHOICES = ("pending", "sent", "failed", "dry_run")
DAY_CHOICES = (1, 7, 30, 90)
SPECIAL_PEOPLE = ("Anyone", "Me", "Unassigned")


def clean_text(value, limit):
    return str(value or "").replace("\x00", "").strip()[:limit]


def clean(raw):
    """Any dictionary (from the address or from a saved view) -> a safe, complete filter dictionary."""
    raw = raw if isinstance(raw, dict) else {}
    result = dict(workq.DEFAULT_FILTERS)
    chosen = raw.get("case") or []
    if isinstance(chosen, str):
        chosen = [chosen]
    if not isinstance(chosen, (list, tuple)):
        chosen = []
    result["case"] = [s for s in cases.STATUSES if s in chosen]
    email = raw.get("email")
    result["email"] = email if email in EMAIL_CHOICES else ""
    person = raw.get("asg")
    result["asg"] = clean_text(person, 200) if isinstance(person, str) else ""
    result["asg"] = result["asg"] or "Anyone"
    result["ovd"] = bool(raw.get("ovd"))
    result["open_only"] = bool(raw.get("open_only"))
    try:
        days = int(raw.get("days") or 0)
    except (TypeError, ValueError, OverflowError):
        days = 0
    result["days"] = days if 0 <= days <= 36500 else 0
    return result


def from_query(data):
    """request.GET or request.POST -> (filters, search text)."""
    filters = clean({
        "case": data.getlist("case"), "email": data.get("email"), "asg": data.get("asg"),
        "ovd": data.get("ovd") == "1", "open_only": data.get("open") == "1", "days": data.get("days"),
    })
    return filters, clean_text(data.get("q"), 200)


def pairs(filters, search="", view=None, page=1):
    """The shortest list of address parts that describes these filters."""
    out = []
    if search:
        out.append(("q", search))
    out += [("case", s) for s in filters["case"]]
    if filters["email"]:
        out.append(("email", filters["email"]))
    if filters["asg"] != "Anyone":
        out.append(("asg", filters["asg"]))
    if filters["ovd"]:
        out.append(("ovd", "1"))
    if filters["open_only"]:
        out.append(("open", "1"))
    if filters["days"]:
        out.append(("days", str(filters["days"])))
    if view:
        out.append(("view", str(view)))
    if page and page > 1:
        out.append(("page", str(page)))
    return out


def query(filters, search="", view=None, page=1):
    """'?...' or '' when nothing is filtered."""
    text = urlencode(pairs(filters, search, view, page))
    return "?" + text if text else ""


def from_view(stored):
    try:
        return clean(json.loads(stored))
    except (TypeError, ValueError):
        return clean({})
