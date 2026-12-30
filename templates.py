"""Email wording. Subject and message are editable in the app; {placeholders} are filled in per alert."""
import html
import re

import db

CALL_PH = [("publisher", "Publisher name"), ("buyer", "Buyer name"), ("did", "DID (number dialed)"),
           ("caller", "Caller's number"), ("campaign", "Campaign"), ("time", "Time of the call"),
           ("connected", "Yes / No"), ("converted", "Yes / No"), ("paid", "Yes / No")]
CAP_PH = [("entity_type", "publisher or buyer"), ("name", "Publisher / buyer name"), ("percent", "Percent used now"),
          ("level", "The alert level that was reached (e.g. 80)"), ("usage", "Calls used"), ("cap", "Cap size"),
          ("remaining", "Calls left"), ("period", "daily / monthly"), ("metric_label", "What counts (paid calls ...)"),
          ("window_start", "When this cap window started")]

TARGET_PH = [("target", "Target name"), ("buyer", "Buyer name"), ("period", "daily / monthly"), ("percent", "Percent used now"),
             ("level", "The alert level that was reached (e.g. 80)"), ("usage", "Calls used (live count from Ringba)"),
             ("cap", "Cap size in Ringba"), ("remaining", "Calls left"), ("window_start", "When this cap window started")]

PLACEHOLDERS = {
    "task_alert": [("heading", "'Task alert' or 'Follow-up: still not done'"), ("count", "How many tasks are in this e-mail"),
                   ("first_title", "Subject of the first task"), ("subject_text", "The task subject (or first subject + how many more)"), ("now", "Date and time now (your time zone, AM/PM)"),
                   ("task_list", "The tasks, with work date, alert time and note"), ("app_url", "Address of this app"),
                   ("followup_note", "When the next follow-up comes if the task is not done")],
    "task_digest": [("date", "Today's date"), ("count", "How many tasks are in the list"),
                    ("task_list", "The list: overdue, due today, and upcoming reminders")],
    "target_cap": TARGET_PH,
    "new_publisher": [("call_number", "1 for the first call, 2 for the second ..."), ("first_n", "The N in 'first N calls'")] + CALL_PH,
    "lapsed_publisher": [("gap_days", "Days of silence"), ("last_call_time", "Time of the previous call")] + CALL_PH,
    "new_buyer": [("call_number", "1 for the first call, 2 for the second ..."), ("first_n", "The N in 'first N calls'")] + CALL_PH,
    "lapsed_buyer": [("gap_days", "Days without any call"), ("last_call_time", "Time of the previous call")] + CALL_PH,
    "blacklisted_publisher": [("publisher", "Publisher name"), ("reason", "Why it was blacklisted (the note)"), ("added_by", "Who blacklisted it"),
                              ("added_at", "When it was blacklisted"), ("count", "How many new calls"), ("call_list", "The new calls (time, DID, caller, campaign)"),
                              ("app_url", "Address of this app")],
    "custom_alert": [("headline", "One line: what happened"), ("name", "Name of your alert"), ("note", "Your note on the alert"),
                     ("what", "What is counted"), ("scope", "What is watched"), ("period", "The period (today, this week ...)"),
                     ("value", "Count now"), ("limit", "The alert number"), ("headsup_at", "The heads-up number"),
                     ("since", "Period started"), ("now", "Time of the check"), ("kind", "LIMIT REACHED or HEAD-UP"),
                     ("app_url", "Address of this app")],
    "watchlist_buyer": CALL_PH,
    "watchlist_target": [("target", "Target name"), ("target_id", "Target ID")] + CALL_PH,
    "publisher_cap": CAP_PH,
    "buyer_cap": CAP_PH,
    "did_new_no_calls": [("did", "The DID"), ("label", "Your label for it"), ("label_part", "' (label)' or empty"),
                         ("publisher", "Publisher this DID is assigned to, or 'none'"), ("campaign", "Campaign this DID belongs to"),
                         ("age_days", "Days since the DID was added"), ("added", "When it was added"),
                         ("alert_number", "1 for the first alert about this DID, 2 for the second ..."),
                         ("repeat_days", "How often this alert is repeated (days)"),
                         ("monthly_cost", "Monthly cost, or 'not set'"), ("next_charge", "Next charge date"),
                         ("next_step", "What happens if nobody answers")],
    "did_inactive": [("did", "The DID"), ("label", "Your label for it"), ("label_part", "' (label)' or empty"),
                     ("publisher", "Publisher this DID is assigned to in Ringba, or 'none'"),
                     ("campaign", "Campaign this DID belongs to"),
                     ("idle_days", "Days without calls"), ("last_call", "Time of last call, or 'never'"),
                     ("calls_30d", "Total calls on this DID in the last 30 days"),
                     ("last_note", "The latest follow-up note from the affiliate manager, or 'none yet'"),
                     ("added", "When the DID was created in Ringba"), ("next_charge", "Date Ringba charges for it next"),
                     ("monthly_cost", "Monthly cost or 'not set'"),
                     ("next_step", "What happens if nobody answers (reminder / pause rules, filled in automatically)")],
    "engine_stale": [("gap_minutes", "Minutes the engine was offline"), ("last_sync", "Time of the last good sync")],
    "sync_error": [("error", "The error message")],
    "unassigned_publisher": [("count", "How many publishers have no affiliate manager"), ("publisher_list", "The list of those publishers (name, last call)"),
                             ("app_url", "Address of this app")],
    "alert_response": [("responder", "Name of the person who answered"), ("choice", "The option they clicked"),
                       ("note", "Their note"), ("original_subject", "Subject of the original alert"),
                       ("effect_text", "What the system did automatically"),
                       ("history", "Every answer / reply / note on this alert so far, with names and times")],
}

