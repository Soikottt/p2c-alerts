"""Update 6: pending answers per manager, red marks, bell, "log in as", retired reason/time for old retired DIDs."""
from django.test import Client
from django.urls import reverse

from . import base, fixtures
from .base import Case, db, everything

import audit  # noqa: E402
import retire_notes  # noqa: E402


def reset_alerts(w):
    db.x("UPDATE alerts SET response_label=NULL, responded_at=NULL, responded_by=NULL, response_note=NULL WHERE id IN (:a, :b)",
         a=w.al_did_a4, b=w.al_did_b)
    db.x("DELETE FROM alerts WHERE alert_type='alert_response'")


class Pending(Case):
    def setUp(self):
        reset_alerts(self.w)
        from portal.managerportal import pending
        pending.clear_cache()

    def numbers(self, who="a"):
        from portal.managerportal import pending, sessions
        acc = sessions.account_row(getattr(self.w, f"acc_{who}"))
        return pending.for_manager(sessions.build(acc))

    def test_manager_sees_a_red_banner_and_red_numbers(self):
        n = self.numbers("a")
        self.assertGreater(n["alerts"], 0)
        page = everything(self.alice().get(reverse("manager:dashboard")))
        self.assertIn('class="pendingbar"', page)
        self.assertIn(f"{n['alerts']} alert(s) waiting for your answer", page)
        self.assertIn('class="chip bad"', page)
        listing = everything(self.alice().get(reverse("manager:email_alerts")))
        self.assertIn("Answer now", listing)
        self.assertIn('class="urgent"', listing)

    def test_answering_lowers_the_number(self):
        before = self.numbers("a")["alerts"]
        label = db.q1("SELECT label FROM alert_action_defs WHERE alert_type='did_inactive' AND effect='record' AND active "
                      "ORDER BY sort_order, id LIMIT 1")["label"]
        self.alice().post(reverse("manager:alert_answer", args=[self.w.al_did_a4]), {"option": label})
        self.assertEqual(self.numbers("a")["alerts"], before - 1)

    def test_admin_sees_every_manager_with_numbers(self):
        a, b = self.numbers("a"), self.numbers("b")
        page = everything(self.admin().get(reverse("pa_pending")))
        self.assertIn("Alice Anders", page)
        self.assertIn("Bob Berger", page)
        self.assertIn(f"{a['total'] + b['total']} answer(s) are pending", page)
        self.assertIn("Log in as", page)
        top = everything(self.admin().get(reverse("dashboard")))
        self.assertIn('class="pendingbar"', top)
        self.assertIn("Pending answers", top)

    def test_a_manager_cannot_open_the_admin_pending_page(self):
        r = self.alice().get(reverse("pa_pending"))
        self.assertNotEqual(r.status_code, 200)
        self.assertNotIn("Pending answers", r.content.decode())

    def test_info_requests_count(self):
        client = self.alice()
        ref = self.make_request(client)
        row = self.row(ref)
        db.x("UPDATE manager_requests SET status='needs_info' WHERE id=:i", i=row["id"])
        try:
            self.assertEqual(self.numbers("a")["info"], 1)
            page = everything(client.get(reverse("manager:requests")))
            self.assertIn('class="chip bad"', page)
            self.assertIn("need more information from you", everything(client.get(reverse("manager:dashboard"))))
        finally:
            db.x("UPDATE manager_requests SET status='submitted' WHERE id=:i", i=row["id"])


class Bell(Case):
    def test_bell_with_a_count_for_manager_and_admin(self):
        reset_alerts(self.w)
        page = everything(self.alice().get(reverse("manager:dashboard")))
        self.assertIn('class="bell hot"', page)
        self.assertIn('class="bellnum"', page)
        admin = everything(self.admin().get(reverse("dashboard")))
        self.assertIn('class="bell', admin)

    def test_bell_counts_unread_notices_for_the_admin(self):
        client = self.alice()
        self.make_request(client)
        self.assertIn('class="bellnum"', everything(self.admin().get(reverse("dashboard"))))


