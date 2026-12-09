"""Group Helper moderation and chat-cleaning plugin."""
from __future__ import annotations

import json
import logging
import os
import re
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any

import asyncpg
from aiogram import Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.filters import Command
from aiogram.types import ChatPermissions, Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from satanslave.plugins.access import has_access, is_builtin_privileged
from html import escape
from satanslave.plugins.logs import send_log, user_link

log = logging.getLogger(__name__)
router = Router(name="group-helper")
EFFECTIVE_CHAT_ID: ContextVar[int | None] = ContextVar("effective_group_chat_id", default=None)


def _chat_id(message: Message) -> int:
    return EFFECTIVE_CHAT_ID.get() or message.chat.id

PERMISSION_FIELDS = (
    "can_send_messages", "can_send_audios", "can_send_documents",
    "can_send_photos", "can_send_videos", "can_send_video_notes",
    "can_send_voice_notes", "can_send_polls", "can_send_other_messages",
    "can_add_web_page_previews", "can_change_info", "can_invite_users",
    "can_pin_messages", "can_manage_topics",
)
MESSAGE_PERMISSION_FIELDS = (
    "can_send_messages", "can_send_audios", "can_send_documents",
    "can_send_photos", "can_send_videos", "can_send_video_notes",
    "can_send_voice_notes", "can_send_polls", "can_send_other_messages",
    "can_add_web_page_previews",
)


def _full_mute_permissions() -> ChatPermissions:
    return ChatPermissions(**{field: False for field in MESSAGE_PERMISSION_FIELDS})


async def _default_chat_permissions(message: Message) -> ChatPermissions:
    chat = await message.bot.get_chat(_chat_id(message))
    defaults = chat.permissions
    if defaults is None:
        return ChatPermissions(can_send_messages=True)
    values = {field: getattr(defaults, field, None) for field in PERMISSION_FIELDS}
    return ChatPermissions(**{key: value for key, value in values.items() if value is not None})
SERVICE_COMMANDS = {"pin", "unpin", "settitle", "setdescription", "setphoto", "setsticker", "link", "invite", "newlink"}


