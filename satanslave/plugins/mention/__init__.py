"""Group member mention plugin."""
from __future__ import annotations

import asyncio
import logging
from html import escape
from typing import Iterable

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

log = logging.getLogger(__name__)
router = Router(name="mention")
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
MENTION_BATCH_MAX_CHARS = 3200
SEND_DELAY_SECONDS = 3.2
_active_mentions: dict[int, asyncio.Task] = {}


async def _is_admin(message: Message) -> bool:
    if not message.from_user:
        return False
    try:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        return member.status in {ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR}
    except Exception:
        return False


def _mention(user_id: int, name: str, hidden: bool) -> str:
    label = "&#8203;" if hidden else escape(name or "Member")
    return f'<a href="tg://user?id={user_id}">{label}</a>'


def _chunks(items: list[str], max_chars: int) -> Iterable[list[str]]:
    batch: list[str] = []
    length = 0
    for item in items:
        extra = len(item) + (1 if batch else 0)
        if batch and length + extra > max_chars:
            yield batch
            batch = []
            length = 0
            extra = len(item)
        batch.append(item)
        length += extra
    if batch:
        yield batch


async def setup_mention_database(pool: asyncpg.Pool) -> None:
    # Member records are populated by the existing InactiveActivityMiddleware.
    # Keep this check explicit so a missing startup dependency fails early.
    exists = await pool.fetchval(
        "SELECT to_regclass('public.inactive_member_activity') IS NOT NULL"
    )
    if not exists:
        raise RuntimeError("MENTION requires the inactive_member_activity table")


async def _start_all_mentions(
    message: Message,
    db_pool: asyncpg.Pool,
    tagged_text: str = "",
) -> None:
    """Start an uncapped mention run for every tracked human member."""
    if not await _is_admin(message):
        await message.reply("⛔ Only group administrators can start mention activity.")
        return

    old_task = _active_mentions.get(message.chat.id)
    if old_task and not old_task.done():
        await message.reply("⚠️ A mention activity is already running. Use /mention stop first.")
        return

    rows = await db_pool.fetch(
        """SELECT user_id, first_name FROM inactive_member_activity
           WHERE chat_id=$1 ORDER BY first_name, user_id""",
        message.chat.id,
    )
    # The activity roster is populated only for human accounts. There is no
    # arbitrary member-count cap; message-size and pacing limits are handled
    # by _send_mentions.
    users_by_id = {
        int(row["user_id"]): (int(row["user_id"]), row["first_name"] or "Member")
        for row in rows
    }
    # Add every current human administrator (including the group owner), even
    # if the bot has not yet observed their messages or join event.
    try:
        admins = await message.bot.get_chat_administrators(message.chat.id)
        for admin in admins:
            if not admin.user.is_bot:
                users_by_id[admin.user.id] = (admin.user.id, admin.user.full_name or "Member")
    except Exception:
        log.exception("Could not fetch administrators for all-mentions in chat %s", message.chat.id)
    users = sorted(users_by_id.values(), key=lambda item: (item[1].casefold(), item[0]))
    if not users:
        await message.reply(
            "No members are recorded yet. I can mention members after the bot has observed their messages "
            "or their join events."
        )
        return

    tagged_text = tagged_text[:500]
    await message.reply(f"📣 Starting mention activity for {len(users)} recorded human member(s)…")
    task = asyncio.create_task(_send_mentions(message, users, tagged_text, False))
    _active_mentions[message.chat.id] = task


