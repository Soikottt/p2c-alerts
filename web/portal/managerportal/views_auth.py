"""Signing in and out, the password link, the account page and notifications."""
import logging
import os
import time

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .. import impersonate, twofa
from . import data, gate, maccounts, notices, pages, passwords, paudit, pending, perms, prefs, present, sessions, throttle

log = logging.getLogger("portal")
WRONG = "Wrong e-mail or password, or this login is switched off."


def _safe_next(request, value):
    """Only a portal page of this site; anything else goes to the portal start page."""
    home = reverse("manager:home")
    if (value and value.startswith(home) and "\\" not in value
            and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()},
                                                require_https=request.is_secure())):
        path = value.split("?")[0]
        if ".." not in path and path not in (reverse("manager:login"), reverse("manager:logout")):
            return value
    return home


def _wait_words(seconds):
    minutes = max(1, (seconds + 59) // 60)
    return f"Too many wrong tries. Wait {minutes} minute{'s' if minutes != 1 else ''} and try again."


@gate.public
@sensitive_post_parameters("password")
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_variables("password")
def login(request):
    next_url = _safe_next(request, request.POST.get("next") or request.GET.get("next"))
    if request.manager:
        return HttpResponseRedirect(next_url)
    error, code, email = "", 200, ""
    if request.method == "POST":
        email = request.POST.get("email", "").replace("\x00", "").strip().lower()[:254]
        password = request.POST.get("password", "")
        if not email or not password:
            error = "Write your e-mail address and password."
        else:
            address = pages.address(request)
            attempt, wait = throttle.reserve(email, address)
            if wait:
                paudit.note("login_blocked", "visitor", "unknown", address=address)
                error, code = _wait_words(wait), 429
            else:
                account = maccounts.by_email(email)
                usable = bool(account and account["password_hash"] and len(password) <= passwords.MAX and "\x00" not in password)
                correct = passwords.matches(password[:passwords.MAX], account["password_hash"] if usable else None)
                if usable and correct and account["active"] and account["manager_active"]:
                    throttle.success(attempt)
                    if twofa.enabled(f"m:{account['id']}"):                  # password right: now the code
                        request.session.flush()
                        request.session["m_pending"] = {"id": account["id"], "t": int(time.time()), "next": next_url}
                        return HttpResponseRedirect(reverse("manager:login_verify"))
                    sessions.log_in(request, account)
                    maccounts.signed_in(account["id"], address, account["email"])
                    if os.environ.get("REQUIRE_MANAGER_2FA", "").lower() in ("1", "true", "yes"):
                        return HttpResponseRedirect(reverse("manager:security"))
                    return HttpResponseRedirect(next_url)
                # the typed e-mail is not logged: only the number of the login, when there is one
                paudit.note("login_failed", "visitor", "unknown", account_id=account["id"] if account else None,
                            address=address)
                error = WRONG
    return render(request, "manager/login.html", {"error": error, "email": email, "next": next_url}, status=code)


@gate.signed_in
@require_POST
def back_to_admin(request):
    """The admin was looking as this manager: put the admin login back."""
    if not impersonate.stop(request):
        return HttpResponseRedirect(reverse("manager:home"))
    return HttpResponseRedirect(reverse("pa_pending"))


@gate.signed_in
@require_POST
def logout(request):
    manager = request.manager
    if impersonate.by(request):
        return back_to_admin(request)
    maccounts.signed_out(manager.account_id, pages.address(request), manager.email)
    sessions.log_out(request)
    return HttpResponseRedirect(reverse("manager:login"))


@gate.public
@require_safe
def setup_link(request, token):
    """The one-time link from the admin. The secret leaves the address bar at once."""
    hashed = maccounts.token_hash(token)
    if not maccounts.account_for_link(hashed):
        return gate.plain_page(request, "This link no longer works",
                               "It was used already or it is too old. Ask your admin for a new link.", 410,
                               link=(reverse("manager:login"), "Go to the sign-in page"))
    request.session[sessions.SETUP_KEY] = hashed
    response = HttpResponseRedirect(reverse("manager:set_password"))
    response["Referrer-Policy"] = "no-referrer"
    return response


@gate.public
@sensitive_post_parameters("password", "again")
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_variables("password", "again")
def set_password(request):
    hashed = request.session.get(sessions.SETUP_KEY)
    account = maccounts.account_for_link(hashed)
    if not account:
        return gate.plain_page(request, "This link no longer works",
                               "It was used already or it is too old. Ask your admin for a new link.", 410,
                               link=(reverse("manager:login"), "Go to the sign-in page"))
    error, code = "", 200
    if request.method == "POST":
        password, again = request.POST.get("password", ""), request.POST.get("again", "")
        error = passwords.problem(password, again, account["email"], account["name"])
        if not error:
            if maccounts.use_link(hashed, password, pages.address(request)):
                sessions.log_out(request)
                messages.success(request, "Your password is saved. Sign in with your e-mail address and the new password.")
                return HttpResponseRedirect(reverse("manager:login"))
            error = "This link stopped working. Ask your admin for a new one."
        code = 400
    return render(request, "manager/set_password.html",
                  {"error": error, "email": account["email"], "minimum": passwords.MIN}, status=code)


@gate.signed_in
@sensitive_post_parameters("current", "password", "again")
@require_http_methods(["GET", "HEAD", "POST"])
@sensitive_variables("current", "password", "again")
def account(request):
    manager = request.manager
    error, code = "", 200
    if request.method == "POST" and impersonate.by(request):
        error, code = "You are looking at this account as the admin. The password cannot be changed here.", 400
    elif request.method == "POST":
        current = request.POST.get("current", "")
        password, again = request.POST.get("password", ""), request.POST.get("again", "")
        address = pages.address(request)
        attempt, wait = throttle.reserve(manager.email, address)
        if wait:
            error, code = _wait_words(wait), 429
        else:
            row = sessions.account_row(manager.account_id)
            if not current or len(current) > passwords.MAX or "\x00" in current or \
                    not passwords.matches(current, row["password_hash"]):
                error = "Your current password is not right."
            else:
                throttle.success(attempt)
                error = passwords.problem(password, again, manager.email, manager.name)
                if not error and password == current:
                    error = "The new password is the same as the old one."
                if not error:
                    fresh = maccounts.change_password(manager.account_id, password, manager.email, address)
                    sessions.log_in(request, fresh)
                    messages.success(request, "Password changed. Other devices have to sign in again.")
                    return HttpResponseRedirect(reverse("manager:account"))
            code = 400
    row = sessions.account_row(manager.account_id)
    rights = [(group, [label for key, label in items if manager.has(key)]) for group, items in perms.GROUPS]
    return pages.show(request, "manager/account.html", "account", {
        "error": error, "minimum": passwords.MIN, "zone": prefs.zone().key,
        "last_login": present.when(row["last_login_at"], prefs.zone()),
        "rights": [(g, names) for g, names in rights if names]}, code)


@gate.signed_in
@require_http_methods(["GET", "HEAD", "POST"])
def notifications(request):
    manager = request.manager
    if request.method == "POST":
        if not impersonate.by(request):
            notices.mark_read_by_manager(manager)
        return HttpResponseRedirect(reverse("manager:notifications"))
    try:
        page = min(max(int(request.GET.get("page")), 1), 100000)
    except (TypeError, ValueError):
        page = 1
    total, rows = notices.for_manager(manager, present.PER_PAGE, (page - 1) * present.PER_PAGE)
    zone = prefs.zone()
    base = reverse("manager:notifications")
    waiting, waiting_total, kinds = [], 0, data.alert_types(manager)
    if page == 1:
        waiting, waiting_total = pending.waiting_alerts(manager)
    return pages.show(request, "manager/notifications.html", "notifications", {
        "waiting": [{"title": f"Alert A{r['id']}: {kinds.get(r['alert_type'], r['alert_type'])}",
                     "message": " · ".join(x for x in (r["did"] and f"DID {r['did']}", ) if x),
                     "when": present.when(r["created_at"], zone),
                     "url": reverse("manager:alert_answer", args=[r["id"]])} for r in waiting],
        "waiting_total": waiting_total, "waiting_more": max(0, waiting_total - len(waiting)),
        "rows": [{"title": r["title"], "message": r["message"], "when": present.when(r["created_at"], zone),
                  "new": r["read_at"] is None, "url": reverse("manager:request_detail", args=[r["reference"]])} for r in rows],
        "page": {"page": page, "pages": max(1, (total + present.PER_PAGE - 1) // present.PER_PAGE)},
        "previous_url": f"{base}?page={page - 1}" if page > 1 else "",
        "next_url": f"{base}?page={page + 1}" if page * present.PER_PAGE < total else ""})
