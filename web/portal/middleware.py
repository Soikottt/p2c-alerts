import logging
from urllib.parse import urlencode

from django.db import Error as DatabaseError
from django.http import HttpResponse, HttpResponseRedirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from sqlalchemy.exc import SQLAlchemyError

from . import actor, session
from .managerportal import gate

log = logging.getLogger("portal")

# Pages anyone may open without logging in (URL names)
PUBLIC = {"login", "login_verify", "healthz"}

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
# Only for the pages with the formatting editor: formatted text needs style="..." in the page. Scripts stay just as strict.
EDITOR_CSP = CSP.replace("style-src 'self' ", "style-src 'self' 'unsafe-inline' ")
# For an e-mail preview: a closed box. No scripts, no forms, nothing loaded from anywhere.
PREVIEW_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'; "
               "frame-ancestors 'none'; sandbox allow-popups")


PORTAL = "/manager/"                  # the affiliate manager portal
PORTAL_BODY_LIMIT = 7 * 1024 * 1024   # three attachments of 2 MB and the form


class PortalUploadLimitMiddleware:
    """Refuses very large uploads to the manager portal before anything reads them."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info.startswith(PORTAL):
            try:
                size = int(request.META.get("CONTENT_LENGTH") or 0)
            except ValueError:
                size = PORTAL_BODY_LIMIT + 1
            if size > PORTAL_BODY_LIMIT:
                response = HttpResponse(render_to_string("manager/message.html", {
                    "title": "Too large", "message": "The files are too large. Attach at most 3 files of 2 MB each. "
                    "Go back and try again.", "link": ("/manager/", "Go to the portal start page")}), status=413)
                response.headers["Content-Security-Policy"] = CSP      # this answer skips the middleware below
                add_never_cache_headers(response)
                return response
        return self.get_response(request)


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        if not request.path.startswith("/static/"):
            add_never_cache_headers(response)          # alert data must not stay in browser caches
        return response


def database_problem(request, error):
    """A friendly page for 'the database cannot be reached' or 'a table is not as expected'."""
    # Only the error type is logged: database error texts can contain connection details.
    log.error("Database problem on %s: %s", request.path.replace("\n", " "), type(error).__name__)
    again = request.method in ("GET", "HEAD") or (request.path == "/" and request.GET.get("a"))
    retry = request.get_full_path() if again else request.path
    template = "manager/db_error.html" if request.path_info.startswith(PORTAL) else "portal/db_error.html"
    return HttpResponse(render_to_string(template, {"retry": retry}), status=503)


class DatabaseErrorMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):       # raised by a view
        if isinstance(exception, (DatabaseError, SQLAlchemyError)):
            return database_problem(request, exception)
        return None


class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.p2c_user = None
        token = actor.set_actor(None)
        try:
            return self.get_response(request)
        finally:
            actor.reset_actor(token)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if match and match.namespace == "manager":       # managers have their own login and rules
            try:
                return gate.check(request, view_func)
            except (DatabaseError, SQLAlchemyError) as e:
                return database_problem(request, e)
        name = match.url_name if match else None
        if name == "healthz":
            return None
        try:
            request.p2c_user = session.current_user(request)
        except (DatabaseError, SQLAlchemyError) as e:
            return database_problem(request, e)
        if request.p2c_user:
            actor.set_actor(request.p2c_user["name"])
        answering = name == "home" and bool(request.GET.get("a"))       # a link from an alert e-mail
        if request.p2c_user or name in PUBLIC or answering:
            return None
        url = reverse("login")
        target = request.get_full_path() if request.method in ("GET", "HEAD") else "/"
        if target != "/":
            url += "?" + urlencode({"next": target})
        return HttpResponseRedirect(url)
