# Stage 10 changelog

## Update 9 (9 Dec)
- Web only: timeline.py (labels, step numbers, summary), templates/portal/_panel.html, static app.css (badge colours), tests ConversationLabels.

## Update 8 (8 Dec)
- Main folder: notify.py (`_request_lines`, `_pending_lines`, `pending_by_manager`). Web: pending.waiting_alerts, views_auth.notifications, notifications.html, views_admin.FLAGS. Tests: NotificationsPage, TelegramPortal.

## Update 7 (8 Dec)
- Main folder: rules.py (`rule_new_and_lapsed_buyer`, registered in run_all as "buyers"), setup_db.py (seeds `new_buyer`, `lapsed_buyer`; ensure_columns checks them), templates.py (texts, placeholders, samples), alerts.py (no manager copy). Web: admin_views.py (buyer types for the buyer-name check). Tests: BuyerCallAlerts in test_08_update6.py.

## Update 6 (7 Dec)
- New: managerportal/pending.py, impersonate.py, templates pa_pending.html, _topbar.html, _bell.html. Changed: context.py, nav.py, sessions.py, gate.py, pages.py, present.py, admin_views.py/admin_urls.py, urls.py, views.py, views_auth.py, views_requests.py, views_reports.py, views_users.py, views_numbers.py, views_follow.py, templates (base, manager/base, report, did, numbers, users, pa_managers), app.css, main-folder retire_notes.py (retired_at, retired_map), tests test_08_update6.py.

## Update 5 (5 Dec)
- New `portal/bossowner.py` (table `publisher_boss_owned`, auto-created). Assign page shows owner/managers, modes incl. owner-only, boss-owned mark; Publishers list columns Real owner / Managed by / Assign, filter `?owner=boss`; manager sessions/accounts follow the mark.
- Files: portal/bossowner.py, views_edit.py, views_data.py, templates entities.html and managers.html, managerportal/maccounts.py, sessions.py, tests_stage10/test_07_update4.py.

## Update 4 (4 Dec)
- Main folder: new `retire_notes.py` (table `did_retire_notes`, made on first use); `rules.py` (`rule_unassigned_publishers`), `setup_db.py` / `templates.py` / `alerts.py` (alert type `unassigned_publisher`: rule, wording, no manager copy), `actions.py` and `dids.py` (retire reason from answers and the automatic check).
- Web: manager `views_alerts.py` + `alert_answer.html` (answer alerts, same `actions.respond`); DID report and admin request pages show the campaign; `IN_APP_ONLY` in `workflow.py` and `email=` in `notices.create` (one final e-mail); admin Publishers / assign page / dashboard show owners and unassigned; admin DIDs page is a table with retire reasons; `columns.js` drag-to-resize; guide updated.

## Update 3 (3 Dec)
- `columns.js` (column chooser + fit-to-screen), table CSS in `app.css`, script tag in both base templates.

## Update 2 (3 Dec)
- `db.py`: web-only option to send the statement time limit together with the first query (`MERGE_TIMEOUT`), and no ping before each query (`apps.py` turns both on for the web app only).
- `guard.py`: the list of known buyer/target/campaign names is kept in memory for 120 seconds.
- New `AFFILIATE_MANAGER_GUIDE.md` / `.docx`.

## Update 1 (3 Dec)
- `dids.py`: a publisher known only from Ringba's number list is created (so it shows in lists and can be assigned).
- Publishers list: the managers column links to the assign page. Manager page: live search in Permissions and Publishers.
- New table `manager_publisher_roles` (own / boss-owned per manager and publisher). Manager Publishers page shows the owner.
- Manager Calls: full caller number and campaign name (hidden when it holds a buyer or target name).
- Clearer wording of the amount field (SQL "Update 1").

## New
- **Affiliate Manager Portal** at `/manager/`: e-mail + password login (Django password hashers) linked to the existing affiliate managers. Set / reset password by a one-time link (72 hours), activate / deactivate, last login, session expiry, logout, login throttling.
- **Dashboard, Publishers, Calls, DIDs, Follow-ups, E-mail alerts, Reports** for each manager, limited in the SQL itself to the publishers assigned to that manager. Read-only. Period, filters, latest source-data time, generated time and time zone are shown and written into every CSV / XLSX.
- **Rights**: deny by default, 20+ separate rights, money columns individually. Every change is audited with old and new value.
- **Change Request & Approval Center**: managers send requests; admins approve, decline (reason needed), ask for more information, write internal notes, answer, amend (the original is kept), record execution and complete (only after execution), reopen or cancel (reason needed). Requests are never deleted. The timeline is append-only.
- **Admin pages** (menu group "Affiliate portal"): Manager logins, Manager requests, Request categories (fields can be edited), Portal settings, Buyer-name check.
- **Notifications**: in-app plus e-mail through the existing alerts queue. No buyer data inside. Shown as "queued", never as "delivered".
- **Buyer-name confidentiality**: the manager queries never select buyer, target or campaign columns. Free text written by the admin to a manager is checked against all known buyer, target and campaign names.
- Four SQL files: `web/sql/stage10_preflight.sql`, `stage10_apply.sql`, `stage10_verify.sql`, `stage10_rollback.sql`.

## Changed in Stage 9 files (small, all additive)
`settings.py`, `urls.py`, `context.py` (unread badge), `dbcheck.py` (new tables not listed as unknown), `middleware.py` (manager gate, upload limit, 503 page), `nav.py` and `base.html` (menu group), `views.py` (manager 404/500/CSRF pages; the client address now uses the proxy's own entry of `X-Forwarded-For`), `requirements.txt` (openpyxl), `run_local.py`.

## Not changed
All old tables, the Streamlit app, the 5-minute engine, the alert rules and templates.
