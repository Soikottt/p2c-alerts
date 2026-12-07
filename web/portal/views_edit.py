"""Adding and changing publishers and buyers, the affiliate managers on CC, and the target watchlist."""
from datetime import timedelta

from django.contrib import messages
from django.http import Http404, HttpResponseRedirect
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

import audit  # main project
import db  # main project

from . import bossowner, display, editing, tables
from .editing import Field

STATUSES = ("active", "paused", "terminated")


def _status(value):
    """The usual statuses, plus whatever the row has now (so saving never changes it by accident)."""
    names = list(STATUSES)
    if value and value not in names:
        names.append(value)
    return Field("status", "Status", "select", choices=tuple((s, s) for s in names), required=True)


def fields(kind, row=None):
    who = "publisher" if kind == "publisher" else "buyer"
    out = [Field("name", f"{who.capitalize()} name", required=True),
           Field(f"ringba_{who}_id", "Ringba ID", help=f"Leave empty for a {who} you add by hand."),
           _status((row or {}).get("status"))]
    if kind == "buyer":
        out.append(Field("watchlist", "Watchlist: e-mail me every time a call connects to this buyer", "check"))
    out += [Field(f"{who}_email", f"{who.capitalize()}’s own e-mail", "emails", max=500),
            Field(f"cc_{who}", f"CC the {who}", "check",
                  help="The alert’s own “CC publisher/buyer” switch must also be on."),
            Field("extra_cc", "Extra CC e-mails", "emails", help="Comma separated. Always copied on these alerts.", max=2000),
            Field("notes", "Notes", "area", max=5000)]
    return out


def _table(kind):
    return "publishers" if kind == "publisher" else "buyers"


def _row(kind, pk):
    row = db.q1(f"SELECT * FROM {_table(kind)} WHERE id=:i", i=pk)
    if not row:
        raise Http404(f"No such {kind}")
    return row


@require_http_methods(["GET", "HEAD", "POST"])
def add(request, kind):
    shape = fields(kind)
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_new(shape, request.POST)
        if ok:
            values["status"] = values["status"] or "active"
            pk = editing.insert(_table(kind), values, items, values["name"], {"created_at": db.now_utc()})
            if pk:
                messages.success(request, f"{kind.capitalize()} added.")
                return HttpResponseRedirect(reverse(f"{kind}_detail", args=[pk]))
        code = 400
    else:
        items = editing.blank(shape, {"status": "active", "watchlist": "0", f"cc_{kind}": "0"})
    return render(request, "portal/edit.html", {
        "active": _table(kind), "title": f"Add a {kind}", "back_url": reverse(_table(kind)),
        "back_title": _table(kind).capitalize(), "items": items, "button": f"Add {kind}",
        "sub": "It links by itself to its calls when the first one arrives."}, status=code)


@require_http_methods(["GET", "HEAD", "POST"])
def edit(request, kind, pk):
    row = _row(kind, pk)
    shape = fields(kind, row)
    here = reverse(f"{kind}_detail", args=[pk])
    code = 200
    if request.method == "POST":
        values, items, ok = editing.read_changes(shape, row, request.POST)
        if ok and editing.update(_table(kind), pk, values, row, items):
            messages.success(request, "Saved." if values else "Nothing changed.")
            return HttpResponseRedirect(here)
        code = 400
    else:
        items = editing.current(shape, row)
    return render(request, "portal/edit.html", {
        "active": _table(kind), "title": f"Edit {row['name'] or kind}", "back_url": here,
        "back_title": row["name"] or kind.capitalize(), "items": items, "button": "Save changes"}, status=code)


# ------------------------------------------------------------------ affiliate managers on CC
MODES = (("add", "Add these managers (keep the existing ones)"), ("replace", "Replace all managers with these"),
         ("remove", "Remove these managers"))


def _ids(values):
    return {int(v) for v in values if v.isascii() and v.isdigit() and len(v) <= 9}


def manager_names():
    """{publisher id: "Name, Name"} of the active affiliate managers."""
    out = {}
    for r in db.q("SELECT pm.publisher_id AS p, m.name FROM publisher_managers pm JOIN affiliate_managers m ON m.id=pm.manager_id "
                  "WHERE m.active=TRUE ORDER BY LOWER(m.name), m.id"):
        out.setdefault(r["p"], []).append(r["name"])
    return {key: ", ".join(names) for key, names in out.items()}


