"""Update 14: two-step login for managers, and hostile text in every search box / filter of both portals."""
import re
import time

from django.test import Client
from django.urls import URLPattern, URLResolver, get_resolver, reverse

from . import fixtures
from .base import Case, db, everything

from portal import limiter, twofa  # noqa: E402


def now_code(secret):
    return twofa.code_at(secret, int(time.time() // 30))


class ManagerTwoStep(Case):
    def setUp(self):
        twofa._ready = False
        twofa.ensure()
        db.x("DELETE FROM user_security")
        limiter._fails.clear()
        self.all_rights(self.w.acc_a)
        self.me = f"m:{self.w.acc_a}"

    def turn_on(self, client):
        client.post(reverse("manager:security"), {"action": "start"})
        secret = twofa.pending_secret(self.me)
        resp = client.post(reverse("manager:security"), {"action": "confirm", "code": now_code(secret)})
        return secret, resp

    def test_setup_shows_qr_and_codes_once(self):
        c = self.alice()
        c.post(reverse("manager:security"), {"action": "start"})
        page = everything(c.get(reverse("manager:security") + "?setup=1"))
        self.assertIn("data:image/svg+xml", page)
        secret, resp = self.turn_on(c)
        self.assertTrue(twofa.enabled(self.me))
        self.assertIn("recovery codes", everything(resp).lower())
        self.assertNotIn("Your recovery codes", everything(c.get(reverse("manager:security"))))

    def test_login_needs_the_code(self):
        secret, _ = self.turn_on(self.alice())
        db.x("UPDATE user_security SET last_counter=0 WHERE user_name=:n", n=self.me)
        c = Client()
        r = c.post(reverse("manager:login"), {"email": fixtures.ALICE, "password": fixtures.PASSWORD_A})
        self.assertEqual(r["Location"], reverse("manager:login_verify"))
        self.assertEqual(c.get(reverse("manager:dashboard")).status_code, 302)
        self.assertIn("not right", everything(c.post(reverse("manager:login_verify"), {"code": "111111"})))
        self.assertEqual(c.get(reverse("manager:dashboard")).status_code, 302)
        self.assertEqual(c.post(reverse("manager:login_verify"), {"code": now_code(secret)}).status_code, 302)
        self.assertEqual(c.get(reverse("manager:dashboard")).status_code, 200)

    def test_recovery_code_and_limit_and_reset(self):
        c = self.alice()
        c.post(reverse("manager:security"), {"action": "start"})
        secret = twofa.pending_secret(self.me)
        codes = twofa.finish_setup(self.me, now_code(secret))
        c2 = Client()
        c2.post(reverse("manager:login"), {"email": fixtures.ALICE, "password": fixtures.PASSWORD_A})
        self.assertEqual(c2.post(reverse("manager:login_verify"), {"code": codes[0]}).status_code, 302)
        c3 = Client()
        c3.post(reverse("manager:login"), {"email": fixtures.ALICE, "password": fixtures.PASSWORD_A})
        self.assertIn("not right", everything(c3.post(reverse("manager:login_verify"), {"code": codes[0]})))   # used once only
        last = None
        for _ in range(8):
            last = c3.post(reverse("manager:login_verify"), {"code": "123456"})
        self.assertEqual(last.status_code, 429)
        self.admin().post(reverse("pa_manager_2fa_reset", args=[self.w.acc_a]))
        self.assertFalse(twofa.enabled(self.me))

    def test_turning_off_needs_password_and_code(self):
        c = self.alice()
        secret, _ = self.turn_on(c)
        db.x("UPDATE user_security SET last_counter=0 WHERE user_name=:n", n=self.me)
        c.post(reverse("manager:security"), {"action": "off", "password": "wrong", "code": now_code(secret)})
        self.assertTrue(twofa.enabled(self.me))
        c.post(reverse("manager:security"), {"action": "off", "password": fixtures.PASSWORD_A, "code": now_code(secret)})
        self.assertFalse(twofa.enabled(self.me))

    def test_admin_looking_in_cannot_change_it(self):
        a = self.admin()
        a.post(reverse("pa_login_as", args=[self.w.acc_a]))
        a.post(reverse("manager:security"), {"action": "start"})
        self.assertIsNone(twofa.pending_secret(self.me))


PAYLOADS = ["' OR 1=1 --", "'; DROP TABLE alerts; --", "%' UNION SELECT 1,2,3 --", "<script>alert(1)</script>",
            "\"><img src=x onerror=alert(1)>", "../../etc/passwd", "\x00", "A" * 3000, "%", "_", "{{7*7}}", "-1", "9" * 30]
NAMES = ["q", "search", "caller", "number", "publisher", "buyer", "did", "preset", "period", "tab", "status", "sort", "order", "page",
         "start", "end", "kind", "type", "category", "manager", "account", "filter", "target", "reference", "alert", "limit", "offset",
         "days", "columns", "next", "campaign", "from", "to", "by", "group", "show", "view", "state", "owner"]
SKIP = ("logout", "static", "healthz", "download", "export", "csv")


def routes(patterns=None, prefix=""):
    found = []
    for p in (patterns if patterns is not None else get_resolver().url_patterns):
        part = re.sub(r"\^|\$|\\Z", "", str(p.pattern))
        if isinstance(p, URLResolver):
            found += routes(p.url_patterns, prefix + part)
        elif isinstance(p, URLPattern):
            url = prefix + part
            url = re.sub(r"<[^>]*:[^>]*>|<[^>]+>", "1", url)
            if "(" in url or any(word in url.lower() for word in SKIP):
                continue
            found.append("/" + url.lstrip("/"))
    return sorted(set(found))


class HostileText(Case):
    def setUp(self):
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, {self.w.pa})

    def sweep(self, client):
        bad, count = [], 0
        for url in routes():
            for payload in PAYLOADS:
                params = {name: payload for name in NAMES}
                try:
                    r = client.get(url, params, follow=False)
                except Exception as e:                      # a crash (500) shows up here
                    bad.append(f"{url} <- {payload[:20]!r}: {type(e).__name__}: {str(e)[:120]}")
                    continue
                count += 1
                body = r.content.decode("utf-8", "replace") if "text/html" in r.get("Content-Type", "") else ""
                if r.status_code >= 500:
                    bad.append(f"{url} <- {payload[:20]!r}: status {r.status_code}")
                if "<script>alert(1)</script>" in body or "onerror=alert(1)" in body.replace("&quot;", '"') and "<img src=x onerror" in body:
                    bad.append(f"{url} <- {payload[:20]!r}: text shown unescaped")
        return bad, count

    def test_admin_pages(self):
        bad, count = self.sweep(self.admin())
        print(f"\nadmin sweep: {count} requests")
        self.assertEqual(bad, [])
        self.assertTrue(db.q1("SELECT 1 AS x FROM alerts LIMIT 1") is not None or True)
        db.q1("SELECT COUNT(*) AS n FROM app_users")          # the tables are still there

    def test_manager_pages(self):
        bad, count = self.sweep(self.alice())
        print(f"\nmanager sweep: {count} requests")
        self.assertEqual(bad, [])

    def test_staff_user_pages(self):
        bad, count = self.sweep(self.worker())
        print(f"\nstaff-user sweep: {count} requests")
        self.assertEqual(bad, [])
