import ipaddress
import logging
import os
import time

from django.http import (HttpResponse, HttpResponseNotAllowed, HttpResponseNotFound, HttpResponseRedirect,
                         HttpResponseServerError)
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_protect
from django.views import defaults
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

import audit  # main project
import config  # main project
import db  # main project

from . import dbcheck, limiter, secnotice, session, twofa, views_answer
from .models import AppUser

log = logging.getLogger("portal")


def _address(request):
    # The LAST entry is the one the hosting proxy added itself; the first entries can be typed by the visitor.
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
    try:
        forwarded = str(ipaddress.ip_address(forwarded))
    except ValueError:
        forwarded = ""
    return (forwarded or request.META.get("REMOTE_ADDR", ""))[:64]


def _safe_next(request, value):
    if value and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure()):
        if value.split("?")[0] not in (reverse("login"), reverse("logout")):
            return value
    return reverse("home")


def _has_any_login():
    if config.get_secret("ADMIN_PIN"):
        return True
    try:
        return AppUser.objects.filter(active=True).exists()
    except Exception:
        return True          # the database problem is reported when somebody tries to log in


@sensitive_post_parameters("pin")
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
def login_view(request):
    next_url = _safe_next(request, request.POST.get("next") or request.GET.get("next"))
    if request.p2c_user:
        return HttpResponseRedirect(next_url)
    error, code, name = "", 200, ""
    if request.method == "POST":
        name = request.POST.get("name", "").strip()[:session.MAX_NAME]
        pin = request.POST.get("pin", "")
        if not name or not pin:
            error = "Write your name and PIN."
        else:
            address = _address(request)
            wait = limiter.reserve(name, address)
            if wait:
                minutes = max(1, (wait + 59) // 60)
                error = f"Too many wrong tries. Wait {minutes} minute{'s' if minutes != 1 else ''} and try again."
                code = 429
            else:
                try:
                    data = session.verify(name, pin)
                except Exception:
                    limiter.release(name, address, success=False)
                    raise
                if data:
                    limiter.release(name, address, success=True)
                    if data["source"] == "db" and twofa.enabled(data["name"]):      # the password was right, now the code
                        request.session.flush()
                        request.session[session.PENDING] = {"data": data, "t": int(time.time()), "next": next_url}
                        return HttpResponseRedirect(reverse("login_verify"))
                    return finish_login(request, data, next_url, address)
                log.info("Wrong name or PIN from %s", address.replace("\n", " ").replace("\r", " "))
                error = "Wrong name or PIN."
                if limiter.is_locked(name, address):
                    secnotice.send("lockout", name, "after wrong PIN tries", address)
    return render(request, "portal/login.html", {
        "error": error, "name": name, "next": next_url, "nobody": not _has_any_login()}, status=code)


def finish_login(request, data, next_url, address, how=""):
    """Everything that happens once a person is fully signed in (password, and the code when two-step login is on)."""
    session.log_in(request, data)
    _record("login", data["name"])
    if data["source"] == "env":
        secnotice.send("login_backup_admin", "admin", "signed in with the backup admin PIN (ADMIN_PIN)", address)
    elif data["role"] == "admin" and twofa.new_address(data["name"], address):
        secnotice.send("login_new_address", data["name"], "an admin signed in from an address not seen before", address)
    if data["role"] == "admin" and data["source"] == "db" and os.environ.get("REQUIRE_2FA", "").lower() in ("1", "true", "yes") \
            and not twofa.enabled(data["name"]):
        return HttpResponseRedirect(reverse("security"))
    return HttpResponseRedirect(next_url)


@sensitive_post_parameters("code")
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
def login_verify(request):
    """Second step of the login: the 6-digit code from the authenticator app, or one recovery code."""
    pending = request.session.get(session.PENDING)
    fresh = isinstance(pending, dict) and int(time.time()) - int(pending.get("t", 0)) < 600
    if request.p2c_user or not fresh:
        request.session.pop(session.PENDING, None)
        return HttpResponseRedirect(reverse("login") if not request.p2c_user else reverse("home"))
    data, error, code_status = pending["data"], "", 200
    if request.method == "POST":
        typed = request.POST.get("code", "").strip()[:30]
        address = _address(request)
        key = "2fa:" + data["name"]
        wait = limiter.reserve(key, address)
        if wait:
            error, code_status = f"Too many wrong codes. Wait {max(1, (wait + 59) // 60)} minute(s) and try again.", 429
        else:
            digits = "".join(ch for ch in typed if ch.isdigit())
            ok, used_recovery = False, False
            if len(digits) == twofa.DIGITS and typed.replace(" ", "").isdigit():
                ok = twofa.check_code(data["name"], typed)
            if not ok and len(typed.replace("-", "").replace(" ", "")) == 12:
                ok = used_recovery = twofa.use_recovery(data["name"], typed)
            if ok:
                limiter.release(key, address, success=True)
                request.session.pop(session.PENDING, None)
                if used_recovery:
                    secnotice.send("recovery_used", data["name"], f"{twofa.recovery_left(data['name'])} recovery code(s) left", address)
                response = finish_login(request, data, pending.get("next") or reverse("home"), address)
                request.session[session.STEPUP] = int(time.time())
                return response
            error = "That code is not right. Use the newest code from your app."
            if limiter.is_locked(key, address):
                secnotice.send("lockout", data["name"], "after wrong two-step codes", address)
    return render(request, "portal/login_verify.html", {"error": error, "name": data["name"]}, status=code_status)


def _record(action, name):
    """Same audit trail entry the Streamlit app writes. audit.log never raises."""
    audit.log(action, "user", name, who=name, detail="web app")


@require_POST
def logout_view(request):
    if impersonate.by(request):
        impersonate.stop(request)
        return redirect("users")
    _record("logout", request.p2c_user["name"])
    session.log_out(request)
    return redirect("login")


@require_safe
def healthz(request):
    """For 'is the app awake?' checks. Needs no login and does not touch the database."""
    return HttpResponse("ok", content_type="text/plain")


def home(request):
    if request.GET.get("a"):                           # a link from an alert e-mail: the answer page (no login)
        return require_http_methods(["GET", "HEAD", "POST"])(views_answer.answer)(request)
    if request.method not in ("GET", "HEAD"):
        return HttpResponseNotAllowed(["GET", "HEAD"])
    return redirect("needs_attention")


# Only "is it set?" is shown, never the value.
SECRET_NAMES = (
    ("DATABASE_URL", "Database (needed)"), ("DJANGO_SECRET_KEY", "Web app secret key (needed online)"),
    ("ADMIN_PIN", "Backup admin PIN"), ("RINGBA_API_TOKEN", "Read-from-Ringba buttons (the engine has its own)"),
    ("RINGBA_ACCOUNT_ID", "Read-from-Ringba buttons"), ("SMTP_USER", "Mail login (daily summary test)"),
    ("SMTP_PASSWORD", "Mail password (e-mail answer links, daily summary test)"), ("TELEGRAM_BOT_TOKEN", "Telegram test"),
    ("TELEGRAM_CHAT_ID", "Telegram test"),
)


def security_checks():
    """(ok?, sentence) lines for the System check page."""
    import auth
    out = []
    try:
        admins = [u for u in auth.users() if u["role"] == "admin" and u["active"]]
    except Exception:
        admins = []
    out.append((not config.get_secret("ADMIN_PIN"), "The backup admin PIN (ADMIN_PIN) is not set." if not config.get_secret("ADMIN_PIN")
                else "ADMIN_PIN is set. It skips two-step login. Remove it once a normal admin has two-step login on."))
    without = [u["name"] for u in admins if not twofa.enabled(u["name"])]
    out.append((not without and bool(admins), "Every admin has two-step login ON." if not without and admins
                else "Two-step login is OFF for admin(s): " + (", ".join(without) or "(no admin user yet)") + "."))
    out.append((bool(os.getenv("DJANGO_SECRET_KEY")), "The web app secret key is set." if os.getenv("DJANGO_SECRET_KEY") else "DJANGO_SECRET_KEY is missing."))
    return out


@require_safe
def status(request):
    if request.p2c_user["role"] != "admin":
        return render(request, "portal/message.html", {
            "title": "Admins only", "message": "This page is only for an admin."}, status=403)
    results, unknown = dbcheck.check()
    secrets = [(name, note, bool(config.get_secret(name) or os.getenv(name))) for name, note in SECRET_NAMES]
    checks = security_checks()
    import usage  # main project
    try:
        data_used = usage.summary(db.now_utc())
        data_used.update({"used_text": usage.human(data_used["used"]), "projected_text": usage.human(data_used["projected"]),
                          "avg_text": usage.human(data_used["avg_run"]),
                          "days": [(d, usage.human(b), min(100, round(b / max(1, data_used["limit_gb"] * 1024 ** 3 / 30) * 100)))
                                   for d, b in data_used["days"]]})
    except Exception:
        data_used = None
    return render(request, "portal/status.html", {"data_used": data_used,
        "active": "status", "results": results, "unknown": unknown, "sec_checks": checks,
        "healthy": dbcheck.is_healthy(results), "secrets": secrets})


def not_found(request, exception):
    if request.path_info.startswith("/manager/"):
        return HttpResponseNotFound(render_to_string("manager/404.html"))
    return defaults.page_not_found(request, exception)


def server_error(request):
    if request.path_info.startswith("/manager/"):
        return HttpResponseServerError(render_to_string("manager/500.html"))
    return defaults.server_error(request)


def csrf_failure(request, reason=""):
    if request.path_info.startswith("/manager/"):
        return render(request, "manager/message.html", {
            "title": "Please try again",
            "message": "This page was open for too long, or the browser blocked a cookie. Open the page again and retry. "
                       "Nothing was saved.",
            "link": (reverse("manager:home"), "Go to the portal start page")}, status=403)
    context = {"title": "Please try again",
               "message": "This page was open for too long, or the browser blocked a cookie. Open the page again and retry."}
    if request.path == reverse("home") and request.GET.get("a"):      # the answer page of an e-mail link
        context["message"] += " Nothing was saved yet."
        context["back"] = request.get_full_path()
    return render(request, "portal/message.html", context, status=403)
