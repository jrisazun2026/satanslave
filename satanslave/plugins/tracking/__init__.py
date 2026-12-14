"""SangMata-style profile change tracking for group members.

Telegram Bot API does not emit profile-change updates. This plugin therefore
compares a sender's visible profile whenever they send a message in a group.
Changes are recorded and announced when next observed; bio/photo history is
not available through the Bot API.
"""
from __future__ import annotations

import logging
from html import escape
from typing import Any

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

from satanslave.plugins.access import owner_ids

log = logging.getLogger(__name__)
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}


async def setup_tracking_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS tracking_profiles (
            chat_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            display_name TEXT NOT NULL DEFAULT '',
            username TEXT,
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS tracking_history (
            id BIGSERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            old_name TEXT NOT NULL DEFAULT '',
            new_name TEXT NOT NULL DEFAULT '',
            old_username TEXT,
            new_username TEXT,
            changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    await pool.execute("""
        CREATE INDEX IF NOT EXISTS tracking_history_member_idx
        ON tracking_history(chat_id, user_id, changed_at DESC)
    """)
    await pool.execute("""
        CREATE INDEX IF NOT EXISTS tracking_history_group_idx
        ON tracking_history(chat_id, changed_at DESC)
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS tracking_settings (
            chat_id BIGINT PRIMARY KEY,
            alerts_enabled BOOLEAN NOT NULL DEFAULT TRUE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


async def _observe_user(pool: asyncpg.Pool, chat_id: int, user: Any) -> dict[str, Any] | None:
    if not user or user.is_bot:
        return None
    new_name = (user.full_name or user.first_name or "Unknown")[:256]
    new_username = user.username
    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.execute("""
                INSERT INTO tracking_profiles(chat_id,user_id,display_name,username)
                VALUES($1,$2,$3,$4)
                ON CONFLICT(chat_id,user_id) DO NOTHING
            """, chat_id, user.id, new_name, new_username)
            previous = await conn.fetchrow("""
                SELECT display_name,username FROM tracking_profiles
                WHERE chat_id=$1 AND user_id=$2 FOR UPDATE
            """, chat_id, user.id)
            old_name = previous["display_name"] or ""
            old_username = previous["username"]
            if old_name == new_name and old_username == new_username:
                await conn.execute("""
                    UPDATE tracking_profiles SET last_seen_at=NOW()
                    WHERE chat_id=$1 AND user_id=$2
                """, chat_id, user.id)
                return None
            await conn.execute("""
                INSERT INTO tracking_history
                    (chat_id,user_id,old_name,new_name,old_username,new_username)
                VALUES($1,$2,$3,$4,$5,$6)
            """, chat_id, user.id, old_name, new_name, old_username, new_username)
            await conn.execute("""
                UPDATE tracking_profiles
                SET display_name=$3,username=$4,last_seen_at=NOW()
                WHERE chat_id=$1 AND user_id=$2
            """, chat_id, user.id, new_name, new_username)
            return {
                "user_id": user.id,
                "old_name": old_name,
                "new_name": new_name,
                "old_username": old_username,
                "new_username": new_username,
            }


def _username(value: str | None) -> str:
    return f"@{escape(value)}" if value else "Not set"


async def _can_use_tracking(message: Message) -> bool:
    """Allow the configured owner or an administrator of this exact group."""
    if not message.from_user:
        return False
    if message.from_user.id in owner_ids():
        return True
    try:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        return member.status in {ChatMemberStatus.CREATOR, ChatMemberStatus.ADMINISTRATOR}
    except Exception:
        # Fail closed if Telegram cannot verify the caller's group role.
        return False


async def _require_tracking_access(message: Message) -> bool:
    if await _can_use_tracking(message):
        return True
    await message.reply("⛔ Tracking commands Owner-നും ഈ ഗ്രൂപ്പിലെ Admins-നും മാത്രമാണ്.")
    return False


class TrackingMiddleware(BaseMiddleware):
    """Observe group message senders and newly joined members."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler, event: Message, data: dict[str, Any]):
        if event.chat.type in GROUP_TYPES:
            try:
                observed = []
                if event.from_user:
                    observed.append(event.from_user)
                observed.extend(event.new_chat_members or [])
                # De-duplicate a user if the same event exposes them twice.
                seen: set[int] = set()
                for user in observed:
                    if not user or user.is_bot or user.id in seen:
                        continue
                    seen.add(user.id)
                    change = await _observe_user(self.pool, event.chat.id, user)
                    if change:
                        alerts = await self.pool.fetchval(
                            "SELECT alerts_enabled FROM tracking_settings WHERE chat_id=$1",
                            event.chat.id,
                        )
                        if alerts is not False:
                            old_user = _username(change["old_username"])
                            new_user = _username(change["new_username"])
                            await event.bot.send_message(
                                event.chat.id,
                                "🕵️ <b>TRACKING — PROFILE CHANGE</b>\n"
                                f"👤 <a href=\"tg://user?id={change['user_id']}\">{escape(change['new_name'])}</a>\n"
                                f"🆔 <code>{change['user_id']}</code>\n"
                                f"📛 Name: {escape(change['old_name'])} → {escape(change['new_name'])}\n"
                                f"🔗 Username: {old_user} → {new_user}",
                                disable_web_page_preview=True,
                            )
            except Exception:
                log.exception("Tracking observation failed in chat %s", event.chat.id)
        return await handler(event, data)


def register_tracking(pool: asyncpg.Pool) -> Router:
    router = Router(name="tracking")

    @router.message(Command("history"))
    async def history(message: Message) -> None:
        if message.chat.type not in GROUP_TYPES:
            await message.reply("Use /history inside a group.")
            return
        if not await _require_tracking_access(message):
            return
        target = message.reply_to_message.from_user if message.reply_to_message else message.from_user
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) > 1 and parts[1].strip().isdigit():
            user_id = int(parts[1].strip())
            try:
                chat = await message.bot.get_chat(user_id)
                display_name = getattr(chat, "full_name", None) or getattr(chat, "first_name", None) or str(user_id)
            except Exception:
                display_name = str(user_id)
        elif target:
            user_id = target.id
            display_name = target.full_name
        else:
            await message.reply("Reply to a member's message or use /history USER_ID.")
            return
        rows = await pool.fetch("""
            SELECT old_name,new_name,old_username,new_username,changed_at
            FROM tracking_history WHERE chat_id=$1 AND user_id=$2
            ORDER BY changed_at DESC LIMIT 20
        """, message.chat.id, user_id)
        if not rows:
            await message.reply(
                f"🕵️ <b>Tracking History</b>\n👤 {escape(display_name)} "
                f"(<code>{user_id}</code>)\n\nNo changes recorded yet. "
                "Tracking starts when the member's profile is observed in a group message."
            )
            return
        lines = [
            "🕵️ <b>TRACKING HISTORY</b>",
            f"👤 {escape(display_name)} · <code>{user_id}</code>",
            "",
        ]
        for row in rows:
            when = row["changed_at"].strftime("%Y-%m-%d %H:%M UTC")
            lines.extend([
                f"🕒 <code>{when}</code>",
                f"📛 {escape(row['old_name'])} → {escape(row['new_name'])}",
                f"🔗 {_username(row['old_username'])} → {_username(row['new_username'])}",
                "",
            ])
        await message.reply("\n".join(lines))

    @router.message(Command("allhistory"))
    async def all_history(message: Message) -> None:
        if message.chat.type not in GROUP_TYPES:
            await message.reply("Use /allhistory inside a group.")
            return
        if not await _require_tracking_access(message):
            return
        rows = await pool.fetch("""
            SELECT user_id,old_name,new_name,old_username,new_username,changed_at
            FROM tracking_history WHERE chat_id=$1
            ORDER BY changed_at DESC LIMIT 20
        """, message.chat.id)
        if not rows:
            await message.reply("🕵️ ഈ ഗ്രൂപ്പിൽ ഇതുവരെ profile changes രേഖപ്പെടുത്തിയിട്ടില്ല.")
            return
        lines = ["🕵️ <b>RECENT TRACKING HISTORY</b>", ""]
        for row in rows:
            when = row["changed_at"].strftime("%d-%m-%Y %H:%M UTC")
            lines.append(
                f"• <a href=\"tg://user?id={row['user_id']}\">{escape(row['new_name'])}</a> "
                f"(<code>{row['user_id']}</code>)\n"
                f"  📛 {escape(row['old_name'])} → {escape(row['new_name'])}\n"
                f"  🔗 {_username(row['old_username'])} → {_username(row['new_username'])}\n"
                f"  🕒 <code>{when}</code>"
            )
        await message.reply("\n\n".join(lines), disable_web_page_preview=True)

    @router.message(Command("tracking"))
    async def tracking_settings(message: Message) -> None:
        if message.chat.type not in GROUP_TYPES:
            await message.reply("Use /tracking inside a group.")
            return
        if not await _require_tracking_access(message):
            return
        parts = (message.text or "").split(maxsplit=1)
        action = parts[1].strip().lower() if len(parts) > 1 else "status"
        if action in {"on", "off"}:
            enabled = action == "on"
            await pool.execute("""
                INSERT INTO tracking_settings(chat_id,alerts_enabled)
                VALUES($1,$2)
                ON CONFLICT(chat_id) DO UPDATE
                SET alerts_enabled=EXCLUDED.alerts_enabled,updated_at=NOW()
            """, message.chat.id, enabled)
            await message.reply(
                "🔔 Tracking change alerts enabled. History collection continues."
                if enabled else
                "🔕 Tracking alerts disabled. History collection continues silently."
            )
            return
        enabled = await pool.fetchval(
            "SELECT alerts_enabled FROM tracking_settings WHERE chat_id=$1",
            message.chat.id,
        )
        await message.reply(
            "🕵️ <b>TRACKING STATUS</b>\n"
            "History collection: <b>Active</b>\n"
            f"Change alerts: <b>{'Enabled' if enabled is not False else 'Disabled'}</b>\n\n"
            "/tracking on — enable alerts (admins)\n"
            "/tracking off — disable alerts (admins)"
        )

    return router
