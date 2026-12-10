"""Blacklisted publishers: the boss adds or removes a publisher with a note. Everybody who can open the app can read the list."""
from django.contrib import messages
from django.http import HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe

import blacklist  # main project
import db  # main project

from . import display
from .views_edit import owner_info


def owners_of(publisher_ids):
    info = owner_info()
    return {p: (info.get(p) or {}).get("owner") or "NOBODY - assign one" for p in publisher_ids}


def _is_admin(request):
    return request.p2c_user["role"] == "admin"


@require_safe
def blacklist_page(request):
    tz = display.timezone()
    rows = blacklist.rows()
    owners = owners_of([r["publisher_id"] for r in rows])
    shown = [{"publisher_id": r["publisher_id"], "name": r["name"], "owner": owners[r["publisher_id"]], "note": r["note"],
              "added_by": r["added_by"] or "-", "added": display.when(db.to_dt(r["added_at"]), tz),
              "last_call": display.when(db.to_dt(r["last_call"]), tz) if r["last_call"] else "no calls yet"} for r in rows]
    listed = {r["publisher_id"] for r in rows}
    choices = [p for p in db.q("SELECT id, name FROM publishers ORDER BY LOWER(name), id") if p["id"] not in listed]
    return render(request, "portal/blacklist.html", {"active": "blacklist", "rows": shown, "choices": choices,
                                                      "can_edit": _is_admin(request), "max_note": blacklist.MAX_NOTE})


def _back():
    return HttpResponseRedirect(reverse("blacklist"))


@require_POST
def blacklist_add(request):
    if not _is_admin(request):
        messages.error(request, "Only the admin can change the blacklist.")
        return _back()
    raw = request.POST.get("publisher", "")
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 9):
        messages.error(request, "Choose a publisher.")
        return _back()
    ok, why = blacklist.add(int(raw), request.POST.get("note", ""), request.p2c_user["name"])
    messages.success(request, "Publisher blacklisted. Every portal shows it now.") if ok else messages.error(request, why)
    return _back()


@require_POST
def blacklist_remove(request, pk):
    if not _is_admin(request):
        messages.error(request, "Only the admin can change the blacklist.")
        return _back()
    if blacklist.remove(pk, request.p2c_user["name"], request.POST.get("note", "")):
        messages.success(request, "Removed from the blacklist. This publisher is allowed again.")
    else:
        messages.error(request, "This publisher is not on the blacklist.")
    return _back()


@require_POST
def blacklist_note(request, pk):
    if not _is_admin(request):
        messages.error(request, "Only the admin can change the blacklist.")
        return _back()
    if blacklist.update_note(pk, request.POST.get("note", ""), request.p2c_user["name"]):
        messages.success(request, "Note saved.")
    else:
        messages.error(request, "Write the reason (note) first.")
    return _back()
