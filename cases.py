"""Follow-up notes and status for every alert (open / follow-up / done). Nothing is ever deleted: this is your history."""
import db

# What the team has done about an alert. 'follow_up' is set automatically when an affiliate manager answers.
STATUSES = ["open", "follow_up", "pending", "in_progress", "waiting", "done", "no_action"]
STATUS_LABEL = {
    "open": "🆕 Open (no answer yet)",
    "follow_up": "💬 Answered - needs action",
    "pending": "⏳ Pending (work not started)",
    "in_progress": "🔧 In progress",
    "waiting": "🕒 Waiting for publisher / AM",
    "done": "✅ Done (action completed)",
    "no_action": "🚫 No action needed",
}
LABEL_STATUS = {v: k for k, v in STATUS_LABEL.items()}


def label(status):
    return STATUS_LABEL.get(status or "open", str(status))


def add_note(alert_id, source, author, text, status=None):
    """source: 'answer' (button on the email page), 'email' (a reply), 'team' (written in the app)."""
    now = db.now_utc()
    clean_text = (text or "").strip()
    clean_author = (author or "").strip() or None
    db.x("INSERT INTO alert_notes (alert_id, source, author, text, status_after, created_at) VALUES (:a,:s,:w,:t,:st,:n)",
         a=alert_id, s=source, w=clean_author, t=clean_text, st=status, n=now)
    try:
        import audit
        audit.log("note_added", "alert", alert_id, alert_id=alert_id, detail=f"{source}: {clean_text[:300]}", who=clean_author)
    except Exception:
        pass
    if status:
        set_status(alert_id, status, now)


def set_status(alert_id, status, now=None):
    if status in STATUSES:
        before = db.q1("SELECT case_status FROM alerts WHERE id=:i", i=alert_id)
        old = (before or {}).get("case_status") or "open"
        db.x("UPDATE alerts SET case_status=:s, case_updated_at=:n WHERE id=:i", s=status, n=now or db.now_utc(), i=alert_id)
        if old != status:
            try:
                import audit
                audit.log("status_change", "alert", alert_id, alert_id=alert_id, old=old, new=status)
            except Exception:
                pass
        if old != status and status in CLOSED:
            close_siblings(alert_id, status, now)


# Alerts made for each new call. One publisher / buyer can have many of them: one "Done" closes the whole group.
# The alert's key tells who it is about: newpub:<publisher>:<call>, lapsed:<publisher>:<call>, newbuyer:<buyer>:<call>, lapsedbuyer:<buyer>:<call>.
KEY_PREFIX = {"new_publisher": "newpub", "lapsed_publisher": "lapsed", "new_buyer": "newbuyer", "lapsed_buyer": "lapsedbuyer",
              "blacklisted_publisher": "blk"}
CLOSED = ("done", "no_action")


def close_siblings(alert_id, status, now=None):
    """Closing one per-call alert (Done / No action) closes the other open alerts of the same kind for the same
    publisher or buyer. Alerts that are already closed are left alone. Returns the ids that were closed."""
    me = db.q1("SELECT alert_type, dedupe_key FROM alerts WHERE id=:i", i=alert_id)
    prefix = KEY_PREFIX.get((me or {}).get("alert_type"))
    parts = str((me or {}).get("dedupe_key") or "").split(":")
    if not prefix or len(parts) < 3 or parts[0] != prefix or not parts[1].isdigit():
        return []
    now = now or db.now_utc()
    like = f"{prefix}:{parts[1]}:%"
    rows = db.q("""SELECT id, case_status FROM alerts WHERE alert_type=:t AND dedupe_key LIKE :k AND id<>:i
                   AND status<>'skipped' AND COALESCE(case_status,'open') NOT IN ('done','no_action')""",
                t=me["alert_type"], k=like, i=alert_id)
    ids = []
    for r in rows:
        db.x("UPDATE alerts SET case_status=:s, case_updated_at=:n WHERE id=:i", s=status, n=now, i=r["id"])
        db.x("INSERT INTO alert_notes (alert_id, source, author, text, status_after, created_at) VALUES (:a,'team',:w,:t,:st,:n)",
             a=r["id"], w="system", t=f"Closed together with alert A{alert_id} (same {me['alert_type'].replace('_', ' ')} group).",
             st=status, n=now)
        try:
            import audit
            audit.log("status_change", "alert", r["id"], alert_id=r["id"], old=r["case_status"] or "open", new=status,
                      detail=f"closed together with A{alert_id}")
        except Exception:
            pass
        ids.append(r["id"])
    return ids


