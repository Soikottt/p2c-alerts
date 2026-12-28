"""How much data the engine reads from the database (Neon's monthly 'network transfer' counts data read).
One small setting per month ('usage_engine_YYYY-MM', JSON). Written by the engine at the end of each run.
This counts the ENGINE only (the web portal and the Streamlit app are not in it), and is an estimate: compare it with
the figure on Neon's own usage page now and then.
"""
import calendar
import json
from datetime import timedelta

import db

LIMIT_GB_DEFAULT = 5.0
WARN_PCT, BAD_PCT = 70, 90
KEEP_DAYS = 35


def _key(when):
    return f"usage_engine_{when:%Y-%m}"


def _load(when):
    try:
        data = json.loads(db.get_setting(_key(when), "") or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def record(now, nbytes):
    """Add one engine run to this month's total."""
    nbytes = int(nbytes or 0)
    data = _load(now)
    days = data.get("days") if isinstance(data.get("days"), dict) else {}
    days[f"{now:%d}"] = int(days.get(f"{now:%d}", 0)) + nbytes
    data = {"bytes": int(data.get("bytes", 0)) + nbytes, "runs": int(data.get("runs", 0)) + 1, "days": days}
    db.set_setting(_key(now), json.dumps(data, separators=(",", ":")))


def summary(now):
    """Numbers for the status page and the warning bar."""
    limit_gb = float(db.get_setting("neon_transfer_limit_gb", str(LIMIT_GB_DEFAULT)) or LIMIT_GB_DEFAULT)
    limit = limit_gb * 1024 ** 3
    data = _load(now)
    used = int(data.get("bytes", 0))
    runs = int(data.get("runs", 0))
    day, dim = now.day, calendar.monthrange(now.year, now.month)[1]
    elapsed = max(day - 1 + (now.hour * 60 + now.minute) / 1440, 0.25)
    projected = used / elapsed * dim if used else 0
    days = data.get("days") if isinstance(data.get("days"), dict) else {}
    last = []
    for back in range(6, -1, -1):
        d = now - timedelta(days=back)
        last.append((f"{d:%d %b}", int(days.get(f"{d:%d}", 0)) if d.month == now.month else 0))
    pct = used / limit * 100 if limit else 0
    ppct = projected / limit * 100 if limit else 0
    level = "bad" if max(pct, ppct) >= BAD_PCT else "warn" if max(pct, ppct) >= WARN_PCT else "ok"
    return {"month": f"{now:%B %Y}", "used": used, "runs": runs, "limit_gb": limit_gb, "pct": pct, "projected": projected,
            "projected_pct": ppct, "level": level, "days": last, "avg_run": used // runs if runs else 0,
            "has_data": runs > 0}


def human(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:,.0f} {unit}" if unit in ("B", "KB") else f"{n:,.2f} {unit}"
        n /= 1024
