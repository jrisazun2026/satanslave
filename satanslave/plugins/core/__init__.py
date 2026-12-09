"""Core Telegram utilities: IDs, user info, pinning and message reports."""
from __future__ import annotations

import logging
import os
import re
import time
from html import escape
from typing import Any

from aiogram import Router
from aiogram.enums import ChatMemberStatus, ChatType
from satanslave.plugins.access import is_builtin_privileged
from satanslave.config import Settings
from aiogram.filters import Command
from aiogram.types import Message

log = logging.getLogger(__name__)
router = Router(name="core")
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}


def _command_args(message: Message) -> str:
    raw = message.text or message.caption or ""
    return raw.partition(" ")[2].strip()


def _entity_target(message: Message) -> tuple[int | None, str | None]:
    text = message.text or ""
    entities = message.entities or []
    for entity in entities:
        if entity.type == "text_mention" and entity.user:
            return entity.user.id, None
        if entity.type == "mention":
            encoded = text.encode("utf-16-le")
            username = encoded[entity.offset * 2:(entity.offset + entity.length) * 2].decode("utf-16-le")
            return None, username
    return None, None


async def _resolve_user(message: Message, value: str | None = None) -> tuple[Any | None, str | None]:
    if message.reply_to_message:
        replied = message.reply_to_message
        if replied.from_user:
            return replied.from_user, None
        if replied.sender_chat:
            return None, f"That reply was sent on behalf of chat <code>{replied.sender_chat.id}</code>."
    if value:
        value = value.strip().lstrip("@")
        if value.isdigit():
            try:
                return await message.bot.get_chat(int(value)), None
            except Exception as exc:
                return None, f"Telegram could not access user ID <code>{escape(value)}</code>. They may not be known to this bot. ({escape(str(exc)[:180])})"
        try:
            return await message.bot.get_chat("@" + value), None
        except Exception as exc:
            return None, f"Could not resolve <code>@{escape(value)}</code>. Check the username and whether Telegram allows this bot to access it. ({escape(str(exc)[:180])})"
    user_id, username = _entity_target(message)
    if user_id:
        try:
            return await message.bot.get_chat(user_id), None
        except Exception:
            return None, f"User ID: <code>{user_id}</code> (profile details are not accessible to the bot)."
    if username:
        try:
            return await message.bot.get_chat(username), None
        except Exception as exc:
            return None, f"Could not resolve {escape(username)}. ({escape(str(exc)[:180])})"
    if message.from_user:
        return message.from_user, None
    return None, "Reply to a user's message or provide a username / user ID."


def _user_card(user: Any) -> str:
    first = escape(getattr(user, "first_name", "") or "")
    last = escape(getattr(user, "last_name", "") or "")
    name = (first + " " + last).strip() or "Unknown"
    username = getattr(user, "username", None)
    lines = [
        "👤 <b>User Information</b>",
        f"🆔 ID: <code>{user.id}</code>",
        f"📛 Name: {name}",
        f"🔗 Username: @{escape(username)}" if username else "🔗 Username: Not set",
        f"🤖 Bot account: {'Yes' if getattr(user, 'is_bot', None) is True else 'No' if getattr(user, 'is_bot', None) is False else 'Not available'}",
    ]
    language = getattr(user, "language_code", None)
    if language:
        lines.append(f"🌐 Language: <code>{escape(language)}</code>")
    return "\n".join(lines)


async def _pin_permission(message: Message) -> bool:
    if message.chat.type not in GROUP_TYPES | {ChatType.CHANNEL}:
        await message.reply("❌ Pin commands can only be used in a group or channel.")
        return False
    if not message.from_user:
        return False
    privileged = is_builtin_privileged(message.from_user.id)
    try:
        actor = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        bot_member = await message.bot.get_chat_member(message.chat.id, (await message.bot.me()).id)
    except Exception:
        await message.reply("❌ Could not verify administrator permissions.")
        return False
    actor_creator = actor.status == ChatMemberStatus.CREATOR
    actor_admin = actor.status == ChatMemberStatus.ADMINISTRATOR
    bot_creator = bot_member.status == ChatMemberStatus.CREATOR
    bot_admin = bot_member.status == ChatMemberStatus.ADMINISTRATOR
    if not (privileged or actor_creator or (actor_admin and (
        getattr(actor, "can_pin_messages", False) or getattr(actor, "can_edit_messages", False)
    ))):
        await message.reply("⛔ You need permission to pin messages.")
        return False
    if not (bot_creator or (bot_admin and (
        getattr(bot_member, "can_pin_messages", False) or getattr(bot_member, "can_edit_messages", False)
    ))):
        await message.reply("❌ I need permission to pin messages.")
        return False
    return True


