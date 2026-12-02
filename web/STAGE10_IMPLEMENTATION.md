# Stage 10 implementation notes

## Where things are
| What | Where |
|---|---|
| Portal code | `web/portal/managerportal/` |
| Manager pages | `web/portal/templates/manager/` |
| Admin pages | `web/portal/templates/portal/pa_*.html`, `web/portal/managerportal/admin_views.py` |
| SQL | `web/sql/` |
| Tests | `web/tests_stage10/` |

## Design
- **Database**: new tables `manager_*` (accounts, permissions, categories, category access, requests, request events, attachments, notifications, audit, login attempts, schema marker). Plain SQL through the same `db` module; no Django migrations. No foreign key to `affiliate_managers`, so Streamlit can still delete a manager.
- **Scoping**: every manager query contains `publisher_id = ANY(CAST(:scope AS int[]))`; the scope is read from the database on each request, so changes act at once. Request, attachment and notification queries also contain the account id.
- **Permissions**: `perms.py` lists the rights. A page without a rule answers 404 (`gate.py`). Money columns are separate rights.
- **Sessions**: separate cookie key `p2c_manager`; the staff key `p2c_user` is untouched. Login rotates the session. A session version number ends all old sessions on logout, password change, e-mail change or disabling.
- **Passwords**: Django hashers. Setup link = 256-bit token stored as a hash, one use, 72 hours. Throttle: per e-mail+address, per address, per e-mail (hourly).
- **Requests**: status flow submitted → needs_info / approved / declined → executed → completed (cancelled / reopened with reason). Each change checks a `version` number, so two admins cannot overwrite each other. A submit token makes double-clicks harmless.
- **Protection in the database**: triggers refuse DELETE / TRUNCATE and the update of original values on requests, events, attachments, notifications and the portal audit.
- **E-mail**: rows are put in the existing `alerts` queue after the database commit, with a dedupe key. The existing mail sender sends them. The page says "queued" until the sender confirms.
- **Buyer confidentiality**: see `data.py` (explicit column lists), `guard.py` (term check on free text), `exports.py` (fixed file and sheet names), `STAGE10_TEST_REPORT.md`.
- **Time zone**: setting `manager_portal_timezone` (empty = the app zone). Choose `Asia/Dhaka` in Portal settings; nothing is hard-coded.

## Known limits
See the "Things you must know" part of `WHATS_NEW.md`.
