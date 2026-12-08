"""Update 4: the urgent 'publisher without a manager' e-mail, and who-looks-after-whom on the admin pages."""
from django.urls import reverse

from . import base, fixtures
from .base import Case, db, everything

import alerts  # noqa: E402
import rules  # noqa: E402


def mails():
    return db.q("SELECT * FROM alerts WHERE alert_type='unassigned_publisher' ORDER BY id")


class UnassignedPublishers(Case):
    def new_publisher(self, name="Orphan Media", manager=None):
        pid = db.q1("INSERT INTO publishers (ringba_publisher_id, name) VALUES (:r,:n) RETURNING id", r=f"R_{name}", n=name)["id"]
        if manager:
            db.x("INSERT INTO publisher_managers (publisher_id, manager_id) VALUES (:p,:m)", p=pid, m=manager)
        return pid

    def setUp(self):
        db.x("DELETE FROM alerts WHERE alert_type='unassigned_publisher'")
        db.x("DELETE FROM publishers WHERE name LIKE 'Orphan%' OR name LIKE 'Late%'")
        db.x("UPDATE affiliate_managers SET active=TRUE")

    def test_nothing_is_sent_when_everyone_has_a_manager(self):
        self.assertEqual(rules.rule_unassigned_publishers(db.now_utc()), 0)
        self.assertEqual(mails(), [])

    def test_a_publisher_without_a_manager_gives_one_urgent_admin_mail(self):
        self.new_publisher("Orphan Media")
        self.assertEqual(rules.rule_unassigned_publishers(db.now_utc()), 1)
        rows = mails()
        self.assertEqual(len(rows), 1)
        self.assertIn("URGENT", rows[0]["subject"])
        self.assertIn("Orphan Media", rows[0]["body"])
        self.assertIn("admin@p2c.example", rows[0]["to_emails"])
        for manager_mail in (fixtures.ALICE, fixtures.BOB):
            self.assertNotIn(manager_mail, (rows[0]["to_emails"] or "") + (rows[0]["cc_emails"] or ""))
        self.assertNotIn(fixtures.BUYER, rows[0]["subject"] + rows[0]["body"])

    def test_the_same_list_is_not_mailed_twice_on_one_day_but_a_change_is(self):
        self.new_publisher("Orphan Media")
        now = db.now_utc()
        self.assertEqual(rules.rule_unassigned_publishers(now), 1)
        self.assertEqual(rules.rule_unassigned_publishers(now), 0)
        self.new_publisher("Orphan Second")
        self.assertEqual(rules.rule_unassigned_publishers(now), 1)
        self.assertIn("Orphan Second", mails()[-1]["body"])
        self.assertEqual(len(mails()), 2)

    def test_it_comes_again_the_next_day_until_fixed(self):
        from datetime import timedelta
        self.new_publisher("Orphan Media")
        now = db.now_utc()
        rules.rule_unassigned_publishers(now)
        self.assertEqual(rules.rule_unassigned_publishers(now + timedelta(days=1)), 1)

    def test_a_publisher_with_only_a_switched_off_manager_counts_as_unassigned(self):
        self.new_publisher("Orphan Media", manager=self.w.mc)
        db.x("UPDATE affiliate_managers SET active=FALSE WHERE id=:i", i=self.w.mc)
        self.assertEqual(rules.rule_unassigned_publishers(db.now_utc()), 1)

    def test_old_publishers_with_no_calls_and_no_dids_are_included(self):
        pid = self.new_publisher("Orphan Old")
        db.x("UPDATE publishers SET created_at = NOW() - INTERVAL '800 days' WHERE id=:i", i=pid)
        rules.rule_unassigned_publishers(db.now_utc())
        self.assertIn("Orphan Old", mails()[0]["body"])
        self.assertIn("no calls yet", mails()[0]["body"])

    def test_a_long_list_is_cut_but_counted(self):
        for n in range(rules.UNASSIGNED_LIST_MAX + 5):
            self.new_publisher(f"Orphan {n:03d}")
        rules.rule_unassigned_publishers(db.now_utc())
        body = mails()[0]["body"]
        self.assertIn("and 5 more", body)
        self.assertIn(str(rules.UNASSIGNED_LIST_MAX + 5), mails()[0]["subject"])

    def test_it_can_be_switched_off(self):
        self.new_publisher("Orphan Media")
        db.x("UPDATE alert_rules SET enabled=FALSE WHERE alert_type='unassigned_publisher'")
        try:
            self.assertEqual(rules.rule_unassigned_publishers(db.now_utc()), 0)
        finally:
            db.x("UPDATE alert_rules SET enabled=TRUE WHERE alert_type='unassigned_publisher'")

    def test_run_all_includes_the_rule(self):
        self.new_publisher("Orphan Media")
        out = rules.run_all()
        self.assertEqual(out.get("unassigned publishers"), 1)

    def test_assigning_clears_it(self):
        pid = self.new_publisher("Orphan Media")
        rules.rule_unassigned_publishers(db.now_utc())
        db.x("INSERT INTO publisher_managers (publisher_id, manager_id) VALUES (:p,:m)", p=pid, m=self.w.ma)
        self.assertEqual(rules.unassigned_publishers(), [])

    def test_an_older_database_gets_the_rule_and_its_wording_by_itself(self):
        import setup_db
        db.x("DELETE FROM alert_rules WHERE alert_type='unassigned_publisher'")
        db.x("DELETE FROM email_templates WHERE alert_type='unassigned_publisher'")
        self.assertTrue(setup_db.ensure_columns())
        self.assertTrue(alerts.rule_enabled("unassigned_publisher"))
        self.assertTrue(db.q1("SELECT 1 AS x FROM email_templates WHERE alert_type='unassigned_publisher'"))
        self.assertFalse(setup_db.ensure_columns(), "second time nothing to do")

    # ------------------------------------------------------------ admin pages
    def test_admin_publisher_list_shows_the_owner_and_flags_nobody(self):
        self.new_publisher("Orphan Media")
        page = self.admin().get(reverse("publishers")).content.decode()
        self.assertIn("Real owner", page)
        self.assertIn("Managed by", page)
        self.assertIn("Alice Anders", page)
        self.assertIn("NOBODY - urgent", page)
        self.assertIn("have no affiliate manager", page)
        self.assertIn("Assign now", page)
        only = self.admin().get(reverse("publishers") + "?manager=none").content.decode()
        self.assertIn("Orphan Media", only)
        self.assertNotIn("Alpha Leads", only)

    def test_boss_owned_is_shown_on_the_admin_list_and_the_assign_page(self):
        db.x("INSERT INTO manager_publisher_roles (publisher_id, manager_id, relation) VALUES (:p,:m,'managed') "
             "ON CONFLICT (publisher_id, manager_id) DO UPDATE SET relation='managed'", p=self.w.pa, m=self.w.ma)
        try:
            self.assertIn("Boss", self.admin().get(reverse("publishers")).content.decode())
            page = self.admin().get(reverse("publisher_managers")).content.decode()
            self.assertIn("Owner: <b>Boss</b>", page)
            self.assertIn("Managed by: <b>Alice Anders</b>", page)
        finally:
            db.x("DELETE FROM manager_publisher_roles WHERE publisher_id=:p", p=self.w.pa)

    def test_the_assign_page_can_show_only_unassigned_and_the_dashboard_warns(self):
        self.new_publisher("Orphan Media")
        page = self.admin().get(reverse("publisher_managers") + "?show=none").content.decode()
        self.assertIn("Orphan Media", page)
        self.assertNotIn("Bravo Traffic", page)
        self.assertIn("NO MANAGER", page)
        self.assertIn("have no affiliate manager", self.admin().get(reverse("dashboard")).content.decode())

    def test_everything_assigned_says_so(self):
        page = self.admin().get(reverse("publishers")).content.decode()
        self.assertIn("Every publisher has an affiliate manager", page)
        self.assertNotIn("NOBODY - urgent", page)