class LoginAsManager(Case):
    def test_admin_opens_the_manager_portal_without_a_password_and_returns(self):
        c = self.admin()
        r = c.post(reverse("pa_login_as", args=[self.w.acc_a]))
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], reverse("manager:home"))
        page = everything(c.get(reverse("manager:dashboard")))
        self.assertIn("You are looking at the app as", page)
        self.assertIn("Alice Anders", page)
        self.assertIn("Back to admin", page)
        self.assert_no_secrets(page, "login as manager")
        self.assertEqual(c.get(reverse("needs_attention")).status_code, 302)       # admin pages are closed while looking as the manager
        back = c.post(reverse("manager:back_to_admin"))
        self.assertEqual(back.status_code, 302)
        self.assertEqual(c.get(reverse("needs_attention")).status_code, 200)
        self.assertEqual(c.get(reverse("pa_pending")).status_code, 200)

    def test_sign_out_button_goes_back_to_admin(self):
        c = self.admin()
        c.post(reverse("pa_login_as", args=[self.w.acc_a]))
        c.post(reverse("manager:logout"))
        self.assertEqual(c.get(reverse("pa_pending")).status_code, 200)

    def test_it_is_written_in_the_audit_trail_and_the_actor_is_marked(self):
        c = self.admin()
        c.post(reverse("pa_login_as", args=[self.w.acc_b]))
        row = db.q1("SELECT * FROM manager_audit WHERE action='admin_login_as' ORDER BY id DESC LIMIT 1")
        self.assertEqual(row["account_id"], self.w.acc_b)
        self.assertEqual(row["actor_name"], fixtures.ADMIN[0])
        c.post(reverse("manager:back_to_admin"))
        self.assertTrue(db.q1("SELECT 1 AS x FROM manager_audit WHERE action='admin_returned'"))

    def test_only_an_admin_can_start_it(self):
        for client in (self.worker(), self.alice(), Client()):
            r = client.post(reverse("pa_login_as", args=[self.w.acc_b]))
            self.assertNotEqual(r["Location"] if r.status_code == 302 else "", reverse("manager:home"))
        c = self.alice()
        c.post(reverse("pa_login_as", args=[self.w.acc_b]))
        self.assertNotIn("Bob Berger", everything(c.get(reverse("manager:dashboard"))))

    def test_a_switched_off_login_cannot_be_opened(self):
        db.x("UPDATE manager_accounts SET active=FALSE WHERE id=:i", i=self.w.acc_b)
        try:
            c = self.admin()
            r = c.post(reverse("pa_login_as", args=[self.w.acc_b]))
            self.assertEqual(r.status_code, 302)
            self.assertNotEqual(r["Location"], reverse("manager:home"))
            self.assertEqual(c.get(reverse("pa_pending")).status_code, 200)
        finally:
            db.x("UPDATE manager_accounts SET active=TRUE WHERE id=:i", i=self.w.acc_b)

    def test_looking_does_not_mark_notices_read_and_password_cannot_be_changed(self):
        client = self.alice()
        ref = self.make_request(client)
        db.x("UPDATE manager_notifications SET read_at=NULL WHERE audience='manager'")
        c = self.admin()
        c.post(reverse("pa_login_as", args=[self.w.acc_a]))
        c.get(reverse("manager:request_detail", args=[ref]))
        c.post(reverse("manager:notifications"))
        self.assertEqual(db.q1("SELECT COUNT(*) AS n FROM manager_notifications WHERE audience='manager' AND read_at IS NOT NULL")["n"], 0)
        before = db.q1("SELECT password_hash FROM manager_accounts WHERE id=:i", i=self.w.acc_a)["password_hash"]
        r = c.post(reverse("manager:account"), {"current": fixtures.PASSWORD_A, "password": "Another-long-pass-99-x", "again": "Another-long-pass-99-x"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(db.q1("SELECT password_hash FROM manager_accounts WHERE id=:i", i=self.w.acc_a)["password_hash"], before)

    def test_an_account_without_a_password_can_be_looked_at(self):
        db.x("UPDATE manager_accounts SET password_hash=NULL WHERE id=:i", i=self.w.acc_b)
        try:
            c = self.admin()
            c.post(reverse("pa_login_as", args=[self.w.acc_b]))
            self.assertEqual(c.get(reverse("manager:dashboard")).status_code, 200)
        finally:
            c.post(reverse("manager:back_to_admin"))


class LoginAsUser(Case):
    def test_admin_looks_as_a_staff_user_and_returns(self):
        c = self.admin()
        user = db.q1("SELECT id FROM app_users WHERE name=:n", n=fixtures.WORKER[0])
        r = c.post(reverse("user_login_as", args=[user["id"]]))
        self.assertEqual(r.status_code, 302)
        page = everything(c.get(reverse("needs_attention")))
        self.assertIn("You are looking at the app as", page)
        self.assertEqual(c.get(reverse("users")).status_code, 403)          # a "user" cannot open admin pages
        self.assertEqual(c.post(reverse("user_login_as", args=[user["id"]])).status_code, 403)
        c.post(reverse("back_to_admin"))
        self.assertEqual(c.get(reverse("users")).status_code, 200)
        self.assertTrue(db.q1("SELECT 1 AS x FROM audit_log WHERE action='login_as_user'"))

    def test_another_admin_cannot_be_opened_and_a_user_cannot_start_it(self):
        admin_row = db.q1("SELECT id FROM app_users WHERE role='admin' LIMIT 1")
        if admin_row:
            r = self.admin().post(reverse("user_login_as", args=[admin_row["id"]]))
            self.assertEqual(r.status_code, 302)
            self.assertEqual(self.admin().get(reverse("users")).status_code, 200)
        user = db.q1("SELECT id FROM app_users WHERE name=:n", n=fixtures.WORKER[0])
        self.assertEqual(self.worker().post(reverse("user_login_as", args=[user["id"]])).status_code, 403)


class OldRetiredDids(Case):
    def setUp(self):
        retire_notes._ready = False
        retire_notes.ensure()
        db.x("DELETE FROM did_retire_notes")
        db.x("DELETE FROM audit_log WHERE did_id IN (:a, :b)", a=self.w.da1, b=self.w.da3)
        db.x("UPDATE dids SET status='retired' WHERE id=:i", i=self.w.da3)
        db.x("UPDATE dids SET status='active' WHERE id=:i", i=self.w.da1)

    def test_an_old_retired_did_gets_a_reason_box_and_a_time_note(self):
        did = self.w.da3
        page = self.admin().get(reverse("did_detail", args=[did])).content.decode()
        self.assertIn("Why this DID is retired", page)
        self.assertIn("Found retired", page)
        self.assertIn("not recorded", page)
        r = self.admin().post(reverse("did_retire_reason", args=[did]), {"text": "Publisher stopped sending traffic"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(retire_notes.latest(did)["note"], "Publisher stopped sending traffic")
        self.assertIn("Publisher stopped sending traffic", self.admin().get(reverse("did_detail", args=[did])).content.decode())
        table = self.admin().get(reverse("numbers") + "?show=retired").content.decode()
        self.assertIn("Publisher stopped sending traffic", table)
        self.assertIn("Found retired", table)

    def test_the_retired_time_comes_from_the_audit_trail(self):
        did = self.w.da3
        audit.log("changed", "dids", did, did_id=did, old="active", new="retired", detail="status", who="someone")
        page = self.admin().get(reverse("did_detail", args=[did])).content.decode()
        self.assertIn("from the audit log", page)
        self.assertNotIn("not recorded", page)

    def test_an_active_did_cannot_get_a_retire_reason(self):
        did = self.w.da1
        db.x("UPDATE dids SET status='active' WHERE id=:i", i=did)
        self.admin().post(reverse("did_retire_reason", args=[did]), {"text": "x"})
        self.assertIsNone(retire_notes.latest(did))

    def test_a_retire_made_now_records_the_time_exactly(self):
        did = self.w.da1
        db.x("UPDATE dids SET status='active' WHERE id=:i", i=did)
        self.admin().post(reverse("numbers_bulk"), {"action": "retire", "id": [did], "retire_reason": ""})
        when, how = retire_notes.retired_at(did)
        self.assertIsNotNone(when)
        self.assertIn("saved by the app", how)
        self.admin().post(reverse("did_retire_reason", args=[did]), {"text": "later text"})
        self.assertEqual(retire_notes.retired_at(did)[0], when)            # writing a reason later does not move the time


# ------------------------------------------------------------------ new buyer / buyer after silence (engine rules)
class BuyerCallAlerts(Case):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

    def setUp(self):
        from datetime import timedelta
        import rules
        self.rules, self.td = rules, timedelta
        db.x("DELETE FROM alerts WHERE alert_type IN ('new_buyer','lapsed_buyer')")
        db.x("DELETE FROM calls WHERE call_id LIKE 'NB-%'")
        db.x("UPDATE calls SET source='history' WHERE call_id NOT LIKE 'NB-%'")      # the fixture's own calls are not part of these tests
        db.x("DELETE FROM buyers WHERE name LIKE 'Nova%'")
        db.x("UPDATE alert_rules SET enabled=TRUE WHERE alert_type IN ('new_buyer','lapsed_buyer')")
        db.x("UPDATE alert_rules SET param_days=15 WHERE alert_type='lapsed_buyer'")
        db.x("UPDATE alert_rules SET param_count=1 WHERE alert_type='new_buyer'")
        db.x("UPDATE dids SET never_alert=FALSE")
        self.now = db.now_utc()

    def buyer(self, name="Nova Buyer"):
        return db.q1("INSERT INTO buyers (ringba_buyer_id, name, buyer_email) VALUES (:r,:n,'nova@buyer.test') RETURNING id",
                     r=f"R_{name}", n=name)["id"]

    def call(self, key, buyer, days_ago=0, source="live", did=None):
        when = self.now - self.td(days=days_ago, minutes=1 if not days_ago else 0)
        db.x("INSERT INTO calls (call_id, call_at, publisher_id, buyer_id, did_id, source, created_at, connected) "
             "VALUES (:i,:at,:p,:b,:d,:s,:cr,TRUE)", i=f"NB-{key}", at=when, p=self.w.pa, b=buyer, d=did or self.w.da1, s=source,
             cr=self.now if source == "live" else when)

    def mails(self, kind=None):
        sql = "SELECT * FROM alerts WHERE alert_type IN ('new_buyer','lapsed_buyer')" + (" AND alert_type=:k" if kind else "") + " ORDER BY id"
        return db.q(sql, k=kind) if kind else db.q(sql)

    def test_a_new_buyers_first_call_gives_one_admin_mail(self):
        b = self.buyer()
        self.call("1", b)
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 1)
        row = self.mails()[0]
        self.assertEqual(row["alert_type"], "new_buyer")
        self.assertIn("Nova Buyer", row["subject"])
        self.assertIn("admin@p2c.example", row["to_emails"])
        everyone = (row["to_emails"] or "") + (row["cc_emails"] or "")
        for hidden in (fixtures.ALICE, fixtures.BOB, "nova@buyer.test", fixtures.BUYER_EMAIL):
            self.assertNotIn(hidden, everyone)

    def test_only_the_first_call_alerts_and_a_rerun_makes_nothing(self):
        b = self.buyer()
        self.call("1", b, days_ago=0)
        self.call("2", b, days_ago=0)
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 1)
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 0)
        self.assertEqual(len(self.mails("new_buyer")), 1)
        self.assertEqual(self.mails("lapsed_buyer"), [])

    def test_an_old_buyer_after_more_than_15_days_gives_a_lapsed_mail(self):
        b = self.buyer()
        self.call("old", b, days_ago=21, source="history")
        self.call("new", b)
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 1)
        row = self.mails()[0]
        self.assertEqual(row["alert_type"], "lapsed_buyer")
        self.assertIn("after 20 days", row["subject"])
        self.assertNotIn(fixtures.ALICE, (row["to_emails"] or "") + (row["cc_emails"] or ""))

    def test_a_gap_of_10_days_gives_nothing_and_the_days_can_be_changed(self):
        b = self.buyer()
        self.call("old", b, days_ago=10, source="history")
        self.call("new", b)
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 0)
        db.x("UPDATE alert_rules SET param_days=5 WHERE alert_type='lapsed_buyer'")
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 1)

    def test_a_buyer_with_recent_history_is_not_new_and_not_lapsed(self):
        b = self.buyer()
        self.call("old", b, days_ago=3, source="history")
        self.call("new", b)
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 0)

    def test_old_history_calls_never_alert(self):
        b = self.buyer()
        self.call("h", b, days_ago=40, source="history")
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 0)

    def test_switched_off_rules_and_never_alert_dids(self):
        b = self.buyer()
        self.call("1", b)
        db.x("UPDATE alert_rules SET enabled=FALSE WHERE alert_type IN ('new_buyer','lapsed_buyer')")
        self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 0)
        db.x("UPDATE alert_rules SET enabled=TRUE WHERE alert_type IN ('new_buyer','lapsed_buyer')")
        db.x("UPDATE dids SET never_alert=TRUE WHERE id=:i", i=self.w.da1)
        try:
            self.assertEqual(self.rules.rule_new_and_lapsed_buyer(self.now), 0)
        finally:
            db.x("UPDATE dids SET never_alert=FALSE")

    def test_the_rules_are_part_of_the_engine_run_and_can_be_seeded_later(self):
        import setup_db
        b = self.buyer()
        self.call("1", b)
        self.assertEqual(self.rules.run_all(self.now).get("buyers"), 1)
        db.x("DELETE FROM alert_rules WHERE alert_type IN ('new_buyer','lapsed_buyer')")
        self.assertTrue(setup_db.ensure_columns())
        self.assertEqual(db.q1("SELECT COUNT(*) AS n FROM alert_rules WHERE alert_type IN ('new_buyer','lapsed_buyer')")["n"], 2)
        self.assertEqual(db.q1("SELECT param_days FROM alert_rules WHERE alert_type='lapsed_buyer'")["param_days"], 15)

    def test_the_wording_can_be_seen_and_edited_on_the_email_templates_page(self):
        import templates
        for kind in ("new_buyer", "lapsed_buyer"):
            subject, body = templates.get_template(kind, alerts_rule(kind))
            text = templates.render(subject, templates.SAMPLE[kind])
            self.assertNotIn("{", text)
        page = everything(self.admin().get(reverse("email_templates")))
        self.assertIn("New buyer got a call", page)
        self.assertIn("Buyer got a call after silence", page)

    def test_managers_never_see_these_alerts(self):
        b = self.buyer()
        self.call("1", b)
        self.rules.rule_new_and_lapsed_buyer(self.now)
        self.assertNotIn("Nova Buyer", everything(self.alice().get(reverse("manager:email_alerts"))))


