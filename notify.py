"""Telegram alerts + daily summary e-mail. Runs inside the 5-minute engine. Never raises out of run()."""
import json
import urllib.parse
import urllib.request
from datetime import timedelta

import config
import db
from timeutil import fmt, tz


# ---------------------------------------------------------------- Telegram
def telegram_configured():
    return bool(config.get_secret("TELEGRAM_BOT_TOKEN") and config.get_secret("TELEGRAM_CHAT_ID"))


def send_telegram(text):
    """Returns (ok, message). Uses only the standard library."""
    token, chat = config.get_secret("TELEGRAM_BOT_TOKEN"), config.get_secret("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False, "TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are missing in your Secrets."
    try:
        data = urllib.parse.urlencode({"chat_id": str(chat), "text": text[:3900], "disable_web_page_preview": "true"}).encode()
        with urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=data), timeout=15) as r:
            body = json.loads(r.read().decode("utf-8", "replace"))
        return (True, "sent") if body.get("ok") else (False, str(body.get("description") or body)[:200])
    except Exception as e:
        return False, str(e).replace(str(token), "***")[:200]


def _on(key):
    return str(db.get_setting(key, "true")).strip().lower() == "true"


def _pointer(key, current_max):
    """Last handled id. First time: start from now, so old history does not flood the chat."""
    v = db.get_setting(key, "")
    if v in (None, ""):
        db.set_setting(key, int(current_max))
        return int(current_max)
    return int(float(v))


def _telegram_events(now, say):
    if not telegram_configured():
        return 0
    sent = 0
    lines = []

    def push(icon, text):
        lines.append(f"{icon} {text}")

    if _on("tg_on_failed"):
        mx = (db.q1("SELECT COALESCE(MAX(id),0) AS m FROM alerts") or {}).get("m", 0)
        last = _pointer("tg_last_failed_id", mx)
        for r in db.q("SELECT id, subject, last_error FROM alerts WHERE status='failed' AND id > :i ORDER BY id LIMIT 20", i=last):
            push("🔴", f"E-mail FAILED A{r['id']}: {r['subject'] or ''} ({str(r.get('last_error') or '')[:80]})")
        db.set_setting("tg_last_failed_id", int(mx))
    if _on("tg_on_reply"):
        mx = (db.q1("SELECT COALESCE(MAX(id),0) AS m FROM alert_notes") or {}).get("m", 0)
        last = _pointer("tg_last_note_id", mx)
        for r in db.q("SELECT n.id, n.alert_id, n.author FROM alert_notes n WHERE n.source='email' AND n.id > :i ORDER BY n.id LIMIT 20", i=last):
            push("💬", f"New reply on A{r['alert_id']} from {r.get('author') or 'someone'}")
        db.set_setting("tg_last_note_id", int(mx))
    if _on("tg_on_engine"):
        mx = (db.q1("SELECT COALESCE(MAX(id),0) AS m FROM alerts") or {}).get("m", 0)
        last = _pointer("tg_last_sys_id", mx)
        for r in db.q("SELECT id, alert_type, subject FROM alerts WHERE alert_type IN ('engine_stale','sync_error') AND id > :i ORDER BY id LIMIT 10", i=last):
            push("⚠️", f"{r['subject'] or r['alert_type']}")
        db.set_setting("tg_last_sys_id", int(mx))
    if _on("tg_on_due"):
        for r in db.q("""SELECT id, assigned_to, due_at FROM alerts WHERE due_at IS NOT NULL AND due_at < :n AND due_notified_at IS NULL
                         AND COALESCE(case_status,'open') NOT IN ('done','no_action') ORDER BY due_at LIMIT 20""", n=now):
            push("⏰", f"A{r['id']} is overdue (assigned to {r.get('assigned_to') or 'nobody'}, was due {fmt(r['due_at'])})")
            db.x("UPDATE alerts SET due_notified_at=:n WHERE id=:i", n=now, i=r["id"])
    for fn in (_request_lines, _pending_lines):
        try:
            lines += fn(now)
        except Exception as e:                       # the portal tables may not exist yet: never block the other messages
            say(f"Telegram: {fn.__name__} skipped ({type(e).__name__})")
    if lines:
        text = "\n".join(lines[:10]) + (f"\n… and {len(lines) - 10} more" if len(lines) > 10 else "")
        ok, msg = send_telegram("P2C Alert Center\n" + text)
        say(f"Telegram: {len(lines)} event(s) -> {'sent' if ok else 'FAILED: ' + msg}")
        sent = len(lines) if ok else 0
    return sent