_CALL_BODY = ("- **Time:** {time}\n- **Publisher:** {publisher}\n- **Buyer:** {buyer}\n- **DID (number dialed):** {did}\n"
              "- **Campaign:** {campaign}\n- **Connected:** {connected}   **Converted:** {converted}   **Paid:** {paid}")
_CAP_BODY = ("**{entity_type} {name}** has used **{percent}%** of its {period} cap.\n\n"
             "- **Usage:** {usage} of {cap} ({metric_label})\n- **Remaining:** {remaining}\n"
             "- **Window started:** {window_start}\n- **Alert level:** {level}%\n\n"
             "**Action:** contact the {entity_type} or set up another route before calls are wasted.")

DEFAULTS = {
    "new_publisher": ("New publisher {publisher} - call #{call_number} of {first_n}",
                      "A call arrived from publisher **{publisher}**.\nThis is **call #{call_number}** of the first {first_n} from this publisher.\n\n" + _CALL_BODY),
    "lapsed_publisher": ("Publisher {publisher} is back after {gap_days} days",
                         "Publisher **{publisher}** just sent a call after **{gap_days} days** of silence (previous call: {last_call_time}).\n\n" + _CALL_BODY),
    "new_buyer": ("New buyer {buyer} got a call - call #{call_number}",
                  "A call arrived for the **new buyer {buyer}**.\nThis is **call #{call_number}** of the first {first_n} for this buyer.\n\n" + _CALL_BODY),
    "lapsed_buyer": ("Buyer {buyer} got a call after {gap_days} days",
                     "Buyer **{buyer}** just got a call after **{gap_days} days** without any call (previous call: {last_call_time}).\n\n" + _CALL_BODY),
    "blacklisted_publisher": ("WARNING: blacklisted publisher {publisher} sent {count} call(s)",
                              "**WARNING: blacklisted publisher {publisher} is still sending calls.**\n\n"
                              "- **Why it was blacklisted:** {reason}\n- **Blacklisted by:** {added_by} on {added_at}\n- **New calls:** {count}\n\n{call_list}\n\n"
                              "**You decide:** open the app, go to **Blacklist**, and either **Allow** this publisher again (remove it from the list) "
                              "or keep it paused and blacklisted (then pause its numbers in Ringba).\n\n{app_url}"),
    "custom_alert": ("{headline}",
                     "**{kind}**\n\n**{name}**\n\n- **Watching:** {scope}\n- **Counting:** {what} {period}\n- **Now:** {value} (alert number {limit}, heads-up at {headsup_at})\n"
                     "- **Counted since:** {since}\n- **Checked at:** {now}\n\n**Your note:** {note}\n\n"
                     "The engine checks every 5 minutes in office hours and once an hour outside them, so the number can already be higher.\n\n{app_url}"),
    "watchlist_buyer": ("Watchlist buyer {buyer} connected a call",
                        "A call **CONNECTED** to watchlist buyer **{buyer}**.\n\n" + _CALL_BODY),
    "watchlist_target": ("Watchlist target {target} connected a call",
                         "A call **CONNECTED** to watchlist target **{target}** (ID {target_id}).\n\n" + _CALL_BODY),
    "task_alert": ("{heading}: {subject_text}",
                   "**{heading}** - {now}\n\n{task_list}\n\nOpen the app, go to **My Tasks** and tick **Done**: {app_url}\n\n{followup_note}"),
    "task_digest": ("My tasks for {date} - {count} to do",
                    "Hello! Your task list for **{date}**.\n\n{task_list}\n\nMark tasks as done in the app (My Tasks tab)."),
    "target_cap": ("TARGET CAP {percent}% ({period}): {target} - {buyer}",
                   "**Target {target}** (buyer **{buyer}**) has used **{percent}%** of its **{period}** cap.\n\n"
                   "- **Usage:** {usage} of {cap} calls (live count from Ringba)\n- **Remaining:** {remaining}\n"
                   "- **Window started:** {window_start}\n- **Alert level:** {level}%\n\n"
                   "**Action:** contact the buyer, or raise the cap in Ringba, before calls are wasted."),
    "publisher_cap": ("CAP {percent}%: {name} ({period}, {metric_label})", _CAP_BODY),
    "buyer_cap": ("CAP {percent}%: {name} ({period}, {metric_label})", _CAP_BODY),
    "did_new_no_calls": ("New DID {did} - still no calls after {age_days} days (alert #{alert_number})",
                         "**New DID {did}{label_part}** has **not received any call yet**.\n\n- **Added:** {added} ({age_days} days ago)\n"
                         "- **Publisher:** {publisher}\n- **Campaign:** {campaign}\n- **Monthly cost:** {monthly_cost}\n- **Next charge:** {next_charge}\n\n"
                         "**Please check:** is the DID assigned to the right publisher and campaign, and has the publisher started sending traffic? "
                         "If the owner asked for more time, use the Pause button and type the number of days.\n\n{next_step}"),
    "did_inactive": ("Inactive DID {did} - {idle_days} days without calls",
                     "**DID {did}{label_part}** has had **no calls for {idle_days} days**.\n\n"
                     "- **Publisher:** {publisher}\n- **Campaign:** {campaign}\n- **Last call on this DID:** {last_call}\n"
                     "- **Total calls in the last 30 days:** {calls_30d}\n- **Created in Ringba:** {added}\n"
                     "- **Next charge:** {next_charge}\n- **Monthly cost:** {monthly_cost}\n"
                     "- **Last follow-up note:** {last_note}\n\n"
                     "**Decision needed:** release this DID to avoid the next charge, or keep it for now?\n\n{next_step}"),
    "engine_stale": ("Alert engine was offline for {gap_minutes} minutes",
                     "The last successful Ringba sync was at **{last_sync}** ({gap_minutes} minutes ago).\n"
                     "Calls in that gap are caught up now, but alerts were late. Check GitHub Actions if this repeats."),
    "sync_error": ("Ringba sync failed", "The engine could not read calls from Ringba.\n\n**Error:** {error}"),
    "unassigned_publisher": ("URGENT: {count} publisher(s) have no affiliate manager",
                             "**{count} publisher(s) have no affiliate manager.** Every publisher must have an owner who looks after it, "
                             "and who sees it in the manager portal.\n\n{publisher_list}\n\n"
                             "**Action:** open the app, go to **Affiliate managers**, and assign each publisher to a manager. "
                             "A publisher the boss owns must be assigned to another manager, who manages it for the boss.\n\n{app_url}"),
    "alert_response": ("Answer received: {choice} ({original_subject})",
                       "**{responder}** answered an alert.\n\n- **Alert:** {original_subject}\n- **Answer:** {choice}\n"
                       "- **Note for the team:** {note}\n- **What the system did:** {effect_text}\n\n"
                       "**History of answers on this alert** (a copy goes to the person who answered, so everyone has the same record):\n{history}"),
}

