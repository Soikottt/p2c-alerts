"""Update 11: This month, caller-ID search, manager search box, blacklisted publishers."""
from datetime import timedelta

from django.urls import reverse

from . import fixtures
from .base import Case, db, everything

import blacklist  # noqa: E402
import cases  # noqa: E402
import rules  # noqa: E402
from portal import reportdata  # noqa: E402


class ThisMonthAndCaller(Case):
    def test_this_month_range(self):
        from datetime import date
        self.assertIn("This month", reportdata.PRESETS)
        self.assertEqual(reportdata.preset_range("This month", date(2026, 12, 10)), (date(2026, 12, 1), date(2026, 12, 10)))

    def test_every_period_list_has_it(self):
        self.assertIn("This month", everything(self.admin().get(reverse("reports"))))
        self.assertIn("This month", everything(self.admin().get(reverse("analytics"))))
        self.assertEqual(self.admin().get(reverse("analytics") + "?period=month").status_code, 200)
        self.all_rights(self.w.acc_a)
        self.assertIn("This month", everything(self.alice().get(reverse("manager:calls"))))
        self.assertEqual(self.alice().get(reverse("manager:calls") + "?period=This+month").status_code, 200)

    def test_admin_calls_report_caller_search(self):
        fixtures.call("CALLER-1", fixtures.day_start(0), self.w.pa, self.w.da1, (1, 1, 0, 0), self.w.buyer, caller="+19998887777")
        page = everything(self.admin().get(reverse("reports") + "?preset=Today&tab=calls&caller=999-888"))
        self.assertIn("+19998887777", page)
        self.assertNotIn("+13125557788", page)
        self.assertIn('name="caller"', page)

    def test_manager_calls_caller_search_is_limited_to_own_publishers(self):
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, {self.w.pa})
        fixtures.call("CALLER-2", fixtures.day_start(0), self.w.pa, self.w.da1, (1, 1, 0, 0), self.w.buyer, caller="+19998880001")
        fixtures.call("CALLER-3", fixtures.day_start(0), self.w.pb, self.w.db1, (1, 1, 0, 0), self.w.buyer, caller="+19998880002")
        page = everything(self.alice().get(reverse("manager:calls") + "?period=Today&caller=9998880"))
        self.assertIn("+19998880001", page)
        self.assertNotIn("+19998880002", page)


class ManagerSearch(Case):
    def setUp(self):
        blacklist._ready = False
        blacklist.ensure()
        db.x("DELETE FROM publisher_blacklist")
        blacklist._names_reset()
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, {self.w.pa})

    def test_box_is_on_every_page_and_finds_own_things_only(self):
        fixtures.call("S-1", fixtures.day_start(0), self.w.pa, self.w.da1, (1, 1, 0, 0), self.w.buyer, caller="+19990001111")
        fixtures.call("S-2", fixtures.day_start(0), self.w.pb, self.w.db1, (1, 1, 0, 0), self.w.buyer, caller="+19990002222")
        self.assertIn(reverse("manager:search"), everything(self.alice().get(reverse("manager:dashboard"))))
        page = everything(self.alice().get(reverse("manager:search") + "?q=999-0001"))
        self.assertIn("+19990001111", page)
        self.assertNotIn("+19990002222", page)
        self.assertIn("Alpha Leads", everything(self.alice().get(reverse("manager:search") + "?q=alpha")))
        self.assertNotIn("Bravo", everything(self.alice().get(reverse("manager:search") + "?q=bravo")))

    def test_short_and_hostile_words(self):
        self.assertIn("at least 2", everything(self.alice().get(reverse("manager:search") + "?q=a")))
        self.assertEqual(self.alice().get(reverse("manager:search") + "?q=%25%27%3Cscript%3E").status_code, 200)
        self.assertNotEqual(Case.client_for(self).get(reverse("manager:search")).status_code, 500)


