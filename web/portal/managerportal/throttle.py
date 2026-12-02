"""Slows down password guessing. Wrong tries are counted in the database, so a restart does not reset them.

Limits: 5 wrong tries for one e-mail from one address in 15 minutes, 30 from one address in 15 minutes,
25 for one e-mail (from anywhere) in 1 hour. A correct password starts the e-mail counters again.
"""
from datetime import timedelta

from django.utils.crypto import salted_hmac

import db  # main project

from . import store

PAIR = (5, timedelta(minutes=15))
ADDRESS = (30, timedelta(minutes=15))
EMAIL = (25, timedelta(hours=1))
KEEP = timedelta(days=2)


def key(email):
    """Only a scrambled form of the typed e-mail is stored (people sometimes type a password into the wrong box)."""
    return salted_hmac("p2c.manager.throttle", (email or "").strip().lower(), algorithm="sha256").hexdigest()


def _wait(times, limit, now):
    count, window = limit
    if len(times) < count:
        return 0
    return max(1, int((times[count - 1] + window - now).total_seconds()) + 1)       # times: newest first


def reserve(email, address):
    """Call BEFORE checking a password. Returns (attempt id, 0) and counts the try, or (None, seconds to wait)."""
    now, k = db.now_utc(), key(email)
    with store.tx() as t:
        # one at a time per address and per e-mail, so many tries at the same moment cannot slip past the limit
        t.q("SELECT pg_advisory_xact_lock(hashtext(:a))", a="p2c-mgr-address:" + address)
        t.q("SELECT pg_advisory_xact_lock(hashtext(:a))", a="p2c-mgr-email:" + k)
        t.x("DELETE FROM manager_login_attempts WHERE at < :old", old=now - KEEP)

        def failed(where, window, limit, **params):
            rows = t.q(f"SELECT at FROM manager_login_attempts WHERE ok=FALSE AND at > :since AND {where} ORDER BY at DESC LIMIT :n",
                       since=now - window, n=limit, **params)
            return [db.to_dt(r["at"]) for r in rows]

        after_success = "id > COALESCE((SELECT MAX(id) FROM manager_login_attempts WHERE ok=TRUE AND email_key=:k{extra}), 0)"
        waits = (
            _wait(failed("email_key=:k AND address=:a AND " + after_success.format(extra=" AND address=:a"),
                         PAIR[1], PAIR[0], k=k, a=address), PAIR, now),
            _wait(failed("address=:a", ADDRESS[1], ADDRESS[0], a=address), ADDRESS, now),
            _wait(failed("email_key=:k AND " + after_success.format(extra=""), EMAIL[1], EMAIL[0], k=k), EMAIL, now),
        )
        if max(waits):
            return None, max(waits)
        row = t.q1("INSERT INTO manager_login_attempts (at, email_key, address, ok) VALUES (:at,:k,:a,FALSE) RETURNING id",
                   at=now, k=k, a=address)
        return row["id"], 0


def success(attempt_id):
    store.x("UPDATE manager_login_attempts SET ok=TRUE WHERE id=:i", i=attempt_id)