def alerts_rule(kind):
    import alerts
    return alerts.get_rule(kind)


class NotificationsPage(Case):
    def test_the_page_lists_what_the_bell_counts(self):
        reset_alerts(self.w)
        client = self.alice()
        dash = everything(client.get(reverse("manager:dashboard")))
        page = everything(client.get(reverse("manager:notifications")))
        from portal.managerportal import pending, sessions
        n = pending.for_manager(sessions.build(sessions.account_row(self.w.acc_a)))["alerts"]
        self.assertGreater(n, 0)
        self.assertIn(f"Waiting for your answer ({n})", page)
        self.assertIn(reverse("manager:alert_answer", args=[self.w.al_did_a4]), page)
        self.assertIn("answer now", page)
        self.assertIn('class="bellnum"', dash)

    def test_no_waiting_box_when_everything_is_answered(self):
        db.x("UPDATE alerts SET responded_at=NOW(), response_label='x' WHERE alert_type IN ('did_inactive','did_new_no_calls','new_publisher','lapsed_publisher','publisher_cap')")
        try:
            page = everything(self.alice().get(reverse("manager:notifications")))
            self.assertNotIn("Waiting for your answer", page)
        finally:
            reset_alerts(self.w)
            db.x("UPDATE alerts SET responded_at=NULL, response_label=NULL WHERE alert_type IN ('did_inactive','did_new_no_calls','new_publisher','lapsed_publisher','publisher_cap') AND response_label='x'")


