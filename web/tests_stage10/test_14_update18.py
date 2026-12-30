"""Update 18: custom alerts ('tell me when this reaches that number')."""
from datetime import timedelta

from . import fixtures
from .base import Case, db

import alerts  # noqa: E402
import customalerts  # noqa: E402


def mail_count(kind="custom_alert"):
    return db.q1("SELECT COUNT(*) AS n FROM alerts WHERE alert_type=:t", t=kind)["n"]


class Engine(Case):
    def setUp(self):
        customalerts._ready = False
        customalerts.ensure()
        db.x("DELETE FROM custom_alerts")
        db.x("DELETE FROM alerts WHERE alert_type='custom_alert'")
        db.x("DELETE FROM calls")
        db.clear_settings_cache()

    def rule(self, **more):
        base = {"name": "Buyer pauses at 3", "note": "pauses after 3 billable calls", "buyer_id": self.w.buyer, "metric": "converted",
                "threshold": 3, "headsup": None, "period": "today", "since_date": None, "cc_emails": "", "off_after": False,
                "ends_on": None, "publisher_id": None, "did_id": None, "campaign_name": None, "target_name": None, "telegram": False}
        base.update(more)
        rid, why = customalerts.add(base, "boss")
        self.assertTrue(rid, why)
        return rid

    def calls(self, n, converted=True, prefix="C", **more):
        for i in range(n):
            fixtures.call(f"{prefix}{i}-{db.now_utc().timestamp()}", fixtures.day_start(0) + timedelta(minutes=i), self.w.pa, self.w.da1,
                          (10, 5, 5, 0.1), self.w.buyer, connected=converted, **more)

    def test_fires_once_when_the_number_is_reached(self):
        rid = self.rule()
        self.calls(2)
        self.assertEqual(customalerts.run(), 0)
        self.calls(1, prefix="D")
        self.assertEqual(customalerts.run(), 1)
        self.assertEqual(customalerts.run(), 0)                      # same day: not again
        self.calls(2, prefix="E")
        self.assertEqual(customalerts.run(), 0)
        mail = db.q1("SELECT subject, body, to_emails FROM alerts WHERE alert_type='custom_alert'")
        self.assertIn("Buyer pauses at 3", mail["subject"])
        self.assertIn("pauses after 3 billable calls", mail["body"])
        self.assertIn("admin@p2c.example", mail["to_emails"])
        self.assertIsNotNone(customalerts.get(rid)["last_fired_at"])

    def test_not_converted_calls_do_not_count_for_converted(self):
        self.rule()
        self.calls(5, converted=False)
        self.assertEqual(customalerts.run(), 0)
        self.rule(name="All calls", metric="calls", threshold=5)
        self.assertEqual(customalerts.run(), 1)

    def test_filters_publisher_did_campaign(self):
        self.rule(name="Pub A", buyer_id=None, publisher_id=self.w.pa, threshold=2)
        self.rule(name="Pub B", buyer_id=None, publisher_id=self.w.pb, threshold=2)
        self.rule(name="Other campaign", buyer_id=None, campaign_name="NO SUCH CAMPAIGN", threshold=1)
        self.calls(2)
        self.assertEqual(customalerts.run(), 1)
        self.assertIn("Pub A", db.q1("SELECT subject FROM alerts WHERE alert_type='custom_alert'")["subject"])

    def test_yesterdays_calls_do_not_count_today(self):
        self.rule(threshold=2)
        for i in range(5):
            fixtures.call(f"Y{i}", fixtures.day_start(1) + timedelta(minutes=i), self.w.pa, self.w.da1, (10, 5, 5, 0.1), self.w.buyer)
        self.assertEqual(customalerts.run(), 0)

    def test_week_month_since_windows_count_more_days(self):
        self.calls(1)
        for i in range(3):
            fixtures.call(f"M{i}", fixtures.day_start(0) - timedelta(hours=1, days=0) + timedelta(seconds=i), self.w.pa, self.w.da1,
                          (10, 5, 5, 0.1), self.w.buyer)
        since = (db.now_utc() - timedelta(days=3)).astimezone(customalerts.timeutil.tz()).date()
        old = fixtures.day_start(2)
        fixtures.call("OLD1", old, self.w.pa, self.w.da1, (10, 5, 5, 0.1), self.w.buyer)
        self.rule(name="since", period="since", since_date=since, threshold=5, metric="calls")
        self.assertEqual(customalerts.run(), 1)
        value, start, key = customalerts.measure(customalerts.get(1) or customalerts.rows()[0], db.now_utc())
        self.assertGreaterEqual(value, 5)
        self.assertEqual(key, "since")

    def test_heads_up_then_limit(self):
        self.rule(threshold=5, headsup=3)
        self.calls(3)
        self.assertEqual(customalerts.run(), 1)
        self.assertIn("Heads-up", db.q1("SELECT subject FROM alerts WHERE alert_type='custom_alert'")["subject"])
        self.assertEqual(customalerts.run(), 0)                      # heads-up only once
        self.calls(2, prefix="F")
        self.assertEqual(customalerts.run(), 1)
        self.assertEqual(mail_count(), 2)

    def test_jump_past_heads_up_sends_only_the_limit_mail(self):
        self.rule(threshold=5, headsup=3)
        self.calls(6)
        self.assertEqual(customalerts.run(), 1)
        self.assertIn("ALERT", db.q1("SELECT subject FROM alerts WHERE alert_type='custom_alert'")["subject"])
        self.assertEqual(customalerts.run(), 0)

    def test_cc_and_switch_off_after(self):
        rid = self.rule(threshold=1, cc_emails="partner@x.example, other@x.example", off_after=True)
        self.calls(1)
        self.assertEqual(customalerts.run(), 1)
        mail = db.q1("SELECT cc_emails FROM alerts WHERE alert_type='custom_alert'")
        self.assertIn("partner@x.example", mail["cc_emails"])
        self.assertFalse(customalerts.get(rid)["active"])

    def test_ended_rule_is_switched_off_and_paused_rule_is_skipped(self):
        r1 = self.rule(name="ended", threshold=1, ends_on=(db.now_utc() - timedelta(days=3)).date())
        r2 = self.rule(name="paused", threshold=1)
        customalerts.set_active(r2, False, "boss")
        self.calls(2)
        self.assertEqual(customalerts.run(), 0)
        self.assertFalse(customalerts.get(r1)["active"])

    def test_editing_a_rule_lets_it_fire_again_today(self):
        rid = self.rule(threshold=1)
        self.calls(1)
        self.assertEqual(customalerts.run(), 1)
        values = dict(customalerts.get(rid))
        values["threshold"] = 2
        customalerts.update(rid, values, "boss")
        self.calls(1, prefix="G")
        self.assertEqual(customalerts.run(), 1)

    def test_rule_off_in_alert_rules_sends_nothing(self):
        self.rule(threshold=1)
        self.calls(1)
        db.x("UPDATE alert_rules SET enabled=FALSE WHERE alert_type='custom_alert'")
        db.clear_settings_cache()
        try:
            self.assertEqual(customalerts.run(), 0)
        finally:
            db.x("UPDATE alert_rules SET enabled=TRUE WHERE alert_type='custom_alert'")
        alerts.get_rule.__globals__["db"].MEMO.clear() if hasattr(db, "MEMO") else None

    def test_week_starts_monday(self):
        from datetime import datetime, timezone
        z = customalerts.timeutil.tz()
        wed = datetime(2026, 12, 30, 15, 0, tzinfo=z).astimezone(timezone.utc)
        start, key = customalerts.window("week", wed)
        self.assertEqual(key, "w2026-12-28")                          # Monday 28 Dec
        sun = datetime(2026, 12, 27, 23, 0, tzinfo=z).astimezone(timezone.utc)
        self.assertEqual(customalerts.window("week", sun)[1], "w2026-12-21")


