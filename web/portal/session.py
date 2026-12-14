"""Name + PIN login for the web app. The PIN check itself is the main project's auth.py (same table, same hashing)."""
import os
import time

from django.conf import settings
from django.middleware.csrf import rotate_token
from django.utils.crypto import constant_time_compare, salted_hmac

import auth  # main project

from . import twofa
from .models import AppUser

KEY = "p2c_user"
PENDING = "p2c_pending"                # password was right, the two-step code is still needed
STEPUP = "p2c_stepup"                  # when the code was last typed again for a sensitive action
ADMIN_SESSION_SECONDS = max(1, min(168, int(os.environ.get("ADMIN_SESSION_HOURS", "12") or 12))) * 3600
MAX_NAME = 100
MAX_PIN = 100


def _fingerprint(secret_part):
    """Changes when the PIN changes, so old logins stop working."""
    return salted_hmac("p2c.login", secret_part, algorithm="sha256").hexdigest()


def verify(name, pin):
    """Returns the data to keep in the login cookie, or None if the name / PIN is wrong."""
    name = (name or "").strip()
    pin = pin or ""
    if not name or not pin or len(name) > MAX_NAME or len(pin) > MAX_PIN or "\x00" in name + pin:
        return None
    env_pin = auth.admin_pin()
    weak = len(pin) < 10
    if env_pin and name.lower() == "admin" and constant_time_compare(pin, env_pin):
        return {"name": "admin", "role": "admin", "source": "env", "fp": _fingerprint(env_pin), "weak": weak}
    try:
        found = auth.check(name, pin)
    except TypeError:                 # auth.py cannot compare non-English characters with ADMIN_PIN
        found = None
    except Exception:
        if env_pin and name.lower() == "admin":
            return None
        raise
    if not found:
        return None
    user = AppUser.objects.filter(name=found["name"]).first()
    if not user or not user.active:
        return None
    return {"name": user.name, "role": "admin" if user.role == "admin" else "user", "source": "db",
            "fp": _fingerprint(user.pin_hash), "weak": weak}


def log_in(request, data, at=None):
    request.session.flush()
    request.session[KEY] = {**data, "iat": int(at or time.time())}
    rotate_token(request)


def log_out(request):
    request.session.flush()
    rotate_token(request)


def _expired(data):
    """Too old (admins are signed out after ADMIN_SESSION_HOURS), or 'sign out everywhere' was used after this login."""
    try:
        iat = int(data.get("iat", 0))
    except (TypeError, ValueError):
        return True
    if iat < twofa.valid_from(data.get("name", "")):
        return True
    return data.get("role") == "admin" and time.time() - iat > ADMIN_SESSION_SECONDS


def current_user(request):
    """The logged-in user, checked against the database on every request. None if not (or no longer) valid."""
    data = request.session.get(KEY)
    if not isinstance(data, dict):
        return None
    if _expired(data):
        request.session.flush()
        return None
    if data.get("source") == "env":
        env_pin = auth.admin_pin()
        if env_pin and constant_time_compare(data.get("fp", ""), _fingerprint(env_pin)):
            return {"name": "admin", "role": "admin", "source": "env", "weak": bool(data.get("weak"))}
    else:
        user = AppUser.objects.filter(name=data.get("name", "")).first()
        if user and user.active and constant_time_compare(data.get("fp", ""), _fingerprint(user.pin_hash)):
            return {"name": user.name, "role": "admin" if user.role == "admin" else "user", "source": "db", "weak": bool(data.get("weak"))}
    request.session.flush()          # deleted, switched off, or PIN changed
    return None
