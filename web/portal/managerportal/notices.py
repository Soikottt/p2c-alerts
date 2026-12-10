"""Notices about requests: inside the app, and by e-mail through the existing e-mail queue (table `alerts`).

The in-app notice is saved together with the change. The e-mail is only PUT IN THE QUEUE afterwards; the 5-minute
engine sends it. "Queued" never means "delivered": the delivery state is copied from the queue later.
E-mails contain no typed text, only fixed words, the reference, the category, the publisher and a link.
"""
import logging

import db  # main project
from alerts import parse_emails  # main project

from . import guard, prefs, store

log = logging.getLogger("portal")
ALERT_TYPE = "manager_request"

DELIVERY = {"pending": "Queued – not sent yet", "sent": "Sent (accepted by the mail server)",
            "dry_run": "Test mode only – not sent", "failed": "Sending failed", "skipped": "Not sent (skipped)"}


def create(t, audience, account_id, request_id, event_id, title, message, email=True):
    """Inside the transaction of the change. Making the same notice twice does nothing."""
    key = f"{audience}:{account_id or 0}:{event_id}"
    row = t.q1("INSERT INTO manager_notifications (audience, account_id, request_id, event_id, title, message, dedupe_key, "
               "created_at, email_state) VALUES (:au,:a,:r,:e,:t,:m,:k,:at,:es) ON CONFLICT (dedupe_key) DO NOTHING RETURNING id",
               au=audience, a=account_id, r=request_id, e=event_id, t=title, m=message, k=key, at=db.now_utc(),
               es="waiting" if email else "none")
    return row["id"] if row else None


def _recipients(row):
    if row["audience"] == "manager":
        return parse_emails(row["account_email"]), "The manager login has no valid e-mail address."
    found = parse_emails(prefs.recipients_text()) or parse_emails(db.get_setting("admin_emails", ""))
    return found, "No recipient e-mail address is set (Portal settings, or the admin e-mails on the Emails page)."


HIDDEN = "(not shown here: it names a protected party. Open the request to read it.)"
MAX_SHOWN = 1500
_WHO = {"submitted": "Manager's note", "reply": "Manager's answer"}


def _shown(checker, text):
    text = str(text or "").replace("\r\n", "\n").strip()
    if not text:
        return ""
    if checker.contains(text):
        return HIDDEN
    return text[:MAX_SHOWN] + (" ... (shortened)" if len(text) > MAX_SHOWN else "")


def _reason_fields(row):
    """[(label, text)] of the request fields called 'reason' (in the key or the label) that were filled in."""
    values = row.get("current_values") or {}
    snapshot = row.get("category_snapshot") or {}
    out = []
    for f in (snapshot.get("fields") if isinstance(snapshot, dict) else snapshot) or []:
        key, label = str(f.get("key", "")), str(f.get("label", ""))
        if "reason" in key.lower() or "reason" in label.lower():
            value = values.get(key)
            if isinstance(value, str) and value.strip():
                out.append((label or "Reason", value))
    return out


def _words_of_the_event(row, checker):
    """The note or reason text that belongs to this e-mail. A note kept inside the admin team is never put in an e-mail to a manager."""
    lines = []
    message = str(row.get("event_message") or "").strip()
    if message and (row["audience"] == "admin" or row.get("event_visibility") == "manager"):
        who = _WHO.get(row.get("event_type"), "Note from the admin") if row["audience"] == "admin" else \
            ("Reason" if row.get("event_type") in ("decline", "cancel") else "Message from the admin")
        lines += [f"{who}:", _shown(checker, message), ""]
    if row["audience"] == "admin":
        for label, text in _reason_fields(row):
            lines += [f"{label}:", _shown(checker, text), ""]
    return lines


def _email_text(row, checker, link):
    category = checker.clean(row["category_name"], f"Category #{row['category_id']}")
    publisher = checker.publisher(row["publisher_id"], row["publisher_name"]) if row["publisher_id"] else "-"
    prefix = checker.clean(db.get_setting("subject_prefix", "[P2C Alert]") or "", "[P2C]")
    subject = " ".join(f"{prefix} {row['title']}".split())
    lines = [row["title"], "", f"Reference: {row['reference']}", f"Category: {category}", f"Publisher: {publisher}"]
    if row["audience"] == "admin":
        lines.append("Manager: " + checker.clean(row["manager_name"], f"Manager #{row['manager_id']}"))
    lines.append("")
    words = _words_of_the_event(row, checker)
    if words:
        lines += words
    lines += ["Open the request (all details, files and history):", link]
    return subject, "\n".join(lines)


def _queue_one(notification_id, link_for, checker):
    row = store.q1(
        "SELECT n.id, n.audience, n.event_id, n.account_id, n.title, n.email_state, r.reference, r.category_id, r.category_name, "
        "r.publisher_id, r.publisher_name, r.manager_id, r.manager_name, a.email AS account_email, "
        "r.current_values, r.category_snapshot, e.message AS event_message, e.visibility AS event_visibility, "
        "e.event_type AS event_type "
        "FROM manager_notifications n JOIN manager_requests r ON r.id = n.request_id "
        "LEFT JOIN manager_request_events e ON e.id = n.event_id "
        "LEFT JOIN manager_accounts a ON a.id = n.account_id WHERE n.id=:i", i=notification_id)
    if not row or row["email_state"] != "waiting":
        return
    to, nobody = _recipients(row)
    if not to:
        store.x("UPDATE manager_notifications SET email_state='not_queued', email_error=:e WHERE id=:i AND email_state='waiting'",
                e=nobody, i=notification_id)
        return
    subject, body = _email_text(row, checker, link_for(row["audience"], row["reference"]))
    key = f"mgrreq:{row['event_id']}:{row['audience']}:{row['account_id'] or 0}"
    with store.tx() as t:
        made = t.q1("INSERT INTO alerts (alert_type, dedupe_key, subject, body, to_emails, cc_emails, status, attempts, "
                    "created_at, case_status) VALUES (:ty,:k,:s,:b,:to,'','pending',0,:at,'no_action') "
                    "ON CONFLICT (dedupe_key) DO NOTHING RETURNING id",
                    ty=ALERT_TYPE, k=key, s=subject, b=body, to=", ".join(to), at=db.now_utc())
        alert_id = made["id"] if made else t.q1("SELECT id FROM alerts WHERE dedupe_key=:k", k=key)["id"]
        t.x("UPDATE manager_notifications SET email_state='queued', email_alert_id=:al, email_queued_at=:at, email_error=NULL "
            "WHERE id=:i", al=alert_id, at=db.now_utc(), i=notification_id)


