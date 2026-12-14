# Security guide (update 13)

## 1. Turn on two-step login (5 minutes, do this first)
1. Upload the update, wait for Render **Live**, press Ctrl+F5, sign in as usual.
2. Install an authenticator app on your phone: Google Authenticator, Microsoft Authenticator or Authy.
3. In the app, open **My security** (link in the left menu, under your name) → **Set up two-step login**.
4. In your phone app choose **Add account → Scan a QR code** and scan the picture. (If you cannot scan: "enter a key" and type the key shown.)
5. Type the 6-digit code your app shows → **Switch two-step login on**.
6. **Save the 8 recovery codes** shown once (password manager, or print and keep safe). Each works one time if you lose the phone.
7. Do the same for every other admin.

From now on: name + PIN, then the 6-digit code.

**Lost phone and recovery codes?** Another admin opens **Users → Reset two-step login** for you. If you are the only admin, set the secret `ADMIN_PIN` in Render (see below), sign in as `admin`, then reset yourself on the Users page, and remove `ADMIN_PIN` again.

## 2. The backup admin PIN (ADMIN_PIN)
It skips two-step login, so it is the weakest door. After every admin has two-step login ON, **delete `ADMIN_PIN` from Render → Environment**. Add it back only when you are locked out. The System check page shows a red "Fix" while it is set.

## 3. New rules and switches
| What | Detail |
|------|--------|
| New admin PIN | at least 10 characters (a few words in a row is fine); new user PIN at least 8. Old PINs keep working until changed. |
| Admin session | signed out after 12 hours. Change with the Render variable `ADMIN_SESSION_HOURS` (1 to 168). |
| Force two-step for all admins | Render variable `REQUIRE_2FA=true`: an admin without it is sent to the setup page after sign-in. Turn on only after everybody is set up. |
| Sign out everywhere | My security page (yourself), Users page (one person), or **Sign out everybody** (all staff, optionally all managers). Use after a lost device or a leak. |
| "Log in as" | When your two-step login is ON you must type a fresh code (valid 10 minutes) before opening the app or the manager portal as someone else. |
| Security e-mails | Sent to the admin e-mail address(es) within about 5 minutes (the engine sends them): sign-in from a new place, backup admin PIN used, lockout, PIN changed, two-step on/off/reset, recovery code used, sign out everywhere, log in as, new user. Also written to the Audit log. |

## 4. GitHub settings (you do these; about 10 minutes)
The repository is public, so these matter.
1. Repo → **Settings → Code security**: switch on **Dependency graph**, **Dependabot alerts**, **Dependabot security updates**, **Secret scanning** and **Push protection**.
2. Account → **Settings → Password and authentication**: switch on two-factor authentication for your GitHub account (use an authenticator app or a passkey).
3. Repo → **Settings → Branches**: add a rule for `main`: require a pull request before merging (optional but good).
4. The files `.github/dependabot.yml` (weekly pull requests for packages with fixes) and `.github/workflows/security-scan.yml` (a weekly vulnerability check, also under **Actions → Security scan → Run workflow**) come with this update. If the scan turns red, open it and read which package needs an update.
5. If a password or token ever appeared in the repo (even in an old commit): change it at the source, do not just delete the file.

## 5. Neon database (you do these)
1. **Backups:** Neon → your project → **Backup & Restore** (or Branches). Check that restore history is on, and once, make a test branch from a past time to see that it works. Write down the retention time of your plan.
2. **Two logins, two passwords:** use a separate database password for the web app and for the engine if you can, and rotate (change) them once a year. After changing, update `DATABASE_URL` in Render and in GitHub Actions secrets.
3. **Read-only role for looking around** (optional). Run this in the Neon SQL editor with a strong password of your own, then use that login in any tool that only needs to read:
   ```sql
   CREATE ROLE p2c_readonly LOGIN PASSWORD 'PUT-A-LONG-RANDOM-PASSWORD-HERE';
   GRANT USAGE ON SCHEMA public TO p2c_readonly;
   GRANT SELECT ON ALL TABLES IN SCHEMA public TO p2c_readonly;
   ```
   Do **not** run this on the app's own login. The web app and the engine create some tables themselves, so they need the normal (owner) login.
4. Neon → **Settings**: keep "Allow all IPs" unless you have a fixed address (Render free has none).

## 6. What this does not do
- It does not encrypt the whole database or the other secrets; it protects logins and the two-step secrets (encrypted with a key made from `DJANGO_SECRET_KEY`, or your own `TWOFA_KEY`).
- **If you change `DJANGO_SECRET_KEY`**, every two-step secret becomes unreadable: people use a recovery code or an admin resets them, then they set it up again. Everybody is also signed out.
- PIN hashing stays as it is (shared with the Streamlit app). The new length rules and two-step login are what make guessing impractical.
- Streamlit app logins do not use two-step login (this update is for the web app only).
- Security e-mails depend on the engine's 5-minute run and on your mail settings working.
