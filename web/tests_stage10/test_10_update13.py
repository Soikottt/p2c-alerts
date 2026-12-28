"""Update 13: security (two-step login, PIN rules, sign out everywhere, security e-mails)."""
import base64
import time

from django.test import Client
from django.urls import reverse

from . import fixtures
from .base import Case, db, everything

import auth  # noqa: E402
from portal import limiter, strength, twofa  # noqa: E402


def now_code(secret):
    return twofa.code_at(secret, int(time.time() // 30))


class Rules(Case):
    def test_totp_matches_the_rfc_example(self):
        secret = base64.b32encode(b"12345678901234567890").decode().rstrip("=")
        self.assertEqual(twofa.code_at(secret, 59 // 30), "287082")

    def test_pin_strength(self):
        self.assertTrue(strength.problem("short1", "admin"))
        self.assertTrue(strength.problem("123456789", "admin"))
        self.assertTrue(strength.problem("aaaaaaaaaaaa", "admin"))
        self.assertTrue(strength.problem("1234567890", "admin"))
        self.assertTrue(strength.problem("password123", "admin"))
        self.assertEqual(strength.problem("blue-river-lamp-47", "admin"), "")
        self.assertEqual(strength.problem("sevenpw", "user") != "", True)
        self.assertEqual(strength.problem("eight-chars", "user"), "")
        self.assertTrue(strength.problem("zoe-forever-1", "user", "forever"))


class TwoStep(Case):
    def setUp(self):
        twofa._ready = False
        twofa.ensure()
        db.x("DELETE FROM user_security")
        db.x("DELETE FROM alerts WHERE alert_type='security_event'")
        limiter._fails.clear()
        db.set_setting("admin_emails", "owner@p2c.example")

    def turn_on(self, client, name="boss"):
        client.post(reverse("security_2fa_start"))
        secret = twofa.pending_secret(name)
        resp = client.post(reverse("security_2fa_confirm"), {"code": now_code(secret)})
        return secret, resp

    def test_setup_shows_qr_and_recovery_codes_once(self):
        c = self.admin()
        c.post(reverse("security_2fa_start"))
        page = everything(c.get(reverse("security") + "?setup=1"))
        self.assertIn("data:image/svg+xml", page)
        secret = twofa.pending_secret("boss")
        self.assertIn(twofa.pretty(secret), page)
        bad = c.post(reverse("security_2fa_confirm"), {"code": "000000"})
        self.assertFalse(twofa.enabled("boss"))
        resp = c.post(reverse("security_2fa_confirm"), {"code": now_code(secret)})
        self.assertTrue(twofa.enabled("boss"))
        text = everything(resp)
        self.assertIn("recovery codes", text.lower())
        self.assertNotIn("recovery codes</h2>", everything(c.get(reverse("security"))))
        self.assertEqual(twofa.recovery_left("boss"), 8)
        row = db.q1("SELECT totp_secret FROM user_security WHERE user_name='boss'")
        self.assertNotIn(secret, row["totp_secret"], "the secret is stored encrypted")

    def test_login_needs_the_code_and_each_code_works_once(self):
        secret, _ = self.turn_on(self.admin())
        db.x("UPDATE user_security SET last_counter=0 WHERE user_name='boss'")
        c = Client()
        r = c.post(reverse("login"), {"name": "boss", "pin": "pin-4471"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], reverse("login_verify"))
        self.assertEqual(c.get(reverse("needs_attention")).status_code, 302)          # still not signed in
        bad = c.post(reverse("login_verify"), {"code": "111111"})
        self.assertIn("not right", everything(bad))
        good = c.post(reverse("login_verify"), {"code": now_code(secret)})
        self.assertEqual(good.status_code, 302)
        self.assertEqual(c.get(reverse("needs_attention")).status_code, 200)
        c2 = Client()
        c2.post(reverse("login"), {"name": "boss", "pin": "pin-4471"})
        again = c2.post(reverse("login_verify"), {"code": now_code(secret)})          # the same code again
        self.assertIn("not right", everything(again))

    def test_recovery_code_works_once_and_sends_a_security_mail(self):
        c = self.admin()
        c.post(reverse("security_2fa_start"))
        secret = twofa.pending_secret("boss")
        codes = twofa.finish_setup("boss", now_code(secret))
        c2 = Client()
        c2.post(reverse("login"), {"name": "boss", "pin": "pin-4471"})
        self.assertEqual(c2.post(reverse("login_verify"), {"code": codes[0]}).status_code, 302)
        self.assertEqual(twofa.recovery_left("boss"), 7)
        c3 = Client()
        c3.post(reverse("login"), {"name": "boss", "pin": "pin-4471"})
        self.assertIn("not right", everything(c3.post(reverse("login_verify"), {"code": codes[0]})))
        mail = db.q1("SELECT subject, to_emails FROM alerts WHERE alert_type='security_event' AND subject ILIKE '%recovery%'")
        self.assertTrue(mail)
        self.assertIn("@", mail["to_emails"])

    def test_wrong_codes_are_limited(self):
        self.turn_on(self.admin())
        c = Client()
        c.post(reverse("login"), {"name": "boss", "pin": "pin-4471"})
        last = None
        for _ in range(7):
            last = c.post(reverse("login_verify"), {"code": "123456"})
        self.assertEqual(last.status_code, 429)

    def test_turn_off_needs_pin_and_code_and_admin_can_reset(self):
        c = self.admin()
        secret, _ = self.turn_on(c)
        db.x("UPDATE user_security SET last_counter=0 WHERE user_name='boss'")
        c.post(reverse("security_2fa_off"), {"pin": "wrong", "code": now_code(secret)})
        self.assertTrue(twofa.enabled("boss"))
        twofa.start_setup("worker"); sec = twofa.pending_secret("worker"); twofa.finish_setup("worker", now_code(sec))
        self.assertTrue(twofa.enabled("worker"))
        uid = [u["id"] for u in auth.users() if u["name"].lower() == fixtures.WORKER[0].lower()][0]
        # the admin has two-step login on and has typed a code a moment ago (setup), so the reset is allowed
        self.admin_session_with_code = True
        c.post(reverse("user_2fa_reset", args=[uid]))
        self.assertFalse(twofa.enabled(fixtures.WORKER[0]))
        self.assertTrue(db.q1("SELECT 1 AS x FROM alerts WHERE alert_type='security_event' AND subject ILIKE '%reset%'"))


class SignOutEverywhere(Case):
    def setUp(self):
        twofa._ready = False
        twofa.ensure()
        db.x("DELETE FROM user_security")
        limiter._fails.clear()

    def test_other_logins_stop_but_this_one_stays(self):
        a, b = self.admin(), self.admin()
        self.assertEqual(b.get(reverse("needs_attention")).status_code, 200)
        time.sleep(1.1)
        a.post(reverse("security_signout"))
        self.assertEqual(a.get(reverse("needs_attention")).status_code, 200)
        self.assertEqual(b.get(reverse("needs_attention")).status_code, 302)

    def test_sign_out_everybody_and_managers(self):
        self.all_rights(self.w.acc_a)
        a, w, m = self.admin(), self.worker(), self.alice()
        self.assertEqual(m.get(reverse("manager:dashboard")).status_code, 200)
        time.sleep(1.1)
        a.post(reverse("security_signout_all"), {"managers": "1"})
        self.assertEqual(w.get(reverse("needs_attention")).status_code, 302)
        self.assertEqual(m.get(reverse("manager:dashboard")).status_code, 302)
        self.assertEqual(a.get(reverse("needs_attention")).status_code, 200)

    def test_workers_cannot_sign_out_everybody(self):
        w = self.worker()
        a = self.admin()
        time.sleep(1.1)
        w.post(reverse("security_signout_all"))
        self.assertEqual(a.get(reverse("needs_attention")).status_code, 200)


class PinRulesAndMails(Case):
    def setUp(self):
        twofa._ready = False
        twofa.ensure()
        db.x("DELETE FROM user_security")
        db.x("DELETE FROM alerts WHERE alert_type='security_event'")
        db.set_setting("admin_emails", "owner@p2c.example")
        limiter._fails.clear()

    def test_weak_pin_refused_and_good_pin_mailed(self):
        c = self.admin()
        c.post(reverse("user_add"), {"name": "weakling", "pin": "abc12345", "again": "abc12345", "role": "admin"})
        self.assertFalse([u for u in auth.users() if u["name"] == "weakling"])
        c.post(reverse("user_add"), {"name": "solid", "pin": "blue-river-lamp-47", "again": "blue-river-lamp-47", "role": "admin"})
        self.assertTrue([u for u in auth.users() if u["name"] == "solid"])
        self.assertTrue(db.q1("SELECT 1 AS x FROM alerts WHERE alert_type='security_event' AND subject ILIKE '%user was added%'"))
        auth.delete_user("solid")

    def test_lockout_sends_one_mail_and_new_address_mail(self):
        c = Client()
        for _ in range(6):
            c.post(reverse("login"), {"name": "boss", "pin": "wrong-pin-x"})
        self.assertTrue(db.q1("SELECT 1 AS x FROM alerts WHERE alert_type='security_event' AND subject ILIKE '%Too many%'"))
        limiter._fails.clear()
        c1 = Client(REMOTE_ADDR="10.1.1.1")
        c1.post(reverse("login"), {"name": "boss", "pin": "pin-4471"})
        self.assertFalse(db.q1("SELECT 1 AS x FROM alerts WHERE alert_type='security_event' AND subject ILIKE '%new place%'"))
        c2 = Client(REMOTE_ADDR="10.2.2.2")
        c2.post(reverse("login"), {"name": "boss", "pin": "pin-4471"})
        self.assertTrue(db.q1("SELECT 1 AS x FROM alerts WHERE alert_type='security_event' AND subject ILIKE '%new place%'"))

    def test_security_page_banner_and_status(self):
        page = everything(self.admin().get(reverse("needs_attention")))
        self.assertIn("Two-step login is OFF", page)
        self.assertIn("Security", everything(self.admin().get(reverse("status"))))

    def test_login_as_needs_a_fresh_code_when_two_step_is_on(self):
        c = self.admin()
        c.post(reverse("security_2fa_start"))
        secret = twofa.pending_secret("boss")
        twofa.finish_setup("boss", now_code(secret))          # directly: no code typed in this browser session
        uid = [u["id"] for u in auth.users() if u["name"].lower() == fixtures.WORKER[0].lower()][0]
        r = c.post(reverse("user_login_as", args=[uid]))
        self.assertEqual(r["Location"].split("?")[0], reverse("stepup"))
