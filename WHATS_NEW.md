# P2C Alert Center: What's new (one block per change)

Every change has its own number. The newest (Update 16) is on top and marked 🆕. For the full how-to of each one, see SETUP_GUIDE.md (the section name is in brackets).

## 🆕 Update 16 (18 Nov): My Tasks made simple, with a Gmail-like editor
| # | Change | What you do |
|---|--------|-------------|
| 16a | 🆕 **Task subject** field. The alert e-mail subject comes from it (one task: its subject; several: first subject + "(+2 more)"). | Nothing. |
| 16b | 🆕 **Details box like Gmail:** buttons for Bold, Italic, Underline, Strikethrough, bullets, numbers, tick box ☐ (click a box to tick it), text colour, highlight colour, clear format. No `**` or `-` needed. | Write in the box and use the buttons. |
| 16c | 🆕 **👁 Preview e-mail** button on the New task form and on Edit a task: shows the subject and the e-mail exactly as it will be sent (uses your chosen template). | Press Preview before you add. |
| 16d | 🆕 **Created (Dhaka)** column in the To do table, with date and time (AM/PM). | Nothing. |
| 16e | 🆕 **Edit a task** section: change the subject and the formatted details of any open task. | Pick the task, edit, Save. |
| 16f | 🆕 Simpler form: subject, details, three dates/time, Repeat. Repeat extras are in a closed "Repeat options" box. | Nothing. |
| 16g | 🆕 Old plain notes still work (each line becomes a bullet). The built-in task e-mail subject is updated automatically unless you changed it in Templates. | Nothing. |

## Update 15 - Neon data transfer (5 GB/month) cut down
**Main cause found:** every 5 minutes the alert rules (new/lapsed publisher, new/lapsed buyer, watchlist buyer, watchlist target) re-read ALL calls of the last 48 hours, again and again (~8,600 runs a month). Now they read only calls saved since the last COMPLETE run (minus 1 hour overlap). If a run fails or hits its alert limit, the mark does not move, so nothing is missed; the window never goes beyond 48 hours.
Measured on a fake database (40,000 calls): those rules read 1,337 KB per run before, 42 KB after (about 30x less). Your real saving depends on your call volume.

Files to upload (replace):
1. `rules.py`, `db.py`, `engine.py` (main folder)
2. `web/portal/views_alertlog.py`, `web/portal/templates/portal/alert_log.html`

Other changes
- Alert log page: reads the newest 3,000 alerts instead of 20,000 (1.8 MB -> 0.36 MB per view). Search still reaches older ones.
- Engine log now ends with "about N KB read" and the 5 biggest reads, so you can see real numbers in GitHub Actions.
- New tests (`test_12_update15.py`) and a measuring tool (`tests_stage10/measure_transfer.py`, not a test, local test database only).

Checked and fine: CSV/Excel exports are already limited (5,000 / EXPORT_LIMIT rows); reports, dashboards and call lists already add up in the database and use LIMIT/OFFSET; `SELECT *` is mostly one row by id.
Still large (kept, changing them risks the screens): DID lists (/numbers, /dids, follow-up schedule: 0.2-0.5 MB per view with 1,500 DIDs).
Not tested: real Neon, GitHub Actions, Streamlit app (not touched; it may use data too). No database change, no data deleted.
One behaviour change: a call older than the last run (+1 h) no longer gets a NEW alert if you switch a rule or watchlist on later. Before, calls up to 48h old could.

## Update 16 - "AM answer" filter on the Alert Log
Files to upload (replace): `web/portal/views_alertlog.py`, `web/portal/templates/portal/alert_log.html`. (Update 15 changed the same two files: this zip has both updates together.)
- New box **AM answer**: All / Answered (any way) / Answered by e-mail reply / Answered with the button or link / Waiting for the AM's answer.
- New box **Which answer**: pick one answer word (for example "Fixed") to see only alerts answered that way.
- Works together with search, E-mail status, Team status and the group tiles; the CSV download follows the filter too.
- Tests: 8 new (filters, odd text like `' OR 1=1 --` ignored). Not tested: real data in your database.

## Update 17 - office-hours schedule + "Data used" panel
**Schedule (Dhaka time, as you described):** every 5 minutes from 6:00 PM to 5:00 AM next morning, for shifts that start Monday to Friday (last office run: Saturday 4:55 AM). All other times: once an hour.
- Done in `.github/workflows/engine.yml` (GitHub reads UTC = Dhaka - 6): `*/5 12-22` Mon-Fri, hourly on all other hours. A test checks every 5 minutes of a whole week against `office.py`.
- I read "Monday to Saturday morning" as: the Monday evening shift to the Saturday morning shift end (the US Monday-Friday day). If you also want Saturday evening, tell me.
- Outside office hours, e-mails, e-mail replies and My Tasks reminders can be up to 1 hour late.
- Fixed a trap: the "Alert engine was offline" alert fires after 45 minutes without a run, so hourly runs would have sent a false alarm every hour. It now allows 90 minutes outside office hours (and for the first run of a shift). Real outages still alert.
- **Settings page (admin) has a new box:** "Engine offline alert, outside office hours: wait N minutes" (default 90, lowest allowed 65, highest 1440). In office hours the number on the Alert Rules page (45) is still used.
- Optional settings (Settings table): `office_tz`, `office_start`, `office_end`, `office_days`. These only change the offline-alert rule. The run times come from the workflow file.

