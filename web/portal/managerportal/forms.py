"""The admin-defined request fields: checking a definition, and checking what a manager typed.

Only these field types exist. A definition is plain data: it is never run, and never used to build SQL or HTML.
"""
import re
from datetime import date
from decimal import Decimal, InvalidOperation

TYPES = (("text", "Short text"), ("email", "E-mail address"), ("textarea", "Long text"), ("date", "Date"), ("integer", "Whole number"),
         ("decimal", "Number with decimals"), ("select", "Choice from a list"), ("checkbox", "Tick box"))
TYPE_NAMES = dict(TYPES)
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
MAX_FIELDS = 30
MAX_LABEL = 120
MAX_HELP = 300
MAX_OPTION = 120
LENGTHS = {"text": 200, "email": 200, "textarea": 2000}
EMAIL = re.compile(r"^[A-Za-z0-9._%+\-']{1,64}@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,24}$")
LENGTH_TOP = 2000
NUMBER_TOP = Decimal("1000000000000")
FORBIDDEN = ("<", ">", "{{", "{%")
PREFIX = "f_"


def text_value(value):
    return str(value or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n").strip()


def unsafe(text):
    return any(mark in text for mark in FORBIDDEN)


def _number(text, whole):
    text = text.replace(",", "")
    if whole:
        if not re.fullmatch(r"[+-]?[0-9]{1,13}", text):
            raise ValueError("Write a whole number.")
        number = Decimal(text)
    else:
        if not re.fullmatch(r"[+-]?([0-9]{1,13}(\.[0-9]{0,4})?|\.[0-9]{1,4})", text):
            raise ValueError("Write a number, with at most 4 digits after the point.")
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise ValueError("Write a number.") from None
    if abs(number) > NUMBER_TOP:
        raise ValueError("This number is too large.")
    return number


def key_from(label, taken):
    base = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:32] or "field"
    if not base[0].isalpha():
        base = "f_" + base
    key, n = base, 2
    while key in taken:
        key, n = f"{base}_{n}", n + 1
    return key


def clean_definition(rows):
    """rows: dicts with key, label, type, required, help, options (one per line), min, max, max_length.
    Returns (fields, problems). Rows without a label and without a key are ignored."""
    fields, problems, keys = [], [], set()
    used = [r for r in rows if text_value(r.get("label")) or text_value(r.get("key"))]
    if len(used) > MAX_FIELDS:
        return [], [f"A category can have at most {MAX_FIELDS} fields."]
    for number, row in enumerate(used, 1):
        label = " ".join(text_value(row.get("label")).split())
        kind = row.get("type") or "text"
        help_text = " ".join(text_value(row.get("help")).split())
        key = text_value(row.get("key"))
        where = f"Field {number}: "
        if not label:
            problems.append(where + "write a label.")
            continue
        if not key:
            key = key_from(label, keys | {text_value(r.get("key")) for r in used})
        field = {"key": key, "label": label, "type": kind, "required": bool(row.get("required")), "help": help_text}
        bad = ""
        if len(label) > MAX_LABEL or len(help_text) > MAX_HELP:
            bad = "the label or help text is too long."
        elif not KEY.match(key):
            bad = "the short name may use small letters, numbers and _ (and starts with a letter)."
        elif key in keys:
            bad = f"the short name “{key}” is used twice."
        elif kind not in TYPE_NAMES:
            bad = "choose a field type from the list."
        elif unsafe(label) or unsafe(help_text):
            bad = "the characters < > {{ {% are not allowed."
        elif kind == "select":
            options = []
            for line in text_value(row.get("options")).split("\n"):
                option = " ".join(line.split())
                if option and option not in options:
                    options.append(option)
            if not 2 <= len(options) <= 50:
                bad = "a choice list needs 2 to 50 different choices (one per line)."
            elif any(len(o) > MAX_OPTION or unsafe(o) for o in options):
                bad = "a choice is too long or contains < > {{ {%."
            field["options"] = options
        elif kind in ("integer", "decimal"):
            for edge in ("min", "max"):
                value = text_value(row.get(edge))
                if value:
                    try:
                        field[edge] = int(_number(value, True)) if kind == "integer" else str(_number(value, False))
                    except ValueError as e:
                        bad = f"{edge}: {e}"
            if not bad and "min" in field and "max" in field and Decimal(str(field["min"])) > Decimal(str(field["max"])):
                bad = "the smallest value is larger than the largest."
        elif kind in LENGTHS:
            value = text_value(row.get("max_length"))
            if value:
                if not value.isascii() or not value.isdigit() or not 1 <= int(value) <= LENGTH_TOP:
                    bad = f"the longest length must be 1 to {LENGTH_TOP}."
                else:
                    field["max_length"] = int(value)
        if bad:
            problems.append(where + bad)
            continue
        keys.add(key)
        fields.append(field)
    return fields, problems


def parse_value(field, raw):
    """The stored value for what was typed; raises ValueError with a sentence for the person."""
    kind = field["type"]
    if kind == "checkbox":
        ticked = raw in ("1", "on", "yes")
        if field.get("required") and not ticked:
            raise ValueError("Please tick this box.")
        return ticked
    value = text_value(raw)
    if not value:
        if field.get("required"):
            raise ValueError("This field is needed.")
        return None
    if kind in LENGTHS:
        if kind == "text":
            value = " ".join(value.split())
        if kind == "email":
            value = value.replace(" ", "")
            if not EMAIL.match(value):
                raise ValueError("Write one e-mail address, like name@company.com.")
            value = value.lower()
        top = field.get("max_length") or LENGTHS[kind]
        if len(value) > top:
            raise ValueError(f"At most {top} characters.")
        return value
    if kind == "date":
        try:
            day = date.fromisoformat(value)
        except ValueError:
            raise ValueError("Write a date as year-month-day.") from None
        if not date(2000, 1, 1) <= day <= date(2100, 12, 31):
            raise ValueError("This date is out of range.")
        return day.isoformat()
    if kind == "select":
        if value not in field.get("options", []):
            raise ValueError("Choose one of the listed answers.")
        return value
    number = _number(value, kind == "integer")
    if "min" in field and number < Decimal(str(field["min"])):
        raise ValueError(f"The smallest allowed value is {field['min']}.")
    if "max" in field and number > Decimal(str(field["max"])):
        raise ValueError(f"The largest allowed value is {field['max']}.")
    return int(number) if kind == "integer" else str(number)


def parse(fields, post):
    """(values, problems by key, general problem)."""
    values, problems = {}, {}
    known = {PREFIX + f["key"] for f in fields}
    extra = [name for name in post if name.startswith(PREFIX) and name not in known]
    general = "The form contains a field that does not belong to it. Start the request again." if extra else ""
    for field in fields:
        try:
            values[field["key"]] = parse_value(field, post.get(PREFIX + field["key"], ""))
        except ValueError as e:
            problems[field["key"]] = str(e)
            values[field["key"]] = None
    return values, problems, general


def shown(field, value):
    if field["type"] == "checkbox":
        return "Yes" if value else "No"
    return "-" if value is None or value == "" else str(value)


def typed(field, value):
    """A stored value as the text of a form box."""
    if field["type"] == "checkbox":
        return "1" if value else ""
    return "" if value is None else str(value)


def inputs(fields, texts, problems=None):
    """For the template: one entry per field with the text to show in its box."""
    problems = problems or {}
    return [{**f, "name": PREFIX + f["key"], "value": texts.get(f["key"], ""), "problem": problems.get(f["key"], ""),
             "length": f.get("max_length") or LENGTHS.get(f["type"])} for f in fields]
