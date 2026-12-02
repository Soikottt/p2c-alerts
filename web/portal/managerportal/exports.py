"""CSV and Excel downloads. They carry the same facts and columns as the screen and nothing else."""
import csv
import io

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font

from ..tables import safe_cell
from . import present

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _text(value):
    """Text that a spreadsheet will never run as a formula."""
    return ILLEGAL_CHARACTERS_RE.sub("", safe_cell(value))


def _file_name(report, ending):
    parts = ["p2c", report.key] + ([report.file_dates] if report.file_dates else [])
    return "_".join(parts) + "." + ending


def _rows(section, zone):
    """(rows for the file, True when the file had to be cut)."""
    if not section.total:
        return [], False
    raw = section.fetch(present.EXPORT_LIMIT, 0)
    kinds = [c.kind for c in section.columns]
    return [[present.plain(v, k, zone) for v, k in zip(row, kinds)] for row in raw], section.total > present.EXPORT_LIMIT


def _response(report, content_type, ending):
    response = HttpResponse(content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{_file_name(report, ending)}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


def csv_file(report, facts, zone):
    """Returns (response, number of data rows)."""
    response = _response(report, "text/csv; charset=utf-8", "csv")
    response.write("﻿")
    writer = csv.writer(response)
    count = 0
    for label, value in facts:
        writer.writerow([_text(label), _text(value)])
    for note in report.notes:
        writer.writerow(["Note", _text(note)])
    for section in report.sections:
        rows, cut = _rows(section, zone)
        writer.writerow([])
        writer.writerow([_text(section.title)])
        writer.writerow([_text(c.title) for c in section.columns])
        for row in rows:
            writer.writerow([_text(v) if isinstance(v, str) else v for v in row])
        if cut:
            writer.writerow([f"Note: only the first {present.EXPORT_LIMIT} rows are in this file. Choose a shorter period."])
        count += len(rows)
    return response, count


def xlsx_file(report, facts, zone):
    book = Workbook(write_only=True)
    book.properties.creator = "P2C manager portal"
    book.properties.lastModifiedBy = "P2C manager portal"
    book.properties.title = report.title
    about = book.create_sheet("About")
    about.column_dimensions["A"].width = 32
    about.column_dimensions["B"].width = 80
    bold = Font(bold=True)

    def cell(sheet, value, font=None, kind="text"):
        if isinstance(value, str):
            value = _text(value)
        c = WriteOnlyCell(sheet, value=value)
        if font:
            c.font = font
        if kind == "money" and value != "":
            c.number_format = '#,##0.00##'
        return c

    for label, value in facts:
        about.append([cell(about, label, bold), cell(about, str(value))])
    for note in report.notes:
        about.append([cell(about, "Note", bold), cell(about, note)])
    count = 0
    for section in report.sections:
        rows, cut = _rows(section, zone)
        sheet = book.create_sheet(section.title[:31])
        for i, column in enumerate(section.columns):
            sheet.column_dimensions[_letter(i)].width = 22 if column.kind in ("text", "time") else 14
        sheet.freeze_panes = "A2"
        sheet.append([cell(sheet, c.title, bold) for c in section.columns])
        for row in rows:
            sheet.append([cell(sheet, v, kind=c.kind) for v, c in zip(row, section.columns)])
        if cut:
            about.append([cell(about, "Note", bold), cell(
                about, f"Only the first {present.EXPORT_LIMIT} rows of '{section.title}' are in this file.")])
        count += len(rows)
    buffer = io.BytesIO()
    book.save(buffer)
    response = _response(report, XLSX, "xlsx")
    response.write(buffer.getvalue())
    return response, count


def _letter(index):
    from openpyxl.utils import get_column_letter
    return get_column_letter(index + 1)
