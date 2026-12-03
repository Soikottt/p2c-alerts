"""Test data: Manager A and Manager B, their publishers and numbers, and recognisable secret "trap" values.

Every value a manager must never see contains the word SENTINEL (the buyer is BUYER_SECRET_SENTINEL_DO_NOT_EXPOSE).
Money values of the two managers use clearly different numbers, so a leak from one to the other is easy to find.
"""
from datetime import datetime, time, timedelta, timezone
from types import SimpleNamespace

from . import harness

harness.setup()

import auth  # noqa: E402
import db  # noqa: E402
from timeutil import tz  # noqa: E402

BUYER = "BUYER_SECRET_SENTINEL_DO_NOT_EXPOSE"
BUYER_RINGBA = "RBUYERID_SENTINEL_9911"
BUYER_EMAIL = "payments@buyersentinelcorp.test"
TARGET = "TARGET_SENTINEL_PRIMEQUEUE"
TARGET_RINGBA = "RTARGET_SENTINEL_5522"
CAMPAIGN = "Zebra Winter Offer"        # shown to managers on purpose (the admin asked for it)
CAMPAIGN_RID = "CRID_SENTINEL_7733"

ALICE = "alice@aff.example"
BOB = "bob@aff.example"
PASSWORD_A = "orange-River-47-lamp"
PASSWORD_B = "quiet-Meadow-92-kite"
ADMIN = ("boss", "pin-4471")
WORKER = ("worker", "pin-8820")
OPS = "ops@p2c.example"

# numbers of manager A's calls today: (revenue, payout, profit, call cost)
MONEY_A = [("101.01", "11.11", "89.90", "0.0711"), ("102.02", "12.12", "89.90", "0.0722"), ("103.03", "13.13", "89.90", "0.0733")]
MONEY_B = [("7001.07", "701.17", "6299.90", "0.9177"), ("7002.08", "702.18", "6299.90", "0.9188")]
SUM_A = {"revenue": "$306.06", "payout": "$36.36", "profit": "$269.70", "telco_cost": "$0.2166"}


def one(sql, **values):
    return db.q1(sql, **values)["id"]


def day_start(days_ago=0):
    """The first seconds of a day in the app's time zone, as UTC (so 'today' rows are never in another period)."""
    day = db.now_utc().astimezone(tz()).date() - timedelta(days=days_ago)
    return datetime.combine(day, time(0, 0, 5), tzinfo=tz()).astimezone(timezone.utc)


def call(call_id, when, publisher, did, money, buyer, connected=True, paid=True, caller="+13125557788", campaign=None):
    revenue, payout, profit, cost = money
    db.x("INSERT INTO calls (call_id, call_at, publisher_id, buyer_id, did_id, campaign_name, campaign_rid, target_name, "
         "caller_number, connected, converted, paid, duration_sec, connected_sec, revenue, payout, profit, telco_cost) VALUES "
         "(:i,:at,:p,:b,:d,:cn,:cr,:t,:c,:co,:co,:pd,120,95,:r,:po,:pr,:tc)",
         i=call_id, at=when, p=publisher, b=buyer, d=did, cn=campaign or CAMPAIGN, cr=CAMPAIGN_RID, t=TARGET, c=caller, co=connected,
         pd=paid, r=revenue, po=payout, pr=profit, tc=cost)


def alert(kind, key, to, when, status="sent", snooze_key=None, **more):
    columns = {"alert_type": kind, "dedupe_key": key, "subject": f"SUBJECT_SENTINEL {BUYER} {TARGET}",
               "body": f"BODY_SENTINEL {BUYER} {CAMPAIGN}", "to_emails": to, "cc_emails": "team@p2c.example", "status": status,
               "created_at": when, "sent_at": when if status == "sent" else None, "snooze_key": snooze_key, **more}
    names = ", ".join(columns)
    marks = ", ".join(f":{k}" for k in columns)
    return one(f"INSERT INTO alerts ({names}) VALUES ({marks}) RETURNING id", **columns)


