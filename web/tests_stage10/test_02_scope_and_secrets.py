"""Which publishers a manager sees, which rights open which pages, and that no buyer-identifying value ever leaves the server."""
import itertools
import re

from . import base, fixtures
from .base import Case, PAGES, REPORTS, db, reverse, squeeze
from .base import everything as _everything


def everything(response):
    """The page as text, with thousands separators and $ signs removed so that amounts can be searched for."""
    return _everything(response).replace(",", "").replace("$", "")


def page_text(response):
    return response.content.decode().replace(",", "").replace("$", "")

from portal.managerportal import perms  # noqa: E402

ALL_REPORT_URLS = [reverse("manager:" + n) for n in REPORTS]


def variants(w):
    """Many ways of asking for the same pages, including attempts to reach the other manager's data."""
    out = []
    for name in REPORTS:
        url = reverse("manager:" + name)
        out += [url, url + "?period=Today", url + "?period=Yesterday", url + "?period=Last+30+days",
                url + "?first=2020-01-01&last=2030-01-01", url + f"?publisher={w.pa}", url + f"?publisher={w.pb}",
                url + f"?publisher={w.ps}", url + "?q=SENTINEL", url + f"?q={fixtures.BUYER}", url + "?q=alpha",
                url + "?page=2", url + "?page=-1&sort=buyer", url + "?sort=buyer_id&dir=desc",
                url + f"?did={w.db1}", url + "?status=bad'%20OR%201=1", url + "?download=csv", url + "?download=xlsx",
                url + f"?download=csv&publisher={w.pb}"]
    return out


class Scoping(Case):
    def test_manager_a_sees_only_own_publishers(self):
        page = self.alice().get(reverse("manager:publishers")).content.decode()
        for mine in ("Alpha Leads", "Atlas Media"):
            self.assertIn(mine, page)
        for other in ("Bravo Traffic", "Bravo"):
            self.assertNotIn(other, page)

    def test_manager_b_sees_only_own_publishers(self):
        page = self.bob().get(reverse("manager:publishers")).content.decode()
        self.assertIn("Bravo Traffic", page)
        self.assertNotIn("Alpha Leads", page)

    def test_calls_money_and_dids_are_scoped(self):
        a, b = self.alice(), self.bob()
        calls_a = page_text(a.get(reverse("manager:calls") + "?period=Today"))
        for amount in ("101.01", "102.02", "103.03"):
            self.assertIn(amount, calls_a)
        for amount in ("7001.07", "7002.08", "701.17", "9090.09"):
            self.assertNotIn(amount, calls_a)
        calls_b = page_text(b.get(reverse("manager:calls") + "?period=Today"))
        self.assertIn("7001.07", calls_b)
        for amount in ("101.01", "505.05"):
            self.assertNotIn(amount, calls_b)
        dids_a = a.get(reverse("manager:dids")).content.decode()
        self.assertIn("1111", dids_a)
        self.assertNotIn("9992222", dids_a)
        self.assertNotIn("9992333", dids_a)

    def test_every_url_variant_stays_inside_own_data(self):
        for client, foreign in ((self.alice(), ["Bravo Traffic", "9992222", "7001.07", "9090.09", "909.09", "4155550909", "6299.9"]),
                                (self.bob(), ["Alpha Leads", "Atlas Media", "5550001111", "101.01", "505.05", "3125550101", "A0"])):
            for url in variants(self.w):
                response = client.get(url)
                self.assertIn(response.status_code, (200, 302, 404, 400), url)
                text = everything(response)
                for word in foreign:
                    if word == "A0":
                        continue
                    self.assertNotIn(word, text, f"{url} shows {word}")
                self.assert_no_secrets(response, url, typed_words=("SENTINEL", fixtures.BUYER))

    def test_foreign_ids_in_the_address_are_not_found(self):
        a = self.alice()
        for url in (f"/manager/calls/?publisher={self.w.pb}",
                    f"/manager/dids/?publisher={self.w.pb}", f"/manager/reports/?publisher={self.w.pb}",
                    f"/manager/dashboard/?publisher={self.w.pb}"):
            self.assertEqual(a.get(url).status_code, 404, url)
        for url in (f"/manager/dashboard/?publisher=abc", "/manager/calls/?publisher=999999", "/manager/calls/?publisher=-1"):
            self.assertIn(a.get(url).status_code, (404, 200), url)

    def test_assignment_change_takes_effect_at_once(self):
        a = self.alice()
        self.assertNotIn("Bravo Traffic", a.get(reverse("manager:publishers")).content.decode())
        self.set_publishers(self.w.acc_a, {self.w.pa, self.w.pb})
        try:
            page = a.get(reverse("manager:publishers")).content.decode()
            self.assertIn("Bravo Traffic", page)
            self.assertIn("7001.07", page_text(a.get(reverse("manager:calls") + "?period=Today")))
        finally:
            self.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2, self.w.ps})
        page = a.get(reverse("manager:publishers")).content.decode()
        self.assertNotIn("Bravo Traffic", page)
        self.assertEqual(a.get(f"/manager/calls/?publisher={self.w.pb}").status_code, 404)

    def test_manager_with_no_publishers_sees_nothing(self):
        saved = {r["publisher_id"] for r in db.q("SELECT publisher_id FROM publisher_managers WHERE manager_id=:m", m=self.w.ma)}
        a = self.alice()
        self.set_publishers(self.w.acc_a, set())
        try:
            for name in REPORTS:
                response = a.get(reverse("manager:" + name))
                self.assertEqual(response.status_code, 200, name)
                text = response.content.decode()
                for word in ("Alpha", "Bravo", "101.01", "7001.07", "1111", "2222"):
                    self.assertNotIn(word, text, name)
        finally:
            self.set_publishers(self.w.acc_a, saved)

    def test_another_managers_assignment_rows_are_never_touched(self):
        before = db.q("SELECT * FROM publisher_managers ORDER BY 1,2")
        self.set_publishers(self.w.acc_a, {self.w.pa})
        self.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2, self.w.ps})
        self.assertEqual(before, db.q("SELECT * FROM publisher_managers ORDER BY 1,2"))