# Earlier built-in wordings. A saved template that still has EXACTLY one of these is upgraded to the new look.
OLD_BODIES = {
    'new_publisher': ('A call arrived from publisher {publisher}.\nThis is call #{call_number} of the first {first_n} from this publisher.\n\nTime: {time}\nPublisher: {publisher}\nBuyer: {buyer}\nDID (number dialed): {did}\nCampaign: {campaign}\nConnected: {connected}   Converted: {converted}   Paid: {paid}',),
    'lapsed_publisher': ('Publisher {publisher} just sent a call after {gap_days} days of silence (previous call: {last_call_time}).\n\nTime: {time}\nPublisher: {publisher}\nBuyer: {buyer}\nDID (number dialed): {did}\nCampaign: {campaign}\nConnected: {connected}   Converted: {converted}   Paid: {paid}',),
    'watchlist_buyer': ('A call CONNECTED to watchlist buyer {buyer}.\n\nTime: {time}\nPublisher: {publisher}\nBuyer: {buyer}\nDID (number dialed): {did}\nCampaign: {campaign}\nConnected: {connected}   Converted: {converted}   Paid: {paid}',),
    'publisher_cap': ('{entity_type} {name} has used {percent}% of its {period} cap.\n\nUsage: {usage} of {cap} ({metric_label})\nRemaining: {remaining}\nWindow started: {window_start}\nAlert level: {level}%\n\nAction: contact the {entity_type} or set up another route before calls are wasted.',),
    'buyer_cap': ('{entity_type} {name} has used {percent}% of its {period} cap.\n\nUsage: {usage} of {cap} ({metric_label})\nRemaining: {remaining}\nWindow started: {window_start}\nAlert level: {level}%\n\nAction: contact the {entity_type} or set up another route before calls are wasted.',),
    'did_inactive': ('**DID {did}{label_part}** has had **no calls for {idle_days} days**.\n\n- **Publisher:** {publisher}\n- **Campaign:** {campaign}\n- **Last call on this DID:** {last_call}\n- **Total calls in the last 30 days:** {calls_30d}\n- **Created in Ringba:** {added}\n- **Next charge:** {next_charge}\n- **Monthly cost:** {monthly_cost}\n- **Last follow-up note:** {last_note}\n\n**Decision needed:** release this DID to avoid the next charge, or keep it for now?', 'DID {did}{label_part} has had no calls for {idle_days} days.\n\nPublisher: {publisher}\nCampaign: {campaign}\nLast call on this DID: {last_call}\nTotal calls in the last 30 days: {calls_30d}\nCreated in Ringba: {added}\nNext charge: {next_charge}\nMonthly cost: {monthly_cost}\nLast follow-up note: {last_note}\n\nDecision needed: release this DID to avoid the next charge, or keep it for now?', 'DID {did}{label_part} has had no calls for {idle_days} days.\nCreated / added: {added}\nLast call: {last_call}\nMonthly cost: {monthly_cost}\n\nDecision needed: release this DID to avoid the monthly charge, or keep it for now?', 'DID {did}{label_part} has had no calls for {idle_days} days.\nPublisher: {publisher}\nCreated in Ringba: {added}\nLast call: {last_call}\nNext charge: {next_charge}\nMonthly cost: {monthly_cost}\n\nDecision needed: release this DID to avoid the next charge, or keep it for now?',),
    'engine_stale': ('The last successful Ringba sync was at {last_sync} ({gap_minutes} minutes ago).\nCalls in that gap are caught up now, but alerts were late. Check GitHub Actions if this repeats.',),
    'sync_error': ('The engine could not read calls from Ringba.\n\nError: {error}',),
    'alert_response': ('**{responder}** answered an alert.\n\n- **Alert:** {original_subject}\n- **Answer:** {choice}\n- **Note for the team:** {note}\n- **What the system did:** {effect_text}', '{responder} answered an alert.\n\nAlert: {original_subject}\nAnswer: {choice}\nNote: {note}\n\nWhat the system did: {effect_text}',),
}

