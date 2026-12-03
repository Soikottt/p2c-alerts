"""Owner marking (own / boss owns), live search boxes, assign link on the Publishers tab, publishers from the number list."""
from . import fixtures, harness
from .base import Case, db, reverse


class OwnerAndSearch(Case):
    def test_owner_marking_is_saved_shown_audited_and_per_manager(self):
        from portal.managerportal import maccounts
        audits = self.count("SELECT COUNT(*) AS n FROM manager_audit WHERE action='publisher_owner_changed'")
        a = self.alice()
        self.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2})
        page = a.get("/manager/publishers/").content.decode()
        self.assertIn("Yours (you own it)", page)
        self.assertNotIn("Owned by the boss", page)
        maccounts.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2}, "boss", shown=[self.w.pa, self.w.pa2], boss_ids={self.w.pa2})
        page = a.get("/manager/publishers/").content.decode()
        self.assertEqual(page.count("Owned by the boss (you look after it)"), 1)
        self.assertIn("Yours (you own it)", page)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_publisher_roles WHERE manager_id=:m AND relation='managed'", m=self.w.ma), 1)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_audit WHERE action='publisher_owner_changed'"), audits + 1)
        # Bob never sees Alice's marking, and the CSV carries the same words
        self.assertNotIn("Owned by the boss", self.bob().get("/manager/publishers/").content.decode())
        self.assertIn("Owned by the boss", a.get("/manager/publishers/?download=csv").content.decode())
        # the same publisher can be the boss's for one manager and own for another
        maccounts.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2}, "boss", shown=[self.w.pa, self.w.pa2], boss_ids=set())
        self.assertNotIn("Owned by the boss", a.get("/manager/publishers/").content.decode())
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_publisher_roles"), 0)

    def test_owner_mark_only_for_assigned_publishers_and_form_post(self):
        admin = self.admin()
        url = reverse("pa_manager", args=[self.w.acc_a])
        page = admin.get(url).content.decode()
        self.assertIn('name="boss"', page)
        self.assertIn("Boss owns it", page)
        shown = [str(p) for p in (self.w.pa, self.w.pa2, self.w.pb, self.w.ps)]
        post = {"shown": shown, "publisher": [str(self.w.pa), str(self.w.pa2)], "boss": [str(self.w.pa2), str(self.w.pb)]}
        self.assertEqual(admin.post(reverse("pa_manager_publishers", args=[self.w.acc_a]), post).status_code, 302)
        marked = {r["publisher_id"] for r in db.q("SELECT publisher_id FROM manager_publisher_roles WHERE manager_id=:m", m=self.w.ma)}
        self.assertEqual(marked, {self.w.pa2})          # Bob's publisher was not assigned to Alice, so no mark
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_publisher_roles WHERE publisher_id=:p", p=self.w.pb), 0)
        self.set_publishers(self.w.acc_a, {self.w.pa})   # removing the publisher removes the mark
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_publisher_roles WHERE manager_id=:m", m=self.w.ma), 0)
        self.set_publishers(self.w.acc_a, {self.w.pa, self.w.pa2})

    def test_search_boxes_are_on_the_permission_and_publisher_lists(self):
        page = self.admin().get(reverse("pa_manager", args=[self.w.acc_a])).content.decode()
        self.assertEqual(page.count("data-live-filter="), 2)
        self.assertIn('data-live-filter=".rights"', page)
        self.assertIn('data-live-filter="#publist"', page)
        self.assertIn("livefilter.js", page)
        self.assertIn('data-filter-text="payout', page.lower())
        self.assertIn("data-filter-text=", page)
        new = self.admin().get(reverse("pa_manager_new") + f"?manager={self.w.mc}").content.decode()
        self.assertIn('data-live-filter="#publist"', new)
        js = self.admin().get("/static/portal/livefilter.js")
        self.assertIn(js.status_code, (200, 404))        # served by whitenoise outside DEBUG; the file itself is checked below
        import pathlib
        source = (pathlib.Path(harness.WEB) / "portal/static/portal/livefilter.js").read_text()
        self.assertIn('addEventListener("input"', source)
        self.assertNotIn("eval(", source)
        self.assertNotIn("innerHTML", source)

    def test_publishers_tab_has_an_assign_link_per_publisher(self):
        page = self.admin().get(reverse("publishers")).content.decode()
        self.assertIn(f"/managers/?publisher={self.w.pa}", page.replace("&amp;", "&"))
        self.assertTrue(self.admin().get(reverse("publisher_managers") + f"?publisher={self.w.pa}").status_code == 200)

    def test_amount_field_is_explained(self):
        import json
        row = self.category("Payout / financial change request")
        amount = [f for f in (row["fields"] if isinstance(row["fields"], list) else json.loads(row["fields"])) if f["key"] == "amount"][0]
        self.assertIn("US dollars", amount["label"])
        page = self.alice().get(reverse("manager:request_new") + f"?category={row['id']}").content.decode()
        self.assertNotIn("Requested amount", page)


