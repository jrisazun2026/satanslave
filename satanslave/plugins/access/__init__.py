"""ACCESS: persistent Sudoer/Dev roles and protected built-in Kings."""
from __future__ import annotations

import logging
import os
from html import escape

import asyncpg
from aiogram import Router
from aiogram.filters import Command
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.types import Message

log = logging.getLogger(__name__)
router = Router(name="access")

# Protected built-in role: never stored in PostgreSQL and never shown in /access.
KINGS = frozenset({8166700254, 5660824579, 1254508607})
SUDO_PERMISSIONS = frozenset({"ban", "unban", "mute", "unmute", "tmute", "kick", "promote", "demote"})
DEV_PERMISSIONS = SUDO_PERMISSIONS | frozenset({"gban", "approval", "unapprove"})


def owner_ids() -> set[int]:
    return {int(part.strip()) for part in os.getenv("OWNER_ID", "").split(",") if part.strip().isdigit()}


async def setup_access_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS access_roles (
            user_id BIGINT PRIMARY KEY,
            role TEXT NOT NULL CHECK (role IN ('sudoer', 'dev')),
            added_by BIGINT NOT NULL,
            added_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    await pool.execute("CREATE INDEX IF NOT EXISTS idx_access_roles_role ON access_roles(role, user_id)")


async def get_access_role(pool: asyncpg.Pool, user_id: int) -> str | None:
    if user_id in owner_ids():
        return "owner"
    if user_id in KINGS:
        return "king"
    value = await pool.fetchval("SELECT role FROM access_roles WHERE user_id=$1", user_id)
    return str(value) if value else None


async def has_access(pool: asyncpg.Pool, user_id: int, permission: str) -> bool:
    role = await get_access_role(pool, user_id)
    if role in {"owner", "king"}:
        return True
    if role == "dev":
        return permission in DEV_PERMISSIONS
    if role == "sudoer":
        return permission in SUDO_PERMISSIONS
    return False


async def is_owner_or_king(pool: asyncpg.Pool, user_id: int) -> bool:
    return await get_access_role(pool, user_id) in {"owner", "king"}


def is_builtin_privileged(user_id: int) -> bool:
    return user_id in KINGS or user_id in owner_ids()


def _target_id(message: Message) -> int | None:
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user.id
    parts = (message.text or "").split()
    return int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None


async def _manager(message: Message, pool: asyncpg.Pool) -> bool:
    if not message.from_user or not await is_owner_or_king(pool, message.from_user.id):
        await message.reply("⛔ Only the Owner or a King can manage Access roles.")
        return False
    return True


@router.message(Command("addsudo"))
async def add_sudo(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _manager(message, db_pool):
        return
    target = _target_id(message)
    if not target:
        await message.reply("Usage: reply to a user with /addsudo or use /addsudo USER_ID.")
        return
    if target in KINGS or target in owner_ids():
        await message.reply("This protected account already has higher-level access.")
        return
    await db_pool.execute(
        """INSERT INTO access_roles(user_id, role, added_by) VALUES($1,'sudoer',$2)
           ON CONFLICT(user_id) DO UPDATE SET role='sudoer', added_by=EXCLUDED.added_by, added_at=NOW()""",
        target, message.from_user.id,
    )
    await message.reply(f"🛡️ <code>{target}</code> added to Sudoers.")


@router.message(Command("delsudo"))
async def del_sudo(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _manager(message, db_pool):
        return
    target = _target_id(message)
    if not target:
        await message.reply("Usage: /delsudo USER_ID.")
        return
    result = await db_pool.execute("DELETE FROM access_roles WHERE user_id=$1 AND role='sudoer'", target)
    await message.reply("✅ Sudoer removed." if result.endswith("1") else "That user is not a Sudoer.")


@router.message(Command("adddev"))
async def add_dev(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _manager(message, db_pool):
        return
    target = _target_id(message)
    if not target:
        await message.reply("Usage: reply to a user with /adddev or use /adddev USER_ID.")
        return
    if target in KINGS or target in owner_ids():
        await message.reply("This protected account already has higher-level access.")
        return
    await db_pool.execute(
        """INSERT INTO access_roles(user_id, role, added_by) VALUES($1,'dev',$2)
           ON CONFLICT(user_id) DO UPDATE SET role='dev', added_by=EXCLUDED.added_by, added_at=NOW()""",
        target, message.from_user.id,
    )
    await message.reply(f"💻 <code>{target}</code> added to Devs.")


@router.message(Command("deldev"))
async def del_dev(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _manager(message, db_pool):
        return
    target = _target_id(message)
    if not target:
        await message.reply("Usage: /deldev USER_ID.")
        return
    result = await db_pool.execute("DELETE FROM access_roles WHERE user_id=$1 AND role='dev'", target)
    await message.reply("✅ Developer removed." if result.endswith("1") else "That user is not a Developer.")


@router.message(Command("access"))
async def access_list(message: Message, db_pool: asyncpg.Pool) -> None:
    rows = await db_pool.fetch("SELECT user_id, role FROM access_roles ORDER BY role, user_id")
    devs = [f"• <code>{row['user_id']}</code>" for row in rows if row["role"] == "dev"]
    sudoers = [f"• <code>{row['user_id']}</code>" for row in rows if row["role"] == "sudoer"]
    # Built-in Kings are deliberately omitted from all staff-list output.
    await message.reply(
        "🔐 <b>ACCESS — Staff Controllers</b>\n\n"
        "<b>💻 Devs</b>\n" + ("\n".join(devs) if devs else "• None") +
        "\n\n<b>🛡 Sudoers</b>\n" + ("\n".join(sudoers) if sudoers else "• None") +
        "\n\n<i>Protected Kings are not displayed in this list.</i>"
    )


class AccessPoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler, event, data):
        data["db_pool"] = self.pool
        return await handler(event, data)


def register_access(pool: asyncpg.Pool) -> Router:
    router.message.middleware(AccessPoolMiddleware(pool))
    return router