SAMPLE = {
    "call": {"time": "2026-11-09 03:15 PM EST", "publisher": "Acme Media", "buyer": "Best Rehab Co", "did": "+16143505503",
             "caller": "+15125550123", "campaign": "Rehab", "connected": "Yes", "converted": "No", "paid": "No"},
    "cap": {"entity_type": "buyer", "name": "Best Rehab Co", "percent": "82", "level": "80", "usage": "41", "cap": "50",
            "remaining": "9", "period": "daily", "metric_label": "paid calls", "window_start": "2026-11-09 12:00 AM EST"},
}
SAMPLE["new_publisher"] = {**SAMPLE["call"], "call_number": "3", "first_n": "10"}
SAMPLE["lapsed_publisher"] = {**SAMPLE["call"], "gap_days": "41", "last_call_time": "2026-09-29 11:02 AM EDT"}
SAMPLE["new_buyer"] = {**SAMPLE["call"], "call_number": "1", "first_n": "1"}
SAMPLE["lapsed_buyer"] = {**SAMPLE["call"], "gap_days": "21", "last_call_time": "2026-11-18 02:40 PM EST"}
SAMPLE["blacklisted_publisher"] = {"publisher": "Acme Media", "reason": "Fake calls, 80% under 5 seconds", "added_by": "boss",
                                   "added_at": "2026-12-01 10:00 AM EST", "count": "2", "call_list": "- 2026-12-10 02:40 PM EST | DID +15550001111 | caller +15557778888 | Rehab",
                                   "app_url": "https://example.onrender.com"}
