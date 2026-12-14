"""XP and level system for group activity."""
from __future__ import annotations

import math
import random
from datetime import date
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


def register_xp(pool: asyncpg.Pool) -> Router:
    router = Router(name="xp_levels")

    @router.message(F.chat.type.in_({"group", "supergroup"}), F.text, ~F.text.startswith("/"))
    async def award_message_xp(message: Message) -> None:
        user = message.from_user
        if not user or user.is_bot:
            return
        display_name = user.full_name[:160]
        row = await pool.fetchrow("""
            INSERT INTO xp_members (chat_id, user_id, username, display_name, xp, last_message_xp)
            VALUES ($1, $2, $3, $4, $5, NOW())
            ON CONFLICT (chat_id, user_id) DO UPDATE
            SET username = EXCLUDED.username,
                display_name = EXCLUDED.display_name,
                xp = CASE
                    WHEN xp_members.last_message_xp IS NULL
                      OR xp_members.last_message_xp <= NOW() - INTERVAL '60 seconds'
                    THEN xp_members.xp + $5 ELSE xp_members.xp END,
                last_message_xp = CASE
                    WHEN xp_members.last_message_xp IS NULL
                      OR xp_members.last_message_xp <= NOW() - INTERVAL '60 seconds'
                    THEN NOW() ELSE xp_members.last_message_xp END,
                updated_at = NOW()
            RETURNING xp
        """, message.chat.id, user.id, user.username, display_name, random.randint(MIN_MESSAGE_XP, MAX_MESSAGE_XP))
        # Level-up notification is emitted only when a message actually earned XP.
        earned = await pool.fetchval("""
            SELECT last_message_xp = date_trunc('second', NOW())
            FROM xp_members WHERE chat_id=$1 AND user_id=$2
        """, message.chat.id, user.id)
        if earned:
            xp = int(row["xp"])
            level = level_for_xp(xp)
            previous = await pool.fetchval("""
                SELECT COALESCE(MAX(level), 0) FROM xp_level_announcements
                WHERE chat_id=$1 AND user_id=$2
            """, message.chat.id, user.id)
            if level > int(previous or 0):
                await pool.execute("""
                    INSERT INTO xp_level_announcements (chat_id,user_id,level)
                    VALUES ($1,$2,$3)
                    ON CONFLICT (chat_id,user_id) DO UPDATE SET level=EXCLUDED.level
                """, message.chat.id, user.id, level)
                if level > 0:
                    await message.answer(
                        f"🎉 {user.mention_html()} reached <b>Level {level}</b>! "
                        f"Keep chatting to earn more XP."
                    )

    @router.message(Command("level", "xp"))
    async def my_level(message: Message) -> None:
        user = message.from_user
        if not user:
            return
        row = await pool.fetchrow(
            "SELECT xp FROM xp_members WHERE chat_id=$1 AND user_id=$2",
            message.chat.id, user.id,
        )
        xp = int(row["xp"]) if row else 0
        level, current, needed = _progress(xp)
        target = message.reply_to_message.from_user if message.reply_to_message and message.reply_to_message.from_user else user
        if target.id != user.id:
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
        row = await pool.fetchrow("""
            INSERT INTO xp_members (chat_id,user_id,username,display_name,xp,daily_claimed_on)
            VALUES ($1,$2,$3,$4,$5,$6)
            ON CONFLICT (chat_id,user_id) DO UPDATE
            SET xp = CASE WHEN xp_members.daily_claimed_on IS DISTINCT FROM $6
                          THEN xp_members.xp + $5 ELSE xp_members.xp END,
                daily_claimed_on = CASE WHEN xp_members.daily_claimed_on IS DISTINCT FROM $6
                                        THEN $6 ELSE xp_members.daily_claimed_on END,
                username=EXCLUDED.username, display_name=EXCLUDED.display_name,
                updated_at=NOW()
            RETURNING xp, daily_claimed_on
        """, message.chat.id, user.id, user.username, user.full_name, DAILY_REWARD_XP, date.today())
        if row["daily_claimed_on"] == date.today():
            # The RETURNING date alone cannot distinguish a fresh claim; inspect transaction marker.
            claimed = await pool.fetchval(
                "SELECT updated_at >= date_trunc('day', NOW()) FROM xp_members WHERE chat_id=$1 AND user_id=$2",
                message.chat.id, user.id,
            )
            if claimed:
                await message.answer(f"🎁 Daily reward: <b>+{DAILY_REWARD_XP} XP</b>! Total: <b>{row['xp']:,} XP</b>")
                return
        await message.answer("⏳ ഇന്നത്തെ Daily Reward ഇതിനകം claim ചെയ്തിട്ടുണ്ട്. നാളെ വീണ്ടും ശ്രമിക്കൂ!")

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
            name = row["display_name"] or (f"@{row['username']}" if row["username"] else str(row["user_id"]))
            lines.append(f"{index}. {escape(name)} — <b>{int(row['xp']):,} XP</b> · Level {level_for_xp(int(row['xp']))}")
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
            await message.answer("ഒരു user-ന്റെ message-ന് reply ചെയ്ത് /addxp 100 അല്ലെങ്കിൽ /removexp 100 ഉപയോഗിക്കുക.")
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
        delta = amount if message.text.startswith("/addxp") else -amount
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

    return router
