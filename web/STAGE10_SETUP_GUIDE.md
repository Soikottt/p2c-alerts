# Stage 10 setup guide (every small step)

Time needed: about 30 minutes. Do the steps in order. Do not skip step 1.
You need: your Neon login, your GitHub login, your Render login, and the new ZIP files.

---
## PART A. Make a safety copy (5 minutes)
1. Open **neon.tech** and sign in.
2. Click your project.
3. In the left menu click **Branches**.
4. Click **Create branch** (or **New branch**). Name it `before-stage10`. Click **Create**.
5. Done. This is your copy. If anything goes wrong, nothing is lost.

## PART B. Check the database (5 minutes)
1. In Neon, click **SQL Editor** in the left menu.
2. Make sure the **main** branch (production) is selected at the top. (Your safety copy is a different branch.)
3. Unzip `p2c-web-stage10.zip` on your computer.
4. Open the file `web/sql/stage10_preflight.sql` with Notepad.
5. Select all (Ctrl+A), copy (Ctrl+C).
6. Click in the SQL Editor box, paste (Ctrl+V), click **Run**.
7. Look at the result table. Every line must say **OK**. A line that starts with **NOTE** is also fine.
8. If any line says **PROBLEM**: stop. Take a screenshot and send it to me. Do not go on.

## PART C. Add the new tables (5 minutes)
1. In the SQL Editor, delete the old text.
2. Open `web/sql/stage10_apply.sql` in Notepad. Select all, copy.
3. Paste in the SQL Editor. Click **Run**.
4. It must finish without a red error. (It only adds new tables. It does not change your old data. You may run it again safely.)
5. Delete the text again. Open `web/sql/stage10_verify.sql`, copy, paste, **Run**.
6. Every line must say **OK**. If not, send me a screenshot.

## PART D. Put the new web files on GitHub (10 minutes)
GitHub's website takes at most 100 files at one time, so use the two part ZIPs.
1. Unzip `p2c-web-stage10-upload-part-0.zip` and `p2c-web-stage10-upload-part-1.zip` into **one** folder (say yes if asked to merge or replace). You get one folder named `web`.
2. Open your repository on **github.com**.
3. Click **Add file** → **Upload files**.
4. Open your computer's `web` folder. Select **everything inside it** and drag it into the GitHub page. If GitHub says too many files, upload the folders one by one (`p2cweb`, `portal`, `deploy`, `sql`, `tests_stage10`, then the loose files).
   - The files must end up at `web/...` in the repository (the same place as before).
5. Never upload a `.env` file or `secrets.toml`.
6. At the bottom write a message like `Stage 10` and click **Commit changes**.

## PART E. Let Render update (5 minutes)
1. Open **render.com** → your web service.
2. Render starts a new deploy by itself after the GitHub commit. Wait until the top says **Live** (about 3–5 minutes). If it does not start: click **Manual Deploy** → **Deploy latest commit**.
3. You do **not** need any new environment variable. Do not change the Build Command or Start Command.
4. If the deploy fails, click **Logs** and send me the last 20 lines (hide any passwords).

## PART F. Sign in and look (2 minutes)
1. Open your web app address and sign in with your admin name and PIN as always.
2. In the left menu you should see a new group **Affiliate portal** with 4 pages: **Manager logins**, **Manager requests**, **Request categories**, **Portal settings**.
3. If you do not see it, press Ctrl+F5 and look again.

## PART G. Settings (2 minutes)
1. Click **Affiliate portal** → **Portal settings**.
2. **Time zone shown to managers**: choose `Asia/Dhaka` (or the zone you want). Every date in the manager portal and in the downloads uses this zone.
3. **E-mail addresses told about manager requests**: write your own e-mail (you can add more, separated by commas).
4. Click **Save**.

## PART H. Make the first manager login (5 minutes)
Do this first with **one** manager as a test.
1. The manager must already exist in your list of affiliate managers. If not: click **Emails** → part **3. Affiliate managers** → **Add a manager**.
2. Click **Affiliate portal** → **Manager logins**.
3. Find the manager and click **Create login**.
4. Check the sign-in e-mail. Click **Create login**.
5. On the manager's page:
   - **Publishers this manager can see**: type part of a name in the search box, tick the publishers → **Save publishers**. Tick **Boss owns it** for a publisher that the boss owns and this manager only looks after. (Careful: assigning also decides which alert e-mails he gets in CC.)
   - **Permissions**: tick only what he needs → **Save permissions**. Everything is off until you tick it. Good first choice: *Dashboard*, *My publishers*, *Calls*, *DID report*, *See their own requests*, *Send new requests and answer questions*. Leave **Revenue / Payout / Cost / Profit** unticked unless you really want him to see money.
   - **Make password link** → copy the link. **It is shown only once.**
6. Send the link to the manager yourself (WhatsApp, e-mail). It works once and for 72 hours. He chooses his own password.
7. The manager signs in at `https://YOUR-APP-ADDRESS/manager/` with his e-mail and the password he chose.

## PART I. Test as the manager (5 minutes)
1. Open a **private/incognito window**. Go to `/manager/` and sign in as the test manager. (Do not use your admin window: it would mix the two.)
2. Check: he sees only his publishers. No buyer names anywhere.
3. Click **New request** → choose "Pause DID" → choose a publisher and DID → write a reason → send. Note the number like `REQ-2026-000001`.
4. Back in your admin window: **Affiliate portal** → **Manager requests**. The request is in the **New** tab. Open it. Try **Approve**, then **Record execution**, then **Complete**.
5. In the manager window: the request shows the new status and your answer. Your internal notes are never shown to him.

## PART J. Go live
Repeat PART H for each manager. Then check **Affiliate portal** → **Buyer-name check** and read it (see "Important" below).

---
## Files (attachments)
They are optional. To switch them off completely:
- For one manager: in his **Permissions**, leave **Attach files to requests** unticked (this is the default).
- For a kind of request: **Request categories** → open it → **Attached files** → **Not possible**.
If you allow files: pictures (PNG, JPG), PDF, CSV, TXT and Excel/Word files, at most 3 files of 2 MB for each send.

## Important
- **Old alert e-mails** can still be copied to managers (rules with "Gets ALL alerts" or "CC manager"), and some contain the buyer name. The portal cannot change that. Open **Buyer-name check** and fix the listed alert types or templates if the buyer name must stay secret.
- **If something goes wrong**, or you want to remove the portal, see `STAGE10_MIGRATION.md` (Rollback). Your old data is not touched either way.
- Free Render sleeps after 15 minutes: the first click may take about 1 minute.
