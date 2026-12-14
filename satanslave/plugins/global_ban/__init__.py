"""Global ban registry; screenshot evidence is optional."""
from __future__ import annotations

import logging
import os
import os
import re
from html import escape
from typing import Any

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from satanslave.plugins.access import has_access
from satanslave.plugins.logs import send_log, user_link

log = logging.getLogger(__name__)
router = Router(name="global-ban")
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}


async def setup_global_ban_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS global_bans (
            user_id BIGINT PRIMARY KEY,
            reason TEXT NOT NULL,
            evidence_file_id TEXT NOT NULL,
            evidence_unique_id TEXT,
            banned_by BIGINT NOT NULL,
            banned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            unbanned_by BIGINT,
            unbanned_at TIMESTAMPTZ
        )
    """)
    await pool.execute("ALTER TABLE global_bans ALTER COLUMN evidence_file_id DROP NOT NULL")
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS global_ban_group_actions (
            user_id BIGINT NOT NULL,
            chat_id BIGINT NOT NULL,
            banned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY(user_id, chat_id)
        )
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS global_ban_known_groups (
            chat_id BIGINT PRIMARY KEY,
            title TEXT,
            first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


def _global_admin_ids() -> set[int]:
    values = set()
    for raw in (os.getenv("OWNER_ID", ""), os.getenv("GBAN_ADMINS", "")):
        for item in raw.split(","):
            item = item.strip()
            if item.isdigit():
                values.add(int(item))
    return values


async def _authorized(message: Message, db_pool: asyncpg.Pool) -> bool:
    if not message.from_user:
        return False
    allowed = await has_access(db_pool, message.from_user.id, "gban")
    # Keep the legacy GBAN_ADMINS allow-list working during migration.
    allowed = allowed or message.from_user.id in _global_admin_ids()
    if not allowed:
        await message.reply("⛔ Only the Owner, Kings, Devs or configured legacy Global Ban admins can use this command.")
        return False
    return True


def _command_payload(message: Message) -> str:
    raw = message.text or message.caption or ""
    return raw.partition(" ")[2].strip()


def _evidence(message: Message) -> tuple[str, str | None] | None:
    candidate = message
    if candidate.photo:
        photo = candidate.photo[-1]
        return photo.file_id, photo.file_unique_id
    if candidate.document and (candidate.document.mime_type or "").startswith("image/"):
        return candidate.document.file_id, candidate.document.file_unique_id
    if candidate.reply_to_message:
        replied = candidate.reply_to_message
        if replied.photo:
            photo = replied.photo[-1]
            return photo.file_id, photo.file_unique_id
        if replied.document and (replied.document.mime_type or "").startswith("image/"):
            return replied.document.file_id, replied.document.file_unique_id
    return None


def _parse_gban_args(raw: str) -> tuple[int | None, str]:
    parts = raw.split(maxsplit=1)
    if parts and parts[0].isdigit():
        return int(parts[0]), parts[1].strip() if len(parts) > 1 else ""
    return None, raw.strip()


class GroupRegistryMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        if event.chat.type in GROUP_TYPES:
            try:
                await self.pool.execute(
                    """INSERT INTO global_ban_known_groups(chat_id,title)
                       VALUES($1,$2) ON CONFLICT(chat_id) DO NOTHING""",
                    event.chat.id, event.chat.title,
                )
            except Exception:
                log.exception("Could not register group %s for global-ban enforcement", event.chat.id)
        data["db_pool"] = self.pool
        return await handler(event, data)


@router.message(Command("gban"))
async def global_ban(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _authorized(message, db_pool):
        return
    target_id, reason = _parse_gban_args(_command_payload(message))
    if target_id is None and message.reply_to_message and message.reply_to_message.from_user:
        target_id = message.reply_to_message.from_user.id
    evidence = _evidence(message)
    if not target_id:
        await message.reply(
            "Usage: reply to the target user's message with /gban REASON, "
            "or send /gban USER_ID REASON. Screenshot evidence is optional."
        )
        return
    if not reason:
        await message.reply("❌ A reason is mandatory. Add the reason after /gban.")
        return
    if len(reason) > 700:
        await message.reply("❌ Please keep the reason under 700 characters.")
        return
    if target_id == message.from_user.id:
        await message.reply("❌ You cannot Global Ban yourself.")
        return
    try:
        bot_id = (await message.bot.me()).id
        if target_id == bot_id:
            await message.reply("❌ The bot itself cannot be Global Banned.")
            return
    except Exception:
        pass

    file_id, file_unique_id = evidence if evidence else (None, None)
    await db_pool.execute(
        """INSERT INTO global_bans(user_id,reason,evidence_file_id,evidence_unique_id,banned_by,is_active,banned_at,unbanned_by,unbanned_at)
           VALUES($1,$2,$3,$4,$5,TRUE,NOW(),NULL,NULL)
           ON CONFLICT(user_id) DO UPDATE SET reason=EXCLUDED.reason,
           evidence_file_id=EXCLUDED.evidence_file_id,evidence_unique_id=EXCLUDED.evidence_unique_id,
           banned_by=EXCLUDED.banned_by,banned_at=NOW(),is_active=TRUE,unbanned_by=NULL,unbanned_at=NULL""",
        target_id, reason, file_id, file_unique_id, message.from_user.id,
    )

    rows = await db_pool.fetch("SELECT chat_id,title FROM global_ban_known_groups")
    success = 0
    failed = 0
    for row in rows:
        chat_id = int(row["chat_id"])
        try:
            member = await message.bot.get_chat_member(chat_id, target_id)
            if member.status == ChatMemberStatus.KICKED:
                continue
            await message.bot.ban_chat_member(chat_id, target_id)
            await db_pool.execute(
                "INSERT INTO global_ban_group_actions(user_id,chat_id) VALUES($1,$2) ON CONFLICT DO NOTHING",
                target_id, chat_id,
            )
            success += 1
        except Exception as exc:
            failed += 1
            log.warning("Global ban could not ban user %s in group %s: %s", target_id, chat_id, exc)

    target_user = message.reply_to_message.from_user if message.reply_to_message else None
    await send_log(
        message.bot,
        "🌐 <b>GLOBAL BAN</b>\n\n"
        f"👤 User: {user_link(target_user) if target_user else f'<code>{target_id}</code>'}\n"
        f"👮 Banned by: {user_link(message.from_user)}\n"
        f"📝 Reason: {escape(reason)}\n"
        f"📸 Screenshot evidence: {'saved' if file_id else 'not attached'}\n"
        f"✅ Groups banned: {success} | ⚠️ Failed: {failed}",
    )
    confirmation = (
        "🌐 <b>GLOBAL BAN REGISTERED</b>\n\n"
        f"👤 User ID: <code>{target_id}</code>\n"
        f"📝 Reason: {escape(reason)}\n"
        f"📸 Screenshot evidence: saved\n"
        f"✅ Banned in known groups: <b>{success}</b>\n"
        f"⚠️ Could not ban / no permission: <b>{failed}</b>\n\n"
        "The active Global Ban record will also be checked when this user joins a group where the bot is present."
    )
    ban_image = os.getenv("BAN_IMAGE_URL", "").strip()
    if ban_image:
        try:
            await message.reply_photo(ban_image, caption=confirmation)
        except Exception:
            await message.reply(confirmation)
    else:
        await message.reply(confirmation)


@router.message(Command("ungban"))
async def global_unban(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _authorized(message, db_pool):
        return
    raw = _command_payload(message)
    match = re.match(r"^(\\d+)(?:\\s|$)", raw)
    if not match:
        await message.reply("Usage: /ungban USER_ID")
        return
    user_id = int(match.group(1))
    active = await db_pool.fetchval(
        "SELECT is_active FROM global_bans WHERE user_id=$1", user_id
    )
    if not active:
        await message.reply("ℹ️ This user does not have an active Global Ban.")
        return

    rows = await db_pool.fetch("SELECT chat_id FROM global_ban_group_actions WHERE user_id=$1", user_id)
    success = 0
    failed = 0
    for row in rows:
        chat_id = int(row["chat_id"])
        try:
            await message.bot.unban_chat_member(chat_id, user_id, only_if_banned=True)
            success += 1
            await db_pool.execute(
                "DELETE FROM global_ban_group_actions WHERE user_id=$1 AND chat_id=$2",
                user_id, chat_id,
            )
        except Exception as exc:
            failed += 1
            log.warning("Global unban could not unban user %s in group %s: %s", user_id, chat_id, exc)

    if failed == 0:
        await db_pool.execute(
            "UPDATE global_bans SET is_active=FALSE,unbanned_by=$2,unbanned_at=NOW() WHERE user_id=$1",
            user_id, message.from_user.id,
        )
        await send_log(
            message.bot,
            "♻️ <b>GLOBAL UNBAN</b>\n\n"
            f"👤 User ID: <code>{user_id}</code>\n"
            f"👮 Unbanned by: {user_link(message.from_user)}\n"
            f"✅ Groups unbanned: {success}",
        )
        await message.reply(
            "✅ <b>GLOBAL BAN REMOVED</b>\\n"
            f"👤 User ID: <code>{user_id}</code>\\n"
            f"Groups unbanned: {success}\\n"
            "The user is not automatically re-added to any group."
        )
    else:
        await message.reply(
            "⚠️ <b>GLOBAL UNBAN PARTIALLY COMPLETED</b>\\n"
            f"👤 User ID: <code>{user_id}</code>\\n"
            f"Groups unbanned: {success}\\n"
            f"Groups still pending: {failed}\\n"
            "The Global Ban remains active until all recorded group bans can be lifted. Run /ungban again to retry."
        )


@router.message(Command("gbaninfo"))
async def global_ban_info(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _authorized(message, db_pool):
        return
    raw = _command_payload(message)
    match = re.match(r"^(\d+)(?:\s|$)", raw)
    if not match:
        await message.reply("Usage: /gbaninfo USER_ID")
        return
    row = await db_pool.fetchrow(
        "SELECT user_id,reason,banned_by,banned_at,is_active,evidence_file_id FROM global_bans WHERE user_id=$1",
        int(match.group(1)),
    )
    if not row:
        await message.reply("No Global Ban record found for this user.")
        return
    status = "ACTIVE" if row["is_active"] else "REVOKED"
    caption = (
        f"🌐 <b>GLOBAL BAN RECORD — {status}</b>\\n"
        f"👤 User: <code>{row['user_id']}</code>\\n"
        f"📝 Reason: {escape(row['reason'])}\\n"
        f"👮 Action by: <code>{row['banned_by']}</code>\\n"
        f"🕒 At: {row['banned_at']:%Y-%m-%d %H:%M UTC}\\n"
        f"📸 Evidence: {'attached' if row['evidence_file_id'] else 'not attached'}"
    )
    if row["evidence_file_id"]:
        await message.reply_photo(row["evidence_file_id"], caption=caption)
    else:
        await message.reply(caption)


@router.message(F.chat.type.in_(GROUP_TYPES), F.new_chat_members)
async def enforce_global_ban_on_join(message: Message, db_pool: asyncpg.Pool) -> None:
    for member in message.new_chat_members:
        row = await db_pool.fetchrow(
            "SELECT reason FROM global_bans WHERE user_id=$1 AND is_active=TRUE",
            member.id,
        )
        if not row:
            continue
        try:
            await message.bot.ban_chat_member(message.chat.id, member.id)
            await db_pool.execute(
                "INSERT INTO global_ban_group_actions(user_id,chat_id) VALUES($1,$2) ON CONFLICT DO NOTHING",
                member.id, message.chat.id,
            )
            log.info("Enforced Global Ban for user %s in group %s", member.id, message.chat.id)
        except Exception:
            log.exception("Could not enforce Global Ban for user %s in group %s", member.id, message.chat.id)


def register_global_ban(pool: asyncpg.Pool) -> Router:
    router.message.outer_middleware(GroupRegistryMiddleware(pool))
    return router
