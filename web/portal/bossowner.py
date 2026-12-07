"""Who really owns a publisher: the boss, or the affiliate manager.

A publisher the boss owns still has an affiliate manager who looks after it for the boss ("manages for the boss"). The mark is
saved per PUBLISHER here, so it can be set before any manager is assigned. Nothing has to be run by hand: the small table is made
the first time it is needed (CREATE TABLE IF NOT EXISTS). A publisher counts as boss-owned when it is marked here OR when an
account form already says "the boss owns it" for one of its managers (Update 1).
"""
import db  # main project

_ready = False


def ensure():
    global _ready
    if _ready:
        return
    db.x("""CREATE TABLE IF NOT EXISTS publisher_boss_owned (
              publisher_id INTEGER PRIMARY KEY REFERENCES publishers(id) ON DELETE CASCADE,
              set_by TEXT, set_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
    _ready = True


def _roles_table():
    return bool((db.q1("SELECT to_regclass('manager_publisher_roles') IS NOT NULL AS there") or {}).get("there"))


def flagged():
    """Publishers marked 'the boss owns it' on the Publishers pages."""
    global _ready
    try:
        ensure()
        return {r["publisher_id"] for r in db.q("SELECT publisher_id FROM publisher_boss_owned")}
    except Exception:
        _ready = False
        return set()


def boss_ids():
    """Every boss-owned publisher: marked here, or marked 'managed for the boss' on a manager account."""
    ids = flagged()
    try:
        if _roles_table():
            ids |= {r["publisher_id"] for r in db.q("SELECT publisher_id FROM manager_publisher_roles WHERE relation='managed'")}
    except Exception:
        pass
    return ids


def mark(publisher_ids, boss, by):
    """Mark (boss=True) or un-mark publishers. Returns the ids whose owner really changed. Also clears 'managed for the boss'
    on manager accounts when un-marking, so the two ways of saying it never disagree."""
    ensure()
    before = boss_ids()
    changed = []
    for p in sorted(set(publisher_ids)):
        if boss:
            db.x("INSERT INTO publisher_boss_owned (publisher_id, set_by, set_at) VALUES (:p,:b,:t) ON CONFLICT (publisher_id) DO NOTHING",
                 p=p, b=(by or "")[:120] or None, t=db.now_utc())
        else:
            db.x("DELETE FROM publisher_boss_owned WHERE publisher_id=:p", p=p)
            if _roles_table():
                db.x("DELETE FROM manager_publisher_roles WHERE publisher_id=:p AND relation='managed'", p=p)
        if (p in before) != boss:
            changed.append(p)
    return changed