SAMPLE["custom_alert"] = {"headline": "ALERT: Buyer Acme pauses at 21 reached 21 (limit 21)", "name": "Buyer Acme pauses at 21",
                          "note": "Acme pauses after 21 billable calls", "what": "converted (billable) calls", "scope": "buyer Acme",
                          "period": "today", "value": "21", "limit": "21", "headsup_at": "18", "since": "2026-12-31 12:00 AM EST",
                          "now": "2026-12-31 03:25 PM EST", "kind": "LIMIT REACHED", "app_url": "https://example.onrender.com"}
SAMPLE["watchlist_buyer"] = SAMPLE["call"]
SAMPLE["unassigned_publisher"] = {"count": "2", "publisher_list": "- Acme Media (last call 2026-12-01)\n- New Leads Co (no calls yet)",
                                  "app_url": "https://example.onrender.com"}
SAMPLE["watchlist_target"] = {**SAMPLE["call"], "target": "Rehab Main Target", "target_id": "PI1234abcd"}
SAMPLE["publisher_cap"] = {**SAMPLE["cap"], "entity_type": "publisher", "name": "Acme Media", "metric_label": "converted calls"}
SAMPLE["buyer_cap"] = SAMPLE["cap"]
SAMPLE["target_cap"] = {"target": "Rehab - Best Rehab Co (Texas)", "buyer": "Best Rehab Co", "period": "monthly", "percent": "92", "level": "90",
                        "usage": "460", "cap": "500", "remaining": "40", "window_start": "2026-11-01 12:00 AM EST"}
SAMPLE["did_new_no_calls"] = {"did": "+16143505599", "label": "", "label_part": "", "publisher": "Acme Media", "campaign": "Rehab", "age_days": "6",
                              "added": "2026-11-09 10:00 AM EST", "alert_number": "2", "repeat_days": "3", "monthly_cost": "$2.50",
                              "next_charge": "2026-12-09",
                              "next_step": "If nobody answers: another alert is sent in 3 days, until this DID gets its first call."}