def manager_labels():
    """{publisher id: "Alice (owner), Bob (manages for the boss)"}: who looks after each publisher, active managers only.
    A publisher the boss owns shows every manager as "manages for the boss"."""
    boss = bossowner.boss_ids()
    out = {}
    for r in db.q("SELECT pm.publisher_id AS p, m.id AS m, m.name FROM publisher_managers pm JOIN affiliate_managers m ON m.id=pm.manager_id "
                  "WHERE m.active=TRUE ORDER BY LOWER(m.name), m.id"):
        out.setdefault(r["p"], []).append(f"{r['name']} (manages for the boss)" if r["p"] in boss else f"{r['name']} (owner)")
    return {key: ", ".join(names) for key, names in out.items()}


OWNERS = (("keep", "Do not change the owner"), ("boss", "The boss is the real owner (the manager only looks after it for the boss)"),
          ("manager", "Not boss-owned: the manager is the owner"))


def owner_info():
    """{publisher id: {"boss": bool, "owner": text, "managers": text}} for every publisher that has a manager or a boss mark."""
    names, boss = manager_names(), bossowner.boss_ids()
    out = {}
    for p in set(names) | boss:
        out[p] = {"boss": p in boss, "managers": names.get(p, ""), "owner": "Boss" if p in boss else names.get(p, "")}
    return out


@require_http_methods(["GET", "HEAD", "POST"])
def managers(request):
    """Give one or many publishers their affiliate managers (they get a copy of the publisher's alerts) and say who really owns them."""
    publishers = db.q("SELECT p.id, p.name, (SELECT COUNT(*) FROM dids d WHERE d.publisher_id=p.id AND d.status='active') AS dids "
                      "FROM publishers p ORDER BY LOWER(p.name), p.id")
    people = db.q("SELECT id, name, email FROM affiliate_managers WHERE active=TRUE ORDER BY LOWER(name), id")
    picked_p = _ids(request.POST.getlist("publisher") if request.method == "POST" else request.GET.getlist("publisher"))
    picked_m, mode, owner, code = set(), "add", "keep", 200
    if request.method == "POST":
        picked_m = _ids(request.POST.getlist("manager"))
        mode = request.POST.get("mode", "")
        owner = request.POST.get("owner", "keep")
        picked_p &= {p["id"] for p in publishers}
        picked_m &= {m["id"] for m in people}
        if owner not in dict(OWNERS):
            owner = "keep"
        if mode != "owner_only" and mode not in dict(MODES):
            mode, problem = "add", "Choose what to do."
        elif not picked_p:
            problem = "Tick at least one publisher."
        elif mode == "owner_only" and owner == "keep":
            problem = "Choose who the real owner is (step 4), or choose another action."
        elif mode != "owner_only" and not picked_m and mode != "replace":
            problem = "Tick at least one manager."
        elif mode != "owner_only" and not picked_m and request.POST.get("empty") != "1":
            problem = "To remove every manager from the ticked publishers, also tick “Yes, leave them without a manager”."
        else:
            if mode != "owner_only":
                _apply_managers(publishers, picked_p, picked_m, people, mode)
            if owner != "keep":
                _apply_owner(publishers, picked_p, owner == "boss", request.p2c_user["name"])
            messages.success(request, f"Done for {len(picked_p)} publisher(s).")
            return HttpResponseRedirect(reverse("publisher_managers"))
        messages.error(request, f"{problem} Nothing was changed.")
        code = 400
    info = owner_info()
    show = request.GET.get("show", "")
    rows = []
    for p in publishers:
        found = info.get(p["id"]) or {"boss": False, "managers": "", "owner": ""}
        rows.append({**p, "boss": found["boss"], "managers": found["managers"], "owner": found["owner"], "on": p["id"] in picked_p})
    nobody = sum(1 for p in rows if not p["managers"])
    boss_count = sum(1 for p in rows if p["boss"])
    if show == "none":
        rows = [p for p in rows if not p["managers"] or p["on"]]
    elif show == "boss":
        rows = [p for p in rows if p["boss"] or p["on"]]
    return render(request, "portal/managers.html", {
        "nobody": nobody, "boss_count": boss_count, "total": len(publishers), "owners": OWNERS, "owner": owner,
        "active": "publishers", "modes": MODES, "mode": mode, "people": people, "picked_m": picked_m, "publishers": rows}, status=code)


def _apply_owner(publishers, picked_p, boss, who):
    names = {p["id"]: p["name"] for p in publishers}
    before = owner_info()
    changed = bossowner.mark(picked_p, boss, who)
    after = owner_info()
    for p in changed:
        audit.log("changed", "publishers", p, old=(before.get(p, {}).get("owner") or "nobody")[:200],
                  new=(after.get(p, {}).get("owner") or "nobody")[:200],
                  detail=f"real owner of {names.get(p, p)}: {'the boss' if boss else 'the affiliate manager'}"[:300])


