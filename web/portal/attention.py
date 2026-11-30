"""What is waiting for the team: the same questions the Streamlit "Needs attention" page asks."""
import logging
import threading
import time
from datetime import timedelta

import db  # main project
import followups  # main project
import mailer  # main project

from . import followctl

log = logging.getLogger("portal")

SHOWN = 10
SHOWN_MINE = 5
_CACHE_SECONDS = 60
_cache = {"at": 0.0, "rows": None}
_lock = threading.Lock()


def clear_cache():
    with _lock:
        _cache.update(at=0.0, rows=None)


def overdue_followups(now):
    """Follow-ups whose date has passed. Working this out reads many rows, so the answer is kept for one minute
    (and thrown away as soon as somebody changes something in this app). None = it could not be worked out."""
    with _lock:
        if _cache["rows"] is not None and time.monotonic() - _cache["at"] < _CACHE_SECONDS:
            return _cache["rows"]
    try:
        rows = followctl.split(followups.upcoming(now), followctl.all_pauses(), now)[1]
    except Exception as e:
        log.error("Follow-up list could not be built: %s", type(e).__name__)
        return None
    with _lock:
        _cache.update(at=time.monotonic(), rows=rows)
    return rows


def health(now):
    row = db.q1("SELECT MAX(finished_at) AS t FROM sync_runs WHERE kind='live' AND status='ok'")
    last = db.to_dt(row["t"]) if row and row["t"] else None
    out = []
    if last is None:
        out.append(("Engine: never ran", "bad"))
    else:
        minutes = max(0, int((now - last).total_seconds() // 60))
        out.append((f"Engine OK · {minutes} min ago", "ok") if minutes <= 15 else (f"Engine late · {minutes} min", "bad"))
    out.append(("Ringba needs attention", "bad") if db.get_setting("numbers_last_error", "") else ("Ringba OK", "ok"))
    out.append(("Inbox needs attention", "bad") if db.get_setting("inbox_last_error", "") else ("Inbox OK", "ok"))
    out.append(("DRY RUN: no real e-mails", "warn") if mailer.is_dry_run() else ("Live sending", "ok"))
    return [{"label": label, "cls": cls} for label, cls in out]


def _counted(columns, rest, order, limit=SHOWN, **params):
    """(how many there are, the first few of them)."""
    rows = db.q(f"SELECT {columns}, COUNT(*) OVER () AS total {rest} ORDER BY {order} LIMIT {int(limit)}", **params)
    return (int(rows[0]["total"]) if rows else 0), rows


def failed_emails(now):
    return _counted("id, subject, to_emails, last_error, created_at",
                    "FROM alerts WHERE status='failed' AND created_at > :t", "id DESC", t=now - timedelta(days=7))


def new_replies(now):
    return _counted(
        "a.id, a.subject, MAX(n.created_at) AS last_reply, MAX(n.author) AS who",
        "FROM alert_notes n JOIN alerts a ON a.id=n.alert_id WHERE n.source='email' AND n.created_at > :t "
        "AND COALESCE(a.case_status,'open') IN ('open','follow_up','pending') GROUP BY a.id, a.subject",
        "MAX(n.created_at) DESC", t=now - timedelta(days=3))


def unanswered_did_alerts():
    return _counted(
        "id, subject, created_at, case_status",
        "FROM alerts WHERE alert_type IN ('did_inactive','did_new_no_calls') AND status='sent' "
        "AND COALESCE(case_status,'open') IN ('open','follow_up')", "id DESC")


def assigned_to(name):
    return _counted(
        "id, subject, due_at, case_status",
        "FROM alerts WHERE assigned_to=:m AND alert_type <> 'alert_response' "
        "AND COALESCE(case_status,'open') NOT IN ('done','no_action')", "due_at IS NULL, due_at, id DESC", limit=SHOWN_MINE, m=name)