def seed(official=True):
    """Fills an empty database. Returns the ids as w.<name>."""
    w = SimpleNamespace()
    now = db.now_utc()
    for key, value in (("manager_request_recipients", OPS), ("admin_emails", "admin@p2c.example")):
        db.set_setting(key, value)
    auth.create_user(*ADMIN, role="admin")
    auth.create_user(*WORKER, role="user")

    w.ma = one("INSERT INTO affiliate_managers (name, email) VALUES ('Alice Anders', :e) RETURNING id", e=ALICE)
    w.mb = one("INSERT INTO affiliate_managers (name, email) VALUES ('Bob Berger', :e) RETURNING id", e=BOB)
    w.mc = one("INSERT INTO affiliate_managers (name, email) VALUES ('Cara NoLogin', 'cara@aff.example') RETURNING id")

    w.buyer = one("INSERT INTO buyers (ringba_buyer_id, name, watchlist, buyer_email, extra_cc, notes) VALUES "
                  "(:r,:n,TRUE,:e,:e,'NOTE_SENTINEL buyer') RETURNING id", r=BUYER_RINGBA, n=BUYER, e=BUYER_EMAIL)
    db.x("INSERT INTO targets (ringba_target_id, name, buyer_id, buyer_name) VALUES (:r,:n,:b,:bn)",
         r=TARGET_RINGBA, n=TARGET, b=w.buyer, bn=BUYER)

    def publisher(name, manager):
        i = one("INSERT INTO publishers (ringba_publisher_id, name, publisher_email, notes) VALUES (:r,:n,'pubmail_sentinel@x.example',"
                "'NOTE_SENTINEL publisher') RETURNING id", r=f"RPUBID_SENTINEL_{name[:8]}", n=name)
        db.x("INSERT INTO publisher_managers (publisher_id, manager_id) VALUES (:p,:m)", p=i, m=manager)
        return i

    w.pa = publisher("Alpha Leads", w.ma)
    w.pa2 = publisher("Atlas Media", w.ma)
    w.pb = publisher("Bravo Traffic", w.mb)
    w.ps = publisher(f"Feed for {BUYER}", w.ma)          # a publisher whose NAME gives the buyer away

    def did(number, publisher_id, days_old=90, last_call_days=None, status="active"):
        return one("INSERT INTO dids (number, ringba_number_id, label, status, monthly_cost, notes, added_at, last_call_at, "
                   "publisher_id, affiliate_name, campaign_id) VALUES (:n,:r,:l,:s,:m,'NOTE_SENTINEL did',:a,:lc,:p,"
                   ":an,:c) RETURNING id", n=number, r=f"RNUMID_SENTINEL_{number[-4:]}", l=f"LABEL_SENTINEL {BUYER}", s=status,
                   m="4.4400" if publisher_id != w.pb else "9.9900", a=now - timedelta(days=days_old),
                   lc=None if last_call_days is None else now - timedelta(days=last_call_days), p=publisher_id,
                   an=f"AFFNAME_SENTINEL {BUYER}", c=CAMPAIGN_RID)

    w.da1 = did("+15550001111", w.pa, last_call_days=0)
    w.da2 = did("+15550001222", w.pa, last_call_days=45)
    w.da3 = did("+15550001333", w.pa, days_old=6)
    w.da4 = did("+15550001444", w.pa2, last_call_days=50)
    w.db1 = did("+15559992222", w.pb, last_call_days=0)
    w.db2 = did("+15559992333", w.pb, last_call_days=40)
    w.ds1 = did("+15557770001", w.ps, last_call_days=1)

    start = day_start()
    for n, money in enumerate(MONEY_A):
        call(f"CALLID_SENTINEL_A{n}", start + timedelta(seconds=n), w.pa, w.da1, money, w.buyer, caller="+13125550101")
    for n, money in enumerate(MONEY_B):
        call(f"CALLID_SENTINEL_B{n}", start + timedelta(seconds=n), w.pb, w.db1, money, w.buyer, caller="+14155550909", campaign=f"{BUYER} special" if n == 1 else None)
    call("CALLID_SENTINEL_AOLD", day_start(3), w.pa, w.da1, ("55.55", "5.05", "50.50", "0.0500"), w.buyer)
    call("CALLID_SENTINEL_AVERYOLD", day_start(60), w.pa, w.da1, ("66.66", "6.06", "60.60", "0.0600"), w.buyer)
    call("CALLID_SENTINEL_BOLD", day_start(3), w.pb, w.db1, ("8888.88", "808.08", "8080.80", "0.8800"), w.buyer)

    if official:
        for ago in range(0, 40):
            day = db.now_utc().astimezone(tz()).date() - timedelta(days=ago)
            for name, revenue in (("Alpha Leads", "505.05"), ("Bravo Traffic", "9090.09")):
                db.x("INSERT INTO daily_stats (day, publisher, campaign, buyer, calls, connected, paid, converted, revenue, "
                     "payout, profit, cost) VALUES (:d,:p,:c,:b,7,6,5,4,:r,:po,:pr,:co)", d=day, p=name, c=CAMPAIGN, b=BUYER,
                     r=revenue, po="50.50" if revenue == "505.05" else "909.09", pr="454.55" if revenue == "505.05" else "8181.00",
                     co="1.23" if revenue == "505.05" else "9.87")
            db.x("INSERT INTO insight_days (day, synced_at, row_count) VALUES (:d,:n,2)", d=day, n=now)

    w.synced = now - timedelta(minutes=17)
    db.x("INSERT INTO sync_runs (kind, started_at, finished_at, status) VALUES ('live', :a, :b, 'ok')",
         a=w.synced - timedelta(minutes=1), b=w.synced)
    db.x("INSERT INTO sync_runs (kind, started_at, finished_at, status, error) VALUES ('live', :a, :b, 'error', "
         "'ERROR_SENTINEL')", a=now - timedelta(minutes=2), b=now - timedelta(minutes=1))

    two_days = now - timedelta(days=2)
    idle = (now - timedelta(days=15)).strftime("%Y-%m-%d")
    w.al_did_a = alert("did_inactive", f"did:{w.da2}:{idle}:1", ALICE, two_days, response_label="RESPONSE_SENTINEL keep",
                       responded_at=two_days + timedelta(hours=1), responded_by="NAME_SENTINEL person",
                       response_note=f"NOTE_SENTINEL {BUYER}", assigned_to="ASSIGNEE_SENTINEL")
    db.x("INSERT INTO snoozes (entity_key, snooze_until, reason) VALUES (:k,:u,:r)", k=f"did:{w.da2}",
         u=now + timedelta(days=5), r=f"REASON_SENTINEL {BUYER}")
    db.x("INSERT INTO alert_notes (alert_id, created_at, source, author, text) VALUES (:a,:at,'team','AUTHOR_SENTINEL',:t)",
         a=w.al_did_a, at=two_days, t=f"NOTE_SENTINEL {BUYER}")
    w.al_did_a4 = alert("did_inactive", f"did:{w.da4}:{idle}:1", ALICE, now - timedelta(days=1))
    w.al_new_a = alert("did_new_no_calls", f"newdid:{w.da3}:1", ALICE, now - timedelta(days=1))
    w.al_did_b = alert("did_inactive", f"did:{w.db2}:{idle}:1", BOB, two_days)
    w.al_pub_a = alert("new_publisher", f"newpub:{w.pa}:CALLID_SENTINEL_A0", ALICE, two_days)
    w.al_pub_b = alert("lapsed_publisher", f"lapsed:{w.pb}:CALLID_SENTINEL_B0", BOB, two_days)
    w.cap_a = one("INSERT INTO caps (entity_type, entity_id, period, metric, cap_value) VALUES ('publisher',:p,'daily','paid',10) "
                  "RETURNING id", p=w.pa)
    w.cap_buyer = one("INSERT INTO caps (entity_type, entity_id, period, metric, cap_value) VALUES ('buyer',:p,'daily','paid',10) "
                      "RETURNING id", p=w.pa)       # a BUYER cap whose id equals publisher A's id: must never show
    w.al_cap_a = alert("publisher_cap", f"cap:{w.cap_a}:10:today:80", "someone.else@aff.example", two_days,
                       snooze_key=f"cap:{w.cap_a}")
    w.al_buyer_cap = alert("buyer_cap", f"cap:{w.cap_buyer}:10:today:80", ALICE, two_days, snooze_key=f"cap:{w.cap_buyer}")
    w.al_watch = alert("watchlist_buyer", f"watchb:{w.buyer}:CALLID_SENTINEL_A1", ALICE, two_days)
    db.clear_settings_cache()
    db._memo.clear()
    return w


def make_logins(w, rights=None):
    """Portal logins for Alice and Bob, with all rights unless said otherwise, and passwords set through the real link."""
    from portal.managerportal import maccounts, perms
    rights = set(perms.KEYS) if rights is None else set(rights)
    for name, manager, email, password in (("a", w.ma, ALICE, PASSWORD_A), ("b", w.mb, BOB, PASSWORD_B)):
        assigned = {r["publisher_id"] for r in db.q("SELECT publisher_id FROM publisher_managers WHERE manager_id=:m", m=manager)}
        account = maccounts.create(manager, email, rights, assigned, ADMIN[0])
        token = maccounts.new_link(account, ADMIN[0])
        assert maccounts.use_link(maccounts.token_hash(token), password, "127.0.0.1")
        setattr(w, f"acc_{name}", account)
    return w
