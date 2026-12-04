"""The SQL files: preflight, apply (twice), verify, rollback, and that the old tables are never touched."""
import hashlib

from . import base, fixtures, harness
from .base import Case, db

CORE_BEFORE = {}


def fingerprint():
    """Structure and every row of every table that is not a manager_ table."""
    tables = [r["table_name"] for r in harness.run_sql(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_name NOT LIKE 'manager\\_%' "
        "AND table_name NOT IN ('p2c_test_marker', 'did_retire_notes') ORDER BY 1")]
    out = {}
    for table in tables:
        columns = harness.run_sql(f"SELECT column_name, data_type, is_nullable, column_default FROM information_schema.columns "
                                  f"WHERE table_schema='public' AND table_name='{table}' ORDER BY ordinal_position")
        rows = harness.run_sql(f"SELECT md5(CAST(t.* AS text)) AS h FROM {table} t ORDER BY 1")
        indexes = harness.run_sql(f"SELECT indexdef FROM pg_indexes WHERE schemaname='public' AND tablename='{table}' ORDER BY 1")
        out[table] = hashlib.sha256(repr((columns, rows, indexes)).encode()).hexdigest()
    return out


class Migration(Case):
    stage10 = False
    logins = False

    def test_1_preflight_is_read_only_and_all_ok(self):
        before = fingerprint()
        rows = harness.run_sql(harness.sql_file("stage10_preflight.sql"))
        self.assertTrue(rows)
        self.assertEqual({r["result"] for r in rows}, {"OK"}, [r for r in rows if r["result"] != "OK"])
        self.assertEqual(before, fingerprint())
        self.assertFalse([t for t in harness.run_sql("SELECT table_name AS t FROM information_schema.tables WHERE table_name LIKE 'manager\\_%'")])

    def test_2_apply_changes_nothing_in_the_old_tables(self):
        CORE_BEFORE.update(fingerprint())
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        self.assertEqual(CORE_BEFORE, fingerprint(), "an existing table or row was changed")

    def test_3_apply_again_is_harmless(self):
        categories = harness.run_sql("SELECT COUNT(*) AS n FROM manager_request_categories")[0]["n"]
        self.assertEqual(categories, 8)
        harness.run_sql("UPDATE manager_request_categories SET name='Renamed by admin' WHERE name='Pause DID'")
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        self.assertEqual(harness.run_sql("SELECT COUNT(*) AS n FROM manager_request_categories")[0]["n"], 8)
        self.assertEqual(harness.run_sql("SELECT COUNT(*) AS n FROM manager_request_categories WHERE name='Renamed by admin'")[0]["n"], 1)
        self.assertEqual(CORE_BEFORE, fingerprint())

    def test_4_verify_all_ok(self):
        rows = harness.run_sql(harness.sql_file("stage10_verify.sql"))
        self.assertGreaterEqual(len(rows), 20)
        self.assertEqual({r["result"] for r in rows}, {"OK"}, [r for r in rows if r["result"] != "OK"])

    def test_5_preflight_after_apply_reports_existing_tables(self):
        rows = harness.run_sql(harness.sql_file("stage10_preflight.sql"))
        self.assertTrue(all(r["result"].split(":")[0] in ("OK", "NOTE", "INFO") for r in rows), [r for r in rows if r["result"].split(":")[0] not in ("OK", "NOTE", "INFO")])

    def test_6_protected_tables_refuse_changes(self):
        harness.run_sql("INSERT INTO manager_audit (at, actor_type, actor_name, action) VALUES (NOW(), 'admin', 'boss', 'test')")
        for sql in ("DELETE FROM manager_audit", "UPDATE manager_audit SET action='x'",
                    "TRUNCATE manager_requests CASCADE", "TRUNCATE manager_request_events"):
            with self.assertRaises(Exception, msg=sql):
                harness.run_sql(sql + " ")

    def test_7_apply_refuses_when_a_needed_table_is_missing(self):
        harness.run_sql("DROP TABLE manager_login_attempts")
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        self.assertTrue(harness.run_sql("SELECT 1 FROM manager_login_attempts LIMIT 1") == [])

    def test_8_rollback_needs_the_confirmation_words(self):
        with self.assertRaises(Exception):
            harness.run_sql(harness.sql_file("stage10_rollback.sql"))
        self.assertGreaterEqual(harness.run_sql("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_name LIKE 'manager\\_%'")[0]["n"], 11)
        self.assertEqual(CORE_BEFORE, fingerprint())

    def test_9_rollback_with_confirmation_removes_only_portal_objects(self):
        sql = harness.sql_file("stage10_rollback.sql").replace("confirmation TEXT := '';", "confirmation TEXT := 'DELETE MANAGER PORTAL DATA';")
        self.assertNotEqual(sql, harness.sql_file("stage10_rollback.sql"))
        harness.run_sql(sql)
        left = harness.run_sql("SELECT table_name AS t FROM information_schema.tables WHERE table_name LIKE 'manager\\_%'")
        self.assertEqual(left, [])
        self.assertEqual(harness.run_sql("SELECT COUNT(*) AS n FROM pg_proc WHERE proname LIKE 'manager\\_%'")[0]["n"], 0)
        self.assertEqual(harness.run_sql("SELECT COUNT(*) AS n FROM pg_class WHERE relname = 'manager_request_number'")[0]["n"], 0)
        after = fingerprint()
        self.assertEqual([t for t in CORE_BEFORE if CORE_BEFORE[t] != after.get(t)], [], "rollback touched an old table")

    def test_z_the_app_still_runs_without_the_portal_tables(self):
        harness.reset_database(stage10=False)
        fixtures.seed()
        from django.test import Client
        from django.urls import reverse
        client = Client()
        client.post(reverse("login"), {"name": fixtures.ADMIN[0], "pin": fixtures.ADMIN[1]})
        for name in ("dashboard", "alerts", "needs_attention", "numbers", "alert_log", "publishers", "status", "settings", "audit_log"):
            self.assertEqual(client.get(reverse(name)).status_code, 200, name)
        page = client.get(reverse("pa_managers"))
        self.assertEqual(page.status_code, 200)
        self.assertIn("stage10_apply", page.content.decode())
        for url in ("/manager/login/", "/manager/dashboard/"):
            # 503 is the planned "not set up yet" page; anything else in the 500s would be a crash
            self.assertIn(Client().get(url).status_code, (200, 302, 503), url)


class OldDatabaseShape(Case):
    """The live database differs from a fresh one in a few columns (email_archive). The portal must not care."""
    stage10 = False
    logins = False

    def test_live_style_email_archive(self):
        harness.run_sql("ALTER TABLE email_archive ADD COLUMN IF NOT EXISTS references_hdr TEXT")
        harness.run_sql("ALTER TABLE email_archive ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ DEFAULT NOW()")
        rows = harness.run_sql(harness.sql_file("stage10_preflight.sql"))
        self.assertEqual({r["result"] for r in rows}, {"OK"})
        harness.run_sql(harness.sql_file("stage10_apply.sql"))
        verify = harness.run_sql(harness.sql_file("stage10_verify.sql"))
        self.assertEqual({r["result"] for r in verify}, {"OK"})


if __name__ == "__main__":
    base.unittest.main()