@router.message(Command("id"))
async def id_handler(message: Message) -> None:
    args = _command_args(message)
    if message.reply_to_message:
        replied = message.reply_to_message
        if replied.from_user:
            await message.reply(
                f"👤 <b>User ID:</b> <code>{replied.from_user.id}</code>\n"
                f"💬 <b>Current chat ID:</b> <code>{message.chat.id}</code>"
            )
            return
        if replied.sender_chat:
            chat = replied.sender_chat
            await message.reply(
                f"💬 <b>Chat ID:</b> <code>{chat.id}</code>\n"
                f"📛 <b>Title:</b> {escape(chat.title or 'Unknown')}\n"
                f"🏷 <b>Type:</b> <code>{chat.type}</code>"
            )
            return
    if args:
        target_id, target_username = _entity_target(message)
        value = args.split()[0]
        if target_id:
            await message.reply(f"👤 <b>User ID:</b> <code>{target_id}</code>")
            return
        if target_username and value.startswith("@"):
            value = target_username
        try:
            lookup = int(value) if value.lstrip("-").isdigit() else (value if value.startswith("@") else "@" + value)
            chat = await message.bot.get_chat(lookup)
            title = getattr(chat, "title", None) or " ".join(filter(None, [
                getattr(chat, "first_name", None), getattr(chat, "last_name", None)
            ])) or "Unknown"
            await message.reply(
                f"🆔 <b>ID:</b> <code>{chat.id}</code>\n"
                f"📛 <b>Name:</b> {escape(title)}\n"
                f"🏷 <b>Type:</b> <code>{chat.type}</code>"
            )
        except Exception as exc:
            await message.reply(f"❌ Could not resolve that user/chat. <code>{escape(str(exc)[:200])}</code>")
        return
    await message.reply(
        f"💬 <b>Chat ID:</b> <code>{message.chat.id}</code>\n"
        f"📛 <b>Title:</b> {escape(message.chat.title or 'Private Chat')}\n"
        f"🏷 <b>Type:</b> <code>{message.chat.type}</code>"
    )


@router.message(Command("info"))
async def info_handler(message: Message) -> None:
    args = _command_args(message)
    value = args.split()[0] if args else None
    user, error = await _resolve_user(message, value)
    if user is None:
        await message.reply(error or "Could not get user information.")
        return
    target_type = getattr(user, "type", None)
    if target_type is not None and target_type != ChatType.PRIVATE:
        await message.reply("This target is a group or channel, not a user. Use /id to get its ID.")
        return
    output = _user_card(user)
    if message.chat.type in GROUP_TYPES:
        try:
            member = await message.bot.get_chat_member(message.chat.id, user.id)
            output += f"\n👥 Group status: <code>{member.status}</code>"
        except Exception:
            output += "\n👥 Group status: Not available"
    await message.reply(output)


@router.message(Command("pin"))
async def pin_handler(message: Message) -> None:
    if not message.reply_to_message:
        await message.reply("Reply to the message you want to pin, then send /pin.")
        return
    if not await _pin_permission(message):
        return
    try:
        await message.bot.pin_chat_message(
            chat_id=message.chat.id,
            message_id=message.reply_to_message.message_id,
            disable_notification=True,
        )
        await message.reply("📌 Message pinned.")
    except Exception as exc:
        await message.reply(f"❌ Pin failed: <code>{escape(str(exc)[:220])}</code>")