SAMPLE["did_inactive"] = {"did": "+16143505503", "label": "Rehab line", "label_part": " (Rehab line)", "publisher": "Acme Media",
                          "campaign": "Rehab", "calls_30d": "0", "last_note": "Mia (Nov 2): publisher paused, will restart next week",
                          "idle_days": "34", "last_call": "2026-10-06 04:41 PM EDT", "added": "2026-06-12 09:30 AM EDT",
                          "next_charge": "2026-11-28", "monthly_cost": "$2.50",
                          "next_step": "If nobody answers this email: a reminder is sent in 3 day(s) (reminder 1 of 3). If you click a 'wait' button, this DID is paused for those days and you get a follow-up email when the pause ends. The alert is never paused for ever."}
SAMPLE["task_alert"] = {"heading": "Follow-up: still not done", "count": "2", "first_title": "Check weekend caps", "subject_text": "Check weekend caps (+1 more)",
                        "now": "Mon 16 Nov 2026, 09:30 AM (Asia/Dhaka)",
                        "task_list": "1) CHECK WEEKEND CAPS\n   \u2022 Work date: Mon 16 Nov 2026\n   \u2022 Alert: Mon 16 Nov 2026, 09:00 AM\n   \u2022 Already alerted 1x\n   \u2022 Details:\n       \u2022 ask Mia about Rehab\n       \u2022 check Rehab FL cap\n\n2) SEND INVOICES\n   \u2022 Work date: Fri 13 Nov 2026\n   \u2022 Alert: Fri 13 Nov 2026, 09:00 AM\n   \u2022 Already alerted 3x",
                        "app_url": "https://your-app.streamlit.app",
                        "followup_note": "If you do not tick Done in the app, a follow-up comes every 30 minutes (up to 10 times)."}
SAMPLE["task_digest"] = {"date": "Mon 16 Nov", "count": "3",
                         "task_list": "OVERDUE\n- Send invoices (was due Fri 13 Nov)\n\nDUE TODAY\n- Check weekend caps\n  Note: ask Mia about Rehab\n\nREMINDERS (work is later)\n- Prepare buyer report (work on Wed 18 Nov)"}
SAMPLE["engine_stale"] = {"gap_minutes": "95", "last_sync": "2026-11-09 01:10 PM EST"}
SAMPLE["sync_error"] = {"error": "HTTP 429: Rate limit exceeded"}
SAMPLE["alert_response"] = {"responder": "Mia", "choice": "Remove this DID", "note": "Publisher confirmed they stopped",
                            "original_subject": "Inactive DID +16143505503 - 34 days without calls",
                            "effect_text": "Nothing changed automatically. Your team decides.",
                            "history": "- 2026-11-14 03:10 PM EST - Mia <mia@example.com> (answer button): Remove this DID - Publisher confirmed they stopped"}


# ---------------------------------------------------------------- formatting (what you type -> a nice email)
#   **bold**   *italic*   __underline__   # Heading   - bullet   1. numbered   [text](https://link)   --- line
#   indent a bullet by two spaces for a sub-bullet. A blank line starts a new paragraph.
FORMAT_HELP = [
    ("**bold text**", "bold text"), ("*italic text*", "italic text"), ("__underlined__", "underlined"),
    ("# Big heading   /   ## Smaller heading", "heading"),
    ("- a bullet   (or  * a bullet)", "bullet list"), ("  - a sub-bullet (2 spaces first)", "nested bullet"),
    ("1. first step   2. second step", "numbered list"), ("[click here](https://example.com)", "a link"),
    ("---", "a dividing line"), ("(empty line)", "new paragraph"),
]
_BULLET = re.compile(r"^(\s*)[-*\u2022]\s+(.*)$")
_NUMBER = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")
_HEAD = re.compile(r"^\s*(#{1,3})\s+(.*)$")
_HR = re.compile(r"^\s*(-{3,}|_{3,}|\*{3,})\s*$")
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+|mailto:[^)\s]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_UNDER = re.compile(r"__(.+?)__")
_ITAL = re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])")