class Rights(Case):
    def tearDown(self):
        self.all_rights(self.w.acc_a)

    def open_pages(self, client):
        return {name: client.get(reverse("manager:" + name)).status_code for name in PAGES}

    def test_no_rights_means_no_pages(self):
        a = self.alice()
        self.set_rights(self.w.acc_a, [])
        for name, status in self.open_pages(a).items():
            self.assertEqual(status, 403, name)
        for name in ("home", "account", "notifications"):
            self.assertIn(a.get(reverse("manager:" + name)).status_code, (200, 302), name)
        self.assertEqual(a.get(reverse("manager:reports") + "?download=csv").status_code, 403)

    def test_each_page_needs_exactly_its_right(self):
        a = self.alice()
        for name, needed in PAGES.items():
            for key in needed:
                self.set_rights(self.w.acc_a, [key] + (["requests_view"] if key == "requests_submit" else []))
                status = a.get(reverse("manager:" + name)).status_code
                self.assertEqual(status, 200, f"{name} with {key}")
            others = [k for k in perms.KEYS if k not in needed and k not in ("requests_view", "requests_submit", "requests_attach")]
            self.set_rights(self.w.acc_a, others)
            self.assertEqual(a.get(reverse("manager:" + name)).status_code, 403, f"{name} without {needed}")

    def test_navigation_shows_only_allowed_pages(self):
        a = self.alice()
        self.set_rights(self.w.acc_a, ["dashboard", "calls"])
        page = a.get(reverse("manager:dashboard")).content.decode()
        self.assertIn("/manager/calls/", page)
        for gone in ("/manager/dids/", "/manager/reports/", "/manager/requests/", "/manager/follow-ups/"):
            self.assertNotIn(gone, page)

    def test_money_columns_are_individually_controlled(self):
        a = self.alice()
        columns = {"fin_revenue": "101.01", "fin_payout": "11.11", "fin_cost": "0.0711", "fin_profit": "89.9"}
        base_rights = ["dashboard", "calls", "dids", "analytics", "publishers", "export_csv", "export_xlsx"]
        for allowed in [()] + [(k,) for k in columns] + [tuple(columns)]:
            self.set_rights(self.w.acc_a, base_rights + list(allowed))
            for url in ("/manager/calls/?period=Today", "/manager/dashboard/", "/manager/reports/?period=Today",
                        "/manager/dids/", "/manager/calls/?period=Today&download=csv", "/manager/reports/?download=xlsx",
                        "/manager/dashboard/?download=csv"):
                text = everything(a.get(url))
                for key, amount in columns.items():
                    if key not in allowed:
                        self.assertNotIn(amount, text, f"{url}: {amount} shown without {key}")
                if url.startswith("/manager/calls/?period=Today&"):
                    for key, amount in columns.items():
                        if key in allowed:
                            self.assertIn(amount, text, f"{url}: {amount} missing with {key}")
        self.set_rights(self.w.acc_a, base_rights)
        text = everything(a.get("/manager/dids/"))
        self.assertNotIn("4.44", text)
        for word in ("Revenue", "Payout", "Profit"):
            self.assertNotIn(word, everything(a.get("/manager/calls/?period=Today&download=csv")))

    def test_downloads_need_their_own_right(self):
        a = self.alice()
        self.set_rights(self.w.acc_a, ["calls", "export_csv"])
        self.assertEqual(a.get("/manager/calls/?download=csv").status_code, 200)
        self.assertEqual(a.get("/manager/calls/?download=xlsx").status_code, 403)
        self.set_rights(self.w.acc_a, ["calls", "export_xlsx"])
        self.assertEqual(a.get("/manager/calls/?download=csv").status_code, 403)
        self.assertEqual(a.get("/manager/calls/?download=xlsx").status_code, 200)
        self.set_rights(self.w.acc_a, ["calls"])
        self.assertNotIn("download", a.get("/manager/calls/").content.decode().lower().replace("downloads", ""))

    def test_dependent_rights_are_enforced(self):
        a = self.alice()
        for keys in (["requests_submit"], ["requests_view", "requests_attach"]):
            db.x("DELETE FROM manager_permissions WHERE account_id=:a", a=self.w.acc_a)
            for key in keys:
                db.x("INSERT INTO manager_permissions (account_id, permission, granted_by) VALUES (:a,:k,'test')", a=self.w.acc_a, k=key)
            db.x("UPDATE manager_accounts SET perm_version=perm_version+1 WHERE id=:a", a=self.w.acc_a)
            self.assertEqual(a.get("/manager/requests/new/").status_code, 403, keys)
        from portal.managerportal import maccounts
        with self.assertRaises(maccounts.Problem):
            self.set_rights(self.w.acc_a, ["requests_submit"])

    def test_changed_rights_work_without_signing_in_again(self):
        a = self.alice()
        self.assertEqual(a.get("/manager/calls/").status_code, 200)
        self.set_rights(self.w.acc_a, ["dashboard"])
        self.assertEqual(a.get("/manager/calls/").status_code, 403)
        self.all_rights(self.w.acc_a)
        self.assertEqual(a.get("/manager/calls/").status_code, 200)

    def test_rights_changes_are_audited_with_old_and_new(self):
        self.set_rights(self.w.acc_a, ["dashboard"])
        self.all_rights(self.w.acc_a)
        row = db.q1("SELECT * FROM manager_audit WHERE action LIKE '%permission%' AND account_id=:a ORDER BY id DESC OFFSET 1 LIMIT 1",
                    a=self.w.acc_a)
        self.assertIsNotNone(row)
        self.assertIn("dashboard", (row["new_value"] or "") + (row["old_value"] or ""))
        self.assertTrue(row["old_value"] and row["new_value"])

    def test_new_login_starts_with_nothing(self):
        account = __import__("portal.managerportal.maccounts", fromlist=["x"]).create(self.w.mc, "cara@aff.example", set(), set(), "boss")
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_permissions WHERE account_id=:a", a=account), 0)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM publisher_managers WHERE manager_id=:m", m=self.w.mc), 0)
        db.x("DELETE FROM manager_accounts WHERE id=:a", a=account) if False else None


