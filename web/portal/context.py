import logging

from . import nav

log = logging.getLogger("portal")


def _new_requests():
    """Unread notices about manager requests (0 when the portal is not set up or cannot be read)."""
    try:
        from .managerportal import notices, schema
        return notices.unread_for_admin() if schema.installed() else 0
    except Exception as e:                       # a badge must never break a page
        log.error("Request badge could not be read: %s", type(e).__name__)
        return 0


def layout(request):
    user = getattr(request, "p2c_user", None)
    if not user:
        return {"user": None}
    groups = nav.groups(user["role"] == "admin")
    if user["role"] == "admin":
        waiting = _new_requests()
        for group in groups:
            for item in group["items"]:
                if item["key"] == "pa_requests":
                    item["badge"] = waiting
    return {"user": user, "nav_groups": groups}
