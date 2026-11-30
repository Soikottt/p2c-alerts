"""Buttons that talk to Ringba. One at a time, with a time limit, and the answer shown as a message."""
import json
import logging
import threading

from django.contrib import messages

import audit  # main project
import config  # main project
import ringba_client as rc  # main project

log = logging.getLogger("portal")

_busy = threading.Lock()
busy = _busy              # the same lock, for the other pages that ask Ringba
sending = threading.Lock()          # one person at a time sends the queued e-mails

MISSING = ("This web app has no RINGBA_API_TOKEN and RINGBA_ACCOUNT_ID, so it cannot ask Ringba. The 5-minute engine "
           "still reads Ringba by itself.")


def ready():
    return bool(config.RINGBA_TOKEN and config.RINGBA_ACCOUNT_ID)


def safe_error(error):
    text = " ".join(f"{error}".split()) or type(error).__name__
    for secret in (config.RINGBA_TOKEN, config.RINGBA_ACCOUNT_ID):
        if secret:
            text = text.replace(str(secret), "***")
    return text[:300]


def clip(message, limit=1300):
    """Messages travel in a cookie, which is small. A very long one would be lost, so it is cut."""
    if len(json.dumps(message)) <= limit:
        return message
    while message and len(json.dumps(message)) > limit:
        message = message[:int(len(message) * 0.9)]
    return message.rstrip() + " …"


def run(request, name, work, seconds):
    """work() -> (all good?, message). Returns True if it ran."""
    if not ready():
        messages.error(request, MISSING)
        return False
    if not _busy.acquire(blocking=False):
        messages.info(request, "Ringba is already being read. Wait a minute, then look again.")
        return False
    try:
        rc.set_deadline(seconds)
        good, message = work()
        (messages.success if good else messages.warning)(request, clip(message))
        audit.log("ringba_read", "settings", name, detail=message[:500])
        return True
    except Exception as e:
        log.error("%s failed: %s", name, type(e).__name__)
        messages.error(request, clip(f"{name} failed: {safe_error(e)}"))
        return False
    finally:
        rc.set_deadline(None)
        _busy.release()