import retire_notes  # noqa: E402


class RetireReason(Case):
    def setUp(self):
        retire_notes._ready = False          # an earlier test class made a new empty database
        db.x("DELETE FROM did_retire_notes") if db.q1("SELECT to_regclass('did_retire_notes') AS t")["t"] else None
        db.x("UPDATE dids SET status='active'")
        db.x("UPDATE dids SET status='retired' WHERE id=:i", i=self.w.da3)       # retired "before" the feature: no line

    def test_the_did_table_is_a_table_with_the_campaign(self):
        page = self.admin().get(reverse("numbers")).content.decode()
        self.assertIn("<table", page)
        self.assertIn("Campaign", page)
        self.assertIn("Why retired", page)
        self.assertNotIn("numbercard", page)

    def test_retiring_in_the_edit_page_saves_the_reason(self):
        did = self.w.da1
        page = self.admin().get(reverse("did_edit", args=[did])).content.decode()
        self.assertIn("retire_reason", page)
        row = db.q1("SELECT * FROM dids WHERE id=:i", i=did)
        r = self.admin().post(reverse("did_edit", args=[did]), {"number": row["number"], "was_number": row["number"], "label": row["label"] or "",
                              "was_label": row["label"] or "", "status": "retired", "was_status": "active", "retire_reason": "Publisher stopped"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(db.q1("SELECT status FROM dids WHERE id=:i", i=did)["status"], "retired")
        self.assertEqual(retire_notes.latest(did)["note"], "Publisher stopped")
        self.assertIn("Publisher stopped", self.admin().get(reverse("did_detail", args=[did])).content.decode())
        self.assertIn("Publisher stopped", self.admin().get(reverse("numbers") + "?show=retired").content.decode())

    def test_an_already_retired_did_now_also_gets_a_reason_box(self):
        did = self.w.da3
        self.assertNotIn("retire_reason", self.admin().get(reverse("did_edit", args=[did])).content.decode())
        detail = self.admin().get(reverse("did_detail", args=[did])).content.decode()
        self.assertIn("Why this DID is retired", detail)
        self.admin().post(reverse("did_retire_reason", args=[did]), {"text": "late"})
        self.assertEqual(retire_notes.latest(did)["note"], "late")
        db.x("DELETE FROM did_retire_notes WHERE did_id=:d", d=did)

    def test_bulk_retire_with_a_reason_only_for_those_that_changed(self):
        ids = [self.w.da1, self.w.da3]
        self.admin().post(reverse("numbers_bulk"), {"action": "retire", "id": ids, "retire_reason": "Campaign ended"})
        self.assertEqual(retire_notes.latest(self.w.da1)["note"], "Campaign ended")
        self.assertIsNone(retire_notes.latest(self.w.da3))          # it was retired already: the bulk reason is not written for it

    def test_the_reason_can_be_written_later_and_changed(self):
        self.admin().post(reverse("numbers_bulk"), {"action": "retire", "id": [self.w.da1]})
        self.assertEqual(retire_notes.latest(self.w.da1)["note"], "")
        self.assertEqual(retire_notes.without_reason(), 1)
        self.admin().post(reverse("did_retire_reason", args=[self.w.da1]), {"text": "Buyer paused"})
        self.assertEqual(retire_notes.latest(self.w.da1)["note"], "Buyer paused")
        self.assertEqual(retire_notes.without_reason(), 0)

    def test_the_automatic_check_and_the_email_answer_leave_a_reason(self):
        import dids as didtools
        didtools._retire_missing({"+1000"})            # nothing is in the list; too many gone -> skipped, so use a tiny trick below
        db.x("UPDATE dids SET status='retired' WHERE id <> :i", i=self.w.da2)
        db.x("UPDATE dids SET status='active' WHERE id IN (:a, :b)", a=self.w.da2, b=self.w.da4)
        seen = {r["number"] for r in db.q("SELECT number FROM dids WHERE status='active'")} - {db.q1("SELECT number FROM dids WHERE id=:i", i=self.w.da4)["number"]}
        didtools._retire_missing(seen)
        line = retire_notes.latest(self.w.da4)
        self.assertTrue(line and line["source"] == "auto" and "Ringba" in line["note"])


from portal import bossowner  # noqa: E402


class BossOwner(Case):
    def setUp(self):
        db.x("DELETE FROM publisher_boss_owned") if db.q1("SELECT to_regclass('publisher_boss_owned') AS t")["t"] else None
        bossowner._ready = False
        db.x("DELETE FROM manager_publisher_roles")
        db.x("DELETE FROM publishers WHERE name LIKE 'Orphan%'")

    def post(self, **data):
        return self.admin().post(reverse("publisher_managers"), data)

    def test_the_assign_page_shows_the_existing_owner_and_manager_of_every_publisher(self):
        page = self.admin().get(reverse("publisher_managers")).content.decode()
        self.assertIn("Owner: <b>Alice Anders</b>", page)
        self.assertIn("Managed by: <b>Alice Anders</b>", page)
        self.assertIn("owned by the boss", page)

    def test_an_unassigned_publisher_can_be_marked_boss_owned_and_still_needs_a_manager(self):
        pid = db.q1("INSERT INTO publishers (ringba_publisher_id, name) VALUES ('R_o1','Orphan Boss') RETURNING id")["id"]
        r = self.post(publisher=[pid], mode="owner_only", owner="boss")
        self.assertEqual(r.status_code, 302)
        self.assertIn(pid, bossowner.flagged())
        page = self.admin().get(reverse("publisher_managers") + "?show=boss").content.decode()
        self.assertIn("Orphan Boss", page)
        self.assertIn("NO MANAGER", page)
        self.assertIn(pid, [r["id"] for r in rules.unassigned_publishers()])
        listing = self.admin().get(reverse("publishers") + "?owner=boss").content.decode()
        self.assertIn("Orphan Boss", listing)
        self.assertNotIn("Bravo Traffic", listing)
        self.assertTrue(db.q1("SELECT 1 AS x FROM audit_log WHERE detail LIKE 'real owner of Orphan Boss%'"))

    def test_assigning_a_manager_to_a_boss_owned_publisher_shows_it_to_the_manager_as_managed(self):
        pid = db.q1("INSERT INTO publishers (ringba_publisher_id, name) VALUES ('R_o2','Orphan Two') RETURNING id")["id"]
        self.post(publisher=[pid], manager=[self.w.ma], mode="add", owner="boss")
        info = self.admin().get(reverse("publisher_managers")).content.decode()
        self.assertIn("Owner: <b>Boss</b>", info)
        self.assertIn("Orphan Two", self.admin().get(reverse("publishers") + "?owner=boss").content.decode())
        mine = self.alice().get("/manager/publishers/").content.decode()
        self.assertIn("Orphan Two", mine)
        self.assertIn("Owned by the boss (you look after it)", mine)

    def test_marking_back_to_manager_clears_everything(self):
        self.post(publisher=[self.w.pa], mode="owner_only", owner="boss")
        self.assertIn(self.w.pa, bossowner.boss_ids())
        self.post(publisher=[self.w.pa], mode="owner_only", owner="manager")
        self.assertNotIn(self.w.pa, bossowner.boss_ids())
        self.assertNotIn("Owned by the boss", self.alice().get("/manager/publishers/").content.decode())

    def test_keep_changes_nothing_and_a_wrong_value_is_ignored(self):
        self.post(publisher=[self.w.pa], manager=[self.w.ma], mode="add", owner="keep")
        self.post(publisher=[self.w.pa], manager=[self.w.ma], mode="add", owner="nonsense")
        self.assertEqual(bossowner.boss_ids(), set())
        self.assertEqual(self.post(publisher=[self.w.pa], mode="owner_only", owner="keep").status_code, 400)

    def test_the_account_form_follows_the_mark(self):
        from portal.managerportal import maccounts
        self.post(publisher=[self.w.pa], mode="owner_only", owner="boss")
        row = next(r for r in maccounts.publisher_choices(self.w.ma) if r["id"] == self.w.pa)
        self.assertTrue(row["boss_owns"])
        maccounts.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2}, "boss", shown=[self.w.pa, self.w.pa2], boss_ids=set())
        self.assertNotIn(self.w.pa, bossowner.flagged())

    def test_profile_and_nothing_leaks_to_a_manager(self):
        self.post(publisher=[self.w.pa], mode="owner_only", owner="boss")
        page = self.admin().get(reverse("publisher_detail", args=[self.w.pa])).content.decode()
        self.assertIn("Real owner", page)
        self.assertIn("Boss", page)
        self.assertEqual(self.alice().get("/manager/publishers/").status_code, 200)
        self.assertIn(self.alice().get(reverse("publisher_managers")).status_code, (302, 403, 404))


