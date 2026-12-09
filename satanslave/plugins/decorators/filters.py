"""Per-group message decorators and automatic reply filters."""
from __future__ import annotations

import asyncio
from html import escape
import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Any

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from satanslave.plugins.access import is_builtin_privileged
from satanslave.cache import AsyncTTLCache
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

log = logging.getLogger(__name__)
router = Router(name="decorators")
_filter_cache = AsyncTTLCache()


async def setup_decorators_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS decorator_filters (
            chat_id BIGINT NOT NULL,
            trigger TEXT NOT NULL,
            filter_type TEXT NOT NULL,
            response TEXT NOT NULL,
            button_label TEXT,
            button_url TEXT,
            created_by BIGINT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY (chat_id, trigger)
        )
    """)
    await pool.execute("CREATE INDEX IF NOT EXISTS idx_decorator_filters_chat ON decorator_filters(chat_id)")


class PoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        data["db_pool"] = self.pool
        return await handler(event, data)


def _parts(message: Message, expected: int | None = None) -> list[str] | None:
    raw = (message.text or "").partition(" ")[2]
    values = [part.strip() for part in raw.split("|")]
    if not raw.strip() or any(not value for value in values):
        return None
    if expected is not None and len(values) != expected:
        return None
    return values


async def _is_admin(message: Message) -> bool:
    if not message.from_user or message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        await message.reply("Use Decorators commands inside a group.")
        return False
    if is_builtin_privileged(message.from_user.id):
        return True
    try:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        if member.status not in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
            await message.reply("⛔ Only group admins can manage filters.")
            return False
    except Exception:
        await message.reply("❌ I couldn't verify your admin permissions.")
        return False
    return True


async def _save(message: Message, pool: asyncpg.Pool, trigger: str, kind: str, response: str,
                label: str | None = None, url: str | None = None) -> None:
    trigger = trigger.strip()
    if not trigger or len(trigger) > 100:
        await message.reply("Trigger must contain 1–100 characters.")
        return
    await pool.execute(
        """INSERT INTO decorator_filters(chat_id,trigger,filter_type,response,button_label,button_url,created_by)
           VALUES($1,$2,$3,$4,$5,$6,$7)
           ON CONFLICT(chat_id,trigger) DO UPDATE SET filter_type=EXCLUDED.filter_type,
           response=EXCLUDED.response,button_label=EXCLUDED.button_label,button_url=EXCLUDED.button_url,
           created_by=EXCLUDED.created_by,created_at=NOW()""",
        message.chat.id, trigger.casefold(), kind, response, label, url,
        message.from_user.id if message.from_user else None,
    )
    _filter_cache.invalidate(message.chat.id)
    await message.reply(f"✅ {kind.title()} filter saved for <code>{escape(trigger)}</code>.")


@router.message(Command("filter"))
async def filter_help(message: Message) -> None:
    await message.reply(
        "🎭 <b>Decorators — Commands</b>\n\n"
        "<code>/addfilter word | reply text</code> — text filter\n"
        "<code>/addemoji word | 😍</code> — emoji response\n"
        "<code>/addcine word | short dialogue</code> — cinema-style reply\n"
        "Reply to a video with <code>/addvideo word</code> — video reply\n"
        "<code>/addbutton word | reply | Button | https://example.com</code> — URL button\n"
        "<code>/addai word | instructions</code> — AI-generated reply\n"
        "<code>/stop word</code> — remove filter\n<code>/filters</code> — list filters\n\n"
        "Triggers match when their text appears anywhere in a group message. Each group has its own filters."
    )


@router.message(Command("addfilter"))
async def add_filter(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _is_admin(message): return
    values = _parts(message, 2)
    if values:
        await _save(message, db_pool, values[0], "text", values[1])
    elif message.reply_to_message and (message.reply_to_message.text or message.reply_to_message.caption):
        raw = (message.text or "").partition(" ")[2].strip()
        if raw:
            await _save(message, db_pool, raw, "text", message.reply_to_message.text or message.reply_to_message.caption or "")
        else:
            await message.reply("Usage: /addfilter trigger (as a reply to the response message), or /addfilter trigger | response")
    else:
        await message.reply("Usage: /addfilter trigger | response text")


@router.message(Command("addemoji"))
async def add_emoji(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _is_admin(message): return
    values = _parts(message, 2)
    if not values:
        await message.reply("Usage: /addemoji trigger | 😍")
        return
    await _save(message, db_pool, values[0], "emoji", values[1])


@router.message(Command("addcine"))
async def add_cine(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _is_admin(message): return
    values = _parts(message, 2)
    if not values:
        await message.reply("Usage: /addcine trigger | short Malayalam cinema-style dialogue")
        return
    await _save(message, db_pool, values[0], "cine", values[1])


@router.message(Command("addvideo"))
async def add_video(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _is_admin(message): return
    if not message.reply_to_message or not message.reply_to_message.video:
        await message.reply("Reply to a Telegram video with /addvideo trigger")
        return
    trigger = (message.text or "").partition(" ")[2].strip()
    if not trigger:
        await message.reply("Usage: reply to a video with /addvideo trigger")
        return
    await _save(message, db_pool, trigger, "video", message.reply_to_message.video.file_id)


@router.message(Command("addbutton"))
async def add_button(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _is_admin(message): return
    values = _parts(message, 4)
    if not values or not values[3].startswith(("https://", "http://", "tg://")):
        await message.reply("Usage: /addbutton trigger | reply text | Button label | https://example.com")
        return
    await _save(message, db_pool, values[0], "button", values[1], values[2], values[3])


@router.message(Command("addai"))
async def add_ai(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _is_admin(message): return
    values = _parts(message, 2)
    if not values:
        await message.reply("Usage: /addai trigger | instructions for the AI")
        return
    await _save(message, db_pool, values[0], "ai", values[1])


@router.message(Command("stop", "stopfilter"))
async def remove_filter(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _is_admin(message): return
    trigger = (message.text or "").partition(" ")[2].strip().casefold()
    if not trigger:
        await message.reply("Usage: /stop trigger")
        return
    result = await db_pool.execute("DELETE FROM decorator_filters WHERE chat_id=$1 AND trigger=$2", message.chat.id, trigger)
    _filter_cache.invalidate(message.chat.id)
    if result.endswith("0"):
        await message.reply("No filter found for that trigger.")
    else:
        await message.reply(f"🗑️ Removed filter <code>{trigger}</code>.")


@router.message(Command("filters"))
async def list_filters(message: Message, db_pool: asyncpg.Pool) -> None:
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        await message.reply("Use /filters inside a group.")
        return
    rows = await db_pool.fetch("SELECT trigger,filter_type FROM decorator_filters WHERE chat_id=$1 ORDER BY trigger LIMIT 100", message.chat.id)
    if not rows:
        await message.reply("No Decorators filters have been added in this group yet.")
        return
    lines = [f"• <code>{escape(row['trigger'])}</code> — {escape(row['filter_type'])}" for row in rows]
    await message.reply("🎭 <b>Group filters</b>\n" + "\n".join(lines))


def _ai_completion(instructions: str, user_text: str) -> str:
    api_key = os.getenv("AI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("AI_API_KEY is not configured")
    base = os.getenv("AI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("AI_MODEL", "gpt-4o-mini").strip()
    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": "Reply briefly and safely. Follow these group-specific instructions: " + instructions},
            {"role": "user", "content": user_text[:3000]},
        ],
        "temperature": 0.7,
        "max_tokens": 180,
    }).encode()
    request = urllib.request.Request(
        base + "/chat/completions", data=payload,
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        data = json.loads(response.read().decode())
    return str(data["choices"][0]["message"]["content"]).strip()[:3500]


@router.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}), F.text | F.caption)
async def apply_filters(message: Message, db_pool: asyncpg.Pool) -> None:
    text_value = message.text or message.caption or ""
    if not text_value or text_value.startswith("/") or not message.from_user or message.from_user.is_bot:
        return
    rows = await _filter_cache.get_or_load(
        message.chat.id,
        lambda: db_pool.fetch(
            "SELECT trigger,filter_type,response,button_label,button_url FROM decorator_filters WHERE chat_id=$1 ORDER BY length(trigger) DESC LIMIT 300",
            message.chat.id,
        ),
        ttl=5,
    )
    folded = text_value.casefold()
    matched = next((row for row in rows if row["trigger"] in folded), None)
    if not matched:
        return
    kind, response = matched["filter_type"], matched["response"]
    try:
        if kind == "video":
            await message.answer_video(response, reply_to_message_id=message.message_id)
        elif kind == "button":
            markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=matched["button_label"], url=matched["button_url"])]])
            await message.reply(response, reply_markup=markup)
        elif kind == "ai":
            answer = await asyncio.to_thread(_ai_completion, response, text_value)
            await message.reply(escape(answer) if answer else "I couldn't generate a reply.")
        else:
            await message.reply(escape(response))
    except Exception as exc:
        log.warning("Decorator filter '%s' failed in chat %s: %s", matched["trigger"], message.chat.id, exc)
        if kind == "ai" and "AI_API_KEY is not configured" in str(exc):
            await message.reply("🤖 AI Filter is not configured yet. Set AI_API_KEY, AI_BASE_URL (optional) and AI_MODEL (optional) in Railway variables.")


def register_decorators(pool: asyncpg.Pool) -> Router:
    router.message.middleware(PoolMiddleware(pool))
    return router