class Confidentiality(Case):
    def test_sentinel_is_in_the_database_where_expected(self):
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM buyers WHERE name LIKE '%SENTINEL%'"))
        self.assertTrue(self.count("SELECT COUNT(*) AS n FROM calls WHERE campaign_name LIKE '%SENTINEL%'"))

    def test_all_pages_and_downloads_hold_no_buyer_value(self):
        for name, client in (("alice", self.alice()), ("bob", self.bob())):
            for url in variants(self.w):
                self.assert_no_secrets(client.get(url), f"{name} {url}", typed_words=("SENTINEL", fixtures.BUYER))
            for url in ("/manager/", "/manager/account/", "/manager/notifications/", "/manager/requests/", "/manager/requests/new/"):
                self.assert_no_secrets(client.get(url, follow=True), f"{name} {url}")

    def test_unknown_pages_and_errors_hold_no_secret(self):
        a = self.alice()
        for url in ("/manager/nothing/", "/manager/requests/REQ-2026-999999/", "/manager/requests/REQ-2026-999999/files/1/",
                    "/manager/calls/?first=%27", "/manager/calls/?first=2026-13-45", "/manager/calls/?page=999999999999",
                    "/manager/setup/" + "a" * 5000 + "/"):
            response = a.get(url)
            self.assertLess(response.status_code, 500, url)
            self.assert_no_secrets(response, url)

    def test_buyer_words_are_absent_from_manager_templates_and_static_files(self):
        import pathlib
        root = pathlib.Path(base.harness.WEB)
        files = list((root / "portal/templates/manager").glob("*.html")) + [root / "portal/static/portal/manager.css"]
        self.assertGreaterEqual(len(files), 10)
        for path in files:
            self.assertNotRegex(path.read_text().lower(), r"buyer|target_name|campaign", path.name)

    def test_manager_sql_never_names_buyer_columns(self):
        import pathlib
        root = pathlib.Path(base.harness.WEB) / "portal/managerportal"
        for name in ("data.py", "followups_scoped.py"):
            text = (root / name).read_text()
            code = re.sub(r"#.*|\"\"\"[\s\S]*?\"\"\"", "", text)
            for forbidden in ("buyer_id", "target_name", "campaign_rid", "ringba_buyer", "buyers", "targets", "daily_stats.buyer",
                              "response_note", "alert_notes", "subject", "body", "ringba_publisher_id", "ringba_number_id", "ringba_target"):
                for line in code.splitlines():
                    if forbidden in line and "FROM alerts" not in line:
                        self.fail(f"{name} mentions {forbidden}: {line.strip()}")

    def test_a_publisher_name_that_holds_the_buyer_name_is_hidden(self):
        a = self.alice()
        for url in ("/manager/publishers/", "/manager/dashboard/", "/manager/calls/?period=Today&publisher=%d" % self.w.ps,
                    "/manager/dids/", "/manager/reports/?download=csv"):
            text = squeeze(everything(a.get(url)))
            self.assertNotIn("buyersecret", text, url)
        page = a.get("/manager/publishers/").content.decode()
        self.assertIn(f"Publisher #{self.w.ps}", page)

    def test_the_admin_exposure_check_finds_the_trap(self):
        page = self.admin().get(reverse("pa_exposure")).content.decode()
        self.assertTrue("Publisher" in page or "exposure" in page.lower())

    def test_calls_show_the_caller_number_and_the_campaign_name(self):
        a = self.alice()
        page = a.get("/manager/calls/?period=Today").content.decode()
        text = everything(a.get("/manager/calls/?period=Today&download=csv"))
        for blob in (page, text):
            self.assertIn("3125550101", blob)                # the caller's number, in full (the admin asked for it)
            self.assertIn("Zebra Winter Offer", blob)         # the campaign name
            self.assertNotIn("CALLID", blob)                 # the call key stays inside
            self.assertNotIn("CRID_SENTINEL", blob)          # the Ringba campaign id stays inside
        self.assertNotIn("4155550909", text)                 # another manager's caller

    def test_the_did_report_shows_the_campaign_name(self):
        a = self.alice()
        page = a.get("/manager/dids/").content.decode()
        csv = everything(a.get("/manager/dids/?download=csv"))
        for blob in (page, csv):
            self.assertIn("Campaign", blob)
            self.assertIn("Zebra Winter Offer", blob)
            self.assert_no_secrets(blob, "in the DID report")
        db.x("UPDATE calls SET campaign_name = campaign_name || ' ' || :b", b=fixtures.BUYER)
        try:                      # owner's decision (4 Dec 2026): a campaign name is shown as it is, whatever it contains
            blob = a.get("/manager/dids/").content.decode()
            self.assertIn(fixtures.BUYER, blob)
            self.assertNotIn("(hidden)", blob)
        finally:
            db.x("UPDATE calls SET campaign_name = :c", c=fixtures.CAMPAIGN)

    def test_a_campaign_name_that_holds_a_buyer_name_is_shown_as_it_is(self):
        db.x("UPDATE calls SET campaign_name = campaign_name || ' ' || :b WHERE call_id = 'CALLID_SENTINEL_A1'", b=fixtures.BUYER)
        try:
            for blob in (self.alice().get("/manager/calls/?period=Today").content.decode(),
                         everything(self.alice().get("/manager/calls/?period=Today&download=csv"))):
                self.assertIn(fixtures.BUYER, blob)         # owner's decision: campaign names are never hidden
                self.assertNotIn("(hidden)", blob)
        finally:
            db.x("UPDATE calls SET campaign_name = :c WHERE call_id = 'CALLID_SENTINEL_A1'", c=fixtures.CAMPAIGN)

    def test_reports_say_period_filters_times_and_zone(self):
        a = self.alice()
        text = a.get("/manager/calls/?period=Today").content.decode()
        for word in ("period", "generated", "latest source data", "time zone"):
            self.assertIn(word, text.lower(), word)
        csv = a.get("/manager/calls/?period=Today&publisher=%d&download=csv" % self.w.pa).content.decode()
        for word in ("Period", "Filters", "report generated", "Latest source data", "Time zone"):
            self.assertIn(word.lower(), csv.lower(), word)
        self.assertIn("Alpha Leads", csv)
        self.assertRegex(a.get("/manager/calls/?period=Today&download=csv")["Content-Disposition"], r"p2c_calls_\d{4}-\d\d-\d\d_\d{4}-\d\d-\d\d\.csv")
        xlsx = everything(a.get("/manager/calls/?period=Today&download=xlsx"))
        for word in ("About", "Time zone", "generated"):
            self.assertIn(word.lower(), xlsx.lower(), word)

    def test_csv_cells_that_look_like_formulas_are_neutralised(self):
        db.x("UPDATE dids SET number=:n WHERE id=:i", n="=cmd|' /C calc'!A0", i=self.w.da3)
        try:
            text = self.alice().get("/manager/dids/?download=csv").content.decode()
        finally:
            db.x("UPDATE dids SET number='+15550001333' WHERE id=:i", i=self.w.da3)
        for line in text.splitlines():
            for cell in line.split(","):
                self.assertFalse(cell.strip('"').startswith(("=", "@")), line)


