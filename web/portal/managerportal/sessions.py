"""A manager's login. Everything that matters is read from the database again on every request."""
from dataclasses import dataclass

from django.conf import settings
from django.middleware.csrf import rotate_token
from django.utils.crypto import constant_time_compare, salted_hmac

import db  # main project

from .. import bossowner
from . import guard, perms, schema, store

KEY = "p2c_manager"
SETUP_KEY = "p2c_manager_setup"
TOUCH_EVERY = 60          # seconds: how often "last seen" is written into the cookie


@dataclass(frozen=True)
class Publisher:
    id: int
    name: str             # already checked: never a buyer or target name
    status: str
    relation: str = "own"      # "own" = this manager's own publisher; "managed" = the boss owns it, the manager looks after it


@dataclass(frozen=True)
class Manager:
    account_id: int
    manager_id: int
    name: str
    email: str
    perms: frozenset
    publishers: tuple
    guard: object

    def has(self, permission):
        return permission in self.perms

    def has_any(self, *permissions):
        return any(p in self.perms for p in permissions)

    @property
    def scope(self):
        """The ids of the publishers this manager may see, as of this request."""
        return [p.id for p in self.publishers]

    def publisher(self, publisher_id):
        return next((p for p in self.publishers if p.id == publisher_id), None)


def fingerprint(password_hash):
    return salted_hmac("p2c.manager.login", password_hash or "", algorithm="sha256").hexdigest()


def account_row(account_id):
    return store.q1("SELECT a.*, m.name AS current_name, m.active AS manager_active FROM manager_accounts a "
                    "LEFT JOIN affiliate_managers m ON m.id = a.manager_id WHERE a.id=:i", i=account_id)


def permissions_of(account_id):
    return perms.effective(r["permission"] for r in
                           store.q("SELECT permission FROM manager_permissions WHERE account_id=:i", i=account_id))


def publishers_of(manager_id, checker):
    boss = bossowner.flagged()
    rows = _publishers_of(manager_id)
    return tuple(Publisher(r["id"], checker.publisher(r["id"], r["name"]), r["status"] or "",
                           "managed" if r["id"] in boss else r["relation"]) for r in rows)


def _publishers_of(manager_id):
    if schema.has_roles():
        rows = store.q("SELECT p.id, p.name, p.status, COALESCE(r.relation, 'own') AS relation FROM publisher_managers pm "
                       "JOIN publishers p ON p.id = pm.publisher_id "
                       "LEFT JOIN manager_publisher_roles r ON r.publisher_id = p.id AND r.manager_id = pm.manager_id "
                       "WHERE pm.manager_id=:m ORDER BY LOWER(p.name), p.id", m=manager_id)
    else:
        rows = store.q("SELECT p.id, p.name, p.status, 'own' AS relation FROM publisher_managers pm JOIN publishers p ON p.id = pm.publisher_id "
                       "WHERE pm.manager_id=:m ORDER BY LOWER(p.name), p.id", m=manager_id)
    return rows


from django.contrib import messages  # noqa: E402


def _now():
    return int(db.now_utc().timestamp())


def log_in(request, row):
    """A fresh session: whatever was in the cookie before (also an admin login) is thrown away."""
    request.session.flush()
    _forget_messages(request)
    now = _now()
    request.session[KEY] = {"id": row["id"], "sv": row["session_version"], "pv": row["perm_version"],
                            "fp": fingerprint(row["password_hash"]), "t0": now, "seen": now}
    request.session.set_expiry(settings.MANAGER_SESSION_SECONDS)
    rotate_token(request)


def log_in_as(request, row):
    """The admin looks at the portal as this manager. The admin's own login is kept in the cookie (see ../impersonate.py)."""
    from .. import impersonate, session as staff
    back = request.session.get(staff.KEY)
    if not isinstance(back, dict):
        return False
    request.session.flush()
    _forget_messages(request)
    now = _now()
    request.session[KEY] = {"id": row["id"], "sv": row["session_version"], "pv": row["perm_version"],
                            "fp": fingerprint(row["password_hash"]), "t0": now, "seen": now, "imp": 1}
    request.session[impersonate.BACK] = {"login": back, "kind": "manager"}
    request.session.set_expiry(settings.MANAGER_SESSION_SECONDS)
    rotate_token(request)
    return True


def _forget_messages(request):
    """Notes waiting for the previous user (an admin, say) are never shown to a manager."""
    try:
        list(messages.get_messages(request))
    except Exception:
        pass


def log_out(request):
    request.session.flush()
    _forget_messages(request)
    rotate_token(request)


def current(request):
    """The logged-in manager, or None. A login that is no longer valid is removed from the cookie."""
    data = request.session.get(KEY)
    if data is None:
        return None
    row = None
    now = _now()
    try:
        from .. import twofa
        fresh = (now - int(data["t0"]) < settings.MANAGER_SESSION_SECONDS
                 and int(data["t0"]) >= twofa.managers_valid_from()
                 and now - int(data["seen"]) < settings.MANAGER_IDLE_SECONDS)
        if fresh:
            row = account_row(int(data["id"]))
        valid = bool(row and row["active"] and row["manager_active"] and (row["password_hash"] or data.get("imp"))
                     and data["sv"] == row["session_version"]
                     and constant_time_compare(str(data["fp"]), fingerprint(row["password_hash"])))
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        from .. import impersonate
        if not impersonate.stop(request):        # an admin who was looking as this manager gets the admin login back
            request.session.flush()
        return None
    if data.get("pv") != row["perm_version"]:        # rights changed: a new cookie
        request.session.cycle_key()
        data = {**data, "pv": row["perm_version"]}
        request.session[KEY] = data
    if now - int(data["seen"]) >= TOUCH_EVERY:
        request.session[KEY] = {**data, "seen": now}
    return build(row)


def build(row):
    """The Manager object for an account row (also used by the admin pages, to count what is waiting)."""
    checker = guard.Guard()
    name = row["current_name"] or row["manager_name"]
    return Manager(row["id"], row["manager_id"], name, row["email"], permissions_of(row["id"]),
                   publishers_of(row["manager_id"], checker), checker)
