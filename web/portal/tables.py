"""Pages for long tables, and CSV downloads."""
import csv

from django.http import HttpResponse

PER_PAGE = 50


def paginate(rows, number, per_page=PER_PAGE):
    total = len(rows)
    pages = max(1, (total + per_page - 1) // per_page)
    try:
        number = int(number)
    except (TypeError, ValueError):
        number = 1
    number = min(max(number, 1), pages)
    start = (number - 1) * per_page
    part = rows[start:start + per_page]
    return {"rows": part, "page": number, "pages": pages, "total": total,
            "first": start + 1 if part else 0, "last": start + len(part)}


def safe_cell(value):
    """A spreadsheet must never run text from an e-mail as a formula. Phone numbers stay as they are."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return text
    if text[0] in "=@\t\r":
        return "'" + text
    if text[0] in "+-" and not all(c.isdigit() or c in " ()-.+" for c in text):
        return "'" + text
    return text


def csv_response(filename, header, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.write("﻿")          # so Excel reads non-English letters correctly
    writer = csv.writer(response)
    writer.writerow(header)
    for row in rows:
        writer.writerow([safe_cell(v) for v in row])
    return response


# ------------------------------------------------------------------ one definition for the screen AND the CSV
CSV_LIMIT = 5000


def cell(text, url="", colour="", csv=None, num=False, bar=None):
    """One table cell. `csv` is the value for the download when it differs from the text on screen.
    `bar` (0 to 100) draws a usage bar next to the text."""
    text = "-" if text is None or text == "" else text
    words = str(text)
    if words.startswith("+") and words[1:].isdigit():
        num = True                                   # a phone number stays on one line
    return {"text": text, "url": url, "colour": colour, "num": num, "mail": "@" in words and len(words) < 40, "bar": None if bar is None else str(round(bar, 1)),
            "csv": ("" if text == "-" else text) if csv is None else csv}


def date_cell(value, tz, short):
    return cell(short(value, tz), csv=value.astimezone(tz).strftime("%Y-%m-%d %H:%M") if value else "", num=True)


class Listing:
    """columns: titles. fetch(limit, offset) -> raw rows. make(raw row) -> list of cells."""

    def __init__(self, name, columns, total, fetch, make, empty="Nothing to show."):
        self.name, self.columns, self.total, self.fetch, self.make, self.empty = name, columns, total, fetch, make, empty

    @classmethod
    def of(cls, name, columns, rows, make, empty="Nothing to show."):
        return cls(name, columns, len(rows), lambda limit, offset: rows[offset:offset + limit], make, empty)

    def csv(self):
        return csv_response(f"{self.name}.csv", self.columns,
                            ([c["csv"] for c in self.make(r)] for r in self.fetch(CSV_LIMIT, 0)))

    def show_all(self, request, key, limit=200):
        """For a page with several tables: the first `limit` rows without page links; ?download=<key> gives the CSV."""
        raw = self.fetch(limit, 0) if self.total else []
        rows = [[{**c, "label": title} for c, title in zip(self.make(r), self.columns)] for r in raw]
        query = request.GET.copy()
        query.pop("page", None)
        query["download"] = key
        page = {"page": 1, "pages": 1, "total": self.total, "first": 1 if rows else 0, "last": len(rows)}
        return {"columns": self.columns, "rows": rows, "page": page, "empty": self.empty, "previous_url": "", "next_url": "",
                "csv_url": request.path + "?" + query.urlencode(), "csv_cut": self.total > CSV_LIMIT, "csv_limit": CSV_LIMIT}

    def show(self, request):
        """The part of the page for ?page=N, with the links around it. Other address values are kept."""
        pages = max(1, (self.total + PER_PAGE - 1) // PER_PAGE)
        try:
            number = int(request.GET.get("page"))
        except (TypeError, ValueError):
            number = 1
        number = min(max(number, 1), pages)
        start = (number - 1) * PER_PAGE
        raw = self.fetch(PER_PAGE, start) if self.total else []
        rows = [[{**c, "label": title} for c, title in zip(self.make(r), self.columns)] for r in raw]

        def url(**changes):
            query = request.GET.copy()
            query.pop("download", None)
            query.pop("page", None)
            for key, value in changes.items():
                query[key] = value
            return request.path + ("?" + query.urlencode() if query else "")

        page = {"page": number, "pages": pages, "total": self.total, "first": start + 1 if rows else 0, "last": start + len(rows)}
        return {"columns": self.columns, "rows": rows, "page": page, "empty": self.empty,
                "previous_url": (url(page=number - 1) if number > 2 else url()) if number > 1 else "",
                "next_url": url(page=number + 1) if number < pages else "",
                "csv_url": url(download="1"), "csv_cut": self.total > CSV_LIMIT, "csv_limit": CSV_LIMIT}


def wants_csv(request):
    return request.GET.get("download") == "1"


def like(words):
    """Text for ILIKE where % and _ typed by a person mean themselves."""
    return "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
