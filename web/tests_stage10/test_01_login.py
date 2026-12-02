"""Signing in and out (spec tests 1-4), sessions, password links, brute-force protection, redirects."""
import re
import threading
from datetime import timedelta
from unittest import mock

from . import base, fixtures
from .base import Case, Client, cookie_text, db, reverse

from portal.managerportal import maccounts, passwords, sessions, throttle  # noqa: E402

LOGIN = reverse("manager:login")


def post_login(client, email=fixtures.ALICE, password=fixtures.PASSWORD_A, **extra):
    return client.post(LOGIN, {"email": email, "password": password, **extra})


class ExistingStaffLogin(Case):
    def test_01_admin_login_still_works(self):
        client = self.admin()
        self.assertEqual(client.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(client.get(reverse("pa_managers")).status_code, 200)

    def test_01_admin_pin_from_environment_still_works(self):
        with mock.patch.dict("os.environ", {"ADMIN_PIN": "environment-pin-1"}):
            client = Client()
            response = client.post(reverse("login"), {"name": "admin", "pin": "environment-pin-1"})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(client.get(reverse("pa_managers")).status_code, 200)

    def test_02_internal_pin_user_login_still_works(self):
        client = self.worker()
        self.assertEqual(client.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(client.get(reverse("pa_managers")).status_code, 403)

    def test_02_wrong_staff_pin_refused(self):
        client = Client()
        response = client.post(reverse("login"), {"name": fixtures.WORKER[0], "pin": "0000000"})
        self.assertNotEqual(response.status_code, 302)
        self.assertEqual(client.get(reverse("dashboard")).status_code, 302)

    def test_a_manager_password_does_not_open_the_staff_login(self):
        client = Client()
        for name in (fixtures.ALICE, "Alice Anders"):
            client.post(reverse("login"), {"name": name, "pin": fixtures.PASSWORD_A})
            self.assertEqual(client.get(reverse("dashboard")).status_code, 302)

    def test_a_staff_pin_does_not_open_the_manager_portal(self):
        client = Client()
        self.assertEqual(post_login(client, fixtures.ADMIN[0], fixtures.ADMIN[1]).status_code, 200)
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)


class ManagerLogin(Case):
    def setUp(self):
        db.x("DELETE FROM manager_login_attempts")
        db.x("UPDATE manager_accounts SET active=TRUE")
        db.x("UPDATE affiliate_managers SET active=TRUE")

    def test_03_email_and_password_sign_in(self):
        client = Client()
        before = db.now_utc()
        response = post_login(client, "  ALICE@Aff.Example ")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/manager/")
        self.assertEqual(client.get("/manager/", follow=True).status_code, 200)
        row = db.q1("SELECT last_login_at FROM manager_accounts WHERE id=:i", i=self.w.acc_a)
        self.assertGreaterEqual(db.to_dt(row["last_login_at"]), before)
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM manager_audit WHERE action='login' AND account_id=:a",
                                   a=self.w.acc_a))

    def test_passwords_are_stored_hashed_only(self):
        for row in db.q("SELECT password_hash FROM manager_accounts"):
            self.assertRegex(row["password_hash"], r"^pbkdf2_sha256\$\d{6,}\$")
        dump = " ".join(str(v) for table in ("manager_accounts", "manager_audit", "audit_log", "manager_login_attempts")
                        for row in db.q(f"SELECT * FROM {table}") for v in row.values())
        for secret in (fixtures.PASSWORD_A, fixtures.PASSWORD_B):
            self.assertNotIn(secret, dump)

    def test_session_cookie_holds_no_password_or_personal_data(self):
        client = self.alice()
        text = cookie_text(client.cookies["sessionid"].value)
        self.assertNotIn(fixtures.PASSWORD_A, text)
        self.assertNotIn("pbkdf2", text)
        self.assertNotIn(fixtures.ALICE, text)
        self.assertTrue(client.cookies["sessionid"]["httponly"])
        self.assertEqual(client.cookies["sessionid"]["samesite"], "Lax")
        self.assertEqual(int(client.cookies["sessionid"]["max-age"]), 12 * 3600)

    def test_04_wrong_password_unknown_address_and_empty_are_refused_alike(self):
        for email, password in ((fixtures.ALICE, "wrong-password-123"), ("nobody@aff.example", "wrong-password-123"),
                                (fixtures.ALICE, fixtures.PASSWORD_B), (fixtures.ALICE, "x" * 5000),
                                (fixtures.ALICE, "abc\x00def"), ("' OR 1=1 --", "x")):
            db.x("DELETE FROM manager_login_attempts")
            client = Client()
            response = post_login(client, email, password)
            self.assertEqual(response.status_code, 200, email)
            text = response.content.decode()
            self.assertIn("Wrong e-mail or password", text)
            if len(password) > 5:
                self.assertNotIn(password[:50], text)
            self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)
        for email, password in (("", ""), (fixtures.ALICE, "")):
            response = post_login(Client(), email, password)
            self.assertIn("Write your e-mail address and password", response.content.decode())

    def test_04_switched_off_login_is_refused(self):
        maccounts.set_active(self.w.acc_a, False, fixtures.ADMIN[0])
        response = post_login(Client())
        self.assertEqual(response.status_code, 200)
        self.assertIn("switched off", response.content.decode())

    def test_04_inactive_affiliate_manager_is_refused(self):
        db.x("UPDATE affiliate_managers SET active=FALSE WHERE id=:i", i=self.w.ma)
        self.assertEqual(post_login(Client()).status_code, 200)

    def test_04_login_without_password_is_refused(self):
        db.x("DELETE FROM manager_login_attempts")
        stored = db.q1("SELECT password_hash FROM manager_accounts WHERE id=:i", i=self.w.acc_a)["password_hash"]
        db.x("UPDATE manager_accounts SET password_hash=NULL WHERE id=:i", i=self.w.acc_a)
        try:
            for password in ("", "None", fixtures.PASSWORD_A):
                client = Client()
                post_login(client, password=password)
                self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)
        finally:
            db.x("UPDATE manager_accounts SET password_hash=:p WHERE id=:i", p=stored, i=self.w.acc_a)

    def test_deactivation_ends_an_open_session_at_once(self):
        client = self.alice()
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 200)
        maccounts.set_active(self.w.acc_a, False, fixtures.ADMIN[0])
        response = client.get(reverse("manager:dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].startswith(LOGIN))
        maccounts.set_active(self.w.acc_a, True, fixtures.ADMIN[0])
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302, "the old session must stay ended")

    def test_switching_off_the_affiliate_manager_ends_the_session(self):
        client = self.alice()
        db.x("UPDATE affiliate_managers SET active=FALSE WHERE id=:i", i=self.w.ma)
        self.assertEqual(client.get(reverse("manager:calls")).status_code, 302)

    def test_logout_ends_the_session_and_copied_cookies(self):
        client = self.alice()
        copied = client.cookies["sessionid"].value
        self.assertEqual(client.get(reverse("manager:logout")).status_code, 405)
        self.assertEqual(client.post(reverse("manager:logout")).status_code, 302)
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)
        thief = Client()
        thief.cookies["sessionid"] = copied
        self.assertEqual(thief.get(reverse("manager:dashboard")).status_code, 302)

    def test_session_expires_after_the_maximum_time(self):
        client = self.alice()
        start = sessions._now()
        step = 100 * 60
        for n in range(1, 10):                                # keeps clicking: idle time never runs out
            with mock.patch.object(sessions, "_now", return_value=start + n * step):
                status = client.get(reverse("manager:dashboard")).status_code
            self.assertEqual(status, 200 if n * step < 12 * 3600 else 302, f"after {n * step / 3600:.1f} hours")
            if status == 302:
                return
        self.fail("the session never expired")

    def test_session_expires_when_idle(self):
        client = self.alice()
        start = sessions._now()
        with mock.patch.object(sessions, "_now", return_value=start + 119 * 60):
            self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 200)
        with mock.patch.object(sessions, "_now", return_value=start + (119 + 121) * 60):
            self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)

    def test_session_is_rotated_at_login_and_when_rights_change(self):
        client = Client()
        client.get(LOGIN)
        before = client.cookies["sessionid"].value if "sessionid" in client.cookies else ""
        post_login(client)
        first = client.cookies["sessionid"].value
        self.assertNotEqual(before, first)
        client.get(reverse("manager:dashboard"))
        import time
        time.sleep(1.1)                                     # signed cookies change with the clock second
        self.set_rights(self.w.acc_a, ["dashboard"])
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 200)
        self.assertNotEqual(client.cookies["sessionid"].value, first)
        self.all_rights(self.w.acc_a)

    def test_signing_in_as_manager_throws_away_a_staff_session(self):
        client = self.admin()
        post_login(client)
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 200)
        for name in ("dashboard", "buyers", "pa_managers"):
            self.assertEqual(client.get(reverse(name)).status_code, 302, name)

    def test_waiting_staff_messages_are_not_shown_to_a_manager(self):
        client = self.admin()
        from django.contrib.messages.storage.cookie import CookieStorage
        from django.http import HttpResponse
        from django.test import RequestFactory
        from django.contrib import messages
        request = RequestFactory().get("/")
        request._messages = CookieStorage(request)
        messages.success(request, f"Saved buyer {fixtures.BUYER}")
        holder = HttpResponse()
        request._messages.update(holder)
        client.cookies["messages"] = holder.cookies["messages"].value
        response = client.post(LOGIN, {"email": fixtures.ALICE, "password": fixtures.PASSWORD_A}, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assert_no_secrets(response.content.decode(), "on the first manager page")
        self.assert_no_secrets(client.get(reverse("manager:account")).content.decode(), "on the account page")
        left = client.cookies.get("messages")
        self.assertTrue(left is None or "SENTINEL" not in cookie_text(left.value))

    def test_no_open_redirect(self):
        bad = ["https://evil.example/", "//evil.example/manager/", "/\\evil.example", "/manager/\\evil.example",
               "/login/", "/manager/../login/", "/manager/login/", "/manager/logout/", "javascript:alert(1)",
               "http:/manager/", "/dashboard/", " //evil.example", "/manager//..//..//evil"]
        for value in bad:
            db.x("DELETE FROM manager_login_attempts")
            response = post_login(Client(), next=value)
            self.assertEqual(response.headers["Location"], "/manager/", value)
            response = self.alice().get(LOGIN, {"next": value})
            self.assertEqual(response.headers["Location"], "/manager/", value)
        response = post_login(Client(), next="/manager/calls/?period=Today")
        self.assertEqual(response.headers["Location"], "/manager/calls/?period=Today")

    def test_deep_link_asks_to_sign_in_and_comes_back(self):
        response = Client().get("/manager/calls/?publisher=1")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/manager/login/?next=%2Fmanager%2Fcalls%2F%3Fpublisher%3D1")

    def test_login_and_logout_need_the_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        response = post_login(client)
        self.assertEqual(response.status_code, 403)
        self.assert_no_secrets(response)
        self.assertNotIn("Alerts", response.content.decode().replace("E-mail alerts", ""))
        token = self.csrf_token(client, LOGIN)
        self.assertEqual(post_login(client, csrfmiddlewaretoken=token).status_code, 302)
        self.assertEqual(client.post(reverse("manager:logout")).status_code, 403)
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 200)

    def test_pages_are_not_cached(self):
        client = self.alice()
        for url in (LOGIN, reverse("manager:dashboard"), reverse("manager:calls") + "?download=csv"):
            response = client.get(url)
            self.assertIn("no-store", response.headers.get("Cache-Control", ""), url)
            self.assertIn("script-src 'self'", response.headers.get("Content-Security-Policy", ""), url)


