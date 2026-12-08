"""Who may open which portal page. Every portal view must say its rule; a view without a rule cannot be opened.

public      – no login needed (sign-in and password-link pages)
signed_in   – any signed-in manager
needs(...)  – a signed-in manager holding at least one of the named rights
"""
from urllib.parse import urlencode

from django.http import HttpResponse, HttpResponseRedirect
from django.template.loader import render_to_string
from django.urls import reverse

import db  # main project

from .. import actor, impersonate
from . import perms, schema, sessions

RULE = "manager_rule"


def public(view):
    setattr(view, RULE, ("public", ()))
    return view


def signed_in(view):
    setattr(view, RULE, ("any", ()))
    return view


def needs(*permissions):
    unknown = [p for p in permissions if p not in perms.LABELS]
    if unknown or not permissions:
        raise ValueError(f"unknown permission: {unknown}")

    def wrap(view):
        setattr(view, RULE, ("permission", permissions))
        return view
    return wrap


def plain_page(request, title, message, status, link=None):
    """A message page that shows nothing from the database."""
    return HttpResponse(render_to_string("manager/message.html", {
        "title": title, "message": message,
        "link": link or (reverse("manager:home"), "Go to the portal start page")}), status=status)


def check(request, view_func):
    """Called by the login middleware for every /manager/ page. Returns None to let the view run."""
    request.manager = None
    rule = getattr(view_func, RULE, None)
    if rule is None:
        return plain_page(request, "Page not found", "This page does not exist.", 404)
    if not schema.installed():
        return plain_page(request, "Not set up yet", "The manager portal is not switched on yet. Please ask your admin.", 503,
                          link=("", ""))
    manager = sessions.current(request)
    request.manager = manager
    if manager:
        via = impersonate.by(request)
        actor.set_actor(f"manager: {manager.email}" + (f" (admin {via} looking)" if via else ""))
    kind, wanted = rule
    if kind == "public":
        return None
    if not manager:
        url = reverse("manager:login")
        target = request.get_full_path() if request.method in ("GET", "HEAD") else ""
        if target and target != reverse("manager:home"):
            url += "?" + urlencode({"next": target})
        return HttpResponseRedirect(url)
    if kind == "permission" and not manager.has_any(*wanted):
        return plain_page(request, "Not allowed", "Your login does not include this page. Ask your admin if you need it.", 403)
    return None
