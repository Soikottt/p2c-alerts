"""Office hours: when the engine runs every 5 minutes (office) and when it runs once an hour (outside).

Default (Dhaka time): a shift starts at 18:00 and ends at 05:00 the next morning, for shifts that start Monday to Friday
(so the last office run is Saturday 04:55). Everything else is 'outside office hours'.
The real schedule is in .github/workflows/engine.yml (GitHub reads it in UTC); this file is only used to
(a) not raise a false 'engine offline' alert when runs are an hour apart.
Settings (optional, Settings table): office_tz, office_start, office_end, office_days (1=Mon ... 7=Sun, the day the shift STARTS).
"""
from datetime import timedelta
from zoneinfo import ZoneInfo

import db

DEFAULTS = {"office_tz": "Asia/Dhaka", "office_start": "18:00", "office_end": "05:00", "office_days": "1,2,3,4,5"}
QUIET_GAP_MINUTES = 90        # default: an hour between runs is normal outside office hours (setting: engine_quiet_minutes)
MIN_QUIET = 65                # never below this: runs are an hour apart, and GitHub can start one a few minutes late


def quiet_gap():
    try:
        value = int(float(db.get_setting("engine_quiet_minutes", str(QUIET_GAP_MINUTES)) or QUIET_GAP_MINUTES))
    except (ValueError, OverflowError):
        value = QUIET_GAP_MINUTES
    return min(max(value, MIN_QUIET), 1440)


def _setting(key):
    return db.get_setting(key, DEFAULTS[key]) or DEFAULTS[key]


def _hm(text, fallback):
    try:
        h, m = str(text).strip().split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except (ValueError, AttributeError):
        pass
    h, m = fallback.split(":")
    return int(h) * 60 + int(m)


def _days(text):
    out = {int(p) for p in str(text).replace(" ", "").split(",") if p.isdigit() and 1 <= int(p) <= 7}
    return out or {1, 2, 3, 4, 5}


def in_office(when, tz=None, start=None, end=None, days=None):
    """True if this moment is inside office hours."""
    try:
        zone = ZoneInfo(tz or _setting("office_tz"))
    except Exception:
        zone = ZoneInfo(DEFAULTS["office_tz"])
    s = _hm(start or _setting("office_start"), DEFAULTS["office_start"])
    e = _hm(end or _setting("office_end"), DEFAULTS["office_end"])
    ds = _days(days or _setting("office_days"))
    local = when.astimezone(zone)
    t = local.hour * 60 + local.minute
    if s < e:                                  # a shift inside one day
        return s <= t < e and local.isoweekday() in ds
    if t >= s:                                 # evening part of a night shift: it started today
        return local.isoweekday() in ds
    if t < e:                                  # morning part: it started yesterday
        return (local - timedelta(days=1)).isoweekday() in ds
    return False


def allowed_gap(now, last, minutes):
    """How many minutes without a good run are normal now (used by the 'engine offline' alert)."""
    if last is None or not in_office(now) or not in_office(last):
        return max(int(minutes), quiet_gap())
    return int(minutes)
