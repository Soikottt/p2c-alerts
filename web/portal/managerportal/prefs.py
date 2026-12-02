"""Portal settings (kept in the existing `settings` table) and the time zone managers see."""
from zoneinfo import ZoneInfo, available_timezones

import db  # main project

RECIPIENTS = "manager_request_recipients"
ZONE = "manager_portal_timezone"


def _setting(key):
    row = db.q1("SELECT value FROM settings WHERE key=:k", k=key)
    return (row["value"] or "").strip() if row else ""


def app_zone_name():
    name = _setting("timezone") or "America/New_York"
    return name if valid_zone(name) else "America/New_York"


def valid_zone(name):
    try:
        ZoneInfo(name)
    except Exception:
        return False
    return True


def own_zone_name():
    """What the admin chose for the portal ('' = same as the app)."""
    return _setting(ZONE)


def zone():
    name = own_zone_name()
    return ZoneInfo(name) if name and valid_zone(name) else ZoneInfo(app_zone_name())


def zone_choices():
    return sorted(z for z in available_timezones() if "/" in z or z == "UTC")


def recipients_text():
    return _setting(RECIPIENTS)
