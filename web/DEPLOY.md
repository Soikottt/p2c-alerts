# Put the web app online (Render, free plan)

Render details checked against Render's documents on 29 Nov 2026. Render can change its screens and limits.
**I have not deployed it to a real Render account.** I tested the same build and start commands on a test computer.

## Read this first

| Limit of the free plan | What it means for you |
|---|---|
| Sleeps after 15 minutes without visitors | The next visit waits about 1 minute. |
| 750 free hours each month, shared by all your free services | Enough for ONE service that is always awake. |
| Cannot send e-mail (ports 25, 465, 587 are blocked) | Your alerts and task e-mails are still sent by the 5-minute engine on GitHub. Online, the buttons that send at once (“Send the summary now”, “Send a test email now”, “Send waiting e-mails now”, “Check and send now”) cannot send; waiting e-mails stay in the queue. **Retry** works, because it only puts the e-mail in the queue. |
| A restart or sleep stops a running history load | Keep the page open while it runs. If it stops, start it again (calls are never doubled). For long ranges use GitHub → **Actions** → “Load history from Ringba (run by hand)”. |
| Render says free services are not for production | If the team depends on it every day, use a paid plan. |

Your Streamlit app keeps working the whole time. Nothing here changes it.

## Step 1: Upload the code to GitHub

GitHub takes at most 100 files at a time, so use the two-part upload zip.

1. Unzip `p2c-web-stage9-github-upload.zip`. You get `upload-1` and `upload-2`.
2. Open your repository on GitHub (first page) → **Add file** → **Upload files**.
3. Open `upload-1`, drag the `web` folder inside it onto the page, wait for the file list, then **Commit changes**.
4. Do steps 2 and 3 again with the `web` folder inside `upload-2`.

⚠️ Your repository is **public**. Never upload `.env` and never write a password or token in a file.

## Step 2: Create the service on Render

1. Go to <https://render.com> and sign up (you can use your GitHub account).
2. **New** → **Web Service** → connect your `p2c-alerts` repository.
3. Fill in:

| Box | Value |
|---|---|
| Name | any name, for example `p2c-alerts` |
| Language | `Python 3` |
| Branch | `main` |
| Region | the one closest to your Neon database (Neon shows its region in the Neon dashboard) |
| Root Directory | **leave empty** |
| Instance Type | `Free` |

4. **Build Command** (copy all of it):

```
pip install -r web/requirements.txt && python web/manage.py collectstatic --noinput
```

5. **Start Command**:

```
gunicorn --chdir web p2cweb.wsgi --workers 1 --threads 8 --timeout 60
```

Keep `--workers 1`. The wrong-PIN protection works only with one worker.

## Step 3: Add the environment variables

Type these in Render only (**Environment Variables**). Never in GitHub files or in a chat.

| Name | Value |
|---|---|
| `PYTHON_VERSION` | `3.13.5` |
| `DATABASE_URL` | the same value as in your Streamlit secrets |
| `DJANGO_SECRET_KEY` | press Render's **Generate** button (or any random text of 40+ characters) |
| `ADMIN_PIN` | optional backup login with the name `admin`. Use a long one (10+ characters). |
| `SMTP_PASSWORD` | the same value as in your GitHub Actions secrets. With it, the answer page knows who clicked an e-mail link. Without it, the page asks for name and e-mail. The web app does not send e-mail with it on the free plan. |
| `RINGBA_API_TOKEN` | optional, same value as in GitHub secrets. Only for the buttons that read Ringba (“Read from Ringba”, “Test Ringba”, load history on Reports and Sync & Import). |
| `RINGBA_ACCOUNT_ID` | optional, goes together with the token |
| `TELEGRAM_BOT_TOKEN` | optional, only for the Telegram test button |
| `TELEGRAM_CHAT_ID` | optional, only for the Telegram test button |

Do **not** add `DJANGO_LOCAL` or `DJANGO_DEBUG` online.
`DATABASE_URL` and `SMTP_PASSWORD` must be exactly the same as the engine uses (GitHub Actions secrets).
You do not need `SMTP_USER` on the free plan. On a paid plan, add `SMTP_USER` (and the same mail settings as the engine) if you want the “send now” buttons to work.

