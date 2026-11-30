"""Before the web app sends e-mail itself, check that it can reach the mail server.

Some web hosts (Render's free plan is one) block mail. Trying to send anyway would use up the attempts of the queued
alerts and mark them "failed". So we first connect once; if that does not work, nothing is touched and the engine
(which can send) takes care of the queue on its next run.
"""
import smtplib

import config  # main project
import mailer  # main project

from .safe import scrub

TIMEOUT = 10


def problem(even_in_test_mode=False):
    """'' when this web app can send, otherwise a sentence for the person."""
    if mailer.is_dry_run() and not even_in_test_mode:
        return ""                                       # test mode: nothing is really sent
    if not config.SMTP_USER or not config.SMTP_PASSWORD:
        return "This web app has no SMTP_USER and SMTP_PASSWORD, so it cannot send e-mail."
    server = None
    try:
        port = int(config.SMTP_PORT)
        if port == 465:
            server = smtplib.SMTP_SSL(config.SMTP_HOST, port, timeout=TIMEOUT)
        else:
            server = smtplib.SMTP(config.SMTP_HOST, port, timeout=TIMEOUT)
            server.starttls()
        server.login(config.SMTP_USER, config.SMTP_PASSWORD)
        return ""
    except Exception as e:
        hint = " Render’s free plan blocks e-mail." if isinstance(e, (OSError, TimeoutError)) and not isinstance(e, smtplib.SMTPException) else ""
        return f"This web app could not reach the mail server ({scrub(e, 160) or type(e).__name__}).{hint}"
    finally:
        if server is not None:
            try:
                server.close()
            except Exception:
                pass
