"""Why a DID was retired.

From 4 December 2026 every DID that changes from active to retired can carry a short reason (who wrote it, when, and where it
came from: the web app, an alert e-mail answer, or the automatic Ringba check). DIDs that were already retired before that day
can still get a reason written later on their DID page.

The table is created the first time it is used (CREATE TABLE IF NOT EXISTS), so nothing has to be run by hand. A problem here
never stops a DID from being retired: record() just returns False.
"""
import logging

import db

log = logging.getLogger("retire_notes")
EFFECTIVE_FROM = "2026-12-04"
MAX_NOTE = 1000
_ready = False


def ensure():
    global _ready
    if _ready:
        return
    db.x("""CREATE TABLE IF NOT EXISTS did_retire_notes (
              id SERIAL PRIMARY KEY,
              did_id INTEGER NOT NULL REFERENCES dids(id) ON DELETE CASCADE,
              note TEXT NOT NULL DEFAULT '',
              noted_by TEXT,
              source TEXT NOT NULL DEFAULT 'admin',
              noted_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
    db.x("CREATE INDEX IF NOT EXISTS did_retire_notes_did ON did_retire_notes (did_id, id)")
    _ready = True


def clean(text):
    return " ".join(str(text or "").replace("\x00", "").split())[:MAX_NOTE]


def record(did_id, note, by, source="admin"):
    """Save the reason of a retirement that just happened (an empty reason is saved too: it shows 'no reason written yet')."""
    global _ready
    for attempt in (1, 2):
        try:
            ensure()
            db.x("INSERT INTO did_retire_notes (did_id, note, noted_by, source, noted_at) VALUES (:d,:n,:b,:s,:t)",
                 d=int(did_id), n=clean(note), b=(by or "")[:120] or None, s=source, t=db.now_utc())
            return True
        except Exception as e:
            _ready = False                  # the table may have been removed: make it again and try once more
            if attempt == 2:
                log.error("Retire note not saved: %s", type(e).__name__)
    return False


def latest(did_id):
    try:
        ensure()
        return db.q1("SELECT note, noted_by, source, noted_at FROM did_retire_notes WHERE did_id=:d ORDER BY id DESC LIMIT 1", d=int(did_id))
    except Exception:
        return None


def retired_at(did_id, notes=None):
    """When the app saw this DID become retired: (time or None, short words saying where the time comes from).
    Newest of: the retire line written by the app, the audit trail, the date stamp of the automatic Ringba check."""
    try:
        ensure()
        row = db.q1("SELECT noted_at FROM did_retire_notes WHERE did_id=:d AND source <> 'edit' ORDER BY id DESC LIMIT 1", d=int(did_id))
        if row:
            return row["noted_at"], "saved by the app when it was retired"
        row = db.q1("SELECT at FROM audit_log WHERE did_id=:d AND (new_value='retired' OR action='did_auto_retired') "
                    "ORDER BY at DESC LIMIT 1", d=int(did_id))
        if row:
            return row["at"], "from the audit log"
    except Exception:
        pass
    import re
    found = re.search(r"\[auto-retired[^\]]*on (\d{4}-\d{2}-\d{2})\]", notes or "")
    if found:
        from datetime import datetime, timezone
        return datetime.strptime(found.group(1), "%Y-%m-%d").replace(tzinfo=timezone.utc), "date only, from the automatic Ringba check"
    return None, ""


def retired_map():
    """{did id: time} for every DID: the newest retire line, otherwise the newest audit entry. (Date stamps in old notes are not used here.)"""
    out = {}
    try:
        ensure()
        for r in db.q("SELECT did_id, MAX(at) AS t FROM audit_log WHERE did_id IS NOT NULL AND (new_value='retired' OR action='did_auto_retired') "
                      "GROUP BY did_id"):
            out[r["did_id"]] = r["t"]
        for r in db.q("SELECT DISTINCT ON (did_id) did_id, noted_at FROM did_retire_notes WHERE source <> 'edit' ORDER BY did_id, id DESC"):
            out[r["did_id"]] = r["noted_at"]
    except Exception:
        pass
    return out


def latest_map():
    """{did id: {note, noted_by, source, noted_at}} of the newest line of every DID that has one."""
    try:
        ensure()
        return {r["did_id"]: r for r in db.q("SELECT DISTINCT ON (did_id) did_id, note, noted_by, source, noted_at "
                                              "FROM did_retire_notes ORDER BY did_id, id DESC")}
    except Exception:
        return {}


def without_reason():
    """How many DIDs retired since 4 December 2026 are still retired and have no written reason."""
    try:
        ensure()
        return int((db.q1("SELECT COUNT(*) AS n FROM dids d WHERE d.status='retired' AND EXISTS (SELECT 1 FROM did_retire_notes n "
                          "WHERE n.did_id = d.id) AND COALESCE((SELECT n.note FROM did_retire_notes n WHERE n.did_id = d.id "
                          "ORDER BY n.id DESC LIMIT 1), '') = ''") or {}).get("n") or 0)
    except Exception:
        return 0