class Checking(Case):
    NAMES = {"publishers": {1, 2}, "buyers": {3}, "dids": {4}}

    def test_good_form(self):
        v, p = customalerts.check({"name": " My  alert ", "buyer_id": "3", "metric": "converted", "period": "today", "threshold": "21",
                                   "headsup": "18", "cc_emails": "a@x.example, b@y.example", "off_after": "on"}, self.NAMES)
        self.assertEqual(p, {})
        self.assertEqual((v["name"], v["buyer_id"], v["threshold"], v["headsup"], v["off_after"]), ("My alert", 3, 21.0, 18.0, True))

    def test_bad_values(self):
        v, p = customalerts.check({"name": "", "buyer_id": "99", "metric": "zzz", "period": "never", "threshold": "-4", "headsup": "x",
                                   "cc_emails": "not-an-email", "since_date": "yesterday"}, self.NAMES)
        for field in ("name", "buyer_id", "metric", "period", "threshold", "headsup", "cc_emails"):
            self.assertIn(field, p, field)

    def test_headsup_must_be_lower(self):
        v, p = customalerts.check({"name": "x", "metric": "calls", "period": "today", "threshold": "5", "headsup": "5"}, self.NAMES)
        self.assertIn("headsup", p)

    def test_since_needs_a_date(self):
        v, p = customalerts.check({"name": "x", "metric": "calls", "period": "since", "threshold": "5"}, self.NAMES)
        self.assertIn("since_date", p)
        v, p = customalerts.check({"name": "x", "metric": "calls", "period": "since", "threshold": "5", "since_date": "2026-12-01"}, self.NAMES)
        self.assertEqual(p, {})

    def test_hostile_text_stays_text(self):
        evil = "'; DROP TABLE calls; --<script>alert(1)</script>"
        v, p = customalerts.check({"name": evil, "note": evil, "campaign_name": evil, "metric": "calls", "period": "today", "threshold": "5"}, self.NAMES)
        self.assertEqual(p, {})
        customalerts._ready = False
        rid, _ = customalerts.add(v, "boss")
        customalerts.run()
        self.assertTrue(db.q1("SELECT COUNT(*) AS n FROM calls") is not None)
        customalerts.remove(rid, "boss")


