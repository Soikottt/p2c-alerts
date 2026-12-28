"""Update 17: office-hours schedule (5 min / hourly), no false 'engine offline' alert, 'Data used' panel."""
import json
import os
from datetime import datetime, timedelta, timezone

from . import base  # noqa: F401
import alerts
import db
import engine
import office
import usage

UTC = timezone.utc
YML = os.path.join(os.path.dirname(__file__), "..", "..", ".github", "workflows", "engine.yml")


def utc(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=UTC)


def cron_every_5(when):
    """Does the workflow file run every 5 minutes at this UTC moment (True), only at minute 0 (False), or never (None)?"""
    lines = [l.split('"')[1].split() for l in open(YML, encoding="utf-8") if l.strip().startswith("- cron:")]
    dow = (when.isoweekday() % 7)               # cron: Sunday = 0
    def field_has(spec, value):
        for part in spec.split(","):
            if part == "*":
                return True
            if part.startswith("*/"):
                if value % int(part[2:]) == 0:
                    return True
            elif "-" in part:
                a, b = part.split("-")
                if int(a) <= value <= int(b):
                    return True
            elif int(part) == value:
                return True
        return False
    hits = [m for m, h, dom, mon, dw in lines if field_has(m, when.minute) and field_has(h, when.hour) and field_has(dw, dow)]
    if not hits:
        return None
    return True if any(m.startswith("*/") for m in hits) else False


class OfficeHours(base.Case):
    # 2026-12-14 is a Monday
    def test_dhaka_examples(self):
        mon = lambda h, m=0: utc(2026, 12, 14, h, m)             # UTC moments; Dhaka = UTC + 6
        self.assertTrue(office.in_office(mon(12, 0)))            # Monday 6:00 PM Dhaka
        self.assertFalse(office.in_office(mon(11, 55)))          # Monday 5:55 PM Dhaka
        self.assertTrue(office.in_office(utc(2026, 12, 15, 22, 55)))   # Tuesday 4:55 AM Dhaka (Monday night shift)
        self.assertFalse(office.in_office(utc(2026, 12, 15, 23, 0)))   # Wednesday 5:00 AM Dhaka
        self.assertFalse(office.in_office(utc(2026, 12, 14, 3, 0)))    # Monday 9:00 AM Dhaka
        self.assertFalse(office.in_office(utc(2026, 12, 14, 0, 0)))    # Monday 6:00 AM Dhaka: Sunday night is not a shift
        self.assertTrue(office.in_office(utc(2026, 12, 18, 12, 0)))    # Friday 6:00 PM Dhaka
        self.assertTrue(office.in_office(utc(2026, 12, 18, 22, 55)))   # Saturday 4:55 AM Dhaka (the last one)
        self.assertFalse(office.in_office(utc(2026, 12, 18, 23, 0)))   # Saturday 5:00 AM Dhaka
        self.assertFalse(office.in_office(utc(2026, 12, 19, 12, 0)))   # Saturday 6:00 PM Dhaka: no shift
        self.assertFalse(office.in_office(utc(2026, 12, 20, 0, 0)))    # Sunday

    def test_workflow_file_matches_office_hours(self):
        """Every hour-of-week and every 5 minutes: the cron lines must agree with office.in_office."""
        t = utc(2026, 12, 14, 0, 0)
        bad = []
        while t < utc(2026, 12, 21, 0, 0):
            cron = cron_every_5(t)
            if t.minute == 0:
                self.assertIsNotNone(cron, f"no run at all at {t}")        # at least one run every hour
            if office.in_office(t):
                if cron is not True:
                    bad.append((t.isoformat(), "office but not every 5 min"))
            elif cron is True:
                bad.append((t.isoformat(), "outside office but runs every 5 min"))
            elif t.minute != 0 and cron is not None:
                bad.append((t.isoformat(), "outside office, runs off the hour"))
            t += timedelta(minutes=5)
        self.assertEqual(bad, [])

    def test_odd_settings_do_not_break(self):
        self.assertTrue(office.in_office(utc(2026, 12, 14, 12, 0), tz="Nowhere/Land"))
        self.assertTrue(office.in_office(utc(2026, 12, 14, 12, 0), start="xx", end="yy", days="a,b"))

    def test_allowed_gap(self):
        office_a, office_b = utc(2026, 12, 14, 13, 0), utc(2026, 12, 14, 13, 5)
        self.assertEqual(office.allowed_gap(office_b, office_a, 45), 45)
        quiet = utc(2026, 12, 14, 8, 0)
        self.assertEqual(office.allowed_gap(quiet, quiet - timedelta(hours=1), 45), 90)
        self.assertEqual(office.allowed_gap(utc(2026, 12, 14, 12, 0), utc(2026, 12, 14, 11, 0), 45), 90)   # first run of a shift


