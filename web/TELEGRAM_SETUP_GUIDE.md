# How to set up the Telegram bot (simple steps)

Telegram messages come from the **5-minute engine** (GitHub Actions), so the two secrets must be in **GitHub**. The web app (Render) only needs them for the **Telegram test button**.

Never write the token in a GitHub file, in a chat, or in an e-mail. Only in the Secrets / Environment pages below.

## Part 1: make the bot and get the token
1. Open Telegram on your phone or computer.
2. Search for **@BotFather** (blue tick) and open it. Press **Start**.
3. Send: `/newbot`
4. It asks for a **name** (any name, for example `P2C Alert Center`).
5. It asks for a **username**. It must end with `bot`, for example `p2c_alert_center_bot`. If it says "taken", try another.
6. BotFather replies with a long text: `Use this token to access the HTTP API: 123456789:AAH...`. **That is your TELEGRAM_BOT_TOKEN.** Copy it. Keep it private. (If it leaks: send `/revoke` to BotFather and make a new one.)

## Part 2: get the chat id (where the messages go)
**Option A: only you get the messages (easiest)**
1. In Telegram search for your new bot by its username and open it. Press **Start**, then send any word, for example `hello`. (This step is a must: a bot cannot write to you before you write to it.)
2. In your browser open this address, but put your real token in place of `TOKEN`:
   `https://api.telegram.org/botTOKEN/getUpdates`
3. You will see text like `"chat":{"id":123456789,...`. The number after `"id":` is your **TELEGRAM_CHAT_ID**. If the page shows `"result":[]`, send another word to the bot and refresh.

**Option B: a group for the whole team**
1. Make a Telegram group, add your bot as a member (and the team).
2. Write one message in the group, for example `hello bot`.
3. Open the same `getUpdates` address. The group id is a **negative number**, for example `-1001234567890`. Use it with the minus sign.
4. If `getUpdates` stays empty in a group: in BotFather send `/setprivacy`, choose your bot, choose **Disable**, then write a new message in the group.

Close the browser tab after copying; the address contains your token.

## Part 3: put the two values in the right places
**GitHub (needed for the real alerts)**
1. Open your repo on GitHub, then **Settings → Secrets and variables → Actions → New repository secret**.
2. Name: `TELEGRAM_BOT_TOKEN`, Secret: the token. Save.
3. Again **New repository secret**. Name: `TELEGRAM_CHAT_ID`, Secret: the chat id. Save.
(The engine file already reads these two names.)

**Render (only for the test button in the web app)**
1. Render → your web service → **Environment** → **Add Environment Variable**.
2. Add `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` with the same values. Save; Render restarts by itself.

## Part 4: test and switch on
1. Web app → **Settings**. Press the **Telegram test** button. You should get "P2C Alert Center: test message" in Telegram within seconds.
2. On the same page tick what you want to receive: **Failed e-mails**, **New replies**, **Engine or Ringba problems**, **Overdue assigned work**, **Also send the daily summary**. Save.
3. The engine sends the real messages on its next 5-minute run.

## If it does not work
| Message | What to do |
|---|---|
| `TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID are missing` | The secret name is wrong or not saved. Names must be exactly as above, no spaces. On Render, wait for the restart. |
| `Unauthorized` | The token is wrong or was revoked. Copy it again from BotFather. |
| `Bad Request: chat not found` | The chat id is wrong, or you never pressed Start / wrote to the bot. For a group, the id must start with `-`. |
| `Forbidden: bot was blocked by the user` / `bot is not a member` | Unblock the bot, or add it to the group again. |
| Test works but no real messages | The secrets are only on Render. Add them to GitHub Actions too, and tick the options on the Settings page. |

**What Telegram sends (from update 8):** failed e-mails, new replies, engine/Ringba problems, overdue work, **new requests from affiliate managers**, and **pending manager answers** (a message when new alerts start waiting for a manager, and one reminder a day while something is still waiting, with the count per manager). Each one has its own tick box on the Settings page.
