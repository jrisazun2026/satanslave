"""Private-chat Pyrogram v2 String Session generator plugin.

Credentials and session strings are kept only in process memory. Use this only
with a bot instance you personally trust and control.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from html import escape

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message
from pyrogram import Client
from pyrogram.errors import SessionPasswordNeeded

log = logging.getLogger(__name__)
router = Router()
SESSION_TIMEOUT = 600


@dataclass
class SessionFlow:
    step: str
    started_at: float
    api_id: int | None = None
    api_hash: str | None = None
    phone: str | None = None
    phone_code_hash: str | None = None
    client: Client | None = None
    timeout_task: asyncio.Task | None = None


_flows: dict[int, SessionFlow] = {}


async def _discard(user_id: int) -> None:
    flow = _flows.pop(user_id, None)
    if not flow:
        return
    task = flow.timeout_task
    if task and task is not asyncio.current_task():
        task.cancel()
    if flow.client:
        try:
            if flow.client.is_connected:
                await flow.client.disconnect()
        except Exception:
            log.exception("Could not close temporary Pyrogram client for user %s", user_id)


async def _expire(user_id: int) -> None:
    try:
        await asyncio.sleep(SESSION_TIMEOUT)
        if user_id in _flows:
            await _discard(user_id)
    except asyncio.CancelledError:
        pass


def _touch(user_id: int, flow: SessionFlow) -> None:
    if flow.timeout_task and not flow.timeout_task.done():
        flow.timeout_task.cancel()
    flow.started_at = time.monotonic()
    flow.timeout_task = asyncio.create_task(_expire(user_id))


def _is_session_flow_input(message: Message) -> bool:
    """Match only non-command private messages for users in an active flow.

    An unfiltered @router.message() handler consumes every otherwise-unmatched
    update in aiogram and prevents /start, /help, and other plugin commands from
    reaching their routers.
    """
    if not message.from_user or message.chat.type != "private":
        return False
    if message.text and message.text.strip().startswith("/"):
        return False
    return message.from_user.id in _flows


async def _delete_sensitive_message(message: Message) -> None:
    # Telegram may reject deletion of an incoming private message; do not rely on it.
    try:
        await message.delete()
    except Exception:
        pass


@router.message(Command("stringsession"))
async def start_session_flow(message: Message) -> None:
    if message.chat.type != "private" or not message.from_user:
        await message.answer("🔐 For account safety, use /stringsession in my private chat.")
        return
    user_id = message.from_user.id
    await _discard(user_id)
    flow = SessionFlow(step="api_id", started_at=time.monotonic())
    _flows[user_id] = flow
    _touch(user_id, flow)
    await message.answer(
        "🔐 <b>Pyrogram v2 String Session Generator</b>\n\n"
        "This creates a user-account session for your own Telegram account. "
        "Use a dedicated assistant account if possible.\n\n"
        "⚠️ You will send your Telegram API hash, login code and possibly your "
        "2-step password to this bot. The bot operator/process can technically "
        "access those messages. Continue only if you trust this bot instance. "
        "Credentials are not written to PostgreSQL or files by this plugin.\n\n"
        "Step 1/4: Send your numeric <code>API_ID</code> from my.telegram.org.\n"
        "Use /cancelstringsession to stop."
    )


@router.message(Command("cancelstringsession"))
async def cancel_session_flow(message: Message) -> None:
    if message.from_user:
        await _discard(message.from_user.id)
    await message.answer("Session generation cancelled. Temporary client closed.")


@router.message(_is_session_flow_input)
async def session_flow_input(message: Message) -> None:
    # The filter guarantees an active private-chat flow for this user.
    user_id = message.from_user.id
    flow = _flows[user_id]
    if not message.text:
        await message.answer("Please send text for this step, or /cancelstringsession.")
        return
    value = message.text.strip()
    _touch(user_id, flow)

    try:
        if flow.step == "api_id":
            try:
                api_id = int(value)
                if api_id <= 0:
                    raise ValueError
            except ValueError:
                await message.answer("❌ API_ID must be a positive number. Try again.")
                return
            flow.api_id = api_id
            flow.step = "api_hash"
            await _delete_sensitive_message(message)
            await message.answer("Step 2/4: Send your Telegram <code>API_HASH</code>.")
            return

        if flow.step == "api_hash":
            if len(value) < 20:
                await message.answer("❌ That API_HASH looks too short. Please check and send it again.")
                return
            flow.api_hash = value
            flow.step = "phone"
            await _delete_sensitive_message(message)
            await message.answer("Step 3/4: Send the phone number of the account, including country code (example: +91XXXXXXXXXX).")
            return

        if flow.step == "phone":
            phone = value.replace(" ", "").replace("-", "")
            if not phone.startswith("+") or not phone[1:].isdigit():
                await message.answer("❌ Use international format, for example +91XXXXXXXXXX.")
                return
            flow.phone = phone
            client = Client(
                name=f"ss_string_{user_id}",
                api_id=flow.api_id,
                api_hash=flow.api_hash,
                in_memory=True,
                no_updates=True,
            )
            flow.client = client
            await client.connect()
            sent_code = await client.send_code(phone)
            flow.phone_code_hash = sent_code.phone_code_hash
            flow.step = "code"
            await _delete_sensitive_message(message)
            await message.answer(
                "A Telegram login code has been requested. Step 4/4: Send the code here. "
                "Do not share it with anyone else."
            )
            return

        if flow.step == "code":
            code = value.replace(" ", "")
            await _delete_sensitive_message(message)
            try:
                await flow.client.sign_in(
                    phone_number=flow.phone,
                    phone_code_hash=flow.phone_code_hash,
                    phone_code=code,
                )
            except SessionPasswordNeeded:
                flow.step = "password"
                await message.answer("🔒 Two-Step Verification is enabled. Send your Telegram 2-step verification password.")
                return
            await _deliver_session(message, user_id, flow)
            return

        if flow.step == "password":
            password = value
            await _delete_sensitive_message(message)
            await flow.client.check_password(password)
            await _deliver_session(message, user_id, flow)
            return

    except Exception as exc:
        # Exception text is deliberately not logged; some library errors can include user input.
        log.warning("String session flow failed for user %s (%s)", user_id, type(exc).__name__)
        await _discard(user_id)
        await message.answer(
            f"❌ Login failed (<code>{escape(type(exc).__name__)}</code>). "
            "Start again with /stringsession. Check API details, phone number and login code."
        )


async def _deliver_session(message: Message, user_id: int, flow: SessionFlow) -> None:
    session_string = await flow.client.export_session_string()
    await _discard(user_id)
    await message.answer(
        "✅ <b>Pyrogram v2 session generated successfully.</b>\n\n"
        "Copy the value below into Railway → SatanSlave service → Variables → "
        "<code>STRING_SESSION</code>, then redeploy.\n\n"
        "<b>Never share or post this string.</b> Anyone with it may access the Telegram account."
    )
    await message.answer(f"<code>{escape(session_string)}</code>")
    # Drop the local reference as soon as the private delivery is queued.
    session_string = ""


def register_string_session() -> Router:
    return router
