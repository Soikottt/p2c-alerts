# Django web app: what's new

## 🆕 Web Stage 10, update 14 (13 Dec): two-step login for managers + hostile-text test of every page
**Files to upload:** `p2c-stage10-update14.zip`. **No main-folder file; no SQL; no new packages** (update 13 must already be uploaded: it brings the two-step code). Upload the `web/...` files with the same paths. Wait for Render **Live**, press Ctrl+F5.

| # | What | How it works |
|---|------|--------------|
| U63 | **Two-step login for managers** | Manager portal → My account → **Two-step login**: QR code, 6-digit code, 8 recovery codes (shown once). After the password, the manager types the code. Switching it off needs password + code. Wrong codes are limited. |
| U64 | **Admin reset** | On a manager's page (Portal admin → Managers → the manager): **Reset two-step login** for a manager who lost the phone and the recovery codes. Asks for your own fresh code if you use two-step login. E-mail + Audit log. |
| U65 | **Force it (optional)** | Render variable `REQUIRE_MANAGER_2FA=true`: after the password, a manager without two-step login is taken straight to the setup page (they are not blocked from the portal). Turn on after you told the managers. |
| U66 | **Hostile-text test** | An automatic test now sends SQL-style and script text (`' OR 1=1 --`, `'; DROP TABLE ...`, `<script>`, `../`, null characters, very long text, `%`) into **every** search box and filter of every page (about 2,100 requests each as admin, as manager and as a staff user). No crash, no database error, no text shown unescaped, tables untouched. |

**Honest notes**
- Tested: **264 tests pass** (8 new). **Not tested:** a real phone app, real e-mail sending, Render, your real database.
- The text test sends the hostile text in the **address (GET) filters and search boxes** only, with record number 1. Form posts (buttons that save or delete) were not fuzzed with hostile text, because that would change test data; their text is stored through the same safe database calls as the login.
- Managers' sessions are still ended by the existing sign-out, password change and "sign out everybody" button.

---
## 🆕 Web Stage 10, update 13 (12 Dec): stronger security (two-step login and more)
**Files to upload:** `p2c-stage10-update13.zip`. **No file goes in the main folder; no SQL.** Upload the `web/...` files and the new `.github/...` files with the same paths. `web/requirements.txt` has **two new packages** (`cryptography`, `segno`): Render installs them by itself on deploy. Wait for **Live**, press Ctrl+F5. **Then read `web/SECURITY_GUIDE.md` and turn on two-step login for every admin.**

| # | What | How it works |
|---|------|--------------|
| U55 | **Two-step login** | Authenticator app (Google/Microsoft Authenticator, Authy). My security page: QR code, 6-digit code, 8 one-time recovery codes. Each code works once. The secret is stored encrypted. 5 wrong codes lock for a while. |
| U56 | **Stronger PINs** | New admin PIN at least 10 characters, user PIN at least 8; blocks repeats, number runs, common words and the user's name. |
| U57 | **Sign out everywhere** | Yourself, one user, or everybody (staff, and optionally all managers). Admin sessions end after 12 hours (`ADMIN_SESSION_HOURS`). |
| U58 | **Security e-mails** | New sign-in place, backup ADMIN_PIN used, lockout, PIN changed, two-step on/off/reset, recovery code used, sign out everywhere, "log in as", new user. Also in the Audit log. |
| U59 | **"Log in as" needs a fresh code** | If your two-step login is on, type your code again (10 minutes) before opening the app or the manager portal as someone else. |
| U60 | **Reminders** | A bar on every admin page while two-step login is OFF or the PIN is short; a Security block on the System check page. Users page shows 2-step ON/OFF and has "Reset two-step login" and "Sign out everywhere" buttons. |
| U61 | **GitHub scans** | `.github/dependabot.yml` (weekly package-fix pull requests) and a weekly "Security scan" workflow (pip-audit). |
| U62 | **Guide** | `SECURITY_GUIDE.md`: setup steps, recovery, GitHub and Neon settings (backups, read-only role), and what this does not cover. |

**Checked and unchanged:** manager file uploads already check the real file type, size, macros and links, and files are only downloaded, never opened in the browser.

**Honest notes**
- Tested: **256 tests pass** (14 new), and the code generator matches the official TOTP test number. **Not tested:** a real phone authenticator app, real e-mail sending (the e-mails go through the engine, up to 5 minutes), Render deploy with the two new packages, GitHub scans, Neon settings (those are steps in the guide for you).
- The backup `ADMIN_PIN` skips two-step login. Remove it from Render once every admin has two-step login (the guide says how).
- Old short PINs keep working until changed (PIN hashing is shared with the Streamlit app and was not changed). Streamlit logins have no two-step login.
- If you change `DJANGO_SECRET_KEY`, all two-step secrets stop working (use recovery codes / admin reset).

---
## 🆕 Web Stage 10, update 12 (11 Dec): blacklisted publishers are red everywhere, tidy Blacklist table with search
**Files to upload:** `p2c-stage10-update12.zip`. **One file goes in the MAIN folder of the repo: `blacklist.py`.** The others keep their `web/...` paths (including `web/p2cweb/settings.py`). No SQL. Wait for Render **Live**, press Ctrl+F5.

| # | What | How it works |
|---|------|--------------|
| U53 | **Red everywhere** | A blacklisted publisher's name is shown in **red bold with a small BLACKLISTED tag** on every page of the admin app and the manager portal (tables, alerts, reports, search results, requests, numbers...). In dropdown lists it shows "(BLACKLISTED)" in red. The list refreshes within 30 seconds of a change. CSV downloads and e-mails are not changed. |
| U54 | **Tidy Blacklist tab with search** | Admin and manager Blacklist pages are now a table: Publisher, Owner, Reason, Blacklisted (by whom/when), Last call (+ Action for admin). The new box searches publisher, owner and reason while you type. |

**Honest notes**
- The red mark is added by a small script in the page by matching the exact publisher name, so two publishers with the same name would both turn red, and a name inside a long text (over 300 characters) is not marked.
- Tested: **242 tests pass**. The script was checked in a real browser engine on a small test page only; **not** looked at on your real pages, and not tested with real Neon / Render.