class Throttle(Case):
    def setUp(self):
        db.x("DELETE FROM manager_login_attempts")

    def test_five_wrong_tries_block_the_sixth_even_with_the_right_password(self):
        client = Client(REMOTE_ADDR="10.9.9.1")
        for n in range(5):
            self.assertEqual(post_login(client, password="wrong-password-1").status_code, 200, n)
        response = post_login(client)
        self.assertEqual(response.status_code, 429)
        self.assertIn("Wait", response.content.decode())
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM manager_audit WHERE action='login_blocked'"))
        # another computer is not blocked by that one
        self.assertEqual(post_login(Client(REMOTE_ADDR="10.9.9.2")).status_code, 302)
        # and after the waiting time the first one works again
        later = db.now_utc() + timedelta(minutes=16)
        with mock.patch.object(db, "now_utc", return_value=later):
            self.assertEqual(post_login(Client(REMOTE_ADDR="10.9.9.1")).status_code, 302)

    def test_many_addresses_cannot_guess_one_login_for_ever(self):
        codes = [post_login(Client(REMOTE_ADDR=f"10.8.{n}.1"), password="wrong-password-1").status_code for n in range(27)]
        self.assertEqual(codes.count(200), 25)
        self.assertEqual(codes[-1], 429)

    def test_one_address_cannot_try_many_logins(self):
        client = Client(REMOTE_ADDR="10.7.7.7")
        codes = [post_login(client, email=f"user{n}@x.example", password="wrong-password-1").status_code for n in range(33)]
        self.assertEqual(codes.count(200), 30)
        self.assertEqual(codes[-1], 429)

    def test_a_correct_password_starts_the_count_again(self):
        client = Client(REMOTE_ADDR="10.6.6.6")
        for _ in range(4):
            post_login(client, password="wrong-password-1")
        self.assertEqual(post_login(client).status_code, 302)
        client = Client(REMOTE_ADDR="10.6.6.6")
        for _ in range(4):
            self.assertEqual(post_login(client, password="wrong-password-1").status_code, 200)
        self.assertEqual(post_login(client).status_code, 302)

    def test_tries_at_the_same_moment_are_counted_one_by_one(self):
        results = []

        def attempt():
            results.append(throttle.reserve(fixtures.ALICE, "10.5.5.5"))

        threads = [threading.Thread(target=attempt) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(results), 20)
        self.assertEqual(sum(1 for r in results if r[0]), 5)

    def test_typed_addresses_are_not_stored(self):
        post_login(Client(), email="my-secret-typed-here@x.example", password="wrong-password-1")
        for row in db.q("SELECT * FROM manager_login_attempts"):
            self.assertNotIn("my-secret", str(row))
        for row in db.q("SELECT * FROM manager_audit"):
            self.assertNotIn("my-secret", str(row))


