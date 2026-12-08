"""Users of the app (name + PIN). Admin only. The saving is the main project's auth.py, so both apps share the users."""
from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_safe

import audit  # main project
import auth  # main project
import db  # main project

from . import display, impersonate, session
from .views_admin import admins_only


def _is_me(request, user):
    return request.p2c_user.get("source") == "db" and user["name"] == request.p2c_user["name"]


def _only_admin(user, users):
    """True if without this user nobody could manage the app any more."""
    if auth.admin_pin():
        return False
    return not any(u["active"] and u["role"] == "admin" and u["id"] != user["id"] for u in users)


def pin_problem(pin, again):
    if pin != pin.strip():
        return "A PIN cannot start or end with a space."
    if not auth.valid_pin(pin):
        return "The PIN needs at least 4 characters."
    if len(pin) > session.MAX_PIN:
        return f"The PIN can have at most {session.MAX_PIN} characters."
    if "\x00" in pin:
        return "This PIN cannot be used."
    if pin != again:
        return "The two PINs are not the same."
    return ""


@require_safe
def users(request):
    denied = admins_only(request)
    if denied:
        return denied
    tz = display.timezone()
    found = auth.users()
    return render(request, "portal/users.html", {
        "active": "users", "env_pin": bool(auth.admin_pin()), "min_pin": 4,
        "users": [{"id": u["id"], "name": u["name"], "role": u["role"], "active": bool(u["active"]), "me": _is_me(request, u),
                   "created": display.short(db.to_dt(u["created_at"]), tz)} for u in found]})


def _done():
    return HttpResponseRedirect(reverse("users"))


@sensitive_post_parameters("pin", "again")
@require_POST
def user_add(request):
    denied = admins_only(request)
    if denied:
        return denied
    name = " ".join(request.POST.get("name", "").replace("\x00", "").split())
    pin, again = request.POST.get("pin", ""), request.POST.get("again", "")
    role = request.POST.get("role", "")
    problem = ""
    if not name:
        problem = "Write a name."
    elif len(name) > session.MAX_NAME:
        problem = f"The name can have at most {session.MAX_NAME} characters."
    elif role not in ("admin", "user"):
        problem = "Choose a role."
    else:
        problem = pin_problem(pin, again)
    if not problem:
        try:
            auth.create_user(name, pin, role)
        except ValueError as e:
            problem = str(e)
    if problem:
        messages.error(request, f"{problem} Nobody was added.")
        return _done()
    auth.forget_cache()
    audit.log("user_added", "user", name, new=role)
    messages.success(request, f"{name} added.")
    return _done()


def _user(pk):
    found = auth.users()
    for user in found:
        if user["id"] == pk:
            return user, found
    raise Http404("No such user")


@sensitive_post_parameters("pin", "again")
@require_POST
def user_pin(request, pk):
    denied = admins_only(request)
    if denied:
        return denied
    user, _ = _user(pk)
    pin, again = request.POST.get("pin", ""), request.POST.get("again", "")
    problem = pin_problem(pin, again)
    if problem:
        messages.error(request, f"{problem} The PIN was not changed.")
        return _done()
    me = _is_me(request, user)
    auth.set_pin(user["name"], pin)
    auth.forget_cache()
    audit.log("user_pin_changed", "user", user["name"])
    if me:                                      # a changed PIN signs a person out; keep the one who changed it signed in
        data = session.verify(user["name"], pin)
        if data:
            session.log_in(request, data)
    messages.success(request, f"PIN of {user['name']} changed." + ("" if me else " That person has to sign in again."))
    return _done()


@require_POST
def user_active(request, pk):
    denied = admins_only(request)
    if denied:
        return denied
    user, found = _user(pk)
    wanted = request.POST.get("active") == "1"
    if wanted == bool(user["active"]):
        messages.info(request, "Nothing changed.")
        return _done()
    if not wanted and _is_me(request, user):
        messages.error(request, "You cannot switch off your own user. Nothing was changed.")
        return _done()
    if not wanted and user["role"] == "admin" and _only_admin(user, found):
        messages.error(request, "This is the only working admin. Add another admin first (or set ADMIN_PIN). Nothing was changed.")
        return _done()
    auth.set_active(user["name"], wanted)
    auth.forget_cache()
    audit.log("user_active", "user", user["name"], new=str(wanted))
    messages.success(request, f"{user['name']} switched {'on' if wanted else 'off'}.")
    return _done()


@require_POST
def user_delete(request, pk):
    denied = admins_only(request)
    if denied:
        return denied
    user, found = _user(pk)
    if _is_me(request, user):
        messages.error(request, "You cannot delete your own user. Nothing was changed.")
        return _done()
    if user["role"] == "admin" and user["active"] and _only_admin(user, found):
        messages.error(request, "This is the only working admin. Add another admin first (or set ADMIN_PIN). Nothing was changed.")
        return _done()
    auth.delete_user(user["name"])
    auth.forget_cache()
    audit.log("user_deleted", "user", user["name"])
    messages.success(request, f"{user['name']} deleted.")
    return _done()


@require_POST
def user_login_as(request, pk):
    """The admin looks at the app as this user (no PIN needed). See impersonate.py."""
    denied = admins_only(request)
    if denied:
        return denied
    user, _ = _user(pk)
    if user["role"] == "admin" or not user["active"]:
        messages.error(request, "Only an active user with the role “user” can be opened this way.")
        return _done()
    if not impersonate.start_user(request, user):
        messages.error(request, "Could not switch to this user.")
        return _done()
    return HttpResponseRedirect(reverse("needs_attention"))


@require_POST
def back_to_admin(request):
    if not impersonate.stop(request):
        return HttpResponseRedirect(reverse("needs_attention"))
    return _done()
