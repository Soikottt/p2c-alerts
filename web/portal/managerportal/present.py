"""One description of a report, used for the screen, the CSV file and the Excel file."""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal

import db  # main project

from .. import reportdata
from . import prefs

PER_PAGE = 50
SCREEN_LIMIT = 500
EXPORT_LIMIT = 50000
MAX_DAYS = 400


@dataclass(frozen=True)
class Column:
    title: str
    kind: str = "text"        # text, int, money, time, day, bool


@dataclass
class Section:
    title: str                              # a fixed wording (also used as the Excel sheet name)
    columns: list
    total: int
    fetch: object                           # fetch(limit, offset) -> list of rows (lists of raw values)
    paged: bool = False
    empty: str = "Nothing to show."
    links: object = None                    # links(row number on screen) is not needed; a cell may be a Link


@dataclass(frozen=True)
class Link:
    text: str
    url: str
    urgent: bool = False                    # shown in red (an answer is still waiting)


def listed(title, columns, rows, empty="Nothing to show.", paged=False):
    return Section(title, columns, len(rows), lambda limit, offset: rows[offset:offset + limit], paged, empty)


@dataclass
class Report:
    key: str                                # fixed word: file name and audit
    title: str
    sections: list = field(default_factory=list)
    filters: list = field(default_factory=list)      # (label, value)
    period: str = ""
    latest_call: object = None              # datetime, None, or False = does not apply
    notes: list = field(default_factory=list)
    file_dates: str = ""


@dataclass(frozen=True)
class Period:
    name: str
    first: date
    last: date
    start: datetime
    end: datetime

    @property
    def words(self):
        days = str(self.first) if self.first == self.last else f"{self.first} to {self.last}"
        return f"{self.name}: {days}"


def read_period(values, default="Last 7 days"):
    """(Period, problem). A wrong choice falls back to the default and says why."""
    name = values.get("period") or default
    problem = ""
    if name not in reportdata.PRESETS:
        name, problem = default, "Choose a period from the list."
    first = last = None
    if name == "Custom range":
        try:
            first, last = date.fromisoformat(values.get("first", "")), date.fromisoformat(values.get("last", ""))
        except ValueError:
            problem = "Write both dates of your range."
        else:
            if first > last:
                problem = "The first day must not be after the last day."
            elif not date(2000, 1, 1) <= first <= date(2100, 1, 1) or (last - first) > timedelta(days=MAX_DAYS - 1):
                problem = f"A range can have at most {MAX_DAYS} days."
        if problem:
            name = default
    if name != "Custom range":
        first, last = reportdata.preset_range(name)
    start, end = reportdata.utc_bounds(first, last)
    return Period(name, first, last, start, end), problem


def stamp(value, zone):
    if value is None:
        return ""
    return db.to_dt(value).astimezone(zone).strftime("%Y-%m-%d %H:%M")


def when(value, zone):
    if value is None:
        return "-"
    return db.to_dt(value).astimezone(zone).strftime("%d %b %Y, %I:%M %p")


def screen(value, kind, zone):
    if isinstance(value, Link):
        return value.text
    if value is None or value == "":
        return "-"
    if kind == "money":
        amount = Decimal(str(value))
        digits = f"{abs(amount):,.4f}".rstrip("0")
        digits += "0" * max(0, 2 - len(digits.split(".")[1]))
        return ("-" if amount < 0 else "") + "$" + digits
    if kind == "int":
        return f"{int(value):,}"
    if kind == "time":
        return when(value, zone)
    if kind == "bool":
        return "Yes" if value else "No"
    return str(value)


def plain(value, kind, zone):
    """The value for a download file."""
    if isinstance(value, Link):
        value = value.text
    if value is None:
        return ""
    if kind == "money":
        return float(value)
    if kind == "int":
        return int(value)
    if kind == "time":
        return stamp(value, zone)
    if kind == "bool":
        return "Yes" if value else "No"
    return str(value)


def facts(report, zone, last_sync):
    """The lines every report shows above its numbers (and carries inside every download)."""
    now = db.now_utc()
    out = [("Report", report.title)]
    out.append(("Period", report.period or "Current state (no period)"))
    out.append(("Filters", "; ".join(f"{k}: {v}" for k, v in report.filters) or "None"))
    out.append(("Latest source data", when(last_sync, zone) if last_sync else "Unknown"))
    if report.latest_call is not False:
        out.append(("Latest call in this selection", when(report.latest_call, zone) if report.latest_call else "None"))
    out.append(("Report generated", when(now, zone)))
    zone_words = getattr(zone, "key", str(zone))
    if report.period and prefs.app_zone_name() != zone_words:
        zone_words += f" (days of a period are counted in {prefs.app_zone_name()})"
    out.append(("Time zone", zone_words))
    return out


def build(section, zone, request, number=1):
    """The part of one table that is shown on screen."""
    if section.paged:
        pages = max(1, (section.total + PER_PAGE - 1) // PER_PAGE)
        number = min(max(number, 1), pages)
        start = (number - 1) * PER_PAGE
        raw = section.fetch(PER_PAGE, start) if section.total else []
    else:
        pages, number, start = 1, 1, 0
        raw = section.fetch(SCREEN_LIMIT, 0) if section.total else []

    rows = [[{"label": c.title, "text": screen(v, c.kind, zone), "url": v.url if isinstance(v, Link) else "",
              "urgent": isinstance(v, Link) and v.urgent, "num": c.kind in ("int", "money", "time", "day")} for v, c in zip(row, section.columns)] for row in raw]

    def url(page):
        query = request.GET.copy()
        query.pop("download", None)
        query.pop("page", None)
        if page > 1:
            query["page"] = page
        return request.path + ("?" + query.urlencode() if query else "")

    return {"title": section.title, "columns": [c.title for c in section.columns], "rows": rows, "empty": section.empty,
            "total": section.total, "first": start + 1 if rows else 0, "last": start + len(rows),
            "cut": not section.paged and section.total > SCREEN_LIMIT,
            "page": {"page": number, "pages": pages},
            "previous_url": url(number - 1) if number > 1 else "", "next_url": url(number + 1) if number < pages else ""}
