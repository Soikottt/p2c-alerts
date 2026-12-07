# Stage 10 test report

Run on: a local throw-away PostgreSQL 16 test database (the test harness refuses any database that is not on localhost, has no "test" in its name, or has foreign tables). **No real database, e-mail server or Ringba account was used.**

**Result: 183 tests, all pass** (update 5 added 7 boss-owner tests in test_07_update4) (`python -m unittest discover -s tests_stage10 -t . -p "test_0*.py"` from `web/`, with `P2C_TEST_DATABASE_URL` set).

| File | Tests | Covers |
|---|---|---|
| test_01_login | 39 | staff login unchanged, manager login/logout, wrong passwords, throttle, password links, session expiry and rotation, open redirect, CSRF, headers |
| test_02_scope_and_secrets | 31 | publisher scoping, deny-by-default rights, money columns, downloads, buyer-name sweep over every page/CSV/XLSX/URL variant, SQL and template static checks |
| test_03_requests | 50 | sending, snapshot, idempotency, validation, IDOR, attachments, status flow, amend, concurrency, internal notes, no delete, tabs/filters, notices and e-mail queue, categories, settings |
| test_04_migration | 11 | preflight is read-only, apply twice, verify, triggers, rollback (needs the words), old tables identical before/after, app still runs without the new tables, live-style `email_archive` |
| test_06_owner_search_publishers | 9 | boss-owned marking, search boxes, assign link, publishers made from the number list, amount wording update |
| test_05_review_fixes | 5 | proxy address header, risky uploads, daily limits, campaign names in the guard |
| test_07_update4 | 29 (+2 in test_02/03) | urgent unassigned-publisher e-mail (dedupe, daily repeat, off switch, old database upgrade), owner labels and filters on admin pages, retire reasons (edit, bulk, e-mail answer, automatic, old retired DIDs untouched), manager answers alerts (same storage, first answer wins, scope, rights, GET saves nothing), DID table, campaign on the DID report and request pages, one final e-mail per request |

Other checks
- **Stage 9 comparison**: all 224 old admin pages fetched with the Stage 9 code and with the Stage 10 code on the same data: 222 identical after removing the new menu group. The 2 others are explained (status page no longer lists the new tables as "unknown"; audit page shows one more login row from the run itself).
- `manage.py check --deploy`: only 2 optional HSTS hints (include-subdomains, preload), left off on purpose on a shared domain.
- **Production-style start**: `collectstatic` + gunicorn (1 worker, 8 threads): health page, security headers, `Secure` cookies, HTTPS redirect, static files all OK.
- **Browser (Chromium, desktop 1280 and phone 390 wide)**: sign-in and 5 pages, no sideways scrolling, no CSP errors. The Google font could not load in my sandbox.
- **Independent review** by a separate agent that was given the code only. Fixed: spoofable client address, risky upload contents, daily request and upload limit, campaign names in the guard.

## Not tested (said plainly)
- Real Neon database, real Render hosting, real SMTP, real Ringba data. Render's free tier cannot send e-mail; they stay "queued" until the engine sends them.
- Real browsers other than Chromium, and screen readers.
- Load or speed tests.
- A manager using nicknames of a buyer in free text cannot be detected by the guard.