def queue(notification_ids, link_for):
    """After the change is saved. A problem here is written on the notice and never undoes or breaks the change."""
    checker = guard.Guard()
    for notification_id in [i for i in notification_ids if i]:
        try:
            _queue_one(notification_id, link_for, checker)
        except Exception as e:
            log.error("Request e-mail could not be queued: %s", type(e).__name__)
            try:
                store.x("UPDATE manager_notifications SET email_state='not_queued', email_error=:e "
                        "WHERE id=:i AND email_state='waiting'", i=notification_id,
                        e=f"Could not be put in the e-mail queue ({type(e).__name__}).")
            except Exception as again:
                log.error("Request e-mail state could not be saved: %s", type(again).__name__)


def retry(notification_id, link_for):
    """Put an e-mail that never reached the queue into it. Returns False if there was nothing to do."""
    changed = store.x("UPDATE manager_notifications SET email_state='waiting', email_error=NULL WHERE id=:i "
                      "AND (email_state='not_queued' OR (email_state='waiting' AND created_at < NOW() - INTERVAL '1 minute'))",
                      i=notification_id)
    if changed:
        queue([notification_id], link_for)
    return bool(changed)


def sync_delivery(request_id=None):
    """Copy what the sender did (status, tries, error) from the queue onto the notices."""
    where, values = "n.email_alert_id = a.id", {"now": db.now_utc()}
    if request_id:
        where += " AND n.request_id = :r"
        values["r"] = request_id
    store.x(f"UPDATE manager_notifications n SET delivery_status=a.status, delivery_attempts=a.attempts, "
            f"delivery_sent_at=a.sent_at, delivery_error=LEFT(a.last_error, 300), delivery_checked_at=:now FROM alerts a "
            f"WHERE {where} AND a.alert_type = '{ALERT_TYPE}' AND (n.delivery_status IS DISTINCT FROM a.status "
            f"OR n.delivery_attempts IS DISTINCT FROM a.attempts OR n.delivery_error IS DISTINCT FROM LEFT(a.last_error, 300))",
            **values)


def delivery_words(row):
    if row["email_state"] == "none":
        return "No e-mail"
    if row["email_state"] == "waiting":
        return "Not queued yet"
    if row["email_state"] == "not_queued":
        return "NOT queued"
    return DELIVERY.get(row["delivery_status"], "Queued – not sent yet")


# ------------------------------------------------------------------ reading
_VISIBLE = "(r.publisher_id IS NULL OR r.publisher_id = ANY(CAST(:scope AS int[])))"


def unread_for_manager(manager):
    if not manager.has("requests_view"):
        return 0
    return store.q1(f"SELECT COUNT(*) AS n FROM manager_notifications n JOIN manager_requests r ON r.id = n.request_id "
                    f"WHERE n.audience='manager' AND n.account_id=:a AND r.account_id=:a AND n.read_at IS NULL AND {_VISIBLE}",
                    a=manager.account_id, scope=manager.scope)["n"]


def for_manager(manager, limit, offset):
    if not manager.has("requests_view"):
        return 0, []
    source = ("FROM manager_notifications n JOIN manager_requests r ON r.id = n.request_id WHERE n.audience='manager' "
              f"AND n.account_id=:a AND r.account_id=:a AND {_VISIBLE}")
    values = {"a": manager.account_id, "scope": manager.scope}
    total = store.q1(f"SELECT COUNT(*) AS n {source}", **values)["n"]
    rows = store.q(f"SELECT n.title, n.message, n.created_at, n.read_at, r.reference {source} ORDER BY n.id DESC "
                   f"LIMIT :limit OFFSET :offset", limit=limit, offset=offset, **values)
    return total, rows


def mark_read_by_manager(manager, request_id=None):
    extra, values = "", {"a": manager.account_id, "at": db.now_utc(), "by": manager.email}
    if request_id:
        extra, values["r"] = " AND request_id=:r", request_id
    store.x(f"UPDATE manager_notifications SET read_at=:at, read_by=:by WHERE audience='manager' AND account_id=:a "
            f"AND read_at IS NULL{extra}", **values)


def unread_for_admin():
    return store.q1("SELECT COUNT(*) AS n FROM manager_notifications WHERE audience='admin' AND read_at IS NULL")["n"]


def mark_read_by_admin(name, request_id=None):
    extra, values = "", {"at": db.now_utc(), "by": name}
    if request_id:
        extra, values["r"] = " AND request_id=:r", request_id
    store.x(f"UPDATE manager_notifications SET read_at=:at, read_by=:by WHERE audience='admin' AND read_at IS NULL{extra}",
            **values)
