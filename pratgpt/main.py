import asyncio
import re
import logging
from datetime import datetime, timedelta

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
)

from pratgpt.config import TELEGRAM_BOT_TOKEN, PERMITTED_USERS
from pratgpt.db import (
    init_db,
    get_user,
    create_user,
    create_user_full,
    update_user_onboarding,
    update_chat_id,
    update_outreach_status_by_name,
    get_pending_outreach,
)
from pratgpt.profile import get_profile, set_profile, DEFAULT_PROFILE
from pratgpt.router import classify_intent
from pratgpt.events import EventBus
from pratgpt.minions.outreach import OutreachMinion
from pratgpt.minions.phd_tracker import PHDTrackerMinion
from pratgpt.minions.content import ContentMinion
from pratgpt.minions.budget import BudgetMinion
from pratgpt.services import gmail as gmail_service

logger = logging.getLogger(__name__)

# In-memory pending state per user (expires 30 min)
pending = {}

event_bus = EventBus()

minions = {}

COMMAND_ROUTES = {
    "phd": "outreach",
    "job": "outreach",
    "person": "outreach",
    "tracker": "outreach",
    "pending": "outreach",
    "stats": "outreach",
    "deadlines": "phd_tracker",
    "checklist": "phd_tracker",
    "update": "phd_tracker",
    "appstatus": "phd_tracker",
    "addapp": "phd_tracker",
    "removeapp": "phd_tracker",
    "content": "content",
    "budget": "budget",
}


# --- Helpers ---

def strip_markdown(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^---+\s*$", "", text, flags=re.MULTILINE)
    return text.strip()


async def send_long_message(chat, text: str):
    text = strip_markdown(text)
    limit = 4096
    if len(text) <= limit:
        await chat.send_message(text)
    else:
        for i in range(0, len(text), limit):
            await chat.send_message(text[i : i + limit])


async def send_research_result(chat, title: str, result: dict):
    await chat.send_message(title)

    research = result.get("research", "").strip()
    if research:
        research = strip_markdown(research)
        await send_long_message(chat, f"RESEARCH\n{'=' * 30}\n\n{research}")

    subject = result.get("subject", "")
    draft = strip_markdown(result.get("draft", ""))
    draft_text = ""
    if subject:
        draft_text += f"Subject: {subject}\n\n"
    draft_text += draft
    await send_long_message(chat, f"DRAFT\n{'=' * 30}\n\n{draft_text}")


def is_expired(entry: dict) -> bool:
    return datetime.now() > entry.get("expires", datetime.max)


def clear_if_expired(username: str):
    if username in pending and is_expired(pending[username]):
        del pending[username]


# --- Auth ---

def authorized(func):
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.callback_query.from_user if update.callback_query else update.effective_user
        if not user or user.username not in PERMITTED_USERS:
            logger.warning("Unauthorized: %s", user.username if user else "unknown")
            return
        if update.effective_chat:
            update_chat_id(user.username, update.effective_chat.id)
        return await func(update, context)

    return wrapper


# --- System commands ---

@authorized
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.effective_user.username

    db_user = get_user(username)
    if db_user and db_user["onboarded"]:
        await update.message.reply_text(
            f"Welcome back, {db_user['name']}.\n\n"
            "Outreach: /phd, /job, /person, /tracker, /stats\n"
            "PhD Tracker: /deadlines, /checklist, /appstatus\n"
            "Content: /content\n"
            "Budget: /budget\n"
            "System: /help, /ping, /setprofile, /cancel"
        )
        return

    if not db_user:
        create_user(username)

    pending[username] = {
        "type": "onboarding",
        "step": "name",
        "data": {},
        "expires": datetime.now() + timedelta(minutes=30),
    }
    await update.message.reply_text("Welcome to PratGPT. Let's set up your profile.\n\nWhat's your name?")


@authorized
async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "PratGPT Commands:\n\n"
        "Outreach:\n"
        "  /phd <name> - professor research + draft\n"
        "  /job <name>, <company> - job outreach draft\n"
        "  /person <name> - general outreach\n"
        "  /tracker - view outreach log\n"
        "  /pending - unanswered outreach\n"
        "  /stats - summary counts\n\n"
        "PhD Tracker:\n"
        "  /addapp <uni>, <type>, <deadline> - add application\n"
        "  /removeapp <uni> - remove application\n"
        "  /deadlines - upcoming deadlines\n"
        "  /checklist [uni] - application checklist\n"
        "  /update <uni> <field> [value] - update a field\n"
        "  /appstatus - application status overview\n\n"
        "Content:\n"
        "  /content [on|off|preview|now|posted]\n\n"
        "Budget:\n"
        "  /budget [week|month|alert]\n\n"
        "Gmail:\n"
        "  /gmailauth - authorize Gmail (one-time)\n"
        "  /testemail <email> - send pending draft as test\n\n"
        "System:\n"
        "  /help - this message\n"
        "  /ping - health check\n"
        "  /setprofile - view/update profile\n"
        "  /cancel - cancel pending action\n\n"
        "After a draft, reply:\n"
        '  "send" - approve and log\n'
        '  "send <email>" - approve, send via Gmail, and log\n'
        '  "edit: <instructions>" - revise\n'
    )


