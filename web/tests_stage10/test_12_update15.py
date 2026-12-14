"""Update 15: the rules only re-read calls since the last complete run (less data from Neon)."""
from datetime import timedelta

from . import base  # noqa: F401
import db
import rules


class Window(base.Case):
    def setUp(self):
        db.x("DELETE FROM settings WHERE key=:k", k=rules.WATERMARK)
        db.clear_settings_cache()

    def test_no_mark_means_48_hours(self):
        now = db.now_utc()
        self.assertEqual(rules._since(now), now - timedelta(hours=rules.LOOKBACK_HOURS))

    def test_mark_shortens_window(self):
        now = db.now_utc()
        db.set_setting(rules.WATERMARK, (now - timedelta(minutes=5)).isoformat())
        self.assertEqual(rules._since(now), now - timedelta(minutes=5) - timedelta(hours=1))

    def test_old_mark_never_goes_past_48h(self):
        now = db.now_utc()
        db.set_setting(rules.WATERMARK, (now - timedelta(days=9)).isoformat())
        self.assertEqual(rules._since(now), now - timedelta(hours=rules.LOOKBACK_HOURS))

    def test_run_all_moves_the_mark(self):
        now = db.now_utc()
        rules.run_all(now)
        self.assertEqual(db.to_dt(db.get_setting(rules.WATERMARK)), now)