---
## 🆕 Web Stage 10, update 11 (11 Dec): This month, caller-ID search, manager search, blacklisted publishers
**Files to upload:** `p2c-stage10-update11.zip`. **Six files go in the MAIN folder of the repo (not in `web/`): `blacklist.py` (new), `rules.py`, `templates.py`, `setup_db.py`, `alerts.py`, `cases.py`.** The others keep their `web/...` paths. **No SQL to run:** the blacklist table and the new alert rule are created by themselves (the engine's next 5-minute run does it, or the first time you open the Blacklist page). Wait for Render **Live**, press Ctrl+F5.

| # | What | How it works |
|---|------|--------------|
| U47 | **"This month" period** | Added to every period list: admin Reports, manager Dashboard / Calls / DID report / E-mail alerts / Reports, and Analytics. It means the 1st of this month until today. |
| U48 | **Search caller ID on the calls reports** | New "Search caller ID" box on the admin Reports page (filters the totals, every table and the CSV) and on the manager Calls page. Type any part of the number, with or without + or dashes. |
| U49 | **Search box for managers** | Same top box as the admin. Finds the manager's own publishers, numbers (DIDs), calls by caller ID (last 90 days) and request codes. A manager never sees another manager's publishers here. |
| U50 | **Blacklisted publishers** | New admin page **Data → Blacklist**: choose a publisher, write the reason (required), add. You can change the reason or **Allow this publisher again** (with an optional note). Only the admin role can change it; other staff can read it. Who added or removed it is in the Audit log. |
| U51 | **Every manager sees the blacklist** | New menu item **Blacklisted publishers** for all managers: all blacklisted publishers, whoever owns them, with the **Owner** (boss or manager name), "Yours / Other manager", the reason and the last call. A reason that names a buyer or target is replaced by "(reason not shown here)". |
| U52 | **Immediate warning** | If a blacklisted publisher still sends a live call, the engine sends an e-mail **WARNING: blacklisted publisher X sent N call(s)** to the admin address only: the reason, who blacklisted it and when, the new calls, and the decision: **Allow** it again on the Blacklist page, or keep it paused and blacklisted. One e-mail per run, never twice for the same call; a new call warns again. One **Done** closes all of its warnings. You can edit the e-mail text under Email templates and switch the rule off under Alert rules ("Blacklisted publisher sent a call"). |

**Honest notes**
- The warning cannot pause the publisher in Ringba by itself: the app only reads Ringba. "Keep blacklisted" means you pause its numbers in Ringba yourself. Until you allow it again, every new call keeps warning you (one e-mail per 5-minute run).
- "Done" on the Blacklist warnings does not remove the publisher from the list; use "Allow this publisher again" for that.
- Tested: **240 tests pass** (11 new), including the alert rule, the reason in the e-mail, owners across managers, and the search limits. **Not tested:** real Neon / Render / e-mail sending / Ringba, and I did not look at the new pages in a real browser.

---
## 🆕 Web Stage 10, update 10 (10 Dec): one Done closes all the same alerts, e-mail shows notes, Ringba invitation request
**Files to upload:** `p2c-stage10-update10.zip`. **One file goes in the MAIN folder of the repo (not in `web/`): `cases.py`.** The others keep their `web/...` paths. **No SQL.** Wait for Render **Live**, press Ctrl+F5.

| # | What | How it works |
|---|------|--------------|
| U43 | **One Done closes the whole group** | When you set an alert to **Done** or **No action**, the other open alerts of the same kind for the same publisher (new publisher, lapsed publisher) or buyer (new buyer, lapsed buyer) are closed too. Each gets a note "Closed together with alert A123". 5 new calls = 1 click. Other statuses (In progress, Pending...) do not spread. Already closed alerts are not touched. Later new calls make new open alerts again. |
| U44 | **Request e-mail shows the manager's note and reason** | The admin e-mail shows "Manager's note" and any "Reason" field. Manager e-mails show the admin's message only when it was written for the manager. Internal notes are never e-mailed. Text that names a buyer is replaced by a short "not shown" line. |
| U45 | **New field type: E-mail address** | Check and lower-cases the address. Available when you build a category. |
| U46 | **Ringba invitation category** | Admin: Request categories → **Add Ringba invitation category** (one click, only once). Fields: person name, e-mail, who (publisher team mate / other e-mail / other), reason. You can edit it like any category. |

**Honest notes**
- Grouping uses the alert's key (publisher or buyer number), so no database change. Alerts made by very old versions with a different key are not grouped.
- Tested: **229 tests pass** (6 new). **Not tested:** real Neon, Render, e-mail sending, Ringba. The Ringba invitation itself is still sent by you in Ringba; the category only collects the request.

---
## 🆕 Web Stage 10, update 9 (9 Dec): the alert conversation is easy to read
**Files to upload:** `p2c-stage10-update9.zip` (5 files, all under `web/`). **No SQL. Nothing in the main folder.** Upload, wait for Render **Live**, press **Ctrl+F5**.

| # | What | How it works |
|---|------|--------------|
| U39 | **Every entry has its own big label and colour** | Open an alert (Alerts → click the row). In **Conversation**: green **FIRST E-MAIL**, orange **REMINDER 1 / REMINDER 2 ...** (the card is tinted orange), purple **FOLLOW-UP**, orange **REPEAT ALERT**, blue **MANAGER ANSWERED** (button or portal), teal **MANAGER REPLIED BY E-MAIL**, grey **TEAM NOTE**. |
| U40 | **Step numbers** | Each entry has a number: Step 1 is the oldest. The list is still newest first. |
| U41 | **Count line** | Above the list: "1 alert e-mail, 2 reminders, 1 manager answer, 1 manager e-mail reply, 1 team note". |
| U42 | **Who got it** | Sent e-mails show "To: ..." under the time, and each entry says in words what it is ("nobody answered, so the app sent a reminder"). |

**Honest notes**
- The labels come from the existing alert keys; nothing in the data changed. Very old reminders made by earlier versions are named the same way as long as their key has the usual form.
- Tested: **223 tests pass** (3 new) and a real Chromium screenshot of the panel. **Not tested:** your real data on Render.

---
## 🆕 Web Stage 10, update 8 (8 Dec): notifications page fixed, Telegram for new requests and pending answers
**Files to upload:** `p2c-stage10-update8.zip`. **One file goes in the MAIN folder of the repo (not in `web/`): `notify.py`** (the engine sends the Telegram messages). The others keep their `web/...` paths. **No SQL.** Wait for Render **Live**, press Ctrl+F5.

| # | What | How it works |
|---|------|--------------|
| U35 | **Notifications page matches the bell** | The bell counted the alerts waiting for the manager's answer, but the page showed only request updates (so it looked empty). Now the page starts with a red box **Waiting for your answer (N)** listing those alerts with an **answer now** link (up to 50, link to see all), then **Updates on your requests**. |
| U36 | **Telegram: new manager requests** | One Telegram line for each new request or answer a manager sends in the portal. |
| U37 | **Telegram: pending answers** | When new alerts start waiting for a manager: "New alert(s) wait: 7 pending - Alice 4, Bob 3". Plus **one reminder a day** while something is still waiting (also counts requests where you asked for information, and alerts of publishers with no manager). |
| U38 | **Switches** | Settings → Telegram: two new tick boxes, **New requests from affiliate managers** and **Pending manager answers**. Both are ON by default. |

**Good to know**
- Needs the Telegram token and chat id already set (see `TELEGRAM_SETUP_GUIDE.md`). Messages go out on the engine's next 5-minute run.
- The first engine run after the upload sends one pending reminder (if something is pending) and does not send old requests (it starts from now).
- Tested: **220 tests pass** (7 new). Telegram sending was tested with a fake sender. **Not tested:** the real Telegram, real Neon, GitHub Actions engine.

---
## 🆕 Web Stage 10, update 7 (8 Dec): alert e-mails for a new buyer and for a buyer after 15 days of silence
**Files to upload:** `p2c-stage10-update7.zip`. **Five files go in the MAIN folder of the repo (not in `web/`):** `rules.py`, `setup_db.py`, `templates.py`, `alerts.py`. One file keeps its `web/...` path: `web/portal/managerportal/admin_views.py`, plus the tests and this note. **No SQL.** Upload, wait for Render **Live**. The 5-minute engine needs the main-folder files (it sends the e-mails).

| # | What | How it works |
|---|------|--------------|
| U32 | **New buyer got a call** | The engine looks at every new call. If it is the **first call ever** of that buyer, one e-mail is made: "New buyer NAME got a call - call #1". You can change "Count" (how many first calls give an e-mail; default 1). |
| U33 | **Buyer got a call after silence** | If a buyer gets a call and had **no call for more than 15 days**, one e-mail is made: "Buyer NAME got a call after N days". The 15 can be changed (Settings → alert rules → Days). |
| U34 | **Where they go** | To the admin e-mail address(es) only. **Not** to affiliate managers and **not** to the buyer (buyer names stay hidden from managers). The wording is in **Email templates** and can be edited; both can be switched off in Settings → alert rules. |

**Good to know**
- Only calls the live engine saved in the last 48 hours can alert, and each call alerts once (the same rule as for publishers). Old history never sends e-mails.
- On the first engine run after the upload, a buyer whose first call is in the last 48 hours will alert once.
- The rule is created by itself on the first engine run (no SQL). "New buyer" depends on the call history in your database: if some old history was never loaded, a long-time buyer can look new once.
- The e-mails have no answer buttons (like the watchlist alerts).
- Tested: **213 tests pass** (10 new) on a throw-away local database. **Not tested:** the real Neon database, GitHub Actions engine, real e-mail sending, real Ringba.

---
## 🆕 Web Stage 10, update 6 (7 Dec): pending answers, red marks, bell, "Log in as", retired reason + time
**Files to upload:** `p2c-stage10-update6.zip` (all under `web/`). **No SQL.** **One file goes in the MAIN folder of the repo (not in `web/`): `retire_notes.py`.** The rest keep their `web/...` paths. Upload, wait for Render **Live**, press **Ctrl+F5**.

| # | What | How it works |
|---|------|--------------|
| U25 | **Pending answers per manager (admin)** | New page **Affiliate portal → Pending answers**: for every active manager login: alerts to answer (last 30 days, nobody answered yet), requests where you asked for information, total (red when above 0), requests waiting for you. Also a number on the left menu. |
| U26 | **Red marks for the manager** | A red bar at the top of every manager page ("4 alert(s) waiting for your answer", "1 request(s) need more information from you"), red numbers in the menu (E-mail alerts, My requests), and red **Answer now** links in the E-mail alerts list. |
| U27 | **Bell with a number, top right (admin and manager)** | Click it to open the notifications. Manager: unread notices + alerts waiting. Admin: unread request notices from managers. A red bar with what is waiting is also shown at the top of every admin page. |
| U28 | **Log in as (no password)** | Admin only. **Pending answers** and **Manager logins**: button **Log in as** (manager portal). **Users**: button **Log in as NAME** (staff users with role "user"). A yellow bar shows who you are looking as, with **Back to admin**. Everything is written in the audit trail ("admin boss looking"). While looking as a manager nothing is marked as read for them and the password cannot be changed. Admin-role users cannot be opened this way. |
| U29 | **Retired reason for every retired DID** | Also DIDs retired long ago now have the box **Why this DID is retired** on the DID page. In the DIDs table the link **Add reason** shows for every retired DID without a reason. |
| U30 | **When the app found the DID retired** | New column **Found retired** in the DIDs table and a line on the DID page. Time comes from: the app's own record (exact), else the audit log, else the date of the automatic Ringba check. Very old DIDs show "not recorded" (nothing was saved then). |
| U31 | **Telegram guide** | New file `TELEGRAM_SETUP_GUIDE.md` (not needed on the server). Read it step by step. |

**Honest notes**
- "Pending alert" means: an alert of the last 30 days about the manager's publishers that has no answer and is not marked done. It is worked out when the page opens (admin numbers are kept 30 seconds).
- The bell is for admin and affiliate managers. Staff users (role "user") have no bell.
- Tested: **203 tests pass** on a throw-away local database, plus real Chromium screenshots (Pending answers page, "Log in as" bar, red banner, bell). **Not tested:** the real Neon database, Render, real e-mail, real Ringba, real Telegram.

---
## 🆕 Web Stage 10, update 5 (5 Dec): see the owner and manager when you assign, and mark "owned by the boss"
**Files to upload:** `p2c-stage10-update5.zip` (8 files, all under `web/`, plus this note and the test report). **No SQL.** Nothing in the main folder. Upload, wait for Render **Live**, press **Ctrl+F5**.

| # | What | How it works |
|---|------|--------------|
| U21 | **Assign page shows who owns each publisher now** | Publishers → **Assign managers**: under every publisher you see **Owner: ...** and **Managed by: ...** (red **NO MANAGER - assign one** when nobody). A line on top counts publishers, how many have no manager and how many the boss owns, with filters **all / no manager / boss-owned**. |
| U22 | **Boss-owner mark** | On the same page, step **4. Who is the real owner?**: "The boss is the real owner (the manager only looks after it)" or "Not boss-owned: the manager is the owner". You can also choose **"Do not change the managers: only save the owner"**. A publisher owned by the boss still needs a manager, so it stays on the urgent list until it has one. |
| U23 | **Publishers list** | New columns **Real owner** (shows a **Boss** badge, or **NOBODY - urgent**), **Managed by** and **Assign**. Filter "Owned by the boss" and a link to mark owners. The publisher profile shows both facts too. |
| U24 | **Manager side** | A manager looking after a boss-owned publisher sees "Owned by the boss (you look after it)". Managers never see other managers' names. The account form (Settings → manager accounts) follows the same mark. |

**Honest notes**
- The table `publisher_boss_owned` is created by itself on first use (not in the Stage 10 SQL; rollback SQL does not touch it). Publishers that already had a "manages for the boss" role show as boss-owned automatically.
- Tested: **183 tests pass** (7 new) on a throw-away local database; real Chromium screenshots of the Publishers list and the assign page. **Not tested:** the real Neon database, Render, real e-mail, real Ringba.
- Repo check: all 245 of my files are in your repo and identical. Nothing is missing.

---
## 🆕 Web Stage 10, update 4b (4 Dec): campaign names are never hidden
**Files to upload:** `p2c-stage10-update4b.zip` (1 file: `web/portal/managerportal/data.py`, plus the tests and this note). No SQL. Upload, wait for Render **Live**.
Before, a campaign name that contained a buyer name was shown to managers as "(hidden)". Now the campaign name is **always shown exactly as it is** (manager Calls page, DID report, CSV/Excel). Buyer and target names everywhere else are still hidden from managers. **Note:** if a campaign is named after a buyer, the manager will see that buyer name there. 176 tests pass.

---

## 🆕 Web Stage 10, update 4 (4 Dec): no publisher without a manager, answer alerts in the portal, one final e-mail, retire reasons
**Files to upload:** `p2c-stage10-update4.zip`. **Seven files go in the MAIN folder of the repo (not in `web/`):** `actions.py`, `alerts.py`, `dids.py`, `retire_notes.py` (new), `rules.py`, `setup_db.py`, `templates.py`. The other files keep their `web/...` paths. **No SQL to run.** Upload, wait for Render **Live**, press **Ctrl+F5**. The 5-minute engine needs the main-folder files too (it sends the new urgent e-mail).

| # | What | How it works |
|---|------|--------------|
| U12 | **Urgent e-mail: publisher without a manager** | Every engine run checks **all** publishers (old and new). Any publisher with no affiliate manager (or only a switched-off manager) goes into **one urgent e-mail to the admin address**. A new e-mail is made at once when the list changes, and again every day while the list is not empty. A publisher the boss owns also needs a manager (who manages it for the boss), so it is on the list too. Wording is editable in Email templates ("URGENT: publisher without an affiliate manager"); it can be switched off in Settings → alert rules. |
| U13 | **See who owns which publisher** | Admin **Publishers** page: column **Affiliate managers** shows "Alice (owner)" or "Bob (manages for the boss)", red **NOBODY - urgent** when empty, an **Assign now** link, a banner with the count and a "Show only these" filter. The Dashboard shows a red line when any publisher has nobody. The assign page (Publishers → managers) also shows the owner text and **Show only these**. |
| U14 | **Campaign name** | Manager **DID report** (and its CSV/Excel) has a **Campaign** column (the newest campaign of that DID's calls; hidden if it holds a buyer name). Admin **Manager requests** list and request page show the **Campaign** (for a DID request: that DID's campaigns; for a publisher request: the publisher's campaigns of the last 90 days). |
| U15 | **One final e-mail per request** | Approve, amend and "work done" give the manager an **in-app notification only**. The **e-mail** goes once at the end: completed, declined or cancelled (also when you ask for information, reopen or answer). The approve notification says: "you get ONE e-mail when completed". |
| U16 | **Managers answer alerts in the portal** | Manager portal → E-mail alerts → **Answer**. Same options as the e-mail buttons, saved by the same code: first answer wins (e-mail or portal), the admin gets the same "answer received" e-mail, the case note and audit are the same. The page shows no buyer, subject or e-mail text. Needs the manager's existing right "E-mail alerts" or "DID alerts". |
| U17 | **Retire reason for DIDs** | When an active DID becomes **retired** (edit page, bulk "Mark as retired", an e-mail/portal answer "Remove this DID", or the automatic Ringba check) a reason is saved with who/when. The edit page and the bulk bar have a **reason box** (optional). DID page → **Why this DID is retired** lets you write or change it later. The DID table has a **Why retired** column. **DIDs that were already retired before today get no box and no line.** |
| U18 | **DIDs are now a table** | Admin DIDs page is a real table (DID, Status, Publisher, **Campaign**, Idle days, Last call, Calls/connected, Created, Next charge, Cost, Why retired, Notes) with the Columns button and bulk tick boxes. The **Edit** link is under the number. |
| U19 | **Column width is editable** | On every table (computer screen): drag the **right edge of a heading** to change that column. Remembered in your browser. **Double-click** the edge or press **Reset widths** to go back. |
| U20 | **Manager guide** | `AFFILIATE_MANAGER_GUIDE.docx/.md`: only a short "What is new" section and three changed lines. |

**What to expect after the upload**
- On its **first run** the engine will send **one urgent e-mail** listing every publisher that has no manager right now. Assign them (Publishers → **Assign now**), and the mails stop.
- The table `did_retire_notes` is created by itself the first time it is needed. It is not part of the Stage 10 SQL, so the rollback SQL does not touch it.

**Honest notes**
- The retire reason is **optional** (a box you can leave empty; the DID page then says "No reason written yet"). I did not make it compulsory because bulk and automatic retirements have nobody to ask. Tell me if you want it compulsory in the web edit page.
- The Streamlit app (`analytics_app.py` / `app.py`) does not ask for a reason; only the web app, e-mail/portal answers and the automatic check record one.
- A manager's answer **"Remove this DID"** really retires the DID (as the e-mail button always did).
- Tested: **176 tests pass** (31 new) on a throw-away local database; real Chromium: column dragging, the DID table, the answer page, the banner. 19 old admin pages compared with Stage 9: identical except the Status page note. **Not tested:** the real Neon database, Render, real e-mail sending, real Ringba.

---
## 🆕 Web Stage 10, update 3 (3 Dec): every table fits the page + choose your columns
**Files to upload:** `p2c-stage10-update3.zip` (all keep their `web/...` paths). No SQL. Upload, wait for Render **Live**, then press **Ctrl+F5**.

| # | What | How it works |
|---|------|--------------|
| U9 | **Columns button on every table** (admin pages and manager portal) | Click **Columns**, tick or untick the columns, **Show all** brings everything back. Your choice is remembered in your browser for that page. At least one column always stays. Downloads (CSV/Excel) always have all columns. |
| U10 | **Tables fit the page** | No sideways scrolling on a computer screen. Numbers and names are no longer cut into pieces. If a table has too many columns for your screen (for example the 16-column Calls table), the page hides the last columns by itself and says so above the table; click **Columns** to choose the ones you want. After you choose, the page never hides columns by itself. |
| U11 | Small touches | Row highlight when the mouse is over a row; smaller, tighter text in big tables. |

**Honest notes**
- On a **phone** a table with many columns still scrolls sideways (squeezing 16 columns into 6 cm cannot be read). Use **Columns** there to keep only what you need.
- The choice is stored in the browser of that computer (not on the server). Another computer or a private window starts again with the default.
- Tested: 145 tests pass; real Chromium at 1366 px, 1024 px and phone width on 12 pages: all desktop tables fit, no script errors.

---

## 🆕 Web Stage 10, update 2 (3 Dec): faster pages + guide for managers
**Files to upload:** `p2c-stage10-update2.zip`. **`db.py` goes in the main folder of the repo (not in `web/`).** The other files keep their `web/...` paths. No SQL this time. Upload, wait for Render **Live**.

| # | What | Details |
|---|------|---------|
| U7 | **Fewer database round trips** | Each database question used to cost 4 network trips (ping, time limit, question, commit). Now it is 2 for the web app. A manager page asked about 28 questions; it is about 9 now (the list of known buyer names is kept 2 minutes in memory). Streamlit and the 5-minute engine behave as before. |
| U8 | **Guide for affiliate managers** | `AFFILIATE_MANAGER_GUIDE.docx` (Word) and `.md`: sign-in, pages, filters, requests, statuses, small problems. Send the .docx to your managers. |

**Honest note about speed.** The website is now as light as it can be on the code side, but three things outside the code decide how fast it feels:
1. **Render free sleeps after 15 minutes without a visit.** The first click then takes up to 1 minute. This is the biggest reason it feels like Streamlit. Fix: `web/deploy/keep-awake.yml` (see DEPLOY.md step 5), or the paid Render plan (about US$7/month).
2. **Distance.** Render, Neon and you should be near each other. In Render → your service → **Settings** look at **Region**. In Neon → project → **Settings** look at the region. They must be the same (for example both `US East`). If they differ, every database question travels across the ocean.
3. **Neon free also sleeps** when nobody uses it for 5 minutes; the first question wakes it (1–3 seconds).
After the first click, pages should now open in about 0.3–1 second from Bangladesh. If a page is still slow **after** the first click, tell me which page and how many seconds.
Tests: 144 pass; the Stage 9 pages are unchanged.

---

## 🆕 Web Stage 10, update 1 (3 Dec): missing publishers, owner marking, search boxes
**Files to upload (20):** the ZIP `p2c-stage10-update1.zip`. **`dids.py` goes in the main folder of the repo (not inside `web/`). All other files keep their `web/...` paths.** Then run **`web/sql/stage10_apply.sql` again** in Neon (safe to run again; adds one small table and the clearer amount wording). Then run `stage10_verify.sql` (every line OK).

| # | What | How it works |
|---|------|--------------|
| U1 | **Missing publishers fixed** | A publisher that Ringba gives a number to, but that has no call yet (for example PortaIndex), is now added to the Publishers list automatically when the DID list is read. So it can be given to a manager. After uploading, open **DIDs → Read DIDs from Ringba now** once. After that the engine does it every hour. |
| U2 | **Assign on the Publishers tab** | In the Publishers list, the column **Affiliate managers** is now a link (**Assign** when empty). It opens the page where you choose the managers of that publisher. |
| U3 | **Search boxes** | On a manager's page, the **Permissions** list and the **Publishers** list have a search box. Every letter narrows the list at once (like Ctrl+F). |
| U4 | **Own or boss-owned** | On a manager's page, each publisher has a tick **Boss owns it**. The manager's **Publishers** page then shows **Yours (you own it)** or **Owned by the boss (you look after it)**. It is per manager, saved in the audit, and in the CSV/Excel too. |
| U5 | **Caller number and campaign on Calls** | The manager's Calls page (and its downloads) now shows the full caller number and the campaign name. If a campaign name contains a buyer or target name, it shows **(hidden)** instead. |
| U6 | **Amount field** | In "Payout / financial change request" the field now says **Amount in US dollars (for example the new payout per call)**. It is a plain number the manager writes if the request is about a payout. If you edited that field yourself, your wording stays. |

**Things you must know**
- U5 is a choice made for you: a campaign name can still tell a manager something about the buyer if the name does not literally contain it. If that matters, tell me and I switch it off.
- U4 is only a label. It does not change who gets alert e-mails.
- If PortaIndex is still not in the list after "Read DIDs from Ringba now", the button message or **Sync & Import** will show a Ringba error; send me a screenshot.
- Tests: 144 pass on a test database (new: 8). Not tested: your real Ringba and Neon.

---

## 🆕 Web Stage 10 (2 Dec): Affiliate Manager Portal + Change Requests
**Files to upload:** the whole `web/` folder (replace the old one). Then run the 3 SQL files from `web/sql/` in Neon (read `STAGE10_MIGRATION.md`; make a Neon branch first). Nothing was run on your real database.

| # | New | What it does |
|---|-----|--------------|
| W10a | Manager login | `/manager/` with e-mail + password. You make a one-time link in **Affiliate portal → Manager logins**. |
| W10b | Manager pages | Dashboard, Publishers, Calls, DIDs, Follow-ups, E-mail alerts, Reports + CSV/Excel. Only their own publishers. Read only. |
| W10c | Rights | Everything is off until you turn it on. Money columns are separate. |
| W10d | Requests | Managers ask (pause DID, add DID, ...). You approve, decline, ask questions, answer, record the work, complete. Nothing is deleted. |
| W10e | Buyer names | A manager never sees buyer, target or campaign names in the portal. **Affiliate portal → Buyer-name check** shows where they may still leak. |

**Things you must know**
- **Old alert e-mails still go to managers** (rules with "Gets ALL alerts" or "CC manager") and some contain the buyer name. I did not change your old rules without asking. Open **Buyer-name check**, then remove the manager CC from those alert types or the {buyer} word from the template.
- Assigning publishers to a manager also decides which e-mail alerts he gets in CC.
- Request e-mails are queued in the normal alert list. On Render free they are sent only when the engine sends them.
- Set the time zone (for example `Asia/Dhaka`) in **Portal settings**. Without it the portal uses the app time zone (America/New_York).
- Uploaded files are stored in Neon (max 3 files of 2 MB; 40 MB per manager per day; 30 requests per manager per day). The weekly backup ZIP does not include the new tables.
- A manager who types a wrong password 25 times in an hour is locked for up to an hour.
- The password link shows once in Render's request log (single use, 72 hours).
- The buyer-name check works on names it knows; nicknames and names under 3 letters are not caught.
- Per-call money, if you give that right, is shown without buyer info, but profit may be worked out from other amounts. Keep the right off if that matters.
- Test status: 136 tests pass on a test database. Not tested: real Neon/Render/e-mail. See `STAGE10_TEST_REPORT.md`.

---

## 🆕 Web Stage 9 (30 Nov): My Tasks, Reports, e-mail pages, Alert Log, Sync & Import
This is the last stage of the plan. Only files inside `web/` changed. Streamlit, the engine and the database tables are the same.

| # | New | What it does |
|---|-----|--------------|
| W9a | My Tasks | Add, edit, done, open again, remove. All repeat types. The same formatting editor as Streamlit. Preview e-mail, e-mail settings, history, CSV. |
| W9b | Reports | Date ranges, publisher and buyer filter, official Ringba numbers, stored-call tables, compare with a Ringba CSV, check and reload missing days. CSV. |
| W9c | Emails | Admin e-mails, test e-mail, sender name, affiliate managers. Each alert type: on/off, its days and extra CC. |
| W9d | Email templates | Edit the wording with the editor, preview, save as new, choose which one is used, answer buttons. |
| W9e | Alert Log | What needs you first, search by #A code, send waiting e-mails, retry failed, resume paused alerts. Admin: backup ZIP and delete test alerts. |
| W9f | Sync & Import | Load history from Ringba, import a Ringba CSV, list of engine runs. |

**Different from Streamlit**
- No “Run engine now” button. On GitHub: **Actions** → **Alert engine (every 5 minutes)** → **Run workflow**.
- “Send test e-mail”, “Send waiting e-mails now” and “Check and send now” first check that this web app can reach the mail server. If it cannot (Render free plan), nothing in the queue is changed and the engine sends later.
- Backup download and deleting alerts are for **admin** only.
- Long Ringba loads and CSV imports run in the background. The page shows the progress. If the web app restarts or sleeps, the load stops: start it again (calls are never doubled).
- Tasks are edited one at a time, each on its own page.
- A preview opens in a new tab.

**Good to know**
- ⚠️ These pages change your **real** data. The 5-minute engine uses it.
- Edit forms save only what you changed. If somebody else changed the same thing while your page was open, nothing is saved and you see a message. (The admin e-mail list is saved exactly as you see it.)
- The Ringba buttons need `RINGBA_API_TOKEN` and `RINGBA_ACCOUNT_ID` where the web app runs.

**Also fixed:** a mail error text now always hides the mail password; the Alert Log code reads `#A83` (a follow-up reads `#A80 · 84`); old messages that said “check Streamlit” were updated.

**Tested (on a test computer with made-up data)**
- 303 automated tests passed, on an upgraded test database and on a new one. The database tables were not changed.
- 1,562 browser checks passed (computer, phone width, dark mode).
- Reports: 58,637 numbers compared with the Streamlit report code, no difference.
- The app's database model matches your live column list (the CSV you sent).

**Not tested:** your real Neon database, real Ringba, real e-mail or Telegram, a real Render account, Windows, Safari, Firefox, a real phone. Nobody else has reviewed the code.

**Upload:** use the two-part upload zip (steps below). No new package.

### What to do now: test both side by side
1. Upload to GitHub. GitHub takes at most 100 files at a time, so there are two parts:
   1. Unzip `p2c-web-stage9-github-upload.zip`. You get `upload-1` and `upload-2`.
   2. Open your repository (first page) → **Add file** → **Upload files**.
   3. Open `upload-1` and drag the `web` folder inside it onto the page → wait until all files are listed → **Commit changes**.
   4. Do the same again with the `web` folder inside `upload-2`. It adds to the same `web` folder.
   - Drag the folder named `web`, not `upload-1`. Never upload `.env`.
2. Open the web app (your computer: `python web/run_local.py`, or Render: see `web/DEPLOY.md`).
3. For a few days, open the same page in Streamlit and in the web app and compare. Start with Reports, Caps, Alert Log and My Tasks.
4. If something is different or missing, send me a screenshot (hide passwords).
5. **Keep Streamlit running** until you are happy. Then change **Your app link** in Settings (Step 6 in `web/DEPLOY.md`).

## 🆕 Web Stage 8 (29 Nov): Dashboard, Cap overview, schedules
Only files inside `web/` changed. Streamlit, the engine and the database tables are the same.

| # | New | What it does |
|---|-----|--------------|
| W8a | Dashboard | The main numbers, health, warnings, calls (today, yesterday, 7 days), caps and target caps with usage bars, latest alerts. CSV. |
| W8b | Cap overview | Total cap per publisher, every cap by campaign, every buyer target, totals per buyer. “Check one target” shows what Ringba returns. CSV. |
| W8c | Follow-up schedule | The checks box, what is due, paused or not sent, a preview of the next e-mail, and the previous follow-ups. CSV. |
| W8d | Schedule | Everything that will be e-mailed in the next 1 to 30 days (tasks and DID follow-ups), and what already happened. |

**Good to know**
- These pages only show data. The two exceptions are buttons you press yourself: “Read targets from Ringba now” and “Check” (both need the Ringba secrets).
- The e-mail preview is shown as plain text.
- The page after sign in is still **Needs attention**. Dashboard is the first item in the menu.

**Upload:** the whole `web` folder (replace the old files). No new package.

## 🆕 Web Stage 7 (29 Nov): Editing
Only files inside `web/` changed. Streamlit, the engine and the database tables are the same.

| # | New | What it does |
|---|-----|--------------|
| W7a | Publishers and Buyers | **Add** and **Edit**. Publishers: **Managers on CC** for many publishers at once. Buyers: **Target watchlist**. |
| W7b | DIDs (new page) | The full number list. Tick many to set “Never alert”, retire or activate. Add by pasting, upload the Ringba CSV, or read from Ringba. |
| W7c | Number page | **Edit** the number, label, status, monthly cost and team notes. **Write a note** on its newest DID alert. |
| W7d | Caps | Buyer target caps (alerts on/off, alert %), publisher caps and buyer caps: add, edit, delete. “Read from Ringba now”. |
| W7e | Users (admin) | Add, change PIN, switch off, delete. The same users as Streamlit. |
| W7f | Settings (admin) | The **General** settings (timezone, reminders, mailbox, app link, real e-mails on/off) and **Test Ringba**. |

**Good to know**
- ⚠️ All of this changes your **real** data, and the 5-minute engine uses it.
- A form saves only the boxes you changed. If somebody else changed the same box while your page was open, nothing is saved and you see a message.
- Turning **real e-mails** on needs a second “Yes” tick.
- You cannot switch off or delete your own user, or the last admin.
- The “Read from Ringba” and “Test Ringba” buttons need `RINGBA_API_TOKEN` and `RINGBA_ACCOUNT_ID` where the web app runs (your `.env`, or Render). Without them the buttons are grey or show a message. The engine still reads Ringba by itself.
- Every change is written in the Audit log with the name of the person.
- Bulk change: at most 200 numbers at once. Import: at most 5000 lines, file at most 2 MB.

**Upload:** the whole `web` folder (replace the old files). No new package.

## 🆕 Web Stage 6 (29 Nov): The answer page for e-mail buttons
Only files inside `web/` changed. Streamlit, the engine and the database tables are the same.

| # | New | What it does |
|---|-----|--------------|
| W6a | Answer page | A button in an alert e-mail can open the web app. No login needed. The manager confirms, can write a note, and can type the number of days to pause. |
| W6b | Knows who answers | A personal e-mail link shows “Answering as ...”. Other links ask for name and e-mail. |
| W6c | Same result as Streamlit | It saves the answer, adds the note, pauses or retires the number, writes the audit log and queues the notice e-mail for the team. It uses the same code. |
| W6d | Safe | Opening the link changes nothing (mail programs open links by themselves). Only **Confirm my answer** saves. The first answer wins. |

**Good to know**
- Your e-mails still open **Streamlit** until you change **Your app link** in Settings. Do that only when the web app is online and tested: see Step 6 in `web/DEPLOY.md`.
- Online, add `SMTP_PASSWORD` (same as in GitHub secrets) so personal links are recognised.
- On your computer you can try it: open an alert e-mail link and replace the first part (before `/?a=`) with `http://127.0.0.1:8000`. ⚠️ Confirm saves a **real** answer.

**Upload:** the whole `web` folder (replace the old files). No new package.

## 🆕 Web Stage 5 (29 Nov): Online hosting guide
| # | New | What it does |
|---|-----|--------------|
| W5a | `web/DEPLOY.md` | Step by step: put the web app online on Render (free plan), with its limits. |
| W5b | `web/deploy/keep-awake.yml` | Optional GitHub job that visits the app about every 10 minutes. You copy it yourself (see the guide). |
| W5c | Settings page | On Render it warns that the free plan cannot send the test e-mail. |

**Upload:** the whole `web` folder. No new package. Nothing outside `web/` changes unless you add the keep-awake file.

## 🆕 Web Stage 4 (29 Nov): Email center, Publishers, Buyers, Analytics, Audit log, Settings
Only files inside `web/` changed. Streamlit, the engine and the database tables are the same.

| # | New | What it does |
|---|-----|--------------|
| W4a | Email center | Outbox, Sent, Failed (with Retry), Replies, Delivery history. Search, pages, CSV. |
| W4b | Reply templates | Add, edit and delete the ready-made replies. |
| W4c | Publishers and Buyers | A list and one profile page for each: DIDs or targets, calls, related alerts. CSV. |
| W4d | Analytics | The same 10 reports as Streamlit, with period, publisher choice and CSV. Numbers and tables, no charts (Streamlit has none there either). |
| W4e | Audit log | Filter by alert number, DID number, person or word. Older events too. CSV. |
| W4f | Settings (admin only) | Telegram on/off choices, daily summary time and addresses, test buttons, preview. |

**Good to know**
- ⚠️ **Retry** can send a real e-mail. **Save** in Settings changes what the 5-minute engine does. **Send the summary now** sends a real e-mail when test mode (dry run) is off.
- The test buttons need `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `SMTP_USER` and `SMTP_PASSWORD` in your `.env` on your computer. The engine keeps using its GitHub secrets.
- Other settings, users and the alert e-mail wording are still in Streamlit.
- To read a sent e-mail, open its alert (click the A number).
- A CSV download has at most 5000 rows (newest first in lists).
- Settings is shown only to an admin in the web app.

**Only in Streamlit (keep it running):** the e-mail answer page (new in Stage 6), Dashboard, Cap overview, Follow-ups schedule pages, Schedule, My Tasks, Reports, editing of Publishers / DIDs / Caps, Emails, Email templates, Alert Log, Sync & Import, and most of Settings.

**Upload:** the whole `web` folder. No new package. Two old files are not used any more: `web/portal/templates/portal/page.html` and `detail.html`. You may delete them on GitHub (leaving them does no harm).

## 🆕 Web Stage 3 (29 Nov): Work queue, Follow-ups, DID lifecycle
Only files inside `web/` changed. Streamlit, the engine and the database tables are the same.

| # | New | What it does |
|---|-----|--------------|
| W3a | Work queue | Tick up to 200 alerts and set status, assign a person, set or remove the due time, add a note, or use a reply template. More than 20 needs an extra "Yes" tick. |
| W3b | Follow-ups | Upcoming, Overdue, Completed and Cancelled lists, with search and CSV. |
| W3c | Pause / Move / Resume / Cancel | On the page of each number. Same effect on the engine as the Streamlit buttons, and written in the audit log. |
| W3d | Next e-mail preview | See the follow-up e-mail before it is sent. |
| W3e | DID lifecycle | Active, Inactive, Paused, Recovered, New, Cancelled, Retired, Deleted: counts, filter, search, CSV. |
| W3f | Number page | Details, follow-ups, alerts and change history of one DID, with CSV. The alert panel has a button to it. |

**Good to know**
- ⚠️ These buttons work on your **real** data. **Pause** or **Cancel** also stops a follow-up e-mail still waiting in the queue. **Resume** can let a due follow-up go out within 5 minutes.
- "Move to date" uses 09:00 UTC (3:00 PM Dhaka), like Streamlit.
- After Resume, a number that was paused by a manager's answer can show "Nothing scheduled" (same as Streamlit).
- A big bulk change saves one alert at a time, so 200 alerts can take a while on your computer. Wait for the message.
- A view saved on the Alerts page also shows on the Work queue.
- The overdue number on Needs attention now leaves out retired numbers, so it matches the Follow-ups page.

**Upload:** the whole `web` folder (replace the old files). No new package.

## 🆕 Web Stage 2 (29 Nov): Needs attention and Alerts
Only files inside `web/` changed. Your Streamlit app, the 5-minute engine and the database tables are the same.

| # | New | What it does |
|---|-----|--------------|
| W2a | Needs attention | Home page: failed e-mails (last 7 days), new replies (last 3 days), overdue follow-ups, DID alerts without an answer, your own alerts, and engine / Ringba / Inbox health. |
| W2b | Alerts list | Search, filters, ready views (My open, Overdue, Failed e-mails ...), your own saved views, 50 rows per page, CSV download. |
| W2c | Slide-in panel | Click a row: the alert opens at the side. Back button and Reload work. Each alert has its own web address. |
| W2d | Conversation | E-mails, replies, follow-ups, notes and status changes together, newest first. |
| W2e | Team work | Add a note, change team status, assign a person and due time, use a reply template. Unsaved note text is kept if you close the panel. |
| W2f | Retry a failed e-mail | Puts it back in the queue. The engine sends it. |
| W2g | Search box on every page | Alerts, DIDs, publishers and buyers. Press `/` to jump to it. |

**Good to know**
- ⚠️ This stage **changes your real database** when you save a note, status, assignment or view, and **Retry can send a real e-mail** (if DRY RUN is off).
- E-mails are shown as plain text. To see the formatted e-mail, use Streamlit.
- A shared saved view can be replaced or deleted only by an admin.
- The overdue follow-up number can be up to 1 minute old.
- Editing reply templates comes in Stage 4. Pause / resume follow-ups comes in Stage 3.
- One new package (`requests`): run the `pip install` line below again.

**Upload:** the whole `web` folder (replace the old files). Nothing outside `web` changed.

## 🆕 Web Stage 1 (28 Nov): the foundation
The new web app lives in a new folder, `web/`. **No existing file is changed**, so your Streamlit app and the
5-minute engine stay as they are.

| # | New | What it does |
|---|-----|--------------|
| W1a | Login with name + PIN | Same users and PINs as the Streamlit app (and `ADMIN_PIN`). Login is always required. |
| W1b | PIN guessing protection | 5 wrong tries = wait 15 minutes. 20 wrong tries in a day = wait longer. A restart resets the count. |
| W1c | Sidebar and one web address per page | For example `/alerts/` and `/alerts/325/`. Works on phone and in dark mode. |
| W1d | System check page (admin) | Shows if your database matches the app and which secrets are set (never their values). |
| W1e | Basic detail pages | One alert, DID, publisher or buyer, read only. |
| W1f | Audit log | Sign in and sign out are recorded, like in Streamlit. |

In Stage 1 the other pages only said which stage they come in.


## Files to upload
Upload the **whole `web` folder** to GitHub (Add file → Upload files → drag the folder → Commit).
**Never upload your `.env` file.** Your repository is public.

## Try it on your computer (Windows)
You need Python installed.

1. On GitHub: **Code → Download ZIP**, then unzip it. To get the newest version, unzip the newest `p2c-web-...zip` package into the same
   folder (replace old files), so that `web` sits next to `app.py`.
2. In that folder, make a file named `.env` with these two lines (use your own values):
   ```
   DATABASE_URL=paste_your_database_url_here
   ADMIN_PIN=choose_a_long_pin
   ```
   In Notepad choose **Save as type: All files**, so the name is not `.env.txt`.
3. Click the folder's address bar, type `cmd`, press Enter.
4. Run these one by one:
   ```
   py -m pip install -r web/requirements.txt
   py web/run_local.py check_db
   py web/run_local.py
   ```
5. Open http://127.0.0.1:8000 . Sign in with your name and PIN (or the name `admin` and your `ADMIN_PIN`).
6. To stop: press **Ctrl+C** in the black window.

A red "development server" warning is normal on your own computer.

This runs against your **real** database. See the warnings in Stages 2, 3 and 4 above.
If your internet is far from the database, pages can feel slow on your computer.

## Putting it online
Follow `web/DEPLOY.md`.