class PasswordLinks(Case):
    def setUp(self):
        db.x("DELETE FROM manager_login_attempts")

    def link(self, account=None):
        admin = self.admin()
        response = admin.post(reverse("pa_manager_link", args=[account or self.w.acc_a]))
        self.assertEqual(response.status_code, 200)
        found = re.search(r"http://testserver(/manager/setup/[A-Za-z0-9_-]+/)", response.content.decode())
        self.assertIsNotNone(found)
        return found.group(1)

    def test_the_link_sets_a_password_once(self):
        url = self.link()
        token = url.rstrip("/").split("/")[-1]
        dump = str(db.q("SELECT * FROM manager_accounts")) + str(db.q("SELECT * FROM manager_audit"))
        self.assertNotIn(token, dump, "only a hash of the link is stored")
        client = Client()
        response = client.get(url)
        self.assertEqual(response.headers["Location"], "/manager/set-password/")
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        page = client.get("/manager/set-password/")
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(token, page.content.decode())
        for first, second in (("short", "short"), ("1234567890123", "1234567890123"), ("password123", "password123"),
                              ("brand-New-phrase-1", "brand-New-phrase-2"), ("aaaaaaaaaaaaaa", "aaaaaaaaaaaaaa"),
                              ("alice@aff.example", "alice@aff.example"), (" padded password ", " padded password "),
                              ("x" * 200, "x" * 200)):
            response = client.post("/manager/set-password/", {"password": first, "again": second})
            self.assertEqual(response.status_code, 400, first)
            self.assertNotIn(first.strip(), response.content.decode().replace("alice@aff.example", ""))
        other = Client()
        other.get(url)
        response = client.post("/manager/set-password/", {"password": "brand-New-phrase-1", "again": "brand-New-phrase-1"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get("/manager/set-password/").status_code, 410)
        self.assertEqual(Client().get(url).status_code, 410)
        late = other.post("/manager/set-password/", {"password": "someone-Else-77", "again": "someone-Else-77"})
        self.assertEqual(late.status_code, 410)
        self.assertEqual(post_login(Client(), password="brand-New-phrase-1").status_code, 302)
        self.assertEqual(post_login(Client(), password="someone-Else-77").status_code, 200)
        self.assertEqual(post_login(Client(), password=fixtures.PASSWORD_A).status_code, 200)
        db.x("DELETE FROM manager_login_attempts")
        token_a = maccounts.new_link(self.w.acc_a, "boss")
        maccounts.use_link(maccounts.token_hash(token_a), fixtures.PASSWORD_A, "127.0.0.1")

    def test_old_expired_and_switched_off_links_fail(self):
        first = self.link()
        second = self.link()
        self.assertEqual(Client().get(first).status_code, 410, "a newer link ends the older one")
        self.assertEqual(Client().get(second).status_code, 302)
        with mock.patch.object(db, "now_utc", return_value=db.now_utc() + timedelta(hours=73)):
            self.assertEqual(Client().get(second).status_code, 410)
        db.x("UPDATE affiliate_managers SET active=FALSE WHERE id=:i", i=self.w.ma)
        self.assertEqual(Client().get(second).status_code, 410)
        db.x("UPDATE affiliate_managers SET active=TRUE WHERE id=:i", i=self.w.ma)
        maccounts.set_active(self.w.acc_a, False, "boss")
        self.assertEqual(Client().get(second).status_code, 410)
        response = self.admin().post(reverse("pa_manager_link", args=[self.w.acc_a]), follow=True)
        self.assertNotIn("/manager/setup/", response.content.decode())
        maccounts.set_active(self.w.acc_a, True, "boss")
        self.assertEqual(Client().get("/manager/setup/not-a-real-token/").status_code, 410)
        self.assertEqual(Client().get("/manager/set-password/").status_code, 410)

    def test_a_new_password_ends_other_sessions(self):
        elsewhere = self.alice()
        token = maccounts.new_link(self.w.acc_a, "boss")
        maccounts.use_link(maccounts.token_hash(token), fixtures.PASSWORD_A, "127.0.0.1")
        self.assertEqual(elsewhere.get(reverse("manager:dashboard")).status_code, 302)

    def test_admin_can_remove_a_password(self):
        client = self.bob()
        response = self.admin().post(reverse("pa_manager_unpassword", args=[self.w.acc_b]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)
        self.assertEqual(post_login(Client(), fixtures.BOB, fixtures.PASSWORD_B).status_code, 200)
        token = maccounts.new_link(self.w.acc_b, "boss")
        maccounts.use_link(maccounts.token_hash(token), fixtures.PASSWORD_B, "127.0.0.1")

    def test_a_changed_sign_in_address_ends_sessions_and_links(self):
        client = self.bob()
        url = self.link(self.w.acc_b)
        maccounts.set_email(self.w.acc_b, "robert@aff.example", "boss")
        self.assertEqual(client.get(reverse("manager:dashboard")).status_code, 302)
        self.assertEqual(Client().get(url).status_code, 410)
        self.assertEqual(post_login(Client(), fixtures.BOB, fixtures.PASSWORD_B).status_code, 200)
        self.assertEqual(post_login(Client(), "robert@aff.example", fixtures.PASSWORD_B).status_code, 302)
        maccounts.set_email(self.w.acc_b, fixtures.BOB, "boss")

    def test_changing_the_own_password(self):
        here, elsewhere = self.alice(), self.alice()
        url = reverse("manager:account")
        for data in ({"current": "wrong-one-12345", "password": "next-Phrase-555", "again": "next-Phrase-555"},
                     {"current": fixtures.PASSWORD_A, "password": "short", "again": "short"},
                     {"current": fixtures.PASSWORD_A, "password": fixtures.PASSWORD_A, "again": fixtures.PASSWORD_A},
                     {"current": "", "password": "next-Phrase-555", "again": "next-Phrase-555"}):
            self.assertEqual(here.post(url, data).status_code, 400, data)
        db.x("DELETE FROM manager_login_attempts")
        response = here.post(url, {"current": fixtures.PASSWORD_A, "password": "next-Phrase-555", "again": "next-Phrase-555"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(here.get(reverse("manager:dashboard")).status_code, 200, "this browser stays signed in")
        self.assertEqual(elsewhere.get(reverse("manager:dashboard")).status_code, 302, "other browsers are signed out")
        here.post(url, {"current": "next-Phrase-555", "password": fixtures.PASSWORD_A, "again": fixtures.PASSWORD_A})

    def test_guessing_the_current_password_is_limited_too(self):
        client = self.alice()
        db.x("DELETE FROM manager_login_attempts")
        codes = [client.post(reverse("manager:account"), {"current": f"wrong-{n}-password", "password": "next-Phrase-555",
                                                          "again": "next-Phrase-555"}).status_code for n in range(7)]
        self.assertEqual(codes, [400] * 5 + [429] * 2)

    def test_password_rules(self):
        self.assertEqual(passwords.problem("orange-River-47-lamp", "orange-River-47-lamp", "a@b.example", "Alice Anders"), "")
        self.assertIn("name or e-mail", passwords.problem("Anders-2026", "Anders-2026", "a@b.example", "Alice Anders"))
        self.assertFalse(passwords.matches("anything", None))
        self.assertFalse(passwords.matches("anything", ""))


if __name__ == "__main__":
    base.unittest.main()
