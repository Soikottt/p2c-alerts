import logging

from django.urls import reverse

from . import impersonate, nav

log = logging.getLogger("portal")


def _new_requests():
    """Unread notices about manager requests (0 when the portal is not set up or cannot be read)."""
    try:
        from .managerportal import notices, schema
        return notices.unread_for_admin() if schema.installed() else 0
    except Exception as e:                       # a badge must never break a page
        log.error("Request badge could not be read: %s", type(e).__name__)
        return 0


def _admin_bar():
    """(bell, notes) for the admin: unread request notices, and answers that managers still owe."""
    try:
        from .managerportal import pending
        n = pending.admin_numbers()
    except Exception as e:
        log.error("Admin top bar could not be built: %s", type(e).__name__)
        return None, [], 0
    notes = []
    if n["unread"]:
        notes.append({"text": f"{n['unread']} new request update(s) from managers", "url": reverse("pa_requests")})
    if n["pending"]:
        notes.append({"text": f"{n['pending']} answer(s) pending from {n['managers']} manager(s)", "url": reverse("pa_pending")})
    title = f"{n['unread']} new request update(s)" if n["unread"] else "No new request updates"
    return {"count": n["unread"], "url": reverse("pa_requests"), "title": title}, notes, n["pending"]


def layout(request):
    viewing = impersonate.by(request)
    user = getattr(request, "p2c_user", None)
    if not user:
        return {"user": None, "viewing_admin": viewing}
    groups = nav.groups(user["role"] == "admin")
    extra = {}
    if user["role"] == "admin":
        waiting = _new_requests()
        for group in groups:
            for item in group["items"]:
                if item["key"] == "pa_requests":
                    item["badge"] = waiting
        extra["bell"], extra["pending_notes"], total = _admin_bar()
        for group in groups:
            for item in group["items"]:
                if item["key"] == "pa_pending":
                    item["badge"] = total
    if user["role"] == "admin" and not viewing:
        from . import twofa
        if user["source"] == "env":
            extra["sec_nag"] = "You are signed in with the backup admin PIN. Create a normal admin user, turn on two-step login there, then remove ADMIN_PIN."
        elif not twofa.enabled(user["name"]):
            extra["sec_nag"] = "Two-step login is OFF for your admin login."
        elif user.get("weak"):
            extra["sec_nag"] = "Your PIN is short. Change it to at least 10 characters (Users page)."
        if user["source"] == "db" and not extra.get("sec_nag") and user.get("weak"):
            extra["sec_nag"] = "Your PIN is short. Change it to at least 10 characters (Users page)."
    if user["role"] == "admin" and not viewing:
        try:
            import usage
            import db
            info = usage.summary(db.now_utc())
            if info["has_data"] and info["level"] != "ok":
                extra["usage_warn"] = (f"The engine has read {info['pct']:.0f}% of this month's {info['limit_gb']:.0f} GB Neon allowance "
                                       f"(heading for about {info['projected_pct']:.0f}%).")
        except Exception as e:                   # a warning bar must never break a page
            log.error("Data-used bar could not be built: %s", type(e).__name__)
    return {"user": user, "nav_groups": groups, "viewing_admin": viewing, **extra}


def blacklisted(request):
    """Names of blacklisted publishers, for signed-in staff and managers only. The page paints them red (blacklist.js)."""
    if getattr(request, "p2c_user", None) or getattr(request, "manager", None):
        import blacklist
        try:
            return {"blacklisted_names": blacklist.names()}
        except Exception:
            pass
    return {"blacklisted_names": []}
