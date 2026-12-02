"""Test set-up for Stage 10.

The tests WIPE the database they are given, again and again. So they only accept a database that

  * is on this computer (127.0.0.1 / localhost),
  * has "test" in its name, and
  * is empty, or was made by these tests (it carries the table p2c_test_marker).

Set P2C_TEST_DATABASE_URL, for example:
    postgresql://p2c:password@127.0.0.1:5432/p2c_stage10_test

Nothing here reads your .env values for the database, sends e-mail or calls Ringba.
"""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

WEB = Path(__file__).resolve().parent.parent
PROJECT = WEB.parent
SQL = WEB / "sql"
_ready = False


def database_url():
    url = os.environ.get("P2C_TEST_DATABASE_URL", "").strip()
    if not url:
        raise SystemExit("Set P2C_TEST_DATABASE_URL to an empty TEST database on this computer (see STAGE10_TEST_REPORT.md).")
    parts = urlsplit(url)
    if parts.hostname not in ("127.0.0.1", "localhost", "::1") or parts.query:
        raise SystemExit("Refused: the tests only run against a database on this computer (no extra options in the address).")
    if "test" not in parts.path.lstrip("/").lower():
        raise SystemExit("Refused: the test database must have 'test' in its name, because the tests wipe it.")
    return url


def raw_connection(autocommit=True):
    import psycopg2
    connection = psycopg2.connect(database_url())
    connection.autocommit = autocommit
    return connection


def run_sql(text):
    """Runs a whole .sql file like the Neon SQL editor does. Returns the rows of the last statement (if any)."""
    connection = raw_connection()
    try:
        with connection.cursor() as cursor:
            cursor.execute(text)
            if cursor.description:
                names = [c[0] for c in cursor.description]
                return [dict(zip(names, row)) for row in cursor.fetchall()]
            return []
    finally:
        connection.close()


def sql_file(name):
    return (SQL / name).read_text(encoding="utf-8")


def _guard_database():
    tables = [r["t"] for r in run_sql("SELECT table_name AS t FROM information_schema.tables WHERE table_schema='public'")]
    if tables and "p2c_test_marker" not in tables:
        raise SystemExit("Refused: the test database is not empty and was not made by these tests.")


def setup():
    """Environment variables and Django. Safe to call many times."""
    global _ready
    if _ready:
        return
    url = database_url()
    os.environ.update({
        "DATABASE_URL": url, "DJANGO_LOCAL": "true", "DJANGO_DEBUG": "", "DRY_RUN": "true",
        "DJANGO_SECRET_KEY": "only-for-tests-0123456789-abcdefghijklmnopqrstuvwxyz",
        "DJANGO_SETTINGS_MODULE": "p2cweb.settings", "ADMIN_PIN": "", "SMTP_USER": "", "SMTP_PASSWORD": "",
        "RINGBA_API_TOKEN": "", "RINGBA_ACCOUNT_ID": "", "DJANGO_ALLOWED_HOSTS": "", "RENDER_EXTERNAL_HOSTNAME": "",
        "MANAGER_SESSION_HOURS": "", "MANAGER_IDLE_MINUTES": "",
    })
    for path in (str(WEB), str(PROJECT)):
        if path not in sys.path:
            sys.path.insert(0, path)
    _guard_database()
    import django
    django.setup()
    from django.test.utils import setup_test_environment
    setup_test_environment()
    import logging
    logging.getLogger("django.request").setLevel(logging.CRITICAL)
    _ready = True


def reset_database(stage10=True):
    """An empty database with the app's normal tables (and, unless stage10=False, the portal tables)."""
    setup()
    _guard_database()
    from django.db import connections
    import db
    import setup_db
    connections.close_all()
    run_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public; CREATE TABLE p2c_test_marker (made_by text)")
    db.get_engine().dispose()
    db._memo.clear()
    db.clear_settings_cache()
    setup_db.run(log=lambda *_: None)
    if stage10:
        run_sql(sql_file("stage10_apply.sql"))
    from portal.managerportal import schema
    schema.forget()
    db._memo.clear()
    db.clear_settings_cache()