def _inline_html(s):
    s = html.escape(s, quote=True)
    s = _LINK.sub(lambda m: f'<a href="{m.group(2)}" style="color:#1a73e8">{m.group(1)}</a>', s)
    s = _BOLD.sub(r"<b>\1</b>", s)
    s = _UNDER.sub(r"<u>\1</u>", s)
    return _ITAL.sub(r"<i>\1</i>", s)


def _inline_text(s):
    s = _LINK.sub(lambda m: f"{m.group(1)} ({m.group(2)})", s)
    s = _BOLD.sub(r"\1", s)
    s = _UNDER.sub(r"\1", s)
    return _ITAL.sub(r"\1", s)


def _value_html(v):
    return html.escape(str(v), quote=True).replace("\n", "<br>")


# A placeholder X can come with a ready-made HTML version under the name X_html (built by our own code, already escaped).
def _fill_html(ctx, name):
    if ctx and name + "_html" in ctx:
        return str(ctx[name + "_html"])
    return _value_html(ctx[name]) if ctx and name in ctx else None




# ---------------------------------------------------------------- rich (editor) templates
# A template written with the formatting editor is stored as safe HTML. {placeholders} inside it are filled the same way.
_HTML_START = re.compile(r"^\s*</?[a-zA-Z][^>]*>")
_BRACE = re.compile(r"\{((?:\w|<[^>]+>)+?)\}")


def is_rich(text):
    return bool(_HTML_START.match(str(text or "")))


def _balanced(tags):
    stack = []
    for t in tags:
        name = re.match(r"</?\s*([a-zA-Z0-9]+)", t).group(1).lower()
        if t.startswith("</"):
            if not stack or stack.pop() != name:
                return False
        elif not t.endswith("/>") and name != "br":
            stack.append(name)
    return not stack


def _fill_rich_html(body, ctx):
    def sub(m):
        inner = m.group(1)
        tags = re.findall(r"<[^>]+>", inner)
        name = re.sub(r"<[^>]+>", "", inner)
        if not name:
            return m.group(0)
        val = _fill_html(ctx, name)
        if val is None:
            return m.group(0)
        opens = "".join(t for t in tags if not t.startswith("</"))
        closes = "".join(t for t in tags if t.startswith("</"))
        return opens + val + closes
    return _BRACE.sub(sub, body)


def rich_to_html(text, ctx=None):
    import tasks                                     # the safe-HTML cleaner lives there (imported late: tasks imports this module)
    body = tasks.clean_html(text)
    body = body.replace("<ul>", "<ul style='margin:4px 0 8px 22px;padding:0'>").replace("<ol>", "<ol style='margin:4px 0 8px 22px;padding:0'>")
    body = _fill_rich_html(body, ctx)
    return ('<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#222">' + body + "</div>")


def rich_to_text(text, ctx=None):
    import tasks
    p = tasks._Text()
    p.feed(tasks.clean_html(text))
    p.close()
    plain = "\n".join(x.rstrip() for x in "".join(p.parts).replace("\r", "").split("\n")).strip()
    plain = re.sub(r"\n{3,}", "\n\n", plain)
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx[m.group(1)]) if ctx and m.group(1) in ctx else m.group(0), plain)


def to_editor_html(text):
    """What the editor opens with: a rich template as it is; an old typed template (with ** and - marks) turned into formatting."""
    if is_rich(text):
        return text
    h = to_html(text, None)
    m = re.match(r'^<div style="[^"]*">(.*)</div>$', h, re.S)
    return m.group(1) if m else h