class Page(Case):
    def setUp(self):
        customalerts._ready = False
        customalerts.ensure()
        db.x("DELETE FROM custom_alerts")
        db.x("DELETE FROM alerts WHERE alert_type='custom_alert'")

    def form(self, **more):
        base = {"name": "Acme pauses at 21", "note": "pauses", "buyer_id": str(self.w.buyer), "metric": "converted", "period": "today",
                "threshold": "21", "headsup": "18", "cc_emails": "partner@x.example"}
        base.update(more)
        return base

    def test_only_admin(self):
        self.assertEqual(self.admin().get("/custom-alerts/").status_code, 200)
        self.assertEqual(self.worker().get("/custom-alerts/").status_code, 403)
        self.assertEqual(self.worker().post("/custom-alerts/save/", self.form()).status_code, 403)
        self.assertEqual(db.q1("SELECT COUNT(*) AS n FROM custom_alerts")["n"], 0)
        self.assertEqual(self.alice().get("/custom-alerts/").status_code, 302)

    def test_menu_shows_it_for_admin_only(self):
        self.assertIn("/custom-alerts/", self.admin().get("/dashboard/").content.decode())
        self.assertNotIn("/custom-alerts/", self.worker().get("/dashboard/").content.decode())

    def test_create_edit_pause_remove(self):
        c = self.admin()
        r = c.post("/custom-alerts/save/", self.form(), follow=True)
        page = r.content.decode()
        self.assertIn("Acme pauses at 21", page)
        self.assertIn("Right now: ", page)
        self.assertIn(" of 21 (converted (billable) calls, today)", page)
        rid = customalerts.rows()[0]["id"]
        self.assertEqual(c.get(f"/custom-alerts/{rid}/").status_code, 200)
        self.assertIn('value="Acme pauses at 21"', c.get(f"/custom-alerts/{rid}/").content.decode())
        c.post("/custom-alerts/save/", {**self.form(threshold="30"), "id": str(rid)})
        self.assertEqual(float(customalerts.get(rid)["threshold"]), 30.0)
        c.post(f"/custom-alerts/{rid}/toggle/")
        self.assertFalse(customalerts.get(rid)["active"])
        self.assertIn("Paused", c.get("/custom-alerts/").content.decode())
        c.post(f"/custom-alerts/{rid}/remove/")
        self.assertIsNone(customalerts.get(rid))
        actions = [r["action"] for r in db.q("SELECT action FROM audit_log WHERE action LIKE 'custom_alert%' ORDER BY id")]
        self.assertEqual(actions, ["custom_alert_add", "custom_alert_edit", "custom_alert_off", "custom_alert_remove"])

    def test_bad_form_is_refused_and_shows_the_mistake(self):
        r = self.admin().post("/custom-alerts/save/", self.form(threshold="abc", cc_emails="nope"))
        self.assertEqual(r.status_code, 400)
        self.assertIn("Write a plain number", r.content.decode())
        self.assertEqual(db.q1("SELECT COUNT(*) AS n FROM custom_alerts")["n"], 0)

    def test_hostile_text_is_escaped(self):
        evil = "<script>alert(1)</script>"
        self.admin().post("/custom-alerts/save/", self.form(name=evil, note=evil, campaign_name=evil))
        page = self.admin().get("/custom-alerts/").content.decode()
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_unknown_or_odd_ids(self):
        c = self.admin()
        self.assertEqual(c.get("/custom-alerts/999999/").status_code, 404)
        self.assertEqual(c.post("/custom-alerts/999999/toggle/").status_code, 302)
        self.assertEqual(c.post("/custom-alerts/save/", {**self.form(), "id": "999999"}).status_code, 302)
        self.assertEqual(c.post("/custom-alerts/save/", self.form(buyer_id="1 OR 1=1")).status_code, 400)

    def test_progress_is_shown(self):
        db.x("DELETE FROM calls")
        rid, _ = customalerts.add(customalerts.check(self.form(threshold="4", headsup=""), customalerts_allowed(self))[0], "boss")
        for i in range(2):
            fixtures.call(f"P{i}", fixtures.day_start(0), self.w.pa, self.w.da1, (10, 5, 5, 0.1), self.w.buyer)
        page = self.admin().get("/custom-alerts/").content.decode()
        self.assertIn("<b>2</b> of 4", page)
        self.assertIn("Watching", page)