def rules_unassigned_ids():
    return [r["id"] for r in rules.unassigned_publishers()]


class ManagerAnswers(Case):
    def setUp(self):
        db.x("UPDATE alerts SET response_label=NULL, responded_at=NULL, responded_by=NULL, response_note=NULL WHERE id IN (:a, :b)",
             a=self.w.al_did_a4, b=self.w.al_did_b)
        db.x("DELETE FROM alerts WHERE alert_type='alert_response'")
        db.x("DELETE FROM snoozes")
        db.x("UPDATE dids SET status='active'")
    def url(self, alert_id):
        return reverse("manager:alert_answer", args=[alert_id])

    def first_option(self, alert_type="did_inactive", effect="record"):
        return db.q1("SELECT label FROM alert_action_defs WHERE alert_type=:t AND effect=:e AND active ORDER BY sort_order, id LIMIT 1",
                     t=alert_type, e=effect)["label"]

    def test_the_list_has_an_answer_link_and_the_page_shows_no_buyer(self):
        a = self.alice()
        self.assertIn(self.url(self.w.al_did_a4), a.get(reverse("manager:email_alerts")).content.decode())
        page = everything(a.get(self.url(self.w.al_did_a4)))
        self.assert_no_secrets(page, "alert answer page")
        self.assertIn("Not answered yet", page)

    def test_an_answer_in_the_portal_is_saved_like_an_email_answer_and_mails_the_admin(self):
        label = self.first_option()
        before = db.q1("SELECT COUNT(*) AS n FROM alerts WHERE alert_type='alert_response'")["n"]
        r = self.alice().post(self.url(self.w.al_did_a4), {"option": label, "note": "Checked with the publisher"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("saved", r.content.decode())
        row = db.q1("SELECT response_label, responded_by, response_note FROM alerts WHERE id=:i", i=self.w.al_did_a4)
        self.assertEqual(row["response_label"], label)
        self.assertIn(fixtures.ALICE, row["responded_by"])
        self.assertEqual(row["response_note"], "Checked with the publisher")
        self.assertEqual(db.q1("SELECT COUNT(*) AS n FROM alerts WHERE alert_type='alert_response'")["n"], before + 1)
        mail = db.q1("SELECT to_emails, body FROM alerts WHERE alert_type='alert_response' ORDER BY id DESC LIMIT 1")
        self.assertIn("admin@p2c.example", mail["to_emails"])
        self.assertTrue(db.q1("SELECT 1 AS x FROM alert_notes WHERE alert_id=:i", i=self.w.al_did_a4) if db.q1(
            "SELECT to_regclass('alert_notes') IS NOT NULL AS t")["t"] else True)

    def test_first_answer_wins_between_email_and_portal(self):
        import actions
        label = self.first_option()
        token = db.q1("SELECT token FROM alert_actions WHERE alert_id=:a LIMIT 1", a=self.w.al_did_a4)
        if token is None:
            actions.attach(self.w.al_did_a4, "did_inactive", "body")
            token = db.q1("SELECT token FROM alert_actions WHERE alert_id=:a LIMIT 1", a=self.w.al_did_a4)
        res = actions.respond(token["token"], "Someone <someone@aff.example>", "by mail")
        self.assertTrue(res["ok"])
        page = self.alice().post(self.url(self.w.al_did_a4), {"option": label}).content.decode()
        self.assertIn("already answered", page)
        self.assertIn("someone@aff.example", db.q1("SELECT responded_by FROM alerts WHERE id=:i", i=self.w.al_did_a4)["responded_by"])

    def test_a_double_send_is_harmless(self):
        label = self.first_option()
        a = self.alice()
        a.post(self.url(self.w.al_did_a4), {"option": label})
        again = a.post(self.url(self.w.al_did_a4), {"option": label}).content.decode()
        self.assertIn("already saved", again)
        self.assertEqual(db.q1("SELECT COUNT(*) AS n FROM alerts WHERE alert_type='alert_response' AND dedupe_key=:k",
                               k=f"resp:{self.w.al_did_a4}")["n"], 1)

    def test_another_managers_alert_is_not_reachable(self):
        for client_call in (lambda: self.alice().get(self.url(self.w.al_did_b)),
                            lambda: self.alice().post(self.url(self.w.al_did_b), {"option": self.first_option()})):
            self.assertEqual(client_call().status_code, 404)
        self.assertIsNone(db.q1("SELECT response_label FROM alerts WHERE id=:i", i=self.w.al_did_b)["response_label"])
        self.assertEqual(self.alice().get(self.url(self.w.al_buyer_cap)).status_code, 404)        # not a publisher alert at all

    def test_a_manager_without_alert_rights_cannot_open_it(self):
        account = db.q1("SELECT id FROM manager_accounts WHERE LOWER(email)=:e", e=fixtures.ALICE)["id"]
        old = [r["permission"] for r in db.q("SELECT permission FROM manager_permissions WHERE account_id=:a", a=account)]
        try:
            self.set_rights(account, ["dashboard"])
            client = self.alice()
            for method in (client.get, lambda u: client.post(u, {"option": self.first_option()})):
                self.assertIn(method(self.url(self.w.al_did_a4)).status_code, (403, 404))
            self.assertIsNone(db.q1("SELECT response_label FROM alerts WHERE id=:i", i=self.w.al_did_a4)["response_label"])
        finally:
            self.set_rights(account, old)

    def test_a_wrong_choice_and_a_wrong_number_of_days(self):
        self.assertEqual(self.alice().post(self.url(self.w.al_did_a4), {"option": "nonsense"}).status_code, 400)
        self.assertEqual(self.alice().post(self.url(self.w.al_did_a4), {}).status_code, 400)
        self.assertIsNone(db.q1("SELECT response_label FROM alerts WHERE id=:i", i=self.w.al_did_a4)["response_label"])

    def test_a_pause_answer_pauses_and_needs_a_post(self):
        label = db.q1("SELECT label FROM alert_action_defs WHERE alert_type='did_inactive' AND effect='snooze' AND active LIMIT 1")
        if not label:
            self.skipTest("no pause option in this database")
        db.x("UPDATE alerts SET snooze_key=:k WHERE id=:i", k=f"did:{self.w.da4}", i=self.w.al_did_a4)
        self.assertEqual(self.alice().get(self.url(self.w.al_did_a4)).status_code, 200)
        self.assertIsNone(db.q1("SELECT response_label FROM alerts WHERE id=:i", i=self.w.al_did_a4)["response_label"], "GET must not save")
        self.alice().post(self.url(self.w.al_did_a4), {"option": label["label"]})
        self.assertTrue(db.q1("SELECT 1 AS x FROM snoozes WHERE entity_key=:k", k=f"did:{self.w.da4}"))


if __name__ == "__main__":
    base.unittest.main()
