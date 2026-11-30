from . import nav


def layout(request):
    user = getattr(request, "p2c_user", None)
    if not user:
        return {"user": None}
    return {"user": user, "nav_groups": nav.groups(user["role"] == "admin")}