def customalerts_allowed(case):
    return {"publishers": {case.w.pa, case.w.pb}, "buyers": {case.w.buyer}, "dids": {case.w.da1, case.w.db1}}


class Seeding(Case):
    def test_missing_rule_type_is_added_by_the_engine_startup_check(self):
        import setup_db
        db.x("DELETE FROM alerts WHERE alert_type='custom_alert'")
        db.x("DELETE FROM alert_rules WHERE alert_type='custom_alert'")
        setup_db.ensure_columns()
        self.assertTrue(db.q1("SELECT 1 AS x FROM alert_rules WHERE alert_type='custom_alert'"))

    def test_rule_shows_on_the_alert_rules_page_and_template_renders(self):
        import templates
        subject, body = templates.render(*templates.get_template("custom_alert", alerts.get_rule("custom_alert"))[:1], templates.SAMPLE["custom_alert"]), None
        self.assertIn("ALERT", subject)
        page = self.admin().get("/email-templates/").content.decode()
        self.assertIn("custom_alert", page)


class InTheEngine(Case):
    def test_run_all_runs_custom_alerts_and_sends_the_mail_text(self):
        import rules
        customalerts._ready = False
        customalerts.ensure()
        db.x("DELETE FROM custom_alerts")
        db.x("DELETE FROM alerts WHERE alert_type='custom_alert'")
        db.x("DELETE FROM calls")
        rid, _ = customalerts.add({"name": "Engine test", "note": "n", "buyer_id": self.w.buyer, "metric": "calls", "threshold": 1, "headsup": None,
                                   "period": "today", "since_date": None, "cc_emails": "cc@x.example", "off_after": False, "ends_on": None,
                                   "publisher_id": None, "did_id": None, "campaign_name": None, "target_name": None}, "boss")
        fixtures.call("ENG1", fixtures.day_start(0), self.w.pa, self.w.da1, (10, 5, 5, 0.1), self.w.buyer)
        out = rules.run_all(db.now_utc())
        self.assertEqual(out["custom alerts"], 1)
        mail = db.q1("SELECT subject, body, cc_emails, status FROM alerts WHERE alert_type='custom_alert'")
        self.assertEqual(mail["status"], "pending")
        self.assertIn("cc@x.example", mail["cc_emails"])
        self.assertIn("Engine test", mail["body"])
        self.assertNotIn("{", mail["body"])                    # every placeholder was filled
        self.assertEqual(rules.run_all(db.now_utc())["custom alerts"], 0)


