"""Edit forms. One description of the fields is used to show a form, check it and save only what changed.

Every form also remembers what it showed ("was_..." hidden fields). So a field the person did not touch is never
written, and if somebody else (a colleague, Streamlit or the engine) changed a touched field in the meantime, nothing
is saved and the person is told. The audit trail gets the same entries the Streamlit app writes.
"""
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy.exc import IntegrityError

import alerts  # main project
import audit  # main project
import db  # main project
import ringba_client as rc  # main project

SPLIT = re.compile(r"[,;\s]+")


@dataclass(frozen=True)
class Field:
    name: str                       # the database column (and the name in the form)
    label: str
    kind: str = "text"              # text, area, emails, select, check, money, int, phone, levels
    help: str = ""
    choices: tuple = ()             # select: ((value, label), ...)
    required: bool = False
    max: int = 200
    low: int = 1
    high: int = 1000000000
    readonly: bool = False


def norm(value):
    """The way two form texts are compared."""
    return str(value if value is not None else "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()


def stored(field, value):
    """A database value as the text the form shows."""
    if field.kind == "check":
        return "1" if value else "0"
    if value is None:
        return ""
    if field.kind == "money":
        return f"{Decimal(str(value)):.2f}"
    return norm(value)


def phone(value):
    number = rc.normalize_phone(value)
    if not number or not 7 <= len(number) - 1 <= 15 or re.search(r"[^0-9+()\-. ]", value):
        raise ValueError("This is not a valid phone number.")
    return number


def levels(value):
    """'80, 100%' -> '80,100'. Empty means the usual 80,100."""
    out = set()
    for part in re.split(r"[,;]", value or ""):
        part = part.strip().rstrip("%").strip()
        if not part:
            continue
        if not (part.isascii() and part.isdigit() and 1 <= int(part) <= 1000):
            raise ValueError("Write whole numbers from 1 to 1000 with commas, for example 80,100.")
        out.add(int(part))
    return ",".join(str(n) for n in sorted(out)) or "80,100"


def parse(field, raw):
    """Form text -> the value for the database. Raises ValueError with a message for the person."""
    text = norm(raw)
    if field.kind == "check":
        return text == "1"
    if field.kind == "area":
        pass
    elif "\n" in text:
        raise ValueError("Use one line only.")
    if len(text) > field.max:
        raise ValueError(f"This is too long (at most {field.max} characters).")
    if not text:
        if field.required:
            raise ValueError("Please fill this in.")
        if field.kind == "levels":
            return levels("")
        return None
    if field.kind == "select":
        if text not in [value for value, _ in field.choices]:
            raise ValueError("Choose one from the list.")
        return text
    if field.kind == "emails":
        for token in SPLIT.split(text):
            if token and not alerts.EMAIL_RE.match(token):
                raise ValueError(f"“{token[:80]}” is not a valid e-mail address.")
        return text
    if field.kind == "int":
        if not (text.isascii() and text.isdigit() and len(text) <= 10 and field.low <= int(text) <= field.high):
            raise ValueError(f"Write a whole number from {field.low} to {field.high}.")
        return int(text)
    if field.kind == "money":
        try:
            number = Decimal(text) if re.fullmatch(r"[0-9]{1,8}(\.[0-9]{1,2})?", text) else None
        except InvalidOperation:
            number = None
        if number is None:
            raise ValueError("Write an amount like 12.50 (no letters, no minus).")
        return number
    if field.kind == "phone":
        return phone(text)
    if field.kind == "levels":
        return levels(text)
    return text


def blank(fields, values=None):
    """The form for a new row. `values`: suggested texts."""
    values = values or {}
    return [{"f": f, "value": values.get(f.name, ""), "was": None, "error": ""} for f in fields]


def current(fields, row):
    """The form for an existing row."""
    return [{"f": f, "value": stored(f, row.get(f.name)), "was": stored(f, row.get(f.name)), "error": ""} for f in fields]


def read_new(fields, post):
    """-> (values for INSERT, form items, ok)"""
    values, items, ok = {}, [], True
    for f in fields:
        raw = norm(post.get(f.name, "0" if f.kind == "check" else ""))
        item = {"f": f, "value": raw, "was": None, "error": ""}
        try:
            values[f.name] = parse(f, raw)
        except ValueError as e:
            item["error"], ok = str(e), False
        items.append(item)
    return values, items, ok


def read_changes(fields, row, post):
    """-> (values for UPDATE, form items, ok). Only fields the person changed are in the values."""
    values, items, ok = {}, [], True
    for f in fields:
        now = stored(f, row.get(f.name))
        was = post.get("was_" + f.name)
        was = now if was is None else norm(was)
        if f.readonly:
            items.append({"f": f, "value": now, "was": now, "error": ""})
            continue
        new = norm(post.get(f.name, "0" if f.kind == "check" else was))
        item = {"f": f, "value": new, "was": was, "error": ""}
        items.append(item)
        if new == was or new == now:
            continue
        if now != was:
            item["error"], ok = (f"Somebody else changed this while the page was open (it is now “{_shown(f, now)}”). "
                                 "Check it and save again.", False)
            item["was"] = now              # saving again is then a deliberate choice
            continue
        try:
            value = parse(f, new)
        except ValueError as e:
            item["error"], ok = str(e), False
            continue
        if stored(f, value) != now:
            values[f.name] = value
    return values, items, ok


def _shown(f, text):
    if f.kind == "check":
        return "ticked" if text == "1" else "not ticked"
    if f.kind == "select":
        return dict(f.choices).get(text, text) or "empty"
    return text[:60] or "empty"


def _taken(items, error):
    """A 'this already exists' answer from the database, put on the right field."""
    text = str(getattr(error, "orig", error)).lower()
    for item in items:
        if f"({item['f'].name})" in text or f"_{item['f'].name}_key" in text:
            item["error"] = "That value already exists."
            return
    items[0]["error"] = "That value already exists, or it is not allowed."


def update(table, pk, values, row, items, did_id=None, key="id"):
    """Save the changed values. Returns False (with a message on the field) if the database refuses them."""
    if not values:
        return True
    sets = ", ".join(f"{column}=:v_{column}" for column in values)           # column names come from Field, never from the person
    try:
        db.x(f"UPDATE {table} SET {sets} WHERE {key}=:pk", pk=pk, **{f"v_{k}": v for k, v in values.items()})
    except IntegrityError as e:
        _taken(items, e)
        return False
    for column, value in values.items():
        audit.log("changed", table, pk, did_id=did_id, old=str(row.get(column))[:200], new=str(value)[:200], detail=column)
    return True


def insert(table, values, items, label, extra=None):
    """Add one row. Returns its id, or None if the database refuses it."""
    everything = {**values, **(extra or {})}
    columns = list(everything)
    try:
        rows = db.q(f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(':' + c for c in columns)}) RETURNING id",
                    **everything)
    except IntegrityError as e:
        _taken(items, e)
        return None
    shown = {k: v for k, v in values.items() if v not in (None, "")}
    audit.log("added", table, label, new=json.dumps(shown, default=str)[:500])
    return rows[0]["id"]