def to_html(text, ctx=None):
    """The template as an HTML email body. {placeholders} are filled with HTML-escaped values."""
    if is_rich(text):
        return rich_to_html(text, ctx)
    out, para, stack = [], [], []          # stack = open lists: ["ul"|"ol", ...]

    def close_lists(to=0):
        while len(stack) > to:
            out.append(f"</li></{stack.pop()}>")

    def flush_para():
        if para:
            out.append('<p style="margin:0 0 10px 0">' + "<br>".join(para) + "</p>")
            para.clear()

    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if not line.strip():
            flush_para(); close_lists()
            continue
        if _HR.match(line):
            flush_para(); close_lists()
            out.append('<hr style="border:0;border-top:1px solid #ddd;margin:12px 0">')
            continue
        h = _HEAD.match(line)
        if h:
            flush_para(); close_lists()
            size = {1: "20px", 2: "17px", 3: "15px"}[len(h.group(1))]
            out.append(f'<div style="font-size:{size};font-weight:bold;margin:12px 0 6px 0">{_inline_html(h.group(2))}</div>')
            continue
        b, n = _BULLET.match(line), _NUMBER.match(line)
        if b or n:
            flush_para()
            m = b or n
            kind = "ul" if b else "ol"
            level = min(len(m.group(1).replace("\t", "  ")) // 2, 3)
            while len(stack) > level + 1:
                out.append(f"</li></{stack.pop()}>")
            if len(stack) == level + 1:
                if stack[-1] != kind:
                    out.append(f"</li></{stack.pop()}>")
                    out.append(f"<{kind} style='margin:4px 0 8px 22px;padding:0'>"); stack.append(kind)
                else:
                    out.append("</li>")
            while len(stack) < level + 1:
                out.append(f"<{kind} style='margin:4px 0 8px 22px;padding:0'>"); stack.append(kind)
            out.append(f"<li style='margin:2px 0'>{_inline_html(m.group(2))}")
            continue
        close_lists()
        para.append(_inline_html(line))
    flush_para(); close_lists()
    body = "".join(out)
    body = re.sub(r"\{(\w+)\}", lambda m: (_fill_html(ctx, m.group(1)) if _fill_html(ctx, m.group(1)) is not None else m.group(0)), body)
    return ('<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5;color:#222">' + body + "</div>")


def to_text(text, ctx=None):
    """The same template as clean plain text (for mail apps that do not show HTML, and for the Alert Log)."""
    if is_rich(text):
        return rich_to_text(text, ctx)
    out = []
    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.rstrip()
        if _HR.match(line):
            out.append("-" * 30); continue
        h = _HEAD.match(line)
        if h:
            out.append(_inline_text(h.group(2)).upper() if len(h.group(1)) == 1 else _inline_text(h.group(2))); continue
        b, n = _BULLET.match(line), _NUMBER.match(line)
        if b:
            pad = "  " * min(len(b.group(1).replace("\t", "  ")) // 2, 3)
            out.append(f"{pad}{chr(8226) if not pad else chr(9702)} {_inline_text(b.group(2))}"); continue
        if n:
            out.append(re.sub(r"^(\s*)(\d+[.)])\s+", r"\1\2 ", _inline_text(line))); continue
        out.append(_inline_text(line))
    plain = "\n".join(out)
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx[m.group(1)]) if ctx and m.group(1) in ctx else m.group(0), plain)


def render_body(text, ctx=None):
    """(plain_text, html) for an email body."""
    return to_text(text, ctx), to_html(text, ctx)


def render(text, ctx):
    """Fill {placeholders}. Unknown ones are left visible so typos are easy to spot."""
    ctx = ctx or {}
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0), text or "")


def get_template(alert_type, rule=None):
    """(subject, body) from the template chosen for this alert, else the first saved one, else built-in."""
    tid = (rule or {}).get("template_id")
    def load():
        r = db.q1("SELECT subject, body FROM email_templates WHERE id=:i AND alert_type=:t", i=tid, t=alert_type) if tid else None
        return r if r is not None else db.q1("SELECT subject, body FROM email_templates WHERE alert_type=:t ORDER BY id LIMIT 1", t=alert_type)
    row = db.memo(("tpl", tid, alert_type), load)
    if row is not None:
        return row["subject"], row["body"]
    return DEFAULTS[alert_type]