def _apply_managers(publishers, picked_p, picked_m, people, mode):
    chosen = ", ".join(m["name"] for m in people if m["id"] in picked_m) or "nobody"
    before = manager_names()
    for p in sorted(picked_p):
        if mode == "replace":
            # only the active managers are shown here, so only they are taken away
            db.x("DELETE FROM publisher_managers WHERE publisher_id=:p AND manager_id IN "
                 "(SELECT id FROM affiliate_managers WHERE active=TRUE)", p=p)
        for m in sorted(picked_m):
            if mode == "remove":
                db.x("DELETE FROM publisher_managers WHERE publisher_id=:p AND manager_id=:m", p=p, m=m)
            else:
                db.x("INSERT INTO publisher_managers (publisher_id, manager_id) VALUES (:p,:m) ON CONFLICT DO NOTHING", p=p, m=m)
    after = manager_names()
    for p in sorted(picked_p):
        if before.get(p) != after.get(p):
            audit.log("changed", "publishers", p, old=(before.get(p) or "no manager")[:200],
                      new=(after.get(p) or "no manager")[:200], detail=f"affiliate managers ({mode}: {chosen})"[:300])


# ------------------------------------------------------------------ target watchlist
def _targets():
    rows = db.q("""SELECT t.id, t.ringba_target_id AS target_id, t.name, COALESCE(t.buyer_name, b.name) AS buyer, t.watchlist
                   FROM targets t LEFT JOIN buyers b ON b.id = t.buyer_id
                   WHERE t.active = TRUE AND (t.buyer_id IS NULL OR COALESCE(b.status, 'active') = 'active')
                   ORDER BY buyer, t.name, t.id""")
    stats = {r["k"]: r for r in db.q(
        """SELECT LOWER(TRIM(target_name)) AS k, COUNT(*) AS n, SUM(CASE WHEN converted THEN 1 ELSE 0 END) AS conv,
                  MAX(call_at) AS last_call FROM calls WHERE call_at >= :s AND target_name IS NOT NULL
           GROUP BY LOWER(TRIM(target_name))""", s=db.now_utc() - timedelta(days=30))}
    seen = {}
    for r in rows:
        k = (r["name"] or "").strip().lower()
        seen[k] = seen.get(k, 0) + 1
        found = stats.get(k) or {}
        r["calls"], r["converted"] = int(found.get("n") or 0), int(found.get("conv") or 0)
        r["last_call"] = found.get("last_call")
    return rows, sorted(name for name, count in seen.items() if count > 1 and name)


@require_http_methods(["GET", "HEAD", "POST"])
def watchlist(request):
    rows, doubles = _targets()
    if request.method == "POST":
        shown = _ids(request.POST.getlist("shown"))
        was = _ids(request.POST.getlist("was_on"))
        now = _ids(request.POST.getlist("on"))
        changed = 0
        for r in rows:
            i = r["id"]
            if i not in shown:
                continue
            wanted, before = i in now, i in was
            if wanted == before or wanted == bool(r["watchlist"]):       # not touched here, or already so
                continue
            db.x("UPDATE targets SET watchlist=:w WHERE id=:i", w=wanted, i=i)
            audit.log("changed", "targets", i, old=str(bool(r["watchlist"])), new=str(wanted), detail="watchlist")
            changed += 1
        messages.success(request, f"Saved: {changed} changed." if changed else "Nothing changed.")
        return HttpResponseRedirect(reverse("target_watchlist"))
    tz = display.timezone()
    if tables.wants_csv(request):
        return tables.csv_response(
            "target_watchlist.csv", ["Target ID", "Target", "Buyer", "Watchlist", "Calls (30 days)", "Converted (30 days)", "Last call"],
            ([r["target_id"], r["name"], r["buyer"], "Yes" if r["watchlist"] else "No", r["calls"], r["converted"],
              db.to_dt(r["last_call"]).astimezone(tz).strftime("%Y-%m-%d %H:%M") if r["last_call"] else ""] for r in rows))
    shown = [{**r, "last": display.short(db.to_dt(r["last_call"]), tz) if r["last_call"] else "none in 30 days"} for r in rows]
    return render(request, "portal/watchlist.html", {
        "active": "buyers", "rows": shown, "on": sum(1 for r in rows if r["watchlist"]), "doubles": doubles[:5]})