Then press **Create Web Service** / **Deploy** and wait until it says **Live**.

## Step 4: Check it

1. Open `https://YOUR-NAME.onrender.com/healthz` → it shows `ok`.
2. Open `https://YOUR-NAME.onrender.com` → sign in with your name and PIN.
3. As admin open **System check** → it should say **Database check passed**.
4. Open **Alerts** and click one alert.

Your web address is public. Give every user a long PIN (8 digits or more).

## Step 5 (optional): Keep it awake

1. GitHub → your repository → **Settings** → **Secrets and variables** → **Actions** → tab **Variables** → **New repository variable**.
   Name `WEB_APP_URL`, value `https://YOUR-NAME.onrender.com`
2. **Add file** → **Create new file**. As the file name type `.github/workflows/keep-awake.yml`
3. Open `web/deploy/keep-awake.yml`, copy all of it, paste it, and **Commit**.
4. Tab **Actions** → **Keep the web app awake** → **Run workflow** → it should turn green.

GitHub often starts timed jobs late, so the app can still sleep sometimes. A free uptime monitor that opens `/healthz` every 5 to 10 minutes is more regular.

⚠️ In a public repository GitHub switches timed workflows off after 60 days without any repository activity. This also affects your **5-minute alert engine**. If GitHub sends you that e-mail, open **Actions** and enable the workflow again.

## Step 6 (only when you are ready): send the e-mail buttons to the new app

Do this **after** the web app is online and you tested it. Until then, skip it.

1. In **Settings** (Streamlit or the web app), find **Your app link (used for the answer buttons in e-mails)**.
2. First write down the old link, so you can go back.
3. Replace it with your new address, for example `https://YOUR-NAME.onrender.com` (no `/` at the end) → **Save settings**.
4. Send one test alert to yourself, click a button, and check that the answer shows in **Alerts**.

Good to know:

- E-mails sent **before** this change still open the old Streamlit app. Keep Streamlit running.
- Task e-mails also use this link.
- If the free web app is asleep, a manager waits about 1 minute after the click. Step 5 makes this less likely. A paid plan removes it.
- To go back, write the old link in the same box and save.

## Stage 10: the affiliate manager portal (only when you want it)

The web app works exactly as before until you do this. Nothing here changes your old tables.

1. Read `STAGE10_MIGRATION.md`. Make a **Neon branch** (or backup) first.
2. In Neon → **SQL Editor**, run `web/sql/stage10_preflight.sql`. Every line must say `OK`.
3. Run `web/sql/stage10_apply.sql`, then `web/sql/stage10_verify.sql`. Every line must say `OK`.
4. Upload the new `web` folder to GitHub. Render redeploys by itself. No new Render variable is needed. The Build Command is the same (`pip install -r web/requirements.txt && python web/manage.py collectstatic --noinput`).
5. Sign in as admin → **Affiliate portal** → **Manager logins** → pick a manager → give rights and publishers → **Make a password link** and send it to the manager yourself.
6. Managers sign in at `https://YOUR-NAME.onrender.com/manager/`.
7. **Portal settings**: choose the time zone (for example `Asia/Dhaka`) and who gets e-mail about new requests.

Before the SQL is run, `/manager/` shows "not set up yet" and the admin pages say what to run. The old pages are not affected.

## If something is wrong

Look at Render → your service → **Logs**.

| You see | Do this |
|---|---|
| `DJANGO_SECRET_KEY is missing` or `too short` | Add it, or make it longer. |
| `DATABASE_URL is empty` / `must start with postgresql://` | Copy the value again, without extra quotes or spaces. |
| `No module named ...` | Check the Build Command and that the whole `web` folder was uploaded. |
| `No module named 'config'` or `'db'` | Root Directory must be empty. |
| **Bad Request (400)** with your own domain | Add `DJANGO_ALLOWED_HOSTS` with that domain, for example `alerts.example.com`. |
| “The database did not answer” | Check `DATABASE_URL` and that the Neon project is active. |
| The answer page asks for name and e-mail from an e-mail link | `DATABASE_URL` or `SMTP_PASSWORD` differs from the engine's value. The page still works. |

After any change to variables or code, Render deploys again. To go back, simply use your Streamlit app: it does not depend on this web app.