**Data used panel:** System check page (admin) shows this month's data read by the engine, runs, average per run, a 7-day table and a month-end forecast. A bar at the top of admin pages appears when you reach 70% (or the forecast does). Limit 5 GB (setting `neon_transfer_limit_gb`).
- Counts the ENGINE only (not the web portal or Streamlit) and is an estimate; compare with Neon's usage page weekly.
- The engine saves one small setting per month (`usage_engine_YYYY-MM`). No new table, no schema change. If the database is unreachable, nothing is saved.

**THIS ZIP IS THE WHOLE PROJECT** (updates 5 to 17 together, because your GitHub still had 4b on 15 Dec). Upload order: see the chat message.
Tests: 286 pass. Not tested: real Neon, GitHub Actions timing (GitHub can start cron runs a few minutes late), real e-mail, Render.

## Update 18 - Custom alerts ("tell me when THIS reaches THAT number")
New admin page **Email > Custom alerts** (admin only). You create a rule: what to watch + what to count + a number + a period.
- **Watch** (any mix, all must match; none = all calls): publisher, buyer, DID, campaign (exact name), target (exact name).
- **Count:** calls, connected calls, converted (billable) calls, revenue, payout, profit.
- **Period:** today, this week (Monday start), this month, since a date. These follow your Settings "Timezone" (America/New_York) and "Day starts at".
- **Alert me at N.** One e-mail when the count reaches N (once per period: once a day for "today").
- **Heads-up at M** (optional, lower than N): one e-mail earlier, e.g. 18 of 21.
- **CC:** extra addresses for that alert (up to 10). The e-mail always goes to your admin address(es). Managers are not copied.
- Optional: "Stop watching after" date, "Switch off after it has fired once", your note (shown in the e-mail).
- The page shows progress for every alert (for example 17 of 21), status (Watching / Heads-up sent / Reached / Paused), last fired. Change, Pause/Switch on, Remove. Every change is in the Audit log.
- Editing or switching an alert on again lets it fire again in the current period.
- The wording of the e-mail can be changed on the Email templates page (type "custom_alert").

Files to upload (replace / add):
1. Main folder: `customalerts.py` (NEW), `rules.py`, `alerts.py`, `setup_db.py`, `templates.py`
2. `web/portal/views_customalerts.py` (NEW), `web/portal/templates/portal/custom_alerts.html` (NEW), `web/portal/urls.py`, `web/portal/nav.py`
3. `web/tests_stage10/test_14_update18.py` (tests, optional), `WHATS_NEW.md`

**Database (additive only, nothing deleted or changed):**
- ONE new table `custom_alerts` is created the first time the page or the engine uses it (CREATE TABLE IF NOT EXISTS).
- ONE new row in `alert_rules` (type `custom_alert`) is added by the engine's normal start-up check (ON CONFLICT DO NOTHING).

Limits (honest):
- The e-mail comes at the next engine check: 5 minutes in office hours, once an hour outside them. The count in the e-mail can already be higher than your number.
- It counts the calls stored in your database (the same data as your reports). Late conversions/payouts from Ringba are added when the engine refreshes them, so it can differ a little from Ringba's own screen.
- E-mail only: no Telegram yet. Alerts about SETUP changes (DID status, caps, etc.) are not in this update.
- Data use: each active alert makes one small counting query per engine run (it returns one number), so the Neon transfer impact is tiny.
- Tests: 313 pass (27 new). Not tested: real Neon, real e-mail sending, a real browser.

## Update 18b - "Also send to Telegram" tick box on custom alerts
- New tick box on each custom alert. When the alert (or its heads-up) fires, a short Telegram message goes out with the headline, what is watched, the count and your note. The e-mail is still sent.
- A Telegram problem never stops the e-mail (it is only written to the engine log). If Telegram is not set up yet, the tick box is ignored and the page says so.
- Needs the secrets `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` (GitHub Actions secrets for the engine; Render environment for the Settings "Telegram test" button).
- Files to upload (replace): `customalerts.py` (main folder), `web/portal/views_customalerts.py`, `web/portal/templates/portal/custom_alerts.html`, `web/tests_stage10/test_14_update18.py`, `WHATS_NEW.md`.
- Database (additive): the `custom_alerts` table gets ONE new column `telegram` (ALTER TABLE ... ADD COLUMN IF NOT EXISTS, default off) the first time the page or engine runs. Nothing is deleted.
- Tests: 319 pass (6 new). Not tested: a real Telegram message (the tests replace the sending), real Neon.
