"""Private-chat group connection and remote Group Helper commands."""
from __future__ import annotations

import re
from urllib.parse import urlparse

import asyncpg
from aiogram import Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from satanslave.plugins.access import is_builtin_privileged

router = Router(name="connection")


async def setup_connection_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS user_group_connections (
            user_id BIGINT PRIMARY KEY,
            chat_id BIGINT NOT NULL,
            chat_title TEXT NOT NULL,
            connected_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


def _public_username(value: str) -> str | None:
    value = value.strip()
    if value.startswith("@") and re.fullmatch(r"@[A-Za-z0-9_]{5,}", value):
        return value
    parsed = urlparse(value if "://" in value else "https://" + value)
    if parsed.netloc.lower() not in {"t.me", "www.t.me", "telegram.me", "www.telegram.me"}:
        return None
    path = parsed.path.strip("/")
    if not path or path.startswith(("+", "joinchat/")):
        return None
    username = path.split("/", 1)[0]
    return "@" + username if re.fullmatch(r"[A-Za-z0-9_]{5,}", username) else None


class ConnectionMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def __call__(self, handler, event: Message, data: dict):
        data["db_pool"] = self.pool
        return await handler(event, data)


@router.message(Command("connect"))
async def connect_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type != ChatType.PRIVATE or not message.from_user:
        await message.reply("Send /connect in my private chat.")
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2:
        await message.reply("Usage:\n/connect -1001234567890\n/connect @publicgroup\n/connect https://t.me/publicgroup")
        return
    raw = parts[1].strip()
    try:
        if re.fullmatch(r"-?\d+", raw):
            chat = await message.bot.get_chat(int(raw))
        else:
            username = _public_username(raw)
            if not username:
                await message.reply(
                    "❌ Public @usernames and public t.me links are supported. Private invite links (+...) "
                    "cannot be resolved to a chat ID by Telegram's Bot API. Add me to that group and use its numeric chat ID."
                )
                return
            chat = await message.bot.get_chat(username)
        if chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
            await message.reply("❌ That is not a group or supergroup.")
            return
        actor = await message.bot.get_chat_member(chat.id, message.from_user.id)
        if not is_builtin_privileged(message.from_user.id) and actor.status not in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
            await message.reply("⛔ You must be an administrator of that group.")
            return
        bot_member = await message.bot.get_chat_member(chat.id, (await message.bot.me()).id)
        if bot_member.status not in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
            await message.reply("❌ Add me to that group as an administrator first.")
            return
        await db_pool.execute(
            """INSERT INTO user_group_connections (user_id,chat_id,chat_title)
               VALUES ($1,$2,$3) ON CONFLICT (user_id) DO UPDATE SET
               chat_id=EXCLUDED.chat_id, chat_title=EXCLUDED.chat_title, connected_at=NOW()""",
            message.from_user.id, chat.id, chat.title or str(chat.id),
        )
        await message.reply(
            f"✅ Connected to <b>{chat.title}</b>. Your previous connection (if any) was replaced.\n\n"
            "Use Group Helper commands here in PM with numeric user IDs, e.g. "
            "/ban 123456789, /mute 123456789, /tmute 30m 123456789."
        )
    except Exception as exc:
        await message.reply(
            "❌ I couldn't access that group. Confirm the chat ID/username and that I am already an administrator.\n"
            f"<code>{str(exc)[:250]}</code>"
        )


@router.message(Command("mygroups"))
async def mygroups_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type != ChatType.PRIVATE or not message.from_user:
        await message.reply("Use /mygroups in my private chat.")
        return
    row = await db_pool.fetchrow(
        "SELECT chat_id,chat_title FROM user_group_connections WHERE user_id=$1",
        message.from_user.id,
    )
    if not row:
        await message.reply("No active group connection. Use /connect CHAT_ID or /connect @username.")
        return
    await message.reply(
        f"🔗 <b>Active connection</b>\n{row['chat_title']}\n<code>{row['chat_id']}</code>\n"
        "Use /disconnect to remove it."
    )


@router.message(Command("disconnect"))
async def disconnect_handler(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type != ChatType.PRIVATE or not message.from_user:
        await message.reply("Use /disconnect in my private chat.")
        return
    result = await db_pool.execute(
        "DELETE FROM user_group_connections WHERE user_id=$1", message.from_user.id
    )
    if result.endswith("0"):
        await message.reply("No active group connection was found.")
    else:
        await message.reply("✅ Disconnected. Remote group commands are now disabled.")


def register_connection(pool: asyncpg.Pool) -> Router:
    router.message.middleware(ConnectionMiddleware(pool))
    return router