# ---------------------------------------------------------------- affiliate manager portal
def _request_lines(now):
    """New requests (and answers to your questions) that managers sent through the portal. One line each."""
    if not _on("tg_on_requests"):
        return []
    if not db.q1("SELECT to_regclass('manager_notifications') AS t")["t"]:
        return []
    mx = (db.q1("SELECT COALESCE(MAX(id),0) AS m FROM manager_notifications WHERE audience='admin'") or {}).get("m", 0)
    last = _pointer("tg_last_request_notice_id", mx)
    out = []
    for r in db.q("SELECT id, title, message FROM manager_notifications WHERE audience='admin' AND id > :i ORDER BY id LIMIT 20", i=last):
        out.append(f"📝 Manager request: {r['title']}" + (f" - {str(r['message'])[:80]}" if r.get("message") else ""))
    db.set_setting("tg_last_request_notice_id", int(mx))
    return out


# alerts an affiliate manager can answer in the portal (same kinds and same 'waiting' meaning as the portal)
_MANAGER_ALERT_SQL = """
  SELECT a.id, a.alert_type, d.publisher_id FROM alerts a
    JOIN dids d ON d.id = CASE WHEN a.dedupe_key ~ '^(did|newdid):[0-9]{1,9}:' THEN CAST(split_part(a.dedupe_key, ':', 2) AS bigint) END
   WHERE a.alert_type IN ('did_inactive','did_new_no_calls') AND a.status <> 'skipped'
  UNION ALL
  SELECT a.id, a.alert_type, CASE WHEN a.dedupe_key ~ '^(newpub|lapsed):[0-9]{1,9}:' THEN CAST(split_part(a.dedupe_key, ':', 2) AS bigint) END
    FROM alerts a WHERE a.alert_type IN ('new_publisher','lapsed_publisher') AND a.status <> 'skipped'
  UNION ALL
  SELECT a.id, a.alert_type, k.entity_id FROM alerts a
    JOIN caps k ON k.entity_type = 'publisher' AND k.id = CASE WHEN a.snooze_key ~ '^cap:[0-9]{1,9}$' THEN CAST(split_part(a.snooze_key, ':', 2) AS bigint) END
   WHERE a.alert_type = 'publisher_cap' AND a.status <> 'skipped'
"""


def pending_by_manager(now, days=30):
    """({manager name: waiting alerts}, newest waiting alert id, waiting alerts with no manager). Waiting = last 30 days, nobody answered, not done."""
    rows = db.q(f"""SELECT x.id, x.publisher_id, m.name AS manager
                    FROM ({_MANAGER_ALERT_SQL}) x JOIN alerts a ON a.id = x.id
                    LEFT JOIN publisher_managers pm ON pm.publisher_id = x.publisher_id
                    LEFT JOIN affiliate_managers m ON m.id = pm.manager_id AND m.active
                    WHERE a.created_at >= :since AND a.responded_at IS NULL AND COALESCE(a.case_status,'open') NOT IN ('done','no_action')""",
                 since=now - timedelta(days=days))
    per, ids, nobody = {}, set(), set()
    for r in rows:
        ids.add(r["id"])
        if r.get("manager"):
            per.setdefault(r["manager"], set()).add(r["id"])
        else:
            nobody.add(r["id"])
    return {k: len(v) for k, v in per.items()}, (max(ids) if ids else 0), len(nobody)


def _info_waiting():
    """Requests where the admin asked a manager for more information, per manager."""
    if not db.q1("SELECT to_regclass('manager_requests') AS t")["t"]:
        return {}
    rows = db.q("""SELECT COALESCE(m.name, a.email) AS who, COUNT(*) AS n FROM manager_requests r
                   JOIN manager_accounts a ON a.id = r.account_id LEFT JOIN affiliate_managers m ON m.id = a.manager_id
                   WHERE r.status = 'needs_info' GROUP BY 1""")
    return {r["who"]: r["n"] for r in rows}


def _pending_lines(now):
    """New alerts that wait for an affiliate manager's answer, and ONE reminder a day while something is still waiting."""
    if not _on("tg_on_pending"):
        return []
    per, newest, nobody = pending_by_manager(now)
    info = _info_waiting()
    last = _pointer("tg_last_pending_id", newest)
    today = str(now.astimezone(tz()).date())
    fresh = newest > last
    daily = bool(per or info) and db.get_setting("tg_pending_day", "") != today
    if not (fresh or daily):
        db.set_setting("tg_last_pending_id", int(max(newest, last)))
        return []
    db.set_setting("tg_last_pending_id", int(max(newest, last)))
    if daily or fresh:
        db.set_setting("tg_pending_day", today)
    total = sum(per.values()) + sum(info.values())
    if not total:
        return []
    parts = [f"{k} {v}" for k, v in sorted(per.items(), key=lambda kv: -kv[1])]
    parts += [f"{k} {v} (needs info)" for k, v in sorted(info.items())]
    head = "New alert(s) wait" if fresh else "Reminder: answers still pending"
    text = f"⏳ {head}: {total} pending - " + ", ".join(parts[:8]) + ("…" if len(parts) > 8 else "")
    if nobody:
        text += f". {nobody} alert(s) belong to a publisher with no manager"
    return [text]