def mark_follow_up_if_open(alert_id):
    r = db.q1("SELECT case_status FROM alerts WHERE id=:i", i=alert_id)
    return "follow_up" if (not r or (r["case_status"] or "open") == "open") else None


def timeline(alert_id):
    return db.q("SELECT created_at, source, author, text, status_after FROM alert_notes WHERE alert_id=:i ORDER BY id", i=alert_id)


def _did_id(key):
    try:
        return int(str(key).split(":")[1]) if str(key).startswith("did:") else None
    except (ValueError, IndexError):
        return None


def latest_by_did(sources=("answer", "email")):
    """{did_id: {'text', 'author', 'when', 'status', 'alert_id'}} using the newest note written by the affiliate manager."""
    out = {}
    rows = db.q("""SELECT n.id, n.alert_id, n.source, n.author, n.text, n.created_at, a.snooze_key, a.case_status
                   FROM alert_notes n JOIN alerts a ON a.id = n.alert_id
                   WHERE a.alert_type = 'did_inactive' ORDER BY n.id""")
    for r in rows:
        did = _did_id(r["snooze_key"])
        if did and r["source"] in sources:
            out[did] = {"text": r["text"], "author": r["author"], "when": db.to_dt(r["created_at"]),
                        "status": r["case_status"], "alert_id": r["alert_id"]}
    return out


def status_by_did():
    """{did_id: status of the newest inactive-DID alert}"""
    out = {}
    for r in db.q("SELECT snooze_key, case_status FROM alerts WHERE alert_type='did_inactive' AND status<>'skipped' ORDER BY id"):
        did = _did_id(r["snooze_key"])
        if did:
            out[did] = r["case_status"] or "open"
    return out


def one_line(note, tzfmt=None):
    """'publisher paused (Mia, 2026-11-02)'"""
    if not note:
        return ""
    when = tzfmt(note["when"], False)[:10] if tzfmt and note.get("when") else ""
    who = note.get("author") or "AM"
    return f"{note['text']} ({who}{', ' + when if when else ''})"


def backfill_email_authors():
    """Notes saved from e-mail replies before the sender's address was stored only have a name. The n-th saved reply of an
    alert belongs to the n-th e-mail note of that alert, so the address is added to those notes. Returns how many were fixed."""
    todo = db.q("SELECT DISTINCT alert_id FROM alert_notes WHERE source='email' AND (author IS NULL OR author NOT LIKE '%@%')")
    if not todo:
        return 0
    ids = [r["alert_id"] for r in todo]
    mails = {}
    for m in db.q_in("SELECT alert_id, from_email FROM inbound_emails WHERE outcome='saved' AND alert_id IN :a ORDER BY received_at", "a", ids):
        mails.setdefault(m["alert_id"], []).append(m["from_email"])
    notes = {}
    for n in db.q_in("SELECT id, alert_id, author FROM alert_notes WHERE source='email' AND alert_id IN :a ORDER BY id", "a", ids):
        notes.setdefault(n["alert_id"], []).append(n)
    fixed = 0
    for aid, lst in notes.items():
        for note, addr in zip(lst, mails.get(aid, [])):
            if addr and "@" not in (note["author"] or ""):
                who = f"{note['author']} <{addr}>" if note["author"] else addr
                db.x("UPDATE alert_notes SET author=:w WHERE id=:i", w=who, i=note["id"])
                fixed += 1
    return fixed