class TelegramPortal(Case):
    def setUp(self):
        import notify
        self.notify = notify
        self.sent = []
        self._cfg, self._send = notify.telegram_configured, notify.send_telegram
        notify.telegram_configured = lambda: True
        notify.send_telegram = lambda text: (self.sent.append(text), (True, "sent"))[1]
        for k in ("tg_on_failed", "tg_on_reply", "tg_on_engine", "tg_on_due"):
            db.set_setting(k, "false")
        db.set_setting("tg_on_requests", "true")
        db.set_setting("tg_on_pending", "true")
        for k in ("tg_last_request_notice_id", "tg_last_pending_id", "tg_pending_day"):
            db.x("DELETE FROM settings WHERE key=:k", k=k)
        reset_alerts(self.w)
        self.now = db.now_utc()
        self.say = lambda m: None

    def tearDown(self):
        self.notify.telegram_configured, self.notify.send_telegram = self._cfg, self._send

    def test_a_new_manager_request_is_announced_once(self):
        self.notify._telegram_events(self.now, self.say)                      # first run only sets the pointer
        self.sent.clear()
        client = self.alice()
        self.make_request(client)
        self.notify._telegram_events(self.now, self.say)
        texts = [t for t in self.sent if "Manager request" in t]
        self.assertEqual(len(texts), 1)
        self.sent.clear()
        self.notify._telegram_events(self.now, self.say)
        self.assertEqual([t for t in self.sent if "Manager request" in t], [])

    def test_pending_answers_are_announced_with_a_daily_reminder_and_new_ones_at_once(self):
        self.notify._telegram_events(self.now, self.say)
        first = [t for t in self.sent if "pending" in t]
        self.assertEqual(len(first), 1)
        self.assertIn("Reminder", first[0])
        self.assertIn("Alice Anders", first[0])
        self.sent.clear()
        self.notify._telegram_events(self.now, self.say)
        self.assertEqual(self.sent, [])                                       # the same day, nothing new: silent
        fixtures.alert("did_inactive", f"did:{self.w.da1}:telegram-test", "admin@p2c.example", self.now, status="sent")
        self.notify._telegram_events(self.now, self.say)
        self.assertEqual(len([t for t in self.sent if "New alert(s) wait" in t]), 1)

    def test_the_switches_work(self):
        db.set_setting("tg_on_requests", "false")
        db.set_setting("tg_on_pending", "false")
        self.make_request(self.alice())
        self.notify._telegram_events(self.now, self.say)
        self.assertEqual(self.sent, [])

    def test_nothing_pending_means_no_message(self):
        db.x("UPDATE alerts SET responded_at=NOW(), response_label='x' WHERE alert_type IN ('did_inactive','did_new_no_calls','new_publisher','lapsed_publisher','publisher_cap')")
        try:
            self.notify._telegram_events(self.now, self.say)
            self.assertEqual([t for t in self.sent if "pending" in t], [])
        finally:
            db.x("UPDATE alerts SET responded_at=NULL, response_label=NULL WHERE response_label='x'")

    def test_the_settings_page_has_the_two_new_switches(self):
        page = everything(self.admin().get(reverse("settings")))
        self.assertIn("New requests from affiliate managers", page)
        self.assertIn("Pending manager answers", page)


