"""XP and level system for group activity."""
from __future__ import annotations

import math
import random
from datetime import datetime
from zoneinfo import ZoneInfo
from html import escape

import asyncpg
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import Message

COOLDOWN_SECONDS = 60
MIN_MESSAGE_XP = 5
MAX_MESSAGE_XP = 15
DAILY_REWARD_XP = 50


def level_for_xp(xp: int) -> int:
    return int(math.isqrt(max(0, xp) // 100))


def xp_for_next_level(level: int) -> int:
    return (level + 1) ** 2 * 100


def _progress(xp: int) -> tuple[int, int, int]:
    level = level_for_xp(xp)
    floor = level * level * 100
    ceiling = xp_for_next_level(level)
    return level, xp - floor, ceiling - floor


async def setup_xp_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS xp_members (
            chat_id BIGINT NOT NULL,
            user_id BIGINT NOT NULL,
            username TEXT,
            display_name TEXT NOT NULL DEFAULT '',
            xp BIGINT NOT NULL DEFAULT 0 CHECK (xp >= 0),
            last_message_xp TIMESTAMPTZ,
            daily_claimed_on DATE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (chat_id, user_id)
        )
    """)
    await pool.execute("""
        CREATE INDEX IF NOT EXISTS xp_members_leaderboard_idx
        ON xp_members (chat_id, xp DESC)
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS xp_level_announcements (
            chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL, level INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (chat_id, user_id)
        )
    """)


def _is_non_command_message(message: Message) -> bool:
    """Keep slash commands available to later routers in the dispatcher."""
    body = message.text or message.caption or ""
    return not body.startswith("/")


def register_xp(pool: asyncpg.Pool) -> Router:
    router = Router(name="xp_levels")

    # Award XP for ordinary group messages, including photos, videos and documents.
    # Exclude slash commands at the filter level: returning from a matched handler
    # still stops aiogram router propagation, even when the handler awards no XP.
    # The database condition makes the 60-second cooldown atomic.
    @router.message(F.chat.type.in_({"group", "supergroup"}), _is_non_command_message)
    async def award_message_xp(message: Message) -> None:
        user = message.from_user
        if not user or user.is_bot:
            return
        body = message.text or message.caption or ""
        if body.startswith("/"):
            return

        display_name = user.full_name[:160]
        earned = random.randint(MIN_MESSAGE_XP, MAX_MESSAGE_XP)
        row = await pool.fetchrow("""
            INSERT INTO xp_members (chat_id, user_id, username, display_name, xp, last_message_xp)
            VALUES ($1, $2, $3, $4, $5, NOW())
            ON CONFLICT (chat_id, user_id) DO UPDATE
            SET username=EXCLUDED.username, display_name=EXCLUDED.display_name,
                xp=xp_members.xp+$5, last_message_xp=NOW(), updated_at=NOW()
            WHERE xp_members.last_message_xp IS NULL
               OR xp_members.last_message_xp <= NOW()-INTERVAL '60 seconds'
            RETURNING xp
        """, message.chat.id, user.id, user.username, display_name, earned)
        if row is None:
            return

        xp = int(row["xp"])
        level = level_for_xp(xp)
        previous = await pool.fetchval(
            "SELECT level FROM xp_level_announcements WHERE chat_id=$1 AND user_id=$2",
            message.chat.id, user.id,
        )
        if level > int(previous or 0):
            await pool.execute("""
                INSERT INTO xp_level_announcements (chat_id,user_id,level) VALUES ($1,$2,$3)
                ON CONFLICT (chat_id,user_id) DO UPDATE SET level=EXCLUDED.level
            """, message.chat.id, user.id, level)
            if level > 0:
                await message.answer(
                    f"🎉 {user.mention_html()} reached <b>Level {level}</b>! Keep chatting."
                )

    @router.message(Command("level", "xp"))
    async def my_level(message: Message) -> None:
        user = message.from_user
        if not user:
            return
        target = (
            message.reply_to_message.from_user
            if message.reply_to_message and message.reply_to_message.from_user
            else user
        )
        row = await pool.fetchrow(
            "SELECT xp FROM xp_members WHERE chat_id=$1 AND user_id=$2",
            message.chat.id, target.id,
        )
        xp = int(row["xp"]) if row else 0
        level, current, needed = _progress(xp)
        await message.answer(
            f"🏅 <b>{escape(target.full_name)}</b>\n"
            f"Level: <b>{level}</b>\nXP: <b>{xp:,}</b>\n"
            f"Progress: <b>{current:,}/{needed:,}</b> XP to next level"
        )

    @router.message(Command("dailyreward"))
    async def daily_reward(message: Message) -> None:
        user = message.from_user
        if not user:
            return
        today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
        row = await pool.fetchrow("""
            INSERT INTO xp_members (chat_id,user_id,username,display_name,xp,daily_claimed_on)
            VALUES ($1,$2,$3,$4,$5,$6)
            ON CONFLICT (chat_id,user_id) DO UPDATE
            SET xp=xp_members.xp+$5, daily_claimed_on=$6,
                username=EXCLUDED.username, display_name=EXCLUDED.display_name, updated_at=NOW()
            WHERE xp_members.daily_claimed_on IS DISTINCT FROM $6
            RETURNING xp
        """, message.chat.id, user.id, user.username, user.full_name, DAILY_REWARD_XP, today)
        if row is None:
            await message.answer("⏳ ഇന്നത്തെ Daily Reward ഇതിനകം claim ചെയ്തിട്ടുണ്ട്. നാളെ വീണ്ടും ശ്രമിക്കൂ!")
            return
        await message.answer(
            f"🎁 Daily reward: <b>+{DAILY_REWARD_XP} XP</b>! Total: <b>{int(row['xp']):,} XP</b>"
        )

    @router.message(Command("xprank", "xpleaderboard"))
    async def leaderboard(message: Message) -> None:
        rows = await pool.fetch("""
            SELECT user_id, display_name, username, xp
            FROM xp_members WHERE chat_id=$1
            ORDER BY xp DESC, updated_at ASC LIMIT 10
        """, message.chat.id)
        if not rows:
            await message.answer("🏆 ഈ ഗ്രൂപ്പിൽ ഇതുവരെ XP records ഇല്ല.")
            return
        lines = ["🏆 <b>XP LEADERBOARD</b>", ""]
        for index, row in enumerate(rows, 1):
            name = row["display_name"] or (
                f"@{row['username']}" if row["username"] else str(row["user_id"])
            )
            lines.append(
                f"{index}. {escape(name)} — <b>{int(row['xp']):,} XP</b> · "
                f"Level {level_for_xp(int(row['xp']))}"
            )
        await message.answer("\n".join(lines))

    async def admin_only(message: Message) -> bool:
        if not message.from_user:
            return False
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        if member.status not in {"administrator", "creator"}:
            await message.answer("ഈ command group admins-ന് മാത്രം.")
            return False
        return True

    @router.message(Command("addxp", "removexp"))
    async def change_xp(message: Message) -> None:
        if not await admin_only(message):
            return
        if not message.reply_to_message or not message.reply_to_message.from_user:
            await message.answer(
                "ഒരു user-ന്റെ message-ന് reply ചെയ്ത് /addxp 100 അല്ലെങ്കിൽ /removexp 100 ഉപയോഗിക്കുക."
            )
            return
        parts = (message.text or "").split()
        try:
            amount = int(parts[1])
            if amount <= 0 or amount > 1_000_000:
                raise ValueError
        except (IndexError, ValueError):
            await message.answer("ഉദാഹരണം: /addxp 100")
            return
        target = message.reply_to_message.from_user
        delta = amount if (message.text or "").split()[0].split("@")[0] == "/addxp" else -amount
        row = await pool.fetchrow("""
            INSERT INTO xp_members (chat_id,user_id,username,display_name,xp)
            VALUES ($1,$2,$3,$4,GREATEST(0,$5))
            ON CONFLICT (chat_id,user_id) DO UPDATE
            SET xp=GREATEST(0,xp_members.xp+$5), updated_at=NOW()
            RETURNING xp
        """, message.chat.id, target.id, target.username, target.full_name, delta)
        await message.answer(f"✅ {escape(target.full_name)}: <b>{int(row['xp']):,} XP</b>")

    @router.message(Command("resetxp"))
    async def reset_xp(message: Message) -> None:
        if not await admin_only(message):
            return
        if not message.reply_to_message or not message.reply_to_message.from_user:
            await message.answer("User-ന്റെ message-ന് reply ചെയ്ത് /resetxp ഉപയോഗിക്കുക.")
            return
        target = message.reply_to_message.from_user
        await pool.execute(
            "DELETE FROM xp_members WHERE chat_id=$1 AND user_id=$2",
            message.chat.id, target.id,
        )
        await pool.execute(
            "DELETE FROM xp_level_announcements WHERE chat_id=$1 AND user_id=$2",
            message.chat.id, target.id,
        )
        await message.answer(f"♻️ {escape(target.full_name)}-ന്റെ XP reset ചെയ്തു.")

    @router.message(Command("achievements", "badges"))
    async def achievements(message: Message) -> None:
        user = message.from_user
        if not user:
            return
        xp = await pool.fetchval(
            "SELECT xp FROM xp_members WHERE chat_id=$1 AND user_id=$2",
            message.chat.id, user.id,
        ) or 0
        awards = [
            (100, "🌱", "Getting Started"),
            (500, "💬", "Active Chatter"),
            (1000, "🔥", "Conversation Pro"),
            (2500, "⭐", "Community Star"),
            (5000, "👑", "Legend"),
        ]
        lines = ["🏅 <b>YOUR ACHIEVEMENTS</b>", ""]
        for threshold, icon, title in awards:
            state = "✅ Unlocked" if xp >= threshold else f"🔒 {threshold-xp:,} XP to go"
            lines.append(f"{icon} <b>{title}</b> — {state}")
        await message.answer("\n".join(lines))

    return router