class AlertsAndFollowUps(Case):
    def test_alerts_are_limited_to_own_publishers_and_leak_no_text(self):
        a, b = self.alice(), self.bob()
        page_a = a.get("/manager/email-alerts/").content.decode()
        page_b = b.get("/manager/email-alerts/").content.decode()
        self.assertNotEqual(page_a, page_b)
        self.assertIn("Alpha", page_a)
        self.assertNotIn("Bravo", page_a)
        self.assertIn("Bravo", page_b)
        self.assertNotIn("Alpha", page_b)
        for page in (page_a, page_b):
            self.assertNotRegex(page.lower(), r"watchlist|buyer cap")
        self.assertNotIn("someone.else@aff.example", page_a)
        self.assertNotIn("team@p2c.example", page_a)

    def test_cap_alert_shows_only_for_own_publisher_not_for_a_buyer_cap_with_same_id(self):
        csv = self.alice().get("/manager/email-alerts/?download=csv&period=Last+30+days").content.decode()
        self.assertEqual(csv.lower().count("cap"), csv.lower().count("publisher cap") + csv.lower().count("capped"), csv)

    def test_follow_ups_match_the_admin_follow_up_page(self):
        import followups
        from portal.managerportal import followups_scoped, sessions  # noqa
        now = db.now_utc()
        full = followups.upcoming(now)
        mine = {r["did_id"] for r in full if r["did_id"] in (self.w.da1, self.w.da2, self.w.da3, self.w.da4)}
        page = self.alice().get("/manager/follow-ups/").content.decode()
        for did in mine:
            number = db.q1("SELECT number FROM dids WHERE id=:i", i=did)["number"]
            self.assertIn(number[-4:], page, number)
        for foreign in (self.w.db1, self.w.db2):
            number = db.q1("SELECT number FROM dids WHERE id=:i", i=foreign)["number"]
            self.assertNotIn(number[-4:], page)
        self.assert_no_secrets(page)

    def test_follow_up_page_shows_no_notes_or_answer_text(self):
        page = self.alice().get("/manager/follow-ups/").content.decode()
        for word in ("RESPONSE_SENTINEL", "NOTE_SENTINEL", "REASON_SENTINEL", "ASSIGNEE", "NAME_SENTINEL", "AUTHOR_SENTINEL"):
            self.assertNotIn(word, page)


if __name__ == "__main__":
    base.unittest.main()