async def setup_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS group_helper_messages (
            chat_id BIGINT NOT NULL, message_id BIGINT NOT NULL,
            command_category TEXT, is_service BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (chat_id, message_id)
        )
    """)
    await pool.execute("""
        CREATE INDEX IF NOT EXISTS idx_group_helper_messages_cleanup
        ON group_helper_messages (chat_id, command_category, is_service, message_id)
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS group_helper_approvals (
            chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL,
            previous_permissions JSONB, was_restricted BOOLEAN NOT NULL DEFAULT FALSE,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (chat_id, user_id)
        )
    """)


def _service_message(message: Message) -> bool:
    return any((
        message.new_chat_members, message.left_chat_member, message.new_chat_title,
        message.new_chat_photo, message.delete_chat_photo, message.group_chat_created,
        message.supergroup_chat_created, message.channel_chat_created,
        message.message_auto_delete_timer_changed, message.pinned_message,
        message.forum_topic_created, message.forum_topic_closed,
        message.forum_topic_reopened, message.forum_topic_edited,
        message.general_forum_topic_hidden, message.general_forum_topic_unhidden,
        message.video_chat_scheduled, message.video_chat_started, message.video_chat_ended,
        message.video_chat_participants_invited, message.write_access_allowed,
        message.proximity_alert_triggered,
    ))


def _command_category(message: Message) -> str | None:
    if not message.text or not message.text.startswith("/"):
        return None
    command = message.text.split(maxsplit=1)[0].split("@", 1)[0][1:].lower()
    if command in {"ban", "unban", "gban"}:
        return "ban"
    if command in {"mute", "unmute", "tmute"}:
        return "mute"
    if command in SERVICE_COMMANDS:
        return "service"
    return "other"


class MessageTrackerMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        if event.chat.type in {ChatType.GROUP, ChatType.SUPERGROUP}:
            category = _command_category(event)
            service = _service_message(event)
            if category or service:
                try:
                    await self.pool.execute(
                        """INSERT INTO group_helper_messages
                           (chat_id, message_id, command_category, is_service)
                           VALUES ($1, $2, $3, $4)
                           ON CONFLICT (chat_id, message_id) DO UPDATE SET
                           command_category=EXCLUDED.command_category,
                           is_service=EXCLUDED.is_service""",
                        event.chat.id, event.message_id, category, service,
                    )
                except Exception:
                    log.exception("Could not track message %s in chat %s", event.message_id, event.chat.id)
        return await handler(event, data)


class PoolInjectionMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        data["db_pool"] = self.pool
        token = None
        if event.chat.type == ChatType.PRIVATE and event.from_user and event.text and event.text.startswith("/"):
            command = event.text.split(maxsplit=1)[0].split("@", 1)[0].lower()
            if command not in {"/connect", "/disconnect", "/mygroups", "/start", "/help"}:
                row = await self.pool.fetchrow(
                    "SELECT chat_id FROM user_group_connections WHERE user_id=$1",
                    event.from_user.id,
                )
                if row:
                    token = EFFECTIVE_CHAT_ID.set(int(row["chat_id"]))
        try:
            return await handler(event, data)
        finally:
            if token is not None:
                EFFECTIVE_CHAT_ID.reset(token)


def _duration(value: str) -> int | None:
    match = re.fullmatch(r"(\d+)([smhd])", value.lower())
    if not match:
        return None
    seconds = int(match.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]
    return seconds if 30 <= seconds <= 366 * 86400 else None


async def _admin_check(message: Message, action: str, db_pool: asyncpg.Pool | None = None) -> bool:
    if not message.from_user:
        return False
    command = (message.text or "").split(maxsplit=1)[0].split("@", 1)[0].lstrip("/").lower()
    access_permission = command if command in {"ban", "unban", "mute", "unmute", "tmute", "kick", "promote", "demote", "approval", "unapprove"} else None
    access_allowed = is_builtin_privileged(message.from_user.id) or bool(db_pool and access_permission and await has_access(db_pool, message.from_user.id, access_permission))
    try:
        actor = await message.bot.get_chat_member(_chat_id(message), message.from_user.id)
        bot_member = await message.bot.get_chat_member(_chat_id(message), (await message.bot.me()).id)
    except Exception:
        await message.reply("❌ Could not verify Telegram permissions.")
        return False
    actor_allowed = access_allowed or actor.status == ChatMemberStatus.CREATOR or (
        actor.status == ChatMemberStatus.ADMINISTRATOR and (
            action == "restrict" and getattr(actor, "can_restrict_members", False)
            or action == "delete" and getattr(actor, "can_delete_messages", False)
            or action == "promote" and getattr(actor, "can_promote_members", False)
        )
    )
    if not actor_allowed:
        await message.reply("⛔ You need the required Telegram admin permission or an authorized ACCESS role.")
        return False
    if bot_member.status not in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
        await message.reply("❌ I need to be an administrator in this group.")
        return False
    needed = {"restrict": "can_restrict_members", "delete": "can_delete_messages", "promote": "can_promote_members"}.get(action)
    if needed and bot_member.status != ChatMemberStatus.CREATOR and not getattr(bot_member, needed, False):
        await message.reply(f"❌ I need the Telegram permission: {needed.replace('can_', '').replace('_', ' ')}.")
        return False
    return True


async def _target_user(message: Message) -> int | None:
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user.id
    if message.text:
        parts = message.text.split()
        candidates = parts[1:]
        if candidates and candidates[0].lower().endswith(("s", "m", "h", "d")) and re.fullmatch(r"\d+[smhd]", candidates[0].lower()):
            candidates = candidates[1:]
        for candidate in candidates:
            if candidate.isdigit():
                return int(candidate)
    return None


async def _delete_tracked(message: Message, pool: asyncpg.Pool, category: str) -> tuple[int, int]:
    if not await _admin_check(message, "delete", pool):
        return 0, 0
    if category == "all":
        rows = await pool.fetch(
            "SELECT message_id FROM group_helper_messages WHERE chat_id=$1 AND command_category IS NOT NULL ORDER BY message_id DESC LIMIT 1000",
            _chat_id(message),
        )
    else:
        rows = await pool.fetch(
            "SELECT message_id FROM group_helper_messages WHERE chat_id=$1 AND command_category=$2 ORDER BY message_id DESC LIMIT 1000",
            _chat_id(message), category,
        )
    ids = {row["message_id"] for row in rows}
    if not EFFECTIVE_CHAT_ID.get():
        ids.add(message.message_id)
    deleted = 0
    for message_id in ids:
        try:
            await message.bot.delete_message(_chat_id(message), message_id)
            deleted += 1
        except Exception:
            pass
    await pool.execute(
        "DELETE FROM group_helper_messages WHERE chat_id=$1 AND message_id = ANY($2::BIGINT[])",
        _chat_id(message), list(ids),
    )
    return deleted, len(ids) - deleted


async def _mute(message: Message, seconds: int | None, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "restrict", db_pool):
        return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to a member or use /mute USER_ID.")
        return
    until = None if seconds is None else datetime.now(timezone.utc) + timedelta(seconds=seconds)
    try:
        await message.bot.restrict_chat_member(
            _chat_id(message), user_id,
            permissions=_full_mute_permissions(), until_date=until,
        )
        await message.reply(f"🔇 User <code>{user_id}</code> muted" + (f" for {seconds} seconds." if seconds else "."))
    except Exception as exc:
        await message.reply(f"❌ Mute failed: {exc}")


@router.message(Command("ban"))
async def ban_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "restrict", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to a member or use /ban USER_ID."); return
    try:
        await message.bot.ban_chat_member(_chat_id(message), user_id)
        target = message.reply_to_message.from_user if message.reply_to_message else None
        group = message.chat.title or str(_chat_id(message))
        await send_log(
            message.bot,
            "🚫 <b>ORDINARY BAN</b>\n\n"
            f"🏷 Group: <b>{escape(group)}</b> (<code>{_chat_id(message)}</code>)\n"
            f"👤 User: {user_link(target) if target else f'<code>{user_id}</code>'}\n"
            f"👮 Banned by: {user_link(message.from_user)}",
        )
        ban_image = os.getenv("BAN_IMAGE_URL", "").strip()
        if ban_image:
            try:
                await message.answer_photo(ban_image, caption=f"🚫 <b>User banned</b>\n🆔 <code>{user_id}</code>")
            except Exception:
                await message.reply(f"🚫 User <code>{user_id}</code> has been banned.")
        else:
            await message.reply(f"🚫 User <code>{user_id}</code> has been banned.")
    except Exception as exc: await message.reply(f"❌ Ban failed: {exc}")


@router.message(Command("unban"))
async def unban_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "restrict", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Use /unban USER_ID."); return
    try:
        await message.bot.unban_chat_member(_chat_id(message), user_id, only_if_banned=True)
        group = message.chat.title or str(_chat_id(message))
        await send_log(
            message.bot,
            "♻️ <b>ORDINARY UNBAN</b>\n\n"
            f"🏷 Group: <b>{escape(group)}</b> (<code>{_chat_id(message)}</code>)\n"
            f"👤 User ID: <code>{user_id}</code>\n"
            f"👮 Unbanned by: {user_link(message.from_user)}",
        )
        await message.reply(f"✅ User <code>{user_id}</code> has been unbanned.")
    except Exception as exc: await message.reply(f"❌ Unban failed: {exc}")


@router.message(Command("mute"))
async def mute_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    await _mute(message, None, db_pool)


@router.message(Command("tmute"))
async def tmute_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    parts = (message.text or "").split()
    duration = _duration(parts[1]) if len(parts) > 1 else None
    if duration is None:
        await message.reply("Usage: reply to a member with /tmute 30m (s, m, h or d; minimum 30s).")
        return
    await _mute(message, duration, db_pool)


@router.message(Command("unmute"))
async def unmute_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "restrict", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to a member or use /unmute USER_ID."); return
    try:
        await message.bot.restrict_chat_member(_chat_id(message), user_id, permissions=await _default_chat_permissions(message))
        await message.reply(f"🔊 User <code>{user_id}</code> can send messages again.")
    except Exception as exc: await message.reply(f"❌ Unmute failed: {exc}")


@router.message(Command("kick"))
async def kick_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "restrict", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to a member or use /kick USER_ID."); return
    try:
        await message.bot.ban_chat_member(_chat_id(message), user_id)
        await message.bot.unban_chat_member(_chat_id(message), user_id, only_if_banned=True)
        await message.reply(f"👢 User <code>{user_id}</code> was removed.")
    except Exception as exc: await message.reply(f"❌ Kick failed: {exc}")


@router.message(Command("promote"))
async def promote_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "promote", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to a member or use /promote USER_ID."); return
    try:
        await message.bot.promote_chat_member(_chat_id(message), user_id, can_manage_chat=True, can_delete_messages=True, can_restrict_members=True, can_invite_users=True, can_pin_messages=True)
        await message.reply(f"⭐ User <code>{user_id}</code> promoted.")
    except Exception as exc: await message.reply(f"❌ Promote failed: {exc}")


@router.message(Command("demote"))
async def demote_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "promote", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to an admin or use /demote USER_ID."); return
    try:
        await message.bot.promote_chat_member(_chat_id(message), user_id, can_change_info=False, can_delete_messages=False, can_invite_users=False, can_restrict_members=False, can_pin_messages=False, can_promote_members=False, can_manage_chat=False, can_manage_video_chats=False, can_manage_topics=False)
        await message.reply(f"↘️ User <code>{user_id}</code> demoted.")
    except Exception as exc: await message.reply(f"❌ Demote failed: {exc}")


@router.message(Command("approval"))
async def approval_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "restrict", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to a member with /approval."); return
    try:
        member = await message.bot.get_chat_member(_chat_id(message), user_id)
        restricted = member.status == ChatMemberStatus.RESTRICTED
        previous = {field: getattr(member, field, None) for field in PERMISSION_FIELDS} if restricted else None
        await db_pool.execute(
            """INSERT INTO group_helper_approvals (chat_id,user_id,previous_permissions,was_restricted)
               VALUES ($1,$2,$3::jsonb,$4) ON CONFLICT (chat_id,user_id) DO UPDATE SET
               previous_permissions=EXCLUDED.previous_permissions, was_restricted=EXCLUDED.was_restricted, updated_at=NOW()""",
            _chat_id(message), user_id, json.dumps(previous) if previous is not None else None, restricted,
        )
        await message.bot.restrict_chat_member(_chat_id(message), user_id, permissions=await _default_chat_permissions(message))
        await message.reply(f"✅ Approval complete for <code>{user_id}</code>. Restrictions removed.")
    except Exception as exc: await message.reply(f"❌ Approval failed: {exc}")


@router.message(Command("unapprove"))
async def unapprove_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin_check(message, "restrict", db_pool): return
    user_id = await _target_user(message)
    if not user_id:
        await message.reply("Reply to a member with /unapprove."); return
    try:
        row = await db_pool.fetchrow("SELECT previous_permissions, was_restricted FROM group_helper_approvals WHERE chat_id=$1 AND user_id=$2", _chat_id(message), user_id)
        raw = row["previous_permissions"] if row else None
        if isinstance(raw, str): raw = json.loads(raw)
        if row and row["was_restricted"] and raw:
            permissions = ChatPermissions(**{k: v for k, v in raw.items() if k in PERMISSION_FIELDS and v is not None})
        else:
            permissions = _full_mute_permissions()
        await message.bot.restrict_chat_member(_chat_id(message), user_id, permissions=permissions)
        await db_pool.execute("DELETE FROM group_helper_approvals WHERE chat_id=$1 AND user_id=$2", _chat_id(message), user_id)
        await message.reply(f"🔒 Unapprove complete for <code>{user_id}</code>.")
    except Exception as exc: await message.reply(f"❌ Unapprove failed: {exc}")


@router.message(Command("cleancmd"))
async def cleancmd_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    parts = (message.text or "").split(maxsplit=1)
    category = parts[1].lower().strip() if len(parts) > 1 else ""
    if category not in {"all", "service", "ban", "mute"}:
        await message.reply("Usage: /cleancmd all | service | ban | mute"); return
    deleted, failed = await _delete_tracked(message, db_pool, category)
    if deleted or failed:
        await message.answer(f"🧹 Cleaned {deleted} command messages. {failed} could not be deleted.")


@router.message(Command("cleanservice"))
async def cleanservice_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or parts[1].lower() != "all":
        await message.reply("Usage: /cleanservice all"); return
    if not await _admin_check(message, "delete", db_pool): return
    rows = await db_pool.fetch("SELECT message_id FROM group_helper_messages WHERE chat_id=$1 AND is_service=TRUE ORDER BY message_id DESC LIMIT 1000", _chat_id(message))
    ids = {row["message_id"] for row in rows}
    if not EFFECTIVE_CHAT_ID.get():
        ids.add(message.message_id)
    deleted = 0
    for message_id in ids:
        try:
            await message.bot.delete_message(_chat_id(message), message_id)
            deleted += 1
        except Exception:
            pass
    await db_pool.execute("DELETE FROM group_helper_messages WHERE chat_id=$1 AND message_id = ANY($2::BIGINT[])", _chat_id(message), list(ids))
    log.info("cleanservice all: deleted=%s attempted=%s chat=%s", deleted, len(ids), _chat_id(message))


@router.message(Command("purge"))
async def purge_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if EFFECTIVE_CHAT_ID.get():
        await message.reply("For /purge, use the command directly in the connected group and reply to the first message.")
        return
    if not await _admin_check(message, "delete", db_pool): return
    if not message.reply_to_message:
        await message.reply("Reply to the first message to delete, then send /purge."); return
    first_id, last_id = message.reply_to_message.message_id, message.message_id
    deleted = 0
    for message_id in range(max(first_id, last_id - 99), last_id + 1):
        try:
            await message.bot.delete_message(_chat_id(message), message_id)
            deleted += 1
        except Exception:
            pass
    log.info("purge: deleted=%s chat=%s", deleted, _chat_id(message))


def register_group_helper(pool: asyncpg.Pool) -> Router:
    router.message.outer_middleware(MessageTrackerMiddleware(pool))
    router.message.middleware(PoolInjectionMiddleware(pool))
    return router
