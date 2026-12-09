"""Inactive-member activity tracking and warning plugin."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from html import escape
from typing import Any

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from satanslave.plugins.access import is_builtin_privileged
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

log = logging.getLogger(__name__)
router = Router(name="inactive-members")
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
INACTIVE_AFTER = timedelta(days=7)
SCAN_INTERVAL_SECONDS = 6 * 60 * 60


async def setup_inactive_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS inactive_member_activity (
            chat_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            first_name TEXT NOT NULL DEFAULT '',
            username TEXT,
            last_message_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_warned_at TIMESTAMPTZ,
            PRIMARY KEY(chat_id, user_id)
        )
    """)
    await pool.execute("""
        CREATE INDEX IF NOT EXISTS idx_inactive_member_activity_scan
        ON inactive_member_activity(chat_id, last_message_at)
    """)
    await pool.execute("""
        CREATE INDEX IF NOT EXISTS idx_inactive_pending_scan
        ON inactive_member_activity(chat_id, last_message_at)
        WHERE last_warned_at IS NULL
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS inactive_member_settings (
            chat_id BIGINT PRIMARY KEY,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


class InactiveActivityMiddleware(BaseMiddleware):
    """Track ordinary activity and seed records for newly joined members."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        if event.chat.type in GROUP_TYPES:
            try:
                if event.from_user and not event.from_user.is_bot:
                    await self.pool.execute(
                        """INSERT INTO inactive_member_activity
                           (chat_id,user_id,first_name,username,last_message_at,last_warned_at)
                           VALUES($1,$2,$3,$4,NOW(),NULL)
                           ON CONFLICT(chat_id,user_id) DO UPDATE SET
                           first_name=EXCLUDED.first_name, username=EXCLUDED.username,
                           last_message_at=NOW(), last_warned_at=NULL""",
                        event.chat.id, event.from_user.id,
                        event.from_user.full_name, event.from_user.username,
                    )
                if event.left_chat_member and not event.left_chat_member.is_bot:
                    await self.pool.execute(
                        "DELETE FROM inactive_member_activity WHERE chat_id=$1 AND user_id=$2",
                        event.chat.id, event.left_chat_member.id,
                    )
                for member in event.new_chat_members or []:
                    if not member.is_bot:
                        await self.pool.execute(
                            """INSERT INTO inactive_member_activity
                               (chat_id,user_id,first_name,username,last_message_at,last_warned_at)
                               VALUES($1,$2,$3,$4,NOW(),NULL)
                               ON CONFLICT(chat_id,user_id) DO NOTHING""",
                            event.chat.id, member.id, member.full_name, member.username,
                        )
            except Exception:
                log.exception("Could not track inactive-member activity in chat %s", event.chat.id)
        return await handler(event, data)


async def _is_admin(message: Message) -> bool:
    if not message.from_user:
        return False
    if is_builtin_privileged(message.from_user.id):
        return True
    try:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        return member.status in {ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR}
    except Exception:
        return False


@router.message(Command("inactive"))
async def inactive_command(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type not in GROUP_TYPES:
        await message.reply("Use this command inside a group.")
        return
    if not await _is_admin(message):
        await message.reply("⛔ Only group admins can configure inactive-member warnings.")
        return
    parts = (message.text or "").split(maxsplit=1)
    action = parts[1].strip().lower() if len(parts) > 1 else "status"
    if action in {"on", "enable"}:
        await db_pool.execute(
            """INSERT INTO inactive_member_settings(chat_id,enabled) VALUES($1,TRUE)
               ON CONFLICT(chat_id) DO UPDATE SET enabled=TRUE,updated_at=NOW()""",
            message.chat.id,
        )
        await message.reply("✅ Inactive-member warnings are enabled. Members with no messages for more than 7 days will be warned.")
    elif action in {"off", "disable"}:
        await db_pool.execute(
            """INSERT INTO inactive_member_settings(chat_id,enabled) VALUES($1,FALSE)
               ON CONFLICT(chat_id) DO UPDATE SET enabled=FALSE,updated_at=NOW()""",
            message.chat.id,
        )
        await message.reply("🔕 Inactive-member warnings are disabled for this group.")
    elif action == "status":
        enabled = await db_pool.fetchval(
            "SELECT enabled FROM inactive_member_settings WHERE chat_id=$1", message.chat.id
        )
        if enabled is None:
            enabled = True
        await message.reply(
            f"📊 <b>Inactive Warning Status</b>\n"
            f"Status: {'🟢 Enabled' if enabled else '🔴 Disabled'}\n"
            "Inactivity threshold: <b>More than 7 days</b>\n"
            "Admins and bots: <b>Excluded</b>"
        )
    elif action == "report":
        rows = await db_pool.fetch(
            """SELECT user_id,first_name,username,last_message_at
               FROM inactive_member_activity
               WHERE chat_id=$1 AND last_message_at < NOW() - INTERVAL '7 days'
                 AND last_warned_at IS NULL
               ORDER BY last_message_at ASC LIMIT 50""",
            message.chat.id,
        )
        if not rows:
            await message.reply("✅ No unreported inactive members found.")
            return
        lines = ["📋 <b>Inactive Members Report</b>"]
        for row in rows:
            name = escape(row["first_name"] or "Member")
            user_id = int(row["user_id"])
            lines.append(f"• <a href=\"tg://user?id={user_id}\">{name}</a> — <code>{user_id}</code>")
        await message.reply("\n".join(lines))
    else:
        await message.reply("Usage: /inactive on | off | status | report")


async def scan_inactive_members(bot, pool: asyncpg.Pool) -> None:
    groups = await pool.fetch(
        """SELECT a.chat_id FROM inactive_member_activity a
           LEFT JOIN inactive_member_settings s ON s.chat_id=a.chat_id
           GROUP BY a.chat_id,s.enabled HAVING COALESCE(s.enabled,TRUE)=TRUE"""
    )
    for group in groups:
        chat_id = int(group["chat_id"])
        rows = await pool.fetch(
            """SELECT user_id,first_name,last_message_at FROM inactive_member_activity
               WHERE chat_id=$1 AND last_message_at < NOW() - INTERVAL '7 days'
                 AND last_warned_at IS NULL
               ORDER BY last_message_at ASC LIMIT 50""",
            chat_id,
        )
        warned: list[str] = []
        for row in rows:
            user_id = int(row["user_id"])
            try:
                member = await bot.get_chat_member(chat_id, user_id)
                if member.status in {ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR}:
                    continue
                if member.status not in {ChatMemberStatus.MEMBER, ChatMemberStatus.RESTRICTED} or (
                    member.status == ChatMemberStatus.RESTRICTED and not getattr(member, "is_member", False)
                ):
                    await pool.execute(
                        "DELETE FROM inactive_member_activity WHERE chat_id=$1 AND user_id=$2",
                        chat_id, user_id,
                    )
                    continue
                name = escape(row["first_name"] or "Member")
                await bot.send_message(
                    chat_id,
                    f"⚠️ <b>INACTIVITY WARNING</b>\n\n"
                    f"<a href=\"tg://user?id={user_id}\">{name}</a>, you have not sent a message here for more than 7 days. "
                    "Please participate in the group to stay active. ❤️",
                    disable_notification=True,
                )
                await pool.execute(
                    "UPDATE inactive_member_activity SET last_warned_at=NOW() WHERE chat_id=$1 AND user_id=$2",
                    chat_id, user_id,
                )
                warned.append(f"• <a href=\"tg://user?id={user_id}\">{name}</a> (<code>{user_id}</code>)")
            except Exception:
                log.exception("Inactive-member scan failed for user %s in chat %s", user_id, chat_id)
        if warned:
            try:
                await bot.send_message(
                    chat_id,
                    "🛡️ <b>ADMIN INACTIVITY REPORT</b>\n\n"
                    f"Warnings sent to {len(warned)} inactive member(s):\n" + "\n".join(warned),
                    disable_notification=True,
                )
            except Exception:
                log.exception("Could not send inactive-member admin report to chat %s", chat_id)


async def inactive_scan_loop(bot, pool: asyncpg.Pool) -> None:
    while True:
        try:
            await scan_inactive_members(bot, pool)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Inactive-member scheduled scan failed")
        await asyncio.sleep(SCAN_INTERVAL_SECONDS)


def register_inactive(pool: asyncpg.Pool) -> Router:
    router.message.middleware(PoolMiddleware(pool))
    return router


class PoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        data["db_pool"] = self.pool
        return await handler(event, data)