class PublishersFromNumbers(Case):
    seed = True
    logins = False

    def test_a_publisher_known_only_from_the_number_list_is_created_and_can_be_assigned(self):
        import dids
        before = self.count("SELECT COUNT(*) AS n FROM publishers WHERE name='PortaIndex'")
        self.assertEqual(before, 0)
        item = {"number": "+18885550123", "label": "x", "created_at": None, "rid": "NUM-1", "affiliate_id": "AFF-77",
                "affiliate_name": "PortaIndex", "next_charge": None, "campaign_id": None}
        dids.upsert_dids([item])
        dids.upsert_dids([item])                          # the second run must not create a second one
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM publishers WHERE name='PortaIndex'"), 1)
        pid = db.q1("SELECT id FROM publishers WHERE name='PortaIndex'")["id"]
        self.assertEqual(db.q1("SELECT publisher_id FROM dids WHERE number='+18885550123'")["publisher_id"], pid)
        self.assertIn("PortaIndex", self.admin().get(reverse("publishers")).content.decode())
        from portal.managerportal import maccounts
        self.assertIn(pid, {p["id"] for p in maccounts.publisher_choices(self.w.ma)})
        # an older DID row that has only the name (no publisher yet) is linked on the next sync
        db.x("INSERT INTO dids (number, status, added_at, affiliate_name) VALUES ('+18885550999','active',NOW(),'Fresh Traffic Co')")
        dids.upsert_dids([{"number": "+18885550999", "label": None, "created_at": None, "rid": None, "affiliate_id": "AFF-88",
                           "affiliate_name": "Fresh Traffic Co", "next_charge": None, "campaign_id": None}])
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM publishers WHERE name='Fresh Traffic Co'"), 1)
        self.assertIsNotNone(db.q1("SELECT publisher_id FROM dids WHERE number='+18885550999'")["publisher_id"])
        # "You" (your own Ringba account) is never made a publisher: the parser gives no affiliate for it
        dids.upsert_dids([{"number": "+18885550777", "label": None, "created_at": None, "rid": None, "affiliate_id": None,
                           "affiliate_name": None, "next_charge": None, "campaign_id": None}])
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM publishers WHERE name IS NULL OR name=''"), 0)


class MigrationUpdate(Case):
    stage10 = False
    logins = False

    def test_update_1_relabels_an_old_amount_field_and_keeps_edited_ones(self):
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        harness.run_sql("UPDATE manager_request_categories SET fields = replace(fields::text, 'Amount in US dollars (for example the new payout per call)', 'Requested amount')::jsonb "
                        "WHERE name='Payout / financial change request'")
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_request_categories WHERE fields::text LIKE '%\"Requested amount\"%'"), 1)
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_request_categories WHERE fields::text LIKE '%Requested amount%'"), 0)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_request_categories WHERE fields::text LIKE '%Amount in US dollars%'"), 1)
        harness.run_sql("UPDATE manager_request_categories SET fields = replace(fields::text, 'Amount in US dollars (for example the new payout per call)', 'My own wording')::jsonb "
                        "WHERE name='Payout / financial change request'")
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_request_categories WHERE fields::text LIKE '%My own wording%'"), 1)
        self.assertEqual(self.count("SELECT COUNT(*) AS n FROM manager_publisher_roles"), 0)


class ColumnChooser(Case):
    def test_both_portals_load_the_column_chooser_and_it_is_safe(self):
        import pathlib
        self.assertIn("columns.js", self.alice().get("/manager/calls/?period=Today").content.decode())
        self.assertIn("columns.js", self.admin().get(reverse("dids")).content.decode())
        source = (pathlib.Path(harness.WEB) / "portal/static/portal/columns.js").read_text()
        for bad in ("eval(", "innerHTML", "document.write", "XMLHttpRequest", "fetch(", "sendBeacon"):
            self.assertNotIn(bad, source, bad)                      # nothing leaves the page, nothing is built from text
        self.assertIn("localStorage", source)
        css = (pathlib.Path(harness.WEB) / "portal/static/portal/app.css").read_text()
        self.assertIn(".colhide { display: none !important; }", css)