# ---------------------------------------------------------------- daily summary
def summary_data(now):
    d = {}
    d["open"] = db.q("""SELECT COALESCE(case_status,'open') AS s, COUNT(*) AS n FROM alerts WHERE alert_type <> 'alert_response'
                        AND COALESCE(case_status,'open') NOT IN ('done','no_action') GROUP BY COALESCE(case_status,'open') ORDER BY n DESC""")
    d["failed"] = (db.q1("SELECT COUNT(*) AS n FROM alerts WHERE status='failed' AND created_at > :t", t=now - timedelta(days=7)) or {}).get("n", 0)
    d["replies"] = (db.q1("SELECT COUNT(*) AS n FROM alert_notes WHERE source='email' AND created_at > :t", t=now - timedelta(hours=24)) or {}).get("n", 0)
    d["did_open"] = (db.q1("""SELECT COUNT(*) AS n FROM alerts WHERE alert_type IN ('did_inactive','did_new_no_calls') AND status='sent'
                              AND COALESCE(case_status,'open') IN ('open','follow_up')""") or {}).get("n", 0)
    d["due"] = db.q("""SELECT COALESCE(assigned_to,'(unassigned)') AS who, COUNT(*) AS n FROM alerts WHERE due_at IS NOT NULL AND due_at < :n
                       AND COALESCE(case_status,'open') NOT IN ('done','no_action') GROUP BY COALESCE(assigned_to,'(unassigned)') ORDER BY n DESC""", n=now)
    try:
        import followups
        d["overdue_fu"] = len([r for r in followups.upcoming(now) if r.get("scheduled") and r.get("next_followup") and r["next_followup"] < now
                               and not (r.get("paused_until") and r["paused_until"] > now)])
    except Exception:
        d["overdue_fu"] = 0
    return d


def summary_text(now):
    d = summary_data(now)
    lines = [f"P2C Alert Center: daily summary ({fmt(now)})", ""]
    lines.append("Open alerts: " + (", ".join(f"{r['s'].replace('_', ' ')} {r['n']}" for r in d["open"]) or "none"))
    lines.append(f"Failed e-mails (7 days): {d['failed']}")
    lines.append(f"Replies in the last 24 hours: {d['replies']}")
    lines.append(f"Overdue follow-ups: {d['overdue_fu']}")
    lines.append(f"DID alerts without an answer: {d['did_open']}")
    if d["due"]:
        lines.append("Overdue assigned work: " + ", ".join(f"{r['who']} {r['n']}" for r in d["due"]))
    url = (db.get_setting("app_url", "") or "").strip()
    if url:
        lines += ["", f"Open the app: {url}"]
    return "\n".join(lines)


def _recipients():
    raw = (db.get_setting("summary_to", "") or db.get_setting("admin_emails", "") or "")
    return [x.strip() for x in raw.replace(";", ",").split(",") if "@" in x]


def send_summary(now, log=print):
    """Send it now (also used by the test button). Returns (ok, message)."""
    import mailer
    text = summary_text(now)
    to = _recipients()
    if not to:
        return False, "No recipient: fill 'Send the daily summary to' in Settings (or the admin e-mails)."
    if mailer.is_dry_run():
        log("DRY RUN summary:\n" + text)
        return True, "DRY RUN is ON: the summary was only printed in the log."
    html_body = "<div style='font-family:Arial,sans-serif;font-size:14px;color:#111'>" + "<br>".join(
        (l.replace("&", "&amp;").replace("<", "&lt;") or "&nbsp;") for l in text.splitlines()) + "</div>"
    mailer.smtp_send(to, [], f"{db.get_setting('subject_prefix', '[P2C Alert]')} Daily summary", text, html=html_body)
    if telegram_configured() and _on("tg_on_summary"):
        send_telegram(text)
    return True, f"Sent to {', '.join(to)}"


def summary_if_due(now, say):
    if str(db.get_setting("summary_on", "false")).lower() != "true":
        return
    local = now.astimezone(tz())
    try:
        hour = int(float(db.get_setting("summary_hour", "9") or 9))
    except Exception:
        hour = 9
    today = local.strftime("%Y-%m-%d")
    if local.hour < hour or db.get_setting("summary_last_date", "") == today:
        return
    db.set_setting("summary_last_date", today)          # first: so a failed send cannot repeat every 5 minutes
    ok, msg = send_summary(now, log=say)
    say(f"daily summary: {msg}")


def run(now, say=print):
    try:
        _telegram_events(now, say)
    except Exception as e:
        say(f"Telegram step failed: {e}")
    try:
        summary_if_due(now, say)
    except Exception as e:
        say(f"daily summary failed: {e}")