class ConversationLabels(Case):
    """The alert panel: first e-mail, reminders, manager answer, manager reply and team note must be easy to tell apart."""

    def setUp(self):
        from datetime import timedelta
        now = db.now_utc()
        base = f"did:{self.w.da1}:2026-12-01:x:"
        self.root = fixtures.alert("did_inactive", base, "admin@p2c.example", now - timedelta(days=9))
        self.r1 = fixtures.alert("did_inactive", base + "r1", "admin@p2c.example", now - timedelta(days=6), thread_id=self.root)
        self.r2 = fixtures.alert("did_inactive", base + "r2", "admin@p2c.example", now - timedelta(days=3), thread_id=self.root)
        db.x("INSERT INTO alert_notes (alert_id, created_at, source, author, text) VALUES (:a,:at,'answer','Alice Anders','Will fix it')",
             a=self.root, at=now - timedelta(days=8))
        db.x("INSERT INTO alert_notes (alert_id, created_at, source, author, text) VALUES (:a,:at,'email','alice@aff.example','Checking now')",
             a=self.r1, at=now - timedelta(days=5))
        db.x("INSERT INTO alert_notes (alert_id, created_at, source, author, text) VALUES (:a,:at,'team','Admin','Called the publisher')",
             a=self.r2, at=now - timedelta(days=2))

    def tearDown(self):
        db.x("DELETE FROM alert_notes WHERE alert_id IN (:a,:b,:c)", a=self.root, b=self.r1, c=self.r2)
        db.x("DELETE FROM alerts WHERE id IN (:a,:b,:c)", a=self.r1, b=self.r2, c=self.root)

    def test_every_kind_has_its_own_label_and_a_step_number(self):
        page = everything(self.admin().get(reverse("alert_panel", args=[self.root])))
        for label in ("FIRST E-MAIL", "REMINDER 1", "REMINDER 2", "MANAGER ANSWERED", "MANAGER REPLIED BY E-MAIL", "TEAM NOTE"):
            self.assertIn(label, page)
        self.assertEqual(page.count("FIRST E-MAIL"), 1)
        self.assertIn('class="step"', page)
        self.assertLess(page.index("TEAM NOTE"), page.index("REMINDER 2"))              # newest first
        self.assertLess(page.index("REMINDER 2"), page.index("FIRST E-MAIL"))
        self.assertIn("1 alert e-mail", page)
        self.assertIn("2 reminders", page)
        self.assertIn("1 manager answer", page)
        self.assertIn("Step 1 is the oldest", page)

    def test_the_steps_run_from_1_for_the_oldest(self):
        from portal import timeline
        built = timeline.build(self.root, __import__("portal.display", fromlist=["x"]).timezone())
        steps = [(i["step"], i["label"]) for i in built["items"]]
        self.assertEqual(steps[-1], (1, "FIRST E-MAIL"))
        self.assertEqual(steps[0][0], len(steps))
        self.assertEqual(sorted(s for s, _ in steps), list(range(1, len(steps) + 1)))

    def test_the_manager_portal_never_gets_this_panel(self):
        r = self.alice().get(reverse("alert_panel", args=[self.root]))
        self.assertNotEqual(r.status_code, 200)


