"""Are the portal tables installed? The web app never creates them: you run sql/stage10_apply.sql yourself."""
from . import store

VERSION = 1
_ready = False


def installed():
    global _ready
    if _ready:
        return True
    found = store.q1("SELECT to_regclass('manager_schema') IS NOT NULL AS there")
    if found and found["there"]:
        row = store.q1("SELECT MAX(version) AS v FROM manager_schema")
        _ready = bool(row and (row["v"] or 0) >= VERSION)
    return _ready


def forget():
    """Used by tests."""
    global _ready
    _ready = False
