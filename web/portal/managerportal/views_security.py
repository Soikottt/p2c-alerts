"""Two-step login for affiliate managers: the second step of the sign-in, and the "Two-step login" page."""
import time

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods, require_POST

from .. import impersonate, limiter, secnotice, twofa
from . import gate, maccounts, pages, passwords, paudit, sessions
from .views_auth import _safe_next

PENDING = "m_pending"


def key(account_id):
    return f"m:{account_id}"


@gate.public
@sensitive_post_parameters("code")
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
def login_verify(request):
    """Password was right; now the 6-digit code from the app, or one recovery code."""
    pending = request.session.get(PENDING)
    if request.manager or not isinstance(pending, dict) or int(time.time()) - int(pending.get("t", 0)) > 600:
        request.session.pop(PENDING, None)
        return HttpResponseRedirect(reverse("manager:home") if request.manager else reverse("manager:login"))
    account = sessions.account_row(pending["id"])
    if not account or not account["active"] or not account["manager_active"] or not account["password_hash"]:
        request.session.pop(PENDING, None)
        return HttpResponseRedirect(reverse("manager:login"))
    error, status = "", 200
    if request.method == "POST":
        typed = request.POST.get("code", "").strip()[:30]
        address = pages.address(request)
        limit_key = "2fa:" + key(account["id"])
        wait = limiter.reserve(limit_key, address)
        if wait:
            error, status = f"Too many wrong codes. Wait {max(1, (wait + 59) // 60)} minute(s) and try again.", 429
        else:
            ok = recovery = False
            if typed.replace(" ", "").isdigit():
                ok = twofa.check_code(key(account["id"]), typed)
            if not ok and len(typed.replace("-", "").replace(" ", "")) == 12:
                ok = recovery = twofa.use_recovery(key(account["id"]), typed)
            if ok:
                limiter.release(limit_key, address, success=True)
                request.session.pop(PENDING, None)
                sessions.log_in(request, account)
                maccounts.signed_in(account["id"], address, account["email"])
                if recovery:
                    secnotice.send("recovery_used", account["email"], f"manager; {twofa.recovery_left(key(account['id']))} recovery code(s) left", address)
                return HttpResponseRedirect(pending.get("next") or reverse("manager:home"))
            paudit.note("login_failed", "visitor", "unknown", account_id=account["id"], address=address)
            error = "That code is not right. Use the newest code from your app."
    return render(request, "manager/login_verify.html", {"error": error}, status=status)


@gate.signed_in
@sensitive_post_parameters("code", "password")
@sensitive_variables("password")
@require_http_methods(["GET", "HEAD", "POST"])
def security(request):
    manager = request.manager
    me, address = key(manager.account_id), pages.address(request)
    codes, error, setup = None, "", request.GET.get("setup") == "1"
    if request.method == "POST":
        if impersonate.by(request):
            error = "You are looking at this account as the admin. Two-step login cannot be changed here."
        else:
            action, code = request.POST.get("action", ""), request.POST.get("code", "")
            limit_key = "2fa:" + me
            wait = limiter.reserve(limit_key, address) if action in ("confirm", "off", "recovery") else 0
            if wait:
                error = "Too many wrong codes. Wait a few minutes and try again."
            elif action == "start" and not twofa.enabled(me):
                twofa.start_setup(me)
                return HttpResponseRedirect(reverse("manager:security") + "?setup=1")
            elif action == "confirm" and not twofa.enabled(me):
                codes = twofa.finish_setup(me, code)
                if codes:
                    limiter.release(limit_key, address, success=True)
                    secnotice.send("twofa_on", manager.email, "manager", address)
                    messages.success(request, "Two-step login is ON. Save your recovery codes below.")
                else:
                    error, setup = "That code is not right. Use the newest code in your app.", True
            elif action == "recovery" and twofa.enabled(me):
                if twofa.check_code(me, code):
                    limiter.release(limit_key, address, success=True)
                    codes = twofa.new_recovery(me)
                    messages.success(request, "New recovery codes made. The old ones do not work any more.")
                else:
                    error = "That code is not right."
            elif action == "off" and twofa.enabled(me):
                row = sessions.account_row(manager.account_id)
                pw = request.POST.get("password", "")
                if (row and 0 < len(pw) <= passwords.MAX and passwords.matches(pw, row["password_hash"])
                        and twofa.check_code(me, code)):
                    limiter.release(limit_key, address, success=True)
                    twofa.disable(me)
                    secnotice.send("twofa_off", manager.email, "manager switched it off", address)
                    messages.success(request, "Two-step login is OFF.")
                    return HttpResponseRedirect(reverse("manager:security"))
                error = "The password or the code is not right. Two-step login stays ON."
    on = twofa.enabled(me)
    context = {"enabled": on, "left": twofa.recovery_left(me) if on else 0, "codes": codes, "error": error, "setup": False,
               "by_admin": impersonate.by(request)}
    if setup and not on:
        secret = twofa.pending_secret(me)
        if secret:
            context.update(setup=True, secret_text=twofa.pretty(secret), qr=twofa.qr_data_uri(twofa.uri(manager.email, secret)))
    return pages.show(request, "manager/security.html", "account", context, 400 if error else 200)