PREFIX = {"new_publisher": "newpub", "lapsed_publisher": "lapsed", "new_buyer": "newbuyer"}


class CloseTogether(Case):
    """Update 10: one Done closes all open alerts of the same kind for the same publisher / buyer."""
    def setUp(self):
        db.x("DELETE FROM alerts WHERE alert_type IN ('new_publisher','new_buyer','lapsed_publisher')")

    def make(self, kind, pub=None, buy=None, n=5, case="open"):
        ids = []
        for i in range(n):
            ids.append(db.q1("INSERT INTO alerts (alert_type, dedupe_key, subject, body, status, case_status, created_at) "
                             "VALUES (:t,:k,'s','b','sent',:c,:n) RETURNING id",
                             t=kind, k=f"{PREFIX[kind]}:{pub or buy}:ct{i}{case}", c=case, n=db.now_utc())["id"])
        return ids

    def state(self, ids):
        return [r["case_status"] for r in db.q("SELECT case_status FROM alerts WHERE id IN :i ORDER BY id", i=tuple(ids))]

    def test_one_done_closes_all_five_of_the_same_publisher(self):
        import cases
        mine = self.make("new_publisher", pub=self.w.pa)
        other = self.make("new_publisher", pub=self.w.pb, n=2)
        diff = self.make("lapsed_publisher", pub=self.w.pa, n=2)
        cases.add_note(mine[0], "team", "boss", "handled", "done")
        self.assertEqual(self.state(mine), ["done"] * 5)
        self.assertEqual(self.state(other), ["open"] * 2)      # another publisher
        self.assertEqual(self.state(diff), ["open"] * 2)       # another kind of alert
        note = db.q1("SELECT text FROM alert_notes WHERE alert_id=:i", i=mine[3])
        self.assertIn(f"A{mine[0]}", note["text"])

    def test_buyer_group_and_no_action(self):
        import cases
        b = db.q1("INSERT INTO buyers (ringba_buyer_id, name) VALUES ('R_ct','Close Test') RETURNING id")["id"]
        ids = self.make("new_buyer", buy=b)
        cases.add_note(ids[2], "team", "boss", "ok", "no_action")
        self.assertEqual(self.state(ids), ["no_action"] * 5)

    def test_already_closed_stay_and_other_statuses_do_not_spread(self):
        import cases
        done_before = self.make("new_publisher", pub=self.w.pa, n=1, case="no_action")
        rest = self.make("new_publisher", pub=self.w.pa, n=3)
        cases.add_note(rest[0], "team", "boss", "working", "in_progress")
        self.assertEqual(self.state(rest), ["in_progress", "open", "open"])
        cases.add_note(rest[0], "team", "boss", "finished", "done")
        self.assertEqual(self.state(rest), ["done"] * 3)
        self.assertEqual(self.state(done_before), ["no_action"])