class Blacklist(Case):
    def setUp(self):
        blacklist._ready = False
        blacklist.ensure()
        db.x("DELETE FROM publisher_blacklist")
        db.x("DELETE FROM alerts WHERE alert_type='blacklisted_publisher'")
        db.x("DELETE FROM calls WHERE call_id LIKE 'BL-%'")
        db.x("UPDATE alert_rules SET enabled=TRUE WHERE alert_type='blacklisted_publisher'")
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, {self.w.pa})

    def live_call(self, key):
        db.x("INSERT INTO calls (call_id, call_at, publisher_id, buyer_id, did_id, source, created_at, connected, caller_number) "
             "VALUES (:i,:at,:p,:b,:d,'live',:cr,TRUE,'+15551230000')", i=f"BL-{key}", at=db.now_utc(), p=self.w.pb, b=self.w.buyer,
             d=self.w.db1, cr=db.now_utc() + timedelta(seconds=1))

    def test_a_note_is_required_and_only_admin_can_change(self):
        self.assertEqual(self.admin().post(reverse("blacklist_add"), {"publisher": self.w.pb, "note": "  "}).status_code, 302)
        self.assertEqual(blacklist.rows(), [])
        self.worker().post(reverse("blacklist_add"), {"publisher": self.w.pb, "note": "bad"})
        self.assertEqual(blacklist.rows(), [])
        self.admin().post(reverse("blacklist_add"), {"publisher": self.w.pb, "note": "Fake calls"})
        self.assertEqual(len(blacklist.rows()), 1)
        self.admin().post(reverse("blacklist_add"), {"publisher": self.w.pb, "note": "again"})
        self.assertEqual(len(blacklist.rows()), 1)
        self.assertTrue(db.q1("SELECT 1 AS x FROM audit_log WHERE action='publisher_blacklisted'"))

    def test_every_portal_shows_it_with_the_owner_even_if_not_the_managers_own(self):
        blacklist.add(self.w.pb, "Fake calls", "boss")                       # Bravo is not Alice's publisher
        admin_page = everything(self.admin().get(reverse("blacklist")))
        self.assertIn("Fake calls", admin_page)
        self.assertIn("Bob Berger", admin_page)
        page = everything(self.alice().get(reverse("manager:blacklist")))
        self.assertIn("Fake calls", page)
        self.assertIn("Bravo", page)
        self.assertIn("Other manager", page)
        self.assertIn("Blacklisted publishers", everything(self.alice().get(reverse("manager:dashboard"))))

    def test_a_call_from_a_blacklisted_publisher_gives_one_warning_with_the_reason(self):
        blacklist.add(self.w.pb, "Fake calls, all under 5 seconds", "boss")
        self.assertEqual(rules.rule_blacklisted_publisher_calls(db.now_utc()), 0)      # no call yet: no warning
        self.live_call("1")
        self.assertEqual(rules.rule_blacklisted_publisher_calls(db.now_utc()), 1)
        row = db.q1("SELECT * FROM alerts WHERE alert_type='blacklisted_publisher'")
        self.assertIn("WARNING", row["subject"])
        self.assertIn("Fake calls, all under 5 seconds", row["body"])
        self.assertIn("admin@p2c.example", row["to_emails"])
        self.assertEqual(rules.rule_blacklisted_publisher_calls(db.now_utc()), 0, "the same call is warned about once")
        self.live_call("2")
        self.assertEqual(rules.rule_blacklisted_publisher_calls(db.now_utc()), 1, "a new call warns again")

    def test_after_allowing_again_there_is_no_warning_and_done_closes_all(self):
        blacklist.add(self.w.pb, "Fake calls", "boss")
        self.live_call("3")
        rules.rule_blacklisted_publisher_calls(db.now_utc())
        self.live_call("4")
        rules.rule_blacklisted_publisher_calls(db.now_utc())
        ids = [r["id"] for r in db.q("SELECT id FROM alerts WHERE alert_type='blacklisted_publisher' ORDER BY id")]
        self.assertEqual(len(ids), 2)
        cases.add_note(ids[0], "team", "boss", "keep paused", "done")
        self.assertEqual({r["case_status"] for r in db.q("SELECT case_status FROM alerts WHERE id IN :i", i=tuple(ids))}, {"done"})
        self.admin().post(reverse("blacklist_remove", args=[self.w.pb]), {"note": "fixed"})
        self.assertEqual(blacklist.rows(), [])
        self.live_call("5")
        self.assertEqual(rules.rule_blacklisted_publisher_calls(db.now_utc()), 0)

    def test_a_reason_naming_a_buyer_is_hidden_from_managers(self):
        buyer = db.q1("SELECT name FROM buyers LIMIT 1")["name"]
        blacklist.add(self.w.pb, f"Sends bad calls to {buyer}", "boss")
        page = everything(self.alice().get(reverse("manager:blacklist")))
        self.assertNotIn(buyer, page)


class RedEverywhere(Case):
    def setUp(self):
        blacklist._ready = False
        blacklist.ensure()
        db.x("DELETE FROM publisher_blacklist")
        blacklist._names_reset()
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, {self.w.pa})

    def test_names_are_given_to_the_page_only_when_signed_in(self):
        blacklist.add(self.w.pb, "Fake calls", "boss")
        self.assertIn("Bravo", everything(self.admin().get(reverse("reports"))))
        page = everything(self.alice().get(reverse("manager:dashboard")))
        self.assertIn('id="blacklisted-names"', page)
        self.assertIn("blacklist.js", page)
        from django.test import Client
        anon = Client().get(reverse("login")).content.decode()
        self.assertNotIn("Bravo", anon)

    def test_tables_have_a_search_box_and_red_rows(self):
        blacklist.add(self.w.pb, "Fake calls", "boss")
        for page in (everything(self.admin().get(reverse("blacklist"))), everything(self.alice().get(reverse("manager:blacklist")))):
            self.assertIn('data-live-filter="#bltable"', page)
            self.assertIn("bl-red", page)
            self.assertIn("Fake calls", page)