class StaleAlert(base.Case):
    def _last_ok(self, when):
        db.x("DELETE FROM sync_runs")
        db.x("INSERT INTO sync_runs (kind, status, started_at, finished_at) VALUES ('live','ok',:t,:t)", t=when)
        db.x("DELETE FROM alerts WHERE alert_type='engine_stale'")
        alerts._rule_cache_clear() if hasattr(alerts, "_rule_cache_clear") else None
        db.MEMO.clear() if hasattr(db, "MEMO") else None

    def _stale_count(self):
        return db.q1("SELECT COUNT(*) AS n FROM alerts WHERE alert_type='engine_stale'")["n"]

    def test_hourly_gap_outside_office_is_normal(self):
        now = utc(2026, 12, 14, 8, 0)
        self._last_ok(now - timedelta(minutes=61))
        engine.check_stale(now)
        self.assertEqual(self._stale_count(), 0)

    def test_real_outage_outside_office_still_alerts(self):
        now = utc(2026, 12, 14, 8, 0)
        self._last_ok(now - timedelta(minutes=200))
        engine.check_stale(now)
        self.assertEqual(self._stale_count(), 1)

    def test_five_minute_gap_in_office_still_alerts_after_45(self):
        now = utc(2026, 12, 14, 14, 0)
        self._last_ok(now - timedelta(minutes=50))
        engine.check_stale(now)
        self.assertEqual(self._stale_count(), 1)


class DataUsed(base.Case):
    def setUp(self):
        db.x("DELETE FROM settings WHERE key LIKE 'usage_engine_%'")
        db.clear_settings_cache()

    def test_record_and_summary(self):
        now = utc(2026, 12, 14, 12, 0)
        usage.record(now, 1_000_000)
        usage.record(now + timedelta(minutes=5), 500_000)
        s = usage.summary(now + timedelta(hours=1))
        self.assertEqual(s["used"], 1_500_000)
        self.assertEqual(s["runs"], 2)
        self.assertTrue(s["has_data"])
        self.assertEqual(s["level"], "ok")
        self.assertEqual(dict(s["days"])["14 Dec"], 1_500_000)

    def test_level_goes_up(self):
        now = utc(2026, 12, 10, 12, 0)
        usage.record(now, int(3.8 * 1024 ** 3))
        self.assertIn(usage.summary(now)["level"], ("warn", "bad"))
        self.assertEqual(usage.summary(now)["level"], "bad")           # projected over 90%

    def test_bad_stored_value_is_ignored(self):
        db.set_setting("usage_engine_2026-12", "not json {")
        self.assertFalse(usage.summary(utc(2026, 12, 14, 12, 0))["has_data"])
        usage.record(utc(2026, 12, 14, 12, 0), 10)
        self.assertEqual(usage.summary(utc(2026, 12, 14, 12, 0))["used"], 10)

    def test_new_month_starts_at_zero(self):
        usage.record(utc(2026, 12, 31, 12, 0), 999)
        self.assertFalse(usage.summary(utc(2027, 1, 1, 12, 0))["has_data"])

    def test_status_page_and_warning_bar(self):
        page = self.admin().get("/status/").content.decode()
        self.assertIn("Data used", page)
        self.assertIn("No numbers yet", page)
        now = db.now_utc()
        usage.record(now, int(4.6 * 1024 ** 3))
        db.clear_settings_cache()
        page = self.admin().get("/status/").content.decode()
        self.assertIn("% used", page)
        self.assertIn("of this month", page)                            # the bar at the top
        manager_page = self.alice().get("/manager/").content.decode()
        self.assertNotIn("Neon allowance", manager_page)


class QuietSetting(base.Case):
    def tearDown(self):
        db.x("DELETE FROM settings WHERE key='engine_quiet_minutes'")
        db.clear_settings_cache()

    def test_default_and_custom(self):
        db.x("DELETE FROM settings WHERE key='engine_quiet_minutes'")
        db.clear_settings_cache()
        quiet, last = utc(2026, 12, 14, 8, 0), utc(2026, 12, 14, 7, 0)
        self.assertEqual(office.allowed_gap(quiet, last, 45), 90)
        db.set_setting("engine_quiet_minutes", "180")
        self.assertEqual(office.allowed_gap(quiet, last, 45), 180)
        self.assertEqual(office.allowed_gap(utc(2026, 12, 14, 14, 0), utc(2026, 12, 14, 13, 55), 45), 45)   # office: unchanged

    def test_too_small_or_broken_value_is_fixed(self):
        quiet, last = utc(2026, 12, 14, 8, 0), utc(2026, 12, 14, 7, 0)
        db.set_setting("engine_quiet_minutes", "10")
        self.assertEqual(office.allowed_gap(quiet, last, 45), 65)
        db.set_setting("engine_quiet_minutes", "abc")
        self.assertEqual(office.allowed_gap(quiet, last, 45), 90)

    def test_saved_from_the_settings_page(self):
        page = self.admin().get("/settings/").content.decode()
        self.assertIn("engine_quiet_minutes", page)
        self.assertIn("outside office hours", page)

    def test_saving_the_value(self):
        c = self.admin()
        base_form = {"timezone": "Asia/Dhaka", "day_start": "00:00", "live_lookback_hours": "6", "subject_prefix": "[P2C Alert]",
                     "numbers_sync_minutes": "60", "backup_email_days": "7", "did_reminder_days": "3", "did_reminder_max": "3",
                     "app_url": "", "imap_host": ""}
        r = c.post("/settings/general/", {**base_form, "engine_quiet_minutes": "150"})
        self.assertIn(r.status_code, (200, 302))
        db.clear_settings_cache()
        self.assertEqual(db.get_setting("engine_quiet_minutes"), "150")
        c.post("/settings/general/", {**base_form, "engine_quiet_minutes": "30"})          # too small: refused
        db.clear_settings_cache()
        self.assertEqual(db.get_setting("engine_quiet_minutes"), "150")