@authorized
async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("pong")


@authorized
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.effective_user.username
    if username in pending:
        del pending[username]
        await update.message.reply_text("Cancelled.")
    else:
        await update.message.reply_text("Nothing pending.")


@authorized
async def cmd_setprofile(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.effective_user.username
    if context.args:
        set_profile(username, " ".join(context.args))
        await update.message.reply_text("Profile updated.")
        return

    current = get_profile(username)
    pending[username] = {
        "type": "profile_update",
        "expires": datetime.now() + timedelta(minutes=30),
    }
    await update.message.reply_text(f"Current profile:\n\n{current}\n\nSend new profile text, or /cancel.")


@authorized
async def cmd_fakereply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Simulate a reply detection for integration testing."""
    if not context.args:
        await update.message.reply_text("Usage: /fakereply <name>")
        return

    username = update.effective_user.username
    name = " ".join(context.args)

    updated = update_outreach_status_by_name(username, name, "replied")
    if not updated:
        await update.message.reply_text(f"No outreach record found for '{name}'.")
        return

    event_bus.fire(username, "outreach", "professor_replied", {"name": name})
    notifications = await event_bus.process_pending(minions, username)

    chat = update.message.chat
    await chat.send_message(f"Simulated reply from {name}. Status updated to 'replied'.")
    for msg in notifications:
        await chat.send_message(msg)


@authorized
async def cmd_gmailauth(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.effective_user.username

    if gmail_service.is_authorized():
        await update.message.reply_text("Gmail is already authorized.")
        return

    done_event = gmail_service.start_auth_server()
    auth_url = gmail_service.get_auth_url()

    await update.message.reply_text(
        f"Open this URL in your browser:\n\n{auth_url}\n\n"
        "Waiting for authorization..."
    )

    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, done_event.wait, 300)

    if gmail_service.complete_auth():
        await update.message.reply_text("Gmail authorized successfully.")
    else:
        await update.message.reply_text("Authorization failed or timed out. Try /gmailauth again.")


@authorized
async def cmd_testemail(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.effective_user.username
    clear_if_expired(username)

    if not context.args:
        await update.message.reply_text("Usage: /testemail <email_address>")
        return

    to_addr = context.args[0]

    if username not in pending or pending[username]["type"] != "approval":
        await update.message.reply_text("No pending draft. Generate one first with /phd, /job, or /person.")
        return

    if not gmail_service.is_authorized():
        await update.message.reply_text("Gmail not authorized. Run /gmailauth first.")
        return

    entry = pending[username]
    payload = entry["payload"]
    subject = payload.get("subject", "Test Draft")
    draft = payload.get("draft", "")

    status = await update.message.reply_text(f"Sending test email to {to_addr}...")

    try:
        await gmail_service.send_email(to_addr, f"[TEST] {subject}", draft)
        await status.edit_text(f"Test email sent to {to_addr}. Draft still pending approval.")
    except Exception as e:
        logger.error("Test email failed: %s", e)
        await status.edit_text(f"Test email failed: {e}")


# --- Minion command dispatch ---

@authorized
async def handle_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.effective_user.username
    clear_if_expired(username)

    command = update.message.text.split()[0].lstrip("/").split("@")[0]
    args = context.args or []

    minion_name = COMMAND_ROUTES.get(command)
    if not minion_name or minion_name not in minions:
        await update.message.reply_text(f"Unknown command: /{command}")
        return

    # New command clears any pending state
    if username in pending:
        del pending[username]

    minion = minions[minion_name]
    profile = get_profile(username)
    task = {"command": command, "args": args, "raw_text": update.message.text}

    status = await update.message.reply_text("Working...")

    try:
        result = await minion.handle(task, profile, username)
    except Exception as e:
        logger.error("Minion %s failed: %s", minion_name, e)
        await status.edit_text(f"Error: {e}")
        return

    chat = update.message.chat

    # Choice response (inline keyboard)
    if result.get("awaiting_choice"):
        choice = result["awaiting_choice"]
        keyboard = [[
            InlineKeyboardButton(label, callback_data=f"choice_{choice['key']}_{value}")
            for label, value in choice["options"]
        ]]
        pending[username] = {
            "type": "choice",
            "task": task,
            "choice_key": choice["key"],
            "minion": minion_name,
            "payload": result.get("payload", {}),
            "expires": datetime.now() + timedelta(minutes=30),
        }
        await status.edit_text(result["response"], reply_markup=InlineKeyboardMarkup(keyboard))
        return

    # Research result (multi-message)
    if result.get("research"):
        await status.delete()
        name = result.get("payload", {}).get("name", "")
        company = result.get("payload", {}).get("company", "")
        mode_label = {"phd": "PhD outreach", "job": "Job outreach", "person": "Outreach"}.get(command, "Outreach")
        title = f"{mode_label}: {name}"
        if company:
            title += f" at {company}"
        await send_research_result(chat, title, result)
    else:
        # Simple response
        response = result.get("response", "")
        if response and len(response) <= 4096:
            await status.edit_text(response)
        elif response:
            await status.delete()
            await send_long_message(chat, response)
        else:
            await status.delete()

    # Approval flow
    if result.get("requires_approval"):
        pending[username] = {
            "type": "approval",
            "action": result.get("action", "send"),
            "payload": result["payload"],
            "minion": minion_name,
            "expires": datetime.now() + timedelta(minutes=30),
        }
        await chat.send_message('Reply "send" to approve or "edit: <instructions>" to revise.')

    # Fire events
    for event in result.get("events", []):
        event_bus.fire(username, minion_name, event["type"], event.get("payload", {}))
    notifications = await event_bus.process_pending(minions, username)
    for msg in notifications:
        await chat.send_message(msg)


# --- Callback (inline keyboard) ---

@authorized
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    username = query.from_user.username
    clear_if_expired(username)

    if username not in pending or pending[username]["type"] != "choice":
        await query.edit_message_text("Session expired.")
        return

    entry = pending[username]
    choice_key = entry["choice_key"]
    value = query.data.split(f"choice_{choice_key}_", 1)[1]

    task = entry["task"].copy()
    task[choice_key] = value
    task.update(entry.get("payload", {}))

    minion_name = entry["minion"]
    minion = minions[minion_name]
    profile = get_profile(username)
    del pending[username]

    await query.edit_message_text("Working...")

    try:
        result = await minion.handle(task, profile, username)
    except Exception as e:
        logger.error("Minion %s failed: %s", minion_name, e)
        await query.edit_message_text(f"Error: {e}")
        return

    chat = query.message.chat

    if result.get("research"):
        try:
            await query.message.delete()
        except Exception:
            pass
        name = result.get("payload", {}).get("name", "")
        channel = task.get("channel", "email")
        await send_research_result(chat, f"Outreach ({channel}): {name}", result)
    else:
        response = result.get("response", "")
        if response:
            await query.edit_message_text(response)

    if result.get("requires_approval"):
        pending[username] = {
            "type": "approval",
            "action": result.get("action", "send"),
            "payload": result["payload"],
            "minion": minion_name,
            "expires": datetime.now() + timedelta(minutes=30),
        }
        await chat.send_message('Reply "send" to approve or "edit: <instructions>" to revise.')

    for event in result.get("events", []):
        event_bus.fire(username, minion_name, event["type"], event.get("payload", {}))
    notifications = await event_bus.process_pending(minions, username)
    for msg in notifications:
        await chat.send_message(msg)


# --- Free text ---

@authorized
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.effective_user.username
    text = update.message.text.strip()
    chat = update.message.chat
    clear_if_expired(username)

    # Onboarding flow
    if username in pending and pending[username]["type"] == "onboarding":
        await _handle_onboarding(update, username, text)
        return

    # Profile update
    if username in pending and pending[username]["type"] == "profile_update":
        set_profile(username, text)
        del pending[username]
        await update.message.reply_text("Profile updated.")
        return

    # Approval flow
    if username in pending and pending[username]["type"] == "approval":
        await _handle_approval(update, username, text, chat)
        return

    # Free text -> router
    try:
        intent = await classify_intent(text)
    except Exception as e:
        logger.error("Router failed: %s", e)
        await update.message.reply_text("I didn't understand that. Try /help for commands.")
        return

    matched_minion = None
    for m in minions.values():
        if m.can_handle(intent):
            matched_minion = m
            break

    if not matched_minion:
        await update.message.reply_text("I'm not sure what you're asking. Try /help for commands.")
        return

    profile = get_profile(username)
    task = {
        "command": intent.get("intent", ""),
        "args": [],
        "entities": intent.get("entities", {}),
        "raw_text": text,
    }

    status = await update.message.reply_text("Working...")

    try:
        result = await matched_minion.handle(task, profile, username)
    except Exception as e:
        logger.error("Minion %s failed: %s", matched_minion.name, e)
        await status.edit_text(f"Error: {e}")
        return

    if result.get("research"):
        await status.delete()
        name = result.get("payload", {}).get("name", "")
        await send_research_result(chat, f"Outreach: {name}", result)
    else:
        response = result.get("response", "")
        if response and len(response) <= 4096:
            await status.edit_text(response)
        elif response:
            await status.delete()
            await send_long_message(chat, response)
        else:
            await status.delete()

    if result.get("requires_approval"):
        pending[username] = {
            "type": "approval",
            "action": result.get("action", "send"),
            "payload": result["payload"],
            "minion": matched_minion.name,
            "expires": datetime.now() + timedelta(minutes=30),
        }
        await chat.send_message('Reply "send" to approve or "edit: <instructions>" to revise.')

    for event in result.get("events", []):
        event_bus.fire(username, matched_minion.name, event["type"], event.get("payload", {}))
    notifications = await event_bus.process_pending(minions, username)
    for msg in notifications:
        await chat.send_message(msg)


async def _handle_approval(update, username, text, chat):
    entry = pending[username]
    minion = minions[entry["minion"]]
    lower = text.lower().strip()

    if lower == "send" or lower.startswith("send "):
        parts = text.strip().split(None, 1)
        email_addr = parts[1] if len(parts) > 1 else ""

        # Send via Gmail if email provided and authorized
        gmail_msg = ""
        if email_addr:
            if not gmail_service.is_authorized():
                await update.message.reply_text("Gmail not authorized. Run /gmailauth first, or just reply 'send' to log without emailing.")
                return
            payload = entry["payload"]
            subject = payload.get("subject", "Outreach")
            draft = payload.get("draft", "")
            try:
                await gmail_service.send_email(email_addr, subject, draft)
                entry["payload"]["email_address"] = email_addr
                gmail_msg = f" Email sent to {email_addr}."
            except Exception as e:
                logger.error("Gmail send failed: %s", e)
                await update.message.reply_text(f"Gmail send failed: {e}")
                return

        try:
            result = await minion.execute(entry["payload"], username)
        except Exception as e:
            logger.error("Execute failed: %s", e)
            await update.message.reply_text(f"Send failed: {e}")
            return

        del pending[username]
        response = result.get("response", "Done.")
        if gmail_msg:
            response += gmail_msg
        await update.message.reply_text(response)

        for event in result.get("events", []):
            event_bus.fire(username, entry["minion"], event["type"], event.get("payload", {}))
        notifications = await event_bus.process_pending(minions, username)
        for msg in notifications:
            await chat.send_message(msg)
        return

    if lower.startswith("edit:"):
        instruction = text[5:].strip()
        if not instruction:
            await update.message.reply_text('Provide instructions: "edit: make it shorter"')
            return

        status = await update.message.reply_text("Revising...")

        try:
            result = await minion.revise(entry["payload"], instruction, username)
        except Exception as e:
            logger.error("Revise failed: %s", e)
            await status.edit_text(f"Revision failed: {e}")
            return

        entry["payload"] = result["payload"]
        pending[username] = entry

        subject = result["payload"].get("subject", "")
        draft = strip_markdown(result["payload"].get("draft", ""))
        draft_text = ""
        if subject:
            draft_text += f"Subject: {subject}\n\n"
        draft_text += draft
        await send_long_message(chat, f"REVISED DRAFT\n{'=' * 30}\n\n{draft_text}")
        await chat.send_message('Reply "send" to approve, "edit: <instructions>" to revise again.')
        return

    if lower == "cancel":
        del pending[username]
        await update.message.reply_text("Cancelled.")
        return

    await update.message.reply_text(
        'Draft pending. Reply "send", "send <email>", "edit: <instructions>", or "cancel".'
    )


async def _handle_onboarding(update, username, text):
    entry = pending[username]
    step = entry["step"]
    data = entry["data"]

    if step == "name":
        data["name"] = text
        entry["step"] = "institution"
        pending[username] = entry
        await update.message.reply_text("What institution are you at? (university, company, etc.)")
        return

    if step == "institution":
        data["institution"] = text
        entry["step"] = "research"
        pending[username] = entry
        await update.message.reply_text("Brief research/work summary (or 'skip'):")
        return

    if step == "research":
        data["research_summary"] = text if text.lower() != "skip" else ""
        entry["step"] = "mode"
        pending[username] = entry
        await update.message.reply_text(
            "Primary mode? (phd / job / person)\n"
            "This sets your default; you can always use any command."
        )
        return

    if step == "mode":
        mode = text.lower().strip()
        if mode not in ("phd", "job", "person"):
            await update.message.reply_text("Pick one: phd, job, or person")
            return

        data["primary_mode"] = mode
        profile_text = f"Name: {data['name']}\nInstitution: {data['institution']}"
        if data.get("research_summary"):
            profile_text += f"\nResearch: {data['research_summary']}"
        profile_text += f"\nPrimary mode: {data['primary_mode']}"

        update_user_onboarding(
            username,
            data["name"],
            data["institution"],
            data.get("research_summary", ""),
            data["primary_mode"],
            profile_text,
        )
        del pending[username]
        await update.message.reply_text(
            f"Setup complete, {data['name']}.\n\nTry /help to see available commands."
        )


async def _poll_inbox(context: ContextTypes.DEFAULT_TYPE):
    if not gmail_service.is_authorized():
        return

    for username in PERMITTED_USERS:
        rows = get_pending_outreach(username)
        if not rows:
            continue

        sent_addrs = [r["email_address"] for r in rows if r.get("email_address")]
        if not sent_addrs:
            continue

        try:
            replies = await gmail_service.check_replies(sent_addrs)
        except Exception as e:
            logger.error("Inbox poll failed for %s: %s", username, e)
            continue

        for reply in replies:
            from_addr = reply["from"]
            name = ""
            for r in rows:
                if r.get("email_address") and r["email_address"] in from_addr:
                    name = r["name"]
                    break
            if not name:
                name = from_addr

            updated = update_outreach_status_by_name(username, name, "replied")
            if updated:
                event_bus.fire(username, "outreach", "professor_replied", {"name": name})
                notifications = await event_bus.process_pending(minions, username)

                user = get_user(username)
                chat_id = user.get("telegram_chat_id") if user else None
                if chat_id:
                    await context.bot.send_message(chat_id, f"Reply detected from {name}!")
                    for msg in notifications:
                        await context.bot.send_message(chat_id, msg)


def _seed_default_user():
    if not get_user("PrathamHegde16"):
        create_user_full(
            "PrathamHegde16",
            "Pratham Hegde",
            "Arizona State University",
            "Systems security, AI security, binary exploitation, ZK proofs",
            "phd",
            DEFAULT_PROFILE,
            onboarded=True,
        )


def main():
    global minions

    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=logging.INFO,
    )

    init_db()
    _seed_default_user()

    minions = {
        "outreach": OutreachMinion(event_bus),
        "phd_tracker": PHDTrackerMinion(event_bus),
        "content": ContentMinion(event_bus),
        "budget": BudgetMinion(event_bus),
    }

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    # System commands
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    app.add_handler(CommandHandler("setprofile", cmd_setprofile))
    app.add_handler(CommandHandler("fakereply", cmd_fakereply))
    app.add_handler(CommandHandler("gmailauth", cmd_gmailauth))
    app.add_handler(CommandHandler("testemail", cmd_testemail))

    # Minion commands
    for cmd in COMMAND_ROUTES:
        app.add_handler(CommandHandler(cmd, handle_command))

    # Callbacks
    app.add_handler(CallbackQueryHandler(handle_callback, pattern="^choice_"))

    # Free text
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Inbox polling (every 20 minutes)
    app.job_queue.run_repeating(_poll_inbox, interval=1200, first=60)

    logger.info("PratGPT starting (polling mode)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
