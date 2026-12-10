"""Blacklisted publishers.

The boss adds a publisher with a reason (note). Every portal (admin and managers) lists all blacklisted publishers with their
owner. If a blacklisted publisher still sends calls, the engine e-mails an immediate warning with the reason (rules.py).
The boss then decides: allow the publisher again (remove it from the list) or keep it paused and blacklisted.

The table is created the first time it is used (CREATE TABLE IF NOT EXISTS), so nothing has to be run by hand.
Who added or removed a publisher, and why, is also written to the audit log.
"""
import logging

import db

log = logging.getLogger("blacklist")
MAX_NOTE = 1000
_ready = False
_names = (0.0, [])


def ensure():
    global _ready
    if _ready:
        return
    db.x("""CREATE TABLE IF NOT EXISTS publisher_blacklist (
              id SERIAL PRIMARY KEY,
              publisher_id INTEGER NOT NULL UNIQUE REFERENCES publishers(id) ON DELETE CASCADE,
              note TEXT NOT NULL DEFAULT '',
              added_by TEXT,
              added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
              last_alert_at TIMESTAMPTZ)""")
    _ready = True


def _names_reset():
    global _names
    _names = (0.0, [])


def clean(text):
    return " ".join(str(text or "").replace("\x00", "").split())[:MAX_NOTE]


def _audit(action, publisher_id, who, detail):
    try:
        import audit
        audit.log(action, "publisher", publisher_id, detail=detail, who=who)
    except Exception:
        pass


def add(publisher_id, note, by):
    """-> (True, '') or (False, why). A note is required: the team must know why."""
    note = clean(note)
    if not note:
        return False, "Write the reason (note) first."
    ensure()
    if not db.q1("SELECT 1 AS x FROM publishers WHERE id=:i", i=int(publisher_id)):
        return False, "This publisher does not exist."
    row = db.q1("INSERT INTO publisher_blacklist (publisher_id, note, added_by, added_at) VALUES (:p,:n,:b,:t) "
                "ON CONFLICT (publisher_id) DO NOTHING RETURNING id", p=int(publisher_id), n=note, b=(by or "")[:120] or None, t=db.now_utc())
    if not row:
        return False, "This publisher is already blacklisted."
    _names_reset()
    _audit("publisher_blacklisted", publisher_id, by, note[:300])
    return True, ""


def remove(publisher_id, by, note=""):
    ensure()
    row = db.q1("DELETE FROM publisher_blacklist WHERE publisher_id=:p RETURNING note", p=int(publisher_id))
    if not row:
        return False
    _names_reset()
    _audit("publisher_unblacklisted", publisher_id, by, f"was: {row['note'][:200]}" + (f" | now: {clean(note)[:300]}" if clean(note) else ""))
    return True


def update_note(publisher_id, note, by):
    note = clean(note)
    if not note:
        return False
    ensure()
    db.x("UPDATE publisher_blacklist SET note=:n WHERE publisher_id=:p", n=note, p=int(publisher_id))
    _audit("publisher_blacklist_note", publisher_id, by, note[:300])
    return True


def rows():
    """Every blacklisted publisher: id, publisher_id, name, note, added_by, added_at, last_call (newest first)."""
    global _ready
    for attempt in (1, 2):
        try:
            ensure()
            return db.q("""SELECT b.id, b.publisher_id, p.name, p.manager_id, b.note, b.added_by, b.added_at, b.last_alert_at,
                                  (SELECT MAX(c.call_at) FROM calls c WHERE c.publisher_id = p.id) AS last_call
                           FROM publisher_blacklist b JOIN publishers p ON p.id = b.publisher_id
                           ORDER BY b.added_at DESC, b.id DESC""")
        except Exception as e:
            _ready = False                  # the table may be missing: make it again and try once more
            if attempt == 2:
                log.error("Blacklist not read: %s", type(e).__name__)
    return []


def names():
    """The names of all blacklisted publishers, longest first (the app paints them red). Cached for 30 seconds."""
    global _names
    import time
    if time.time() - _names[0] > 30:
        _names = (time.time(), sorted({r["name"] for r in rows() if r["name"]}, key=lambda n: (-len(n), n)))
    return _names[1]


def ids():
    return {r["publisher_id"] for r in rows()}
