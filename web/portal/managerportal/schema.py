"""Are the portal tables installed? The web app never creates them: you run sql/stage10_apply.sql yourself."""
from . import store

VERSION = 1
_ready = False
_roles = False


def installed():
    global _ready
    if _ready:
        return True
    found = store.q1("SELECT to_regclass('manager_schema') IS NOT NULL AS there")
    if found and found["there"]:
        row = store.q1("SELECT MAX(version) AS v FROM manager_schema")
        _ready = bool(row and (row["v"] or 0) >= VERSION)
    return _ready


def has_roles():
    """True once sql/stage10_apply.sql 'Update 1' was run (own / boss-owned marking)."""
    global _roles
    if _roles:
        return True
    row = store.q1("SELECT to_regclass('manager_publisher_roles') IS NOT NULL AS there")
    _roles = bool(row and row["there"])
    return _roles


def forget():
    """Used by tests."""
    global _ready, _roles
    _ready = False
    _roles = False
