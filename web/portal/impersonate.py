"""The admin looks at the app exactly as another account sees it, without knowing the password.

How it is kept safe:
  * only a signed-in admin can start it; every start and every return is written in the audit trail,
  * the admin's own login is kept inside the signed cookie (nobody can edit it) and put back by "Back to admin",
  * while looking as a manager, "read" marks and the password are left alone (the real manager still sees what is new),
  * a manager account that is switched off cannot be opened this way.
"""
import auth  # main project
import audit  # main project

from . import session
from .models import AppUser

BACK = "p2c_back"


def by(request):
    """The admin's name while the admin is looking as somebody else, otherwise ''."""
    back = request.session.get(BACK)
    if isinstance(back, dict) and isinstance(back.get("login"), dict):
        return str(back["login"].get("name", ""))[:100]
    return ""


def _remember(request):
    data = request.session.get(session.KEY)
    return {"login": data, "kind": ""} if isinstance(data, dict) else None


def start_user(request, user_row):
    """Staff account (name + PIN login). Returns False if that account cannot be opened."""
    back = _remember(request)
    user = AppUser.objects.filter(name=user_row["name"]).first()
    if not back or not user or not user.active or user.role == "admin":
        return False
    admin = back["login"]["name"]
    back["kind"] = "user"
    request.session.flush()
    request.session[session.KEY] = {"name": user.name, "role": "user", "source": "db", "fp": session._fingerprint(user.pin_hash)}
    request.session[BACK] = back
    audit.log("login_as_user", "user", user.name, who=admin, detail="admin looks at the app as this user")
    return True


def stop(request):
    """Put the admin's own login back. Returns the admin's name, or '' when there was nothing to put back."""
    back = request.session.get(BACK)
    if not isinstance(back, dict) or not isinstance(back.get("login"), dict):
        return ""
    login, kind = back["login"], back.get("kind", "")
    seen = request.session.get("p2c_manager") or {}
    request.session.flush()
    request.session[session.KEY] = login
    try:
        if kind == "manager":
            from .managerportal import paudit
            paudit.note("admin_returned", "admin", login.get("name", "admin"), account_id=seen.get("id"),
                        detail="admin went back to the admin pages")
        else:
            audit.log("login_as_ended", "user", None, who=login.get("name", "admin"))
    except Exception:
        pass
    return str(login.get("name", ""))