@router.message(Command("all"))
async def all_command(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.reply("Use /all inside a group.")
        return
    parts = (message.text or "").split(maxsplit=1)
    await _start_all_mentions(message, db_pool, parts[1] if len(parts) > 1 else "")


async def _start_admin_mentions(message: Message, tagged_text: str = "") -> None:
    if not await _is_admin(message):
        await message.reply("⛔ Only group administrators can start mention activity.")
        return
    old_task = _active_mentions.get(message.chat.id)
    if old_task and not old_task.done():
        await message.reply("⚠️ A mention activity is already running. Use /mention stop first.")
        return
    try:
        admins = await message.bot.get_chat_administrators(message.chat.id)
        users = [
            (admin.user.id, admin.user.full_name or "Admin")
            for admin in admins if not admin.user.is_bot
        ]
    except Exception:
        log.exception("Could not fetch administrators for chat %s", message.chat.id)
        await message.reply("❌ I couldn't retrieve this group's administrators.")
        return
    if not users:
        await message.reply("No human administrators were found.")
        return
    await message.reply(
        f"📣 Mentioning {len(users)} group administrator(s). "
        "Telegram does not expose reliable live-online status for every admin, so this includes all human admins."
    )
    task = asyncio.create_task(_send_mentions(message, users, tagged_text[:500], False))
    _active_mentions[message.chat.id] = task


@router.message(F.text.regexp(r"(?i)^@admin(?:\\s|$)"))
async def admin_tag_handler(message: Message) -> None:
    if message.chat.type not in GROUP_TYPES:
        return
    text = (message.text or "").strip()
    await _start_admin_mentions(message, text[6:].strip())


@router.message(F.text.regexp(r"(?i)^@all(?:\s|$)"))
async def all_tag_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type not in GROUP_TYPES:
        return
    text = (message.text or "").strip()
    tagged_text = text[4:].strip()
    await _start_all_mentions(message, db_pool, tagged_text)


async def _send_mentions(message: Message, users: list[tuple[int, str]], tagged_text: str, hidden: bool) -> None:
    chat_id = message.chat.id
    current = asyncio.current_task()
    try:
        mentions = [_mention(user_id, name, hidden) for user_id, name in users]
        batches = list(_chunks(mentions, MENTION_BATCH_MAX_CHARS))
        for index, batch in enumerate(batches):
            if current and current.cancelling():
                break
            prefix = f"<b>{escape(tagged_text)}</b>\n\n" if index == 0 and tagged_text else ""
            suffix = f"\n\n<i>Members mentioned: {len(users)}</i>" if index == len(batches) - 1 else ""
            await message.bot.send_message(
                chat_id,
                prefix + " ".join(batch) + suffix,
                disable_web_page_preview=True,
            )
            if index < len(batches) - 1:
                await asyncio.sleep(SEND_DELAY_SECONDS)
    except asyncio.CancelledError:
        log.info("Mention activity stopped in chat %s", chat_id)
        raise
    except (TelegramBadRequest, TelegramForbiddenError):
        log.exception("Telegram rejected a mention batch in chat %s", chat_id)
    except Exception:
        log.exception("Mention activity failed in chat %s", chat_id)
    finally:
        if _active_mentions.get(chat_id) is current:
            _active_mentions.pop(chat_id, None)


@router.message(Command("mention"))
async def mention_command(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.reply("Use /mention inside a group.")
        return

    parts = (message.text or "").split(maxsplit=3)
    action = parts[1].lower() if len(parts) > 1 else "help"

    if action == "stop":
        task = _active_mentions.get(message.chat.id)
        if task and not task.done():
            task.cancel()
            await message.reply("🛑 Mention activity stopped.")
        else:
            await message.reply("There is no active mention activity in this group.")
        return

    if not await _is_admin(message):
        await message.reply("⛔ Only group administrators can start mention activity.")
        return

    hidden = False
    tagged_text = ""
    if action == "all":
        if len(parts) >= 3 and parts[2].lower() == "w/o":
            hidden = True
            tagged_text = parts[3] if len(parts) > 3 else ""
        else:
            tagged_text = " ".join(parts[2:]) if len(parts) > 2 else ""
        # Preserve the existing hidden-name option while removing any
        # arbitrary member-count limit.
        if not await _is_admin(message):
            await message.reply("⛔ Only group administrators can start mention activity.")
            return
        old_task = _active_mentions.get(message.chat.id)
        if old_task and not old_task.done():
            await message.reply("⚠️ A mention activity is already running. Use /mention stop first.")
            return
        rows = await db_pool.fetch(
            """SELECT user_id, first_name FROM inactive_member_activity
               WHERE chat_id=$1 ORDER BY first_name, user_id""",
            message.chat.id,
        )
        users = [(int(row["user_id"]), row["first_name"] or "Member") for row in rows]
    elif action == "adm":
        tagged_text = " ".join(parts[2:]) if len(parts) > 2 else ""
        try:
            admins = await message.bot.get_chat_administrators(message.chat.id)
            users = [
                (admin.user.id, admin.user.full_name)
                for admin in admins
                if not admin.user.is_bot
            ]
        except Exception:
            log.exception("Could not fetch administrators for chat %s", message.chat.id)
            await message.reply("❌ I couldn't retrieve this group's administrators.")
            return
    else:
        await message.reply(
            "📣 <b>MENTION commands</b>\n\n"
            "/mention all [message] — mention all tracked human members\n"
            "/all [message] or @all [message] — mention all tracked human members\n"
            "/mention all w/o [message] — mention members with hidden names\n"
            "/mention adm [message] or @admin [message] — mention group administrators\n"
            "/mention stop — stop the running mention activity"
        )
        return

    tagged_text = tagged_text[:500]

    # Do not allow multiple mention jobs to flood the same chat.
    old_task = _active_mentions.get(message.chat.id)
    if old_task and not old_task.done():
        await message.reply("⚠️ A mention activity is already running. Use /mention stop first.")
        return
    if not users:
        await message.reply(
            "No members are recorded yet. I can mention members after the bot has observed their messages "
            "or their join events."
        )
        return

    await message.reply(f"📣 Starting mention activity for {len(users)} member(s)…")
    task = asyncio.create_task(_send_mentions(message, users, tagged_text, hidden))
    _active_mentions[message.chat.id] = task


class MentionPoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler, event, data):
        data["db_pool"] = self.pool
        return await handler(event, data)


def register_mention(pool: asyncpg.Pool) -> Router:
    router.message.middleware(MentionPoolMiddleware(pool))
    return router
