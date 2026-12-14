"""My security page: two-step login, recovery codes, sign out everywhere. And the "type your code again" step."""
import time

from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import limiter, secnotice, session, twofa
from .views import _address

STEPUP_SECONDS = 10 * 60


def _back():
    return HttpResponseRedirect(reverse("security"))


def _db_user(request):
    return request.p2c_user if request.p2c_user["source"] == "db" else None


@require_safe
def security_page(request, codes=None):
    me = request.p2c_user
    setup = False
    secret_text = qr = ""
    if me["source"] == "db" and not twofa.enabled(me["name"]):
        pending = twofa.pending_secret(me["name"])
        if pending and request.GET.get("setup"):
            setup, secret_text = True, twofa.pretty(pending)
            qr = twofa.qr_data_uri(twofa.uri(me["name"], pending))
    on = me["source"] == "db" and twofa.enabled(me["name"])
    return render(request, "portal/security.html", {
        "active": "security", "enabled": on, "left": twofa.recovery_left(me["name"]) if on else 0, "setup": setup,
        "secret_text": secret_text, "qr": qr, "env_admin": me["source"] == "env", "codes": codes})


@require_POST
def security_2fa_start(request):
    if not _db_user(request):
        return _back()
    twofa.start_setup(request.p2c_user["name"])
    return HttpResponseRedirect(reverse("security") + "?setup=1")


@sensitive_post_parameters("code")
@require_POST
def security_2fa_confirm(request):
    me = _db_user(request)
    if not me:
        return _back()
    address = _address(request)
    wait = limiter.reserve("2fa:" + me["name"], address)
    if wait:
        messages.error(request, "Too many wrong codes. Wait a few minutes and try again.")
        return HttpResponseRedirect(reverse("security") + "?setup=1")
    codes = twofa.finish_setup(me["name"], request.POST.get("code", ""))
    if not codes:
        messages.error(request, "That code is not right. Check the newest code in your app and try again.")
        return HttpResponseRedirect(reverse("security") + "?setup=1")
    limiter.release("2fa:" + me["name"], address, success=True)
    request.session[session.STEPUP] = int(time.time())
    secnotice.send("twofa_on", me["name"], "", address)
    messages.success(request, "Two-step login is ON. Save your recovery codes below.")
    return security_page(request, codes=codes)


@sensitive_post_parameters("pin", "code")
@require_POST
def security_2fa_off(request):
    me = _db_user(request)
    if not me or not twofa.enabled(me["name"]):
        return _back()
    address = _address(request)
    wait = limiter.reserve("2fa:" + me["name"], address)
    data = session.verify(me["name"], request.POST.get("pin", "")) if not wait else None
    if wait or not data or not twofa.check_code(me["name"], request.POST.get("code", "")):
        messages.error(request, "The PIN or the code is not right. Two-step login stays ON.")
        return _back()
    limiter.release("2fa:" + me["name"], address, success=True)
    twofa.disable(me["name"])
    secnotice.send("twofa_off", me["name"], "switched off by the user", address)
    messages.success(request, "Two-step login is OFF.")
    return _back()


@sensitive_post_parameters("code")
@require_POST
def security_recovery(request):
    me = _db_user(request)
    if not me or not twofa.enabled(me["name"]):
        return _back()
    address = _address(request)
    wait = limiter.reserve("2fa:" + me["name"], address)
    if wait or not twofa.check_code(me["name"], request.POST.get("code", "")):
        messages.error(request, "That code is not right.")
        return _back()
    limiter.release("2fa:" + me["name"], address, success=True)
    messages.success(request, "New recovery codes made. The old ones do not work any more.")
    return security_page(request, codes=twofa.new_recovery(me["name"]))


@require_POST
def security_signout(request):
    me = request.p2c_user
    at = twofa.revoke(me["name"])
    data = request.session.get(session.KEY)
    request.session[session.KEY] = {**data, "iat": at}                       # this browser stays signed in
    secnotice.send("signout_all", me["name"], "own logins", _address(request))
    messages.success(request, "All your other sign-ins were stopped.")
    return _back()


@require_POST
def security_signout_all(request):
    me = request.p2c_user
    if me["role"] != "admin":
        messages.error(request, "Only an admin can do this.")
        return _back()
    at = twofa.revoke_all_staff()
    data = request.session.get(session.KEY)
    request.session[session.KEY] = {**data, "iat": at}
    detail = "every staff login"
    if request.POST.get("managers") == "1":
        twofa.revoke_all_managers()
        detail += " and every manager login"
    secnotice.send("signout_all", me["name"], detail, _address(request))
    messages.success(request, "Done: " + detail + " must sign in again. You stay signed in here.")
    return _back()


def needs_stepup(request):
    """True when this admin has two-step login on but has not typed a code in the last 10 minutes."""
    me = request.p2c_user
    if me["source"] != "db" or not twofa.enabled(me["name"]):
        return False
    return int(time.time()) - int(request.session.get(session.STEPUP, 0)) > STEPUP_SECONDS


def stepup_redirect(request, url):
    return HttpResponseRedirect(reverse("stepup") + "?next=" + url)


@sensitive_post_parameters("code")
@csrf_protect
@require_http_methods(["GET", "HEAD", "POST"])
def stepup(request):
    me = request.p2c_user
    nxt = request.POST.get("next") or request.GET.get("next") or reverse("home")
    if not url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        nxt = reverse("home")
    if me["source"] != "db" or not twofa.enabled(me["name"]):
        return HttpResponseRedirect(nxt)
    error = ""
    if request.method == "POST":
        address = _address(request)
        wait = limiter.reserve("2fa:" + me["name"], address)
        if wait:
            error = "Too many wrong codes. Wait a few minutes."
        elif twofa.check_code(me["name"], request.POST.get("code", "")):
            limiter.release("2fa:" + me["name"], address, success=True)
            request.session[session.STEPUP] = int(time.time())
            return HttpResponseRedirect(nxt)
        else:
            error = "That code is not right."
    return render(request, "portal/stepup.html", {"error": error, "next": nxt, "active": ""})
