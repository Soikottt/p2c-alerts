"""Security e-mails to the admin address(es) plus an audit entry. Never raises: a mail problem must not stop a login."""
import logging
import time

import audit  # main project
import db  # main project

log = logging.getLogger("portal.security")
ALERT_TYPE = "security_event"

TITLES = {
    "login_new_address": "Sign-in from a new place",
    "login_backup_admin": "Backup admin PIN (ADMIN_PIN) was used to sign in",
    "lockout": "Too many wrong tries: a login is locked for a while",
    "pin_changed": "A PIN was changed",
    "twofa_on": "Two-step login was switched on",
    "twofa_off": "Two-step login was switched off",
    "twofa_reset": "Two-step login was reset by an admin",
    "recovery_used": "A recovery code was used to sign in",
    "signout_all": "Sign out everywhere was used",
    "login_as": "An admin opened the app as another login",
    "user_added": "A new user was added",
}


def _recipients():
    from .managerportal import prefs
    from .managerportal.notices import parse_emails
    return parse_emails(prefs.recipients_text()) or parse_emails(db.get_setting("admin_emails", ""))


def send(event, who, detail="", address=""):
    title = TITLES.get(event, event)
    try:
        audit.log("security_" + event, "user", who, detail=(detail or "")[:300], who=who)
    except Exception:
        pass
    try:
        to = _recipients()
        if not to:
            return False
        lines = [title + ".", "", f"Who: {who}", f"Details: {detail or '-'}", f"From address: {address or '-'}", "",
                 "If this was not you or somebody you know, open the app now: Security page > Sign out everywhere, and change the PINs."]
        db.x("INSERT INTO alerts (alert_type, dedupe_key, subject, body, to_emails, cc_emails, status, attempts, created_at, case_status) "
             "VALUES (:ty,:k,:s,:b,:to,'','pending',0,:at,'no_action') ON CONFLICT (dedupe_key) DO NOTHING",
             ty=ALERT_TYPE, k=f"sec:{event}:{who}:{time.time_ns()}", s=f"Security: {title}", b="\n".join(lines), to=", ".join(to), at=db.now_utc())
        return True
    except Exception as e:
        log.error("Security e-mail not queued: %s", type(e).__name__)
        return False
