"""How values from the database are shown."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .models import Setting

DEFAULT_TZ = "America/New_York"


def setting(key, default=""):
    row = Setting.objects.filter(key=key).first()
    return row.value if row and row.value not in (None, "") else default


def timezone():
    """The same 'timezone' setting the Streamlit app uses."""
    try:
        return ZoneInfo(setting("timezone", DEFAULT_TZ))
    except Exception:
        return ZoneInfo(DEFAULT_TZ)


def when(value, tz):
    if value is None:
        return "-"
    return value.astimezone(tz).strftime("%d %b %Y, %I:%M %p %Z")


def short(value, tz):
    """Compact form for tables: the year is left out when it is this year."""
    if value is None:
        return "-"
    local = value.astimezone(tz)
    this_year = datetime.now(tz).year
    return local.strftime("%d %b, %I:%M %p" if local.year == this_year else "%d %b %Y, %I:%M %p")


def text(value):
    return "-" if value in (None, "") else str(value)


def yes_no(value):
    return "Yes" if value else "No"
