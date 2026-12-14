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
