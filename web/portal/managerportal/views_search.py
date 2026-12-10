"""Search box of the manager portal. Looks only at the manager's own publishers, numbers, calls and requests."""
from datetime import timedelta

from django.urls import reverse
from django.views.decorators.http import require_safe

import db  # main project

from . import data, gate, pages, prefs, present, store

SHOW = 20


def _words(request):
    return " ".join(request.GET.get("q", "").replace("\x00", "").split())[:100]


def _like(text):
    return "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@gate.signed_in
@require_safe
def search(request):
    manager = request.manager
    words = _words(request)
    short = 0 < len(words) < 2
    groups = []
    if len(words) >= 2 and manager.scope:
        like, digits = _like(words), "".join(ch for ch in words if ch.isdigit())
        scope, zone = list(manager.scope), prefs.zone()
        found = store.q(f"SELECT p.id, p.name FROM publishers p WHERE p.id {data.SCOPE} AND p.name ILIKE :w ORDER BY LOWER(p.name) LIMIT :n",
                        scope=scope, w=like, n=SHOW)
        if found and manager.has("publishers"):
            groups.append({"title": "Publishers", "items": [
                {"title": r["name"], "sub": "", "url": reverse("manager:calls") + f"?publisher={r['id']}" if manager.has("calls") else reverse("manager:publishers")}
                for r in found]})
        if manager.has("dids") and (digits or len(words) >= 3):
            found = store.q(f"SELECT d.id, d.number, d.status, p.name AS pub FROM dids d JOIN publishers p ON p.id = d.publisher_id "
                            f"WHERE d.publisher_id {data.SCOPE} AND (regexp_replace(d.number,'[^0-9]','','g') LIKE :digits OR d.label ILIKE :w) "
                            f"ORDER BY d.number LIMIT :n", scope=scope, digits=f"%{digits or 'x'}%", w=like, n=SHOW)
            if found:
                groups.append({"title": "Numbers (DIDs)", "items": [
                    {"title": r["number"], "sub": f"{r['pub']} · {r['status']}", "url": reverse("manager:dids") + f"?number={r['number']}"}
                    for r in found]})
        if manager.has("calls") and digits:
            since = db.now_utc() - timedelta(days=90)
            found = store.q(f"SELECT c.call_at, c.caller_number, d.number AS did, p.name AS pub FROM calls c "
                            f"LEFT JOIN dids d ON d.id = c.did_id LEFT JOIN publishers p ON p.id = c.publisher_id "
                            f"WHERE c.publisher_id {data.SCOPE} AND c.call_at >= :since "
                            f"AND regexp_replace(COALESCE(c.caller_number,''),'[^0-9]','','g') LIKE :digits "
                            f"ORDER BY c.call_at DESC LIMIT :n", scope=scope, since=since, digits=f"%{digits[:20]}%", n=SHOW)
            if found:
                groups.append({"title": "Calls by caller ID (last 90 days)", "more": reverse("manager:calls") + f"?period=Last+6+months&caller={digits[:20]}",
                               "items": [{"title": data.caller(r["caller_number"]), "sub": f"{present.when(r['call_at'], zone)} · {r['pub'] or '-'} · {r['did'] or '-'}",
                                          "url": reverse("manager:calls") + f"?period=Last+6+months&caller={digits[:20]}"} for r in found]})
        if manager.has("requests_view"):
            found = store.q("SELECT reference, status FROM manager_requests WHERE account_id=:a AND reference ILIKE :w "
                            "ORDER BY id DESC LIMIT :n", a=manager.account_id, w=like, n=SHOW)
            if found:
                groups.append({"title": "My requests", "items": [
                    {"title": r["reference"], "sub": r["status"], "url": reverse("manager:request_detail", args=[r["reference"]])} for r in found]})
    return pages.show(request, "manager/search.html", "", {"words": words, "short": short, "groups": groups})
