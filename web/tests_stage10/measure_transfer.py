"""NOT a test. Measures how many bytes every portal page (and CSV/Excel export) reads from the database, on a big fake data set.
Only runs on the local test database. Run:  python -m tests_stage10.measure_transfer
"""
import sys
import time

from . import base, fixtures, harness  # noqa: F401
import db
from tests_stage10.test_11_update14 import routes

import os
N_CALLS = int(os.environ.get("N_CALLS", "150000"))


def big(w):
    db.x("INSERT INTO publishers (ringba_publisher_id, name, publisher_email) SELECT 'RP'||g, 'Publisher '||g, 'p'||g||'@x.example' FROM generate_series(1,250) g")
    db.x("INSERT INTO buyers (ringba_buyer_id, name) SELECT 'RB'||g, 'Buyer '||g FROM generate_series(1,40) g")
    db.x("INSERT INTO publisher_managers (publisher_id, manager_id) SELECT id, :m FROM publishers WHERE id NOT IN (SELECT publisher_id FROM publisher_managers) AND id % 2 = 0", m=w.ma)
    db.x("INSERT INTO dids (number, ringba_number_id, label, status, monthly_cost, publisher_id, added_at, last_call_at) "
         "SELECT '+1777'||lpad(g::text,7,'0'), 'RN'||g, 'Label '||g, 'active', 4.44, (SELECT min(id) FROM publishers)+ (g % 250), now()-interval '90 days', now()-(g%40||' days')::interval FROM generate_series(1,1500) g")
    db.x("INSERT INTO calls (call_id, call_at, publisher_id, buyer_id, did_id, campaign_name, campaign_rid, target_name, caller_number, connected, converted, paid, duration_sec, connected_sec, revenue, payout, profit, telco_cost) "
         "SELECT 'BIG'||g, now()-((g*38)%3000000||' seconds')::interval, (SELECT min(id) FROM publishers)+(g%250), (SELECT min(id) FROM buyers)+(g%40), (SELECT min(id) FROM dids)+(g%1500), "
         "'Campaign '||(g%30), 'CR'||(g%30), 'Target '||(g%60), '+1312'||lpad((g%900000)::text,7,'0'), g%3>0, g%4=0, g%5=0, 120, 95, 10, 5, 5, 0.07 FROM generate_series(1,:n) g", n=N_CALLS)
    db.x("INSERT INTO alerts (alert_type, dedupe_key, to_emails, subject, body, status, created_at) SELECT 'did_inactive', 'k'||g, 'a@x.example', 'Subject '||g, repeat('body text ',60), 'sent', now()-(g||' minutes')::interval FROM generate_series(1,20000) g")


class Run(base.Case):
    def test_measure(self):
        big(self.w)
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, set(range(1, 400)))
        db.x("ANALYZE")
        rows = []
        for who, client in (("admin", self.admin()), ("manager", self.alice())):
            for url in routes():
                db.STATS["bytes"] = 0
                t = time.time()
                try:
                    r = client.get(url, follow=False)
                    code = r.status_code
                except Exception as e:
                    code = type(e).__name__
                rows.append((db.STATS.get("bytes", 0), who, url, code, time.time() - t))
        rows.sort(reverse=True)
        print("\nBYTES-READ   WHO      URL")
        for b, who, url, code, sec in rows[:40]:
            print(f"{b/1024:10,.0f} KB {who:8} {url} [{code}] {sec:.1f}s")
        print("total of all pages:", sum(r[0] for r in rows) // 1024, "KB over", len(rows), "pages")


class Detail(base.Case):
    def test_detail(self):
        big(self.w)
        self.all_rights(self.w.acc_a)
        self.set_publishers(self.w.acc_a, set(range(1, 400)))
        c, m = self.admin(), self.alice()
        for who, cl, url in (("admin", c, "/alert-log/"), ("admin", c, "/numbers/"), ("admin", c, "/follow-up-schedule/"), ("admin", c, "/settings/"),
                             ("manager", m, "/manager/dashboard/"), ("manager", m, "/manager/security/"), ("admin", c, "/dids/")):
            db.BYTES_BY_SQL.clear()
            cl.get(url)
            print("\n==", who, url)
            for b, t, r, k in db.top_reads(4):
                print(f"   {b/1024:8,.0f} KB {t}x {r} rows  {k}")


class Engine(base.Case):
    def test_engine_parts(self):
        big(self.w)
        import rules, ingest, dids as dd, insights, notify, alerts as al
        now = db.now_utc()
        db.STATS["bytes"] = 0
        for name, fn in (("ingest._resolve_dids", lambda: ingest._resolve_dids()), ("rules.run_all", lambda: rules.run_all(now)),
                         ("dids.sync_if_due(force)", lambda: dd.sync_if_due(now, force=False))):
            db.BYTES_BY_SQL.clear()
            before = db.STATS.get("bytes", 0)
            try:
                fn()
            except Exception as e:
                print("ERR", name, type(e).__name__, str(e)[:150])
            print(f"\n== {name}: {(db.STATS.get('bytes',0)-before)/1024:,.0f} KB")
            for b, t, r, k in db.top_reads(6):
                print(f"   {b/1024:8,.0f} KB {t}x {r} rows  {k}")


class Before_after(base.Case):
    def test_window(self):
        big(self.w)
        import rules
        db.x("UPDATE calls SET created_at = call_at, source='live'")
        db.x("UPDATE calls SET created_at = now() - interval '1 minute' * (random()*4)::int WHERE call_id IN (SELECT call_id FROM calls ORDER BY random() LIMIT 40)")
        now = db.now_utc()
        rules.run_all(now)                  # first catch-up run
        for label, mark in (("OLD (48h window every run)", None), ("NEW (since last complete run)", now)):
            db.x("DELETE FROM settings WHERE key=:k", k=rules.WATERMARK)
            if mark:
                db.set_setting(rules.WATERMARK, (db.now_utc() - __import__("datetime").timedelta(minutes=5)).isoformat())
            db.clear_settings_cache()
            db.STATS["bytes"] = 0
            rules.rule_new_and_lapsed_publisher(db.now_utc()); rules.rule_new_and_lapsed_buyer(db.now_utc())
            rules.rule_watchlist_buyer(db.now_utc()); rules.rule_watchlist_target(db.now_utc())
            print(f"\n{label}: {db.STATS['bytes']/1024:,.0f} KB for the 4 call rules in one run")