@router.message(Command("unpin"))
async def unpin_handler(message: Message) -> None:
    if not await _pin_permission(message):
        return
    try:
        if message.reply_to_message:
            await message.bot.unpin_chat_message(
                chat_id=message.chat.id,
                message_id=message.reply_to_message.message_id,
            )
            await message.reply("📍 Replied message unpinned.")
        else:
            await message.bot.unpin_all_chat_messages(chat_id=message.chat.id)
            await message.reply("📍 All pinned messages were unpinned.")
    except Exception as exc:
        await message.reply(f"❌ Unpin failed: <code>{escape(str(exc)[:220])}</code>")


@router.message(Command("report"))
async def report_handler(message: Message) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.reply("Use /report by replying to a message in a group.")
        return
    target = message.reply_to_message
    if not target:
        await message.reply("Reply to the message you want to report, then send /report [reason].")
        return
    if message.from_user and target.from_user and message.from_user.id == target.from_user.id:
        await message.reply("You cannot report your own message.")
        return

    reason = _command_args(message) or "No reason provided"
    reporter = message.from_user
    reporter_text = (
        f"<a href=\"tg://user?id={reporter.id}\">{escape(reporter.full_name)}</a> "
        f"(<code>{reporter.id}</code>)"
        if reporter else "Unknown reporter"
    )
    target_user = target.from_user
    target_text = (
        f"<a href=\"tg://user?id={target_user.id}\">{escape(target_user.full_name)}</a> "
        f"(<code>{target_user.id}</code>)"
        if target_user else "Unknown / channel sender"
    )
    report_text = (
        "🚨 <b>Message Report</b>\n"
        f"🏠 Chat: {escape(message.chat.title or 'Group')} (<code>{message.chat.id}</code>)\n"
        f"👤 Reported user: {target_text}\n"
        f"🧑‍⚖️ Reported by: {reporter_text}\n"
        f"📝 Reason: {escape(reason[:500])}\n"
        f"🔗 Message ID: <code>{target.message_id}</code>"
    )
    report_chat_id = os.getenv("REPORT_CHAT_ID", "").strip()
    try:
        if report_chat_id:
            destination = int(report_chat_id)
            await message.bot.send_message(destination, report_text)
            await message.bot.copy_message(
                chat_id=destination,
                from_chat_id=message.chat.id,
                message_id=target.message_id,
            )
            await message.reply("✅ Report sent to the configured admin report chat. Thank you.")
            return

        admins = await message.bot.get_chat_administrators(message.chat.id)
        mentions = []
        for admin in admins:
            user = admin.user
            if user.is_bot:
                continue
            mentions.append(f'<a href="tg://user?id={user.id}">{escape(user.full_name)}</a>')
        audience = ", ".join(mentions[:20]) or "Group admins"
        alert = await message.bot.send_message(
            message.chat.id,
            report_text + f"\n\n🔔 Admins: {audience}",
            disable_web_page_preview=True,
        )
        await message.bot.copy_message(
            chat_id=message.chat.id,
            from_chat_id=message.chat.id,
            message_id=target.message_id,
            reply_to_message_id=alert.message_id,
        )
        await message.reply("✅ Report and reported message forwarded to the group administrators.")
    except Exception as exc:
        log.exception("Could not deliver report for message %s in chat %s", target.message_id, message.chat.id)
        await message.reply(
            "❌ I couldn't deliver the report. Set REPORT_CHAT_ID to an admin log group/channel "
            "where I can send messages, or ensure I can post in this group."
        )


@router.message(Command("ping"))
async def ping_handler(message: Message, settings: Settings) -> None:
    started = time.perf_counter()
    if settings.ping_image_url:
        try:
            sent = await message.answer_photo(
                settings.ping_image_url,
                caption="🏓 <b>Pong!</b>\n⚡ Checking response speed...",
            )
            elapsed = (time.perf_counter() - started) * 1000
            await sent.edit_caption(caption=f"🏓 <b>Pong!</b>\n⚡ Response time: <code>{elapsed:.0f} ms</code>")
            return
        except Exception:
            pass
    elapsed = (time.perf_counter() - started) * 1000
    await message.reply(f"🏓 <b>Pong!</b>\n⚡ Response time: <code>{elapsed:.0f} ms</code>")


def register_core(settings: Settings) -> Router:
    router.message.middleware(lambda handler, event, data: handler(event, {**data, "settings": settings}))
    return router
