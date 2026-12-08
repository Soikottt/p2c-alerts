"""What is waiting for an answer. Two things count as "pending" for an affiliate manager:
  1. an alert (last 30 days) of their publishers that nobody has answered yet,
  2. a request where the admin asked for more information ("Needs information").
The admin sees the same numbers for every manager. Read only: nothing here changes data."""
import logging
import threading
import time
from datetime import timedelta

import db  # main project

from . import data, notices, schema, sessions, store, workflow

log = logging.getLogger("portal")
WINDOW_DAYS = 30
_TTL = 30                                   # seconds the admin numbers are kept (many managers = many queries)
_cache = {"at": 0.0, "value": None}
_lock = threading.Lock()


def clear_cache():
    with _lock:
        _cache.update(at=0.0, value=None)


def for_manager(manager):
    """{'alerts': n, 'info': n, 'total': n} for one signed-in manager."""
    now = db.now_utc()
    alerts = 0
    if data.alert_types(manager):
        alerts = data.count_alerts(manager, now - timedelta(days=WINDOW_DAYS), now + timedelta(days=1))["waiting"] or 0
    info = workflow.manager_counts(manager)["needs_info"] if manager.has("requests_view") else 0
    return {"alerts": alerts, "info": info, "total": alerts + info}


def waiting_alerts(manager, limit=50):
    """The alerts counted in for_manager()['alerts'], newest first: (rows, how many in total). The bell counts them, so the
    notifications page lists them."""
    if not data.alert_types(manager):
        return [], 0
    now = db.now_utc()
    rows = data.alerts(manager, now - timedelta(days=WINDOW_DAYS), now + timedelta(days=1), limit=1000)
    waiting = [r for r in rows if r["responded_at"] is None and (r["case_status"] or "open") not in ("done", "no_action")]
    return waiting[:limit], len(waiting)


def _safe_for_manager(manager):
    try:
        return for_manager(manager)
    except Exception as e:                    # a red number must never break a page
        log.error("Pending numbers could not be read: %s", type(e).__name__)
        return {"alerts": 0, "info": 0, "total": 0}


def for_manager_page(manager):
    return _safe_for_manager(manager)


def _accounts():
    return store.q("SELECT a.*, m.name AS current_name, m.active AS manager_active FROM manager_accounts a "
                   "LEFT JOIN affiliate_managers m ON m.id = a.manager_id WHERE a.active AND m.active "
                   "ORDER BY LOWER(m.name), a.id")


def _waiting_for_admin():
    """Requests per account that wait for the admin (new or answered)."""
    rows = store.q("SELECT account_id, COUNT(*) AS n FROM manager_requests WHERE status='submitted' GROUP BY account_id")
    return {r["account_id"]: r["n"] for r in rows}


def admin_overview(force=False):
    """One line per active manager login + totals. Kept for 30 seconds."""
    with _lock:
        if not force and _cache["value"] is not None and time.monotonic() - _cache["at"] < _TTL:
            return _cache["value"]
    rows, mine = [], _waiting_for_admin()
    for acc in _accounts():
        manager = sessions.build(acc)
        got = for_manager(manager)
        rows.append({"id": acc["id"], "name": manager.name, "email": acc["email"], "alerts": got["alerts"], "info": got["info"],
                     "total": got["total"], "for_admin": mine.get(acc["id"], 0), "has_password": bool(acc["password_hash"]),
                     "alert_rights": bool(data.alert_types(manager))})
    value = {"rows": rows, "total": sum(r["total"] for r in rows), "managers": sum(1 for r in rows if r["total"]),
             "for_admin": sum(r["for_admin"] for r in rows)}
    with _lock:
        _cache.update(at=time.monotonic(), value=value)
    return value


def admin_numbers():
    """For the top banner and the bell of the admin. Never raises."""
    try:
        if not schema.installed():
            return {"unread": 0, "waiting": 0, "managers": 0, "pending": 0}
        view = admin_overview()
        return {"unread": notices.unread_for_admin(), "waiting": view["for_admin"], "managers": view["managers"],
                "pending": view["total"]}
    except Exception as e:
        log.error("Admin pending numbers could not be read: %s", type(e).__name__)
        return {"unread": 0, "waiting": 0, "managers": 0, "pending": 0}