class TelegramTick(Case):
    def setUp(self):
        customalerts._ready = False
        customalerts.ensure()
        db.x("DELETE FROM custom_alerts")
        db.x("DELETE FROM alerts WHERE alert_type='custom_alert'")
        db.x("DELETE FROM calls")
        import notify
        self.notify, self.sent = notify, []
        self._old = (notify.send_telegram, notify.telegram_configured)
        notify.send_telegram = lambda text: (self.sent.append(text), (True, "sent"))[1]
        notify.telegram_configured = lambda: True

    def tearDown(self):
        self.notify.send_telegram, self.notify.telegram_configured = self._old

    def rule(self, **more):
        base = {"name": "Tele rule", "note": "my note", "buyer_id": self.w.buyer, "metric": "calls", "threshold": 2, "headsup": 1,
                "period": "today", "since_date": None, "cc_emails": "", "off_after": False, "ends_on": None, "publisher_id": None,
                "did_id": None, "campaign_name": None, "target_name": None, "telegram": True}
        base.update(more)
        return customalerts.add(base, "boss")[0]

    def call(self, i):
        fixtures.call(f"T{i}", fixtures.day_start(0) + timedelta(minutes=i), self.w.pa, self.w.da1, (10, 5, 5, 0.1), self.w.buyer)

    def test_headsup_and_limit_go_to_telegram(self):
        self.rule()
        self.call(1)
        customalerts.run()
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Heads-up", self.sent[0])
        self.call(2)
        customalerts.run()
        self.assertEqual(len(self.sent), 2)
        self.assertIn("ALERT: Tele rule", self.sent[1])
        self.assertIn("my note", self.sent[1])
        customalerts.run()
        self.assertEqual(len(self.sent), 2)                           # not again

    def test_not_ticked_sends_nothing(self):
        self.rule(telegram=False)
        self.call(1)
        self.call(2)
        customalerts.run()
        self.assertEqual(self.sent, [])
        self.assertEqual(db.q1("SELECT COUNT(*) AS n FROM alerts WHERE alert_type='custom_alert'")["n"], 1)

    def test_telegram_failure_does_not_stop_the_email(self):
        self.notify.send_telegram = lambda text: (_ for _ in ()).throw(RuntimeError("boom"))
        self.rule(headsup=None, threshold=1)
        self.call(1)
        self.assertEqual(customalerts.run(), 1)

    def test_not_configured_is_skipped(self):
        self.notify.telegram_configured = lambda: False
        self.rule(headsup=None, threshold=1)
        self.call(1)
        self.assertEqual(customalerts.run(), 1)
        self.assertEqual(self.sent, [])

    def test_tick_box_on_the_page_and_saved(self):
        c = self.admin()
        page = c.get("/custom-alerts/").content.decode()
        self.assertIn('name="telegram"', page)
        c.post("/custom-alerts/save/", {"name": "T", "metric": "calls", "period": "today", "threshold": "3", "telegram": "on"})
        self.assertTrue(customalerts.rows()[0]["telegram"])
        self.assertIn("+ Telegram", c.get("/custom-alerts/").content.decode())
        rid = customalerts.rows()[0]["id"]
        self.assertIn("checked", c.get(f"/custom-alerts/{rid}/").content.decode().split('name="telegram"')[1][:40])

    def test_old_table_without_the_column_gets_it(self):
        db.x("ALTER TABLE custom_alerts DROP COLUMN telegram")
        customalerts._ready = False
        customalerts.ensure()
        self.assertTrue(db.q1("SELECT telegram FROM custom_alerts LIMIT 1") is None or True)
        db.q("SELECT telegram FROM custom_alerts")
