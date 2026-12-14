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


class AmFilter(base.Case):
    def _alert(self, key, label=None, note_source=None, buttons=False):
        a = db.q1("INSERT INTO alerts (alert_type, dedupe_key, to_emails, subject, body, status, response_label) "
                  "VALUES ('did_inactive', :k, 'a@x.example', :s, 'b', 'sent', :l) RETURNING id", k=key, s="Subj " + key, l=label)["id"]
        if note_source:
            db.x("INSERT INTO alert_notes (alert_id, source, author, text) VALUES (:a, :s, 'AM Sam', 'hello')", a=a, s=note_source)
        if buttons:
            db.x("INSERT INTO alert_actions (alert_id, label, token) VALUES (:a, 'Fixed', :t)", a=a, t="tok" + key)
        return a

    def get(self, **q):
        r = self.admin().get("/alert-log/", q)
        self.assertEqual(r.status_code, 200)
        return r.content.decode()

    def test_filters(self):
        self._alert("amA", label="Fixed", buttons=True)                         # answered with the button
        self._alert("amB", note_source="email", buttons=True)                   # answered by e-mail reply
        self._alert("amC", buttons=True)                                        # still waiting
        self._alert("amD")                                                      # info only
        page = self.get(am="answered")
        self.assertIn("Subj amA", page); self.assertIn("Subj amB", page); self.assertNotIn("Subj amC", page); self.assertNotIn("Subj amD", page)
        page = self.get(am="email")
        self.assertIn("Subj amB", page); self.assertNotIn("Subj amA", page)
        page = self.get(am="button")
        self.assertIn("Subj amA", page); self.assertNotIn("Subj amB", page)
        page = self.get(am="none")
        self.assertIn("Subj amC", page); self.assertNotIn("Subj amA", page); self.assertNotIn("Subj amD", page)
        page = self.get(label="Fixed")
        self.assertIn("Subj amA", page); self.assertNotIn("Subj amC", page)

    def test_bad_values_are_ignored(self):
        self.get(am="x' OR 1=1 --", label="'; DROP TABLE alerts; --")
        self.assertTrue(db.q1("SELECT COUNT(*) AS n FROM alerts") is not None)
