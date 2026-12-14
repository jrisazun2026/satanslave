"""Welcome, goodbye and command-lock plugin for Telegram groups."""
from __future__ import annotations

from html import escape
import logging
import os
import random
from typing import Any

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from satanslave.plugins.access import is_builtin_privileged
from satanslave.cache import AsyncTTLCache
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

router = Router(name="greetings")
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}
_settings_cache = AsyncTTLCache()
log = logging.getLogger(__name__)
_welcome_ai_engine: Any = None


async def _cached_greeting(pool: asyncpg.Pool, chat_id: int):
    return await _settings_cache.get_or_load(("greeting", chat_id), lambda: pool.fetchrow("SELECT * FROM group_greetings WHERE chat_id=$1", chat_id), ttl=10)


async def _cached_command_lock(pool: asyncpg.Pool, chat_id: int):
    return await _settings_cache.get_or_load(("command_lock", chat_id), lambda: pool.fetchval("SELECT commands_locked FROM group_command_locks WHERE chat_id=$1", chat_id), ttl=3)


async def setup_greetings_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS group_greetings (
            chat_id BIGINT PRIMARY KEY,
            welcome_text TEXT,
            welcome_photo TEXT,
            welcome_video TEXT,
            welcome_button_label TEXT,
            welcome_button_url TEXT,
            goodbye_text TEXT,
            goodbye_photo TEXT,
            goodbye_button_label TEXT,
            goodbye_button_url TEXT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    await pool.execute("ALTER TABLE group_greetings ADD COLUMN IF NOT EXISTS welcome_video TEXT")
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS group_rules (
            chat_id BIGINT PRIMARY KEY,
            rules_text TEXT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS group_command_locks (
            chat_id BIGINT PRIMARY KEY,
            commands_locked BOOLEAN NOT NULL DEFAULT FALSE,
            updated_by BIGINT,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)


class CommandLockMiddleware(BaseMiddleware):
    """Enforce group command locks before any plugin command handler runs."""
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        if event.chat.type in GROUP_TYPES and event.text and event.text.startswith("/") and event.from_user:
            command = event.text.split(maxsplit=1)[0].split("@", 1)[0].lower()
            # Tracking performs its own Owner/group-admin authorization. Do not let
            # command-lock membership lookup failures silently delete these commands.
            if command in {"/history", "/allhistory", "/tracking"}:
                log.info("Tracking command passed through command-lock middleware: %s (chat=%s user=%s)",
                         command, event.chat.id, event.from_user.id)
                return await handler(event, data)
            if not is_builtin_privileged(event.from_user.id):
                locked = await _cached_command_lock(self.pool, event.chat.id)
                if locked:
                    try:
                        member = await event.bot.get_chat_member(event.chat.id, event.from_user.id)
                        if member.status not in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
                            try:
                                await event.delete()
                            except Exception:
                                pass
                            return None
                    except Exception:
                        log.warning("Command-lock membership check failed; deleting command in chat %s for user %s",
                                    event.chat.id, event.from_user.id, exc_info=True)
                        try:
                            await event.delete()
                        except Exception:
                            pass
                        return None
        return await handler(event, data)


class PoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool) -> None:
        self.pool = pool

    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        data["db_pool"] = self.pool
        return await handler(event, data)


async def _admin(message: Message) -> bool:
    if not message.from_user or message.chat.type not in GROUP_TYPES:
        await message.reply("Use this command inside a group.")
        return False
    if is_builtin_privileged(message.from_user.id):
        return True
    try:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        if member.status not in {ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR}:
            await message.reply("⛔ Only group admins can change Greetings settings.")
            return False
    except Exception:
        await message.reply("❌ I couldn't verify your admin permissions.")
        return False
    return True


def _command_args(message: Message) -> str:
    return (message.text or "").partition(" ")[2].strip()


def _parse_payload(raw: str) -> tuple[str, str | None, str | None]:
    parts = [part.strip() for part in raw.split("|")]
    if not parts[0]:
        return "", None, None
    if len(parts) == 1:
        return parts[0], None, None
    if len(parts) != 3 or not parts[1] or not parts[2].startswith(("https://", "http://", "tg://")):
        return "", None, None
    return parts[0], parts[1], parts[2]


def _render(template: str, member: Any, chat_title: str) -> str:
    user = member
    first = escape(getattr(user, "first_name", "") or "there")
    last = escape(getattr(user, "last_name", "") or "")
    username_raw = getattr(user, "username", None)
    user_id = getattr(user, "id", 0)
    full_name = escape(" ".join(x for x in (
        getattr(user, "first_name", "") or "",
        getattr(user, "last_name", "") or "",
    ) if x).strip() or "there")
    username = escape("@" + username_raw) if username_raw else (
        f'<a href="tg://user?id={user_id}">{first}</a>' if user_id else first
    )
    mention = f'<a href="tg://user?id={user_id}">{first}</a>' if user_id else first
    values = {
        "{first}": first, "{last}": last, "{fullname}": full_name,
        "{username}": username, "{mention}": mention, "{id}": str(user_id),
        "{chatname}": escape(chat_title or "this group"),
    }
    result = template
    for key, value in values.items():
        result = result.replace(key, value)
    return result


def _markup(label: str | None, url: str | None) -> InlineKeyboardMarkup | None:
    if not label or not url:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=label[:64], url=url)]])


def _greeting_markup(template: str, label: str | None, url: str | None, chat_id: int):
    has_rules = "{rules}" in template or "{rules:same}" in template
    clean_text = template.replace("{rules:same}", "").replace("{rules}", "")
    rows: list[list[InlineKeyboardButton]] = []
    if label and url:
        rows.append([InlineKeyboardButton(text=label[:64], url=url)])
    if has_rules:
        button = InlineKeyboardButton(text="📜 Read Group Rules", callback_data=f"greetings:rules:{chat_id}")
        if "{rules:same}" in template and rows:
            rows[-1].append(button)
        else:
            rows.append([button])
    return clean_text, (InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)


def _rules_markup(chat_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="📜 Read Group Rules", callback_data=f"greetings:rules:{chat_id}")
    ]])


def _message_options(template: str):
    options = {
        "disable_web_page_preview": "{preview}" not in template and "{preview:top}" not in template,
        "disable_notification": "{nonotif}" in template,
        "protect_content": "{protect}" in template,
    }
    spoiler = "{mediaspoiler}" in template
    text = template
    for token in ("{preview}", "{preview:top}", "{nonotif}", "{protect}", "{mediaspoiler}"):
        text = text.replace(token, "")
    return text.strip(), options, spoiler


async def _save_greeting(message: Message, pool: asyncpg.Pool, kind: str, editing: bool) -> None:
    if not await _admin(message):
        return
    raw = _command_args(message)
    photo = None
    video = None
    if message.reply_to_message and message.reply_to_message.photo:
        photo = message.reply_to_message.photo[-1].file_id
        if not raw and message.reply_to_message.caption:
            raw = message.reply_to_message.caption
    elif kind == "welcome" and message.reply_to_message and message.reply_to_message.video:
        video = message.reply_to_message.video.file_id
        if not raw and message.reply_to_message.caption:
            raw = message.reply_to_message.caption
    if not raw:
        action = "edit" if editing else "set"
        await message.reply(
            f"Usage: reply to a photo/video with /{action}{kind} Welcome text | Button label | https://example.com\n"
            f"Or use /{action}{kind} Welcome text without media. Buttons are optional."
        )
        return
    text, label, url = _parse_payload(raw)
    if not text:
        await message.reply("❌ Format: Message text | Button label | https://example.com")
        return

    existing = await _cached_greeting(pool, message.chat.id)
    text_col, photo_col = f"{kind}_text", f"{kind}_photo"
    label_col, url_col = f"{kind}_button_label", f"{kind}_button_url"
    if editing and not existing:
        await message.reply(f"No {kind} message is configured yet. Use /set{kind} first.")
        return
    if editing and existing:
        if kind == "welcome":
            await pool.execute(
                f"""UPDATE group_greetings SET {text_col}=$2, {photo_col}=CASE WHEN $6 IS NOT NULL THEN NULL ELSE COALESCE($3,{photo_col}) END,
                    {label_col}=$4, {url_col}=$5, welcome_video=COALESCE($6,welcome_video),
                    updated_at=NOW() WHERE chat_id=$1""",
                message.chat.id, text, photo, label, url, video,
            )
        else:
            await pool.execute(
                f"""UPDATE group_greetings SET {text_col}=$2, {photo_col}=COALESCE($3,{photo_col}),
                    {label_col}=$4, {url_col}=$5, updated_at=NOW() WHERE chat_id=$1""",
                message.chat.id, text, photo, label, url,
            )
    else:
        if kind == "welcome":
            await pool.execute(
                f"""INSERT INTO group_greetings(chat_id,{text_col},{photo_col},welcome_video,{label_col},{url_col})
                    VALUES($1,$2,$3,$4,$5,$6)
                    ON CONFLICT(chat_id) DO UPDATE SET {text_col}=EXCLUDED.{text_col},
                    {photo_col}=CASE WHEN EXCLUDED.welcome_video IS NOT NULL THEN NULL ELSE COALESCE(EXCLUDED.{photo_col},group_greetings.{photo_col}) END,
                    welcome_video=COALESCE(EXCLUDED.welcome_video,group_greetings.welcome_video),
                    {label_col}=EXCLUDED.{label_col},{url_col}=EXCLUDED.{url_col},updated_at=NOW()""",
                message.chat.id, text, photo, video, label, url,
            )
        else:
            await pool.execute(
                f"""INSERT INTO group_greetings(chat_id,{text_col},{photo_col},{label_col},{url_col})
                    VALUES($1,$2,$3,$4,$5)
                    ON CONFLICT(chat_id) DO UPDATE SET {text_col}=EXCLUDED.{text_col},
                    {photo_col}=COALESCE(EXCLUDED.{photo_col},group_greetings.{photo_col}),
                    {label_col}=EXCLUDED.{label_col},{url_col}=EXCLUDED.{url_col},updated_at=NOW()""",
                message.chat.id, text, photo, label, url,
            )
    _settings_cache.invalidate(("greeting", message.chat.id))
    await message.reply(f"✅ {kind.title()} message {'updated' if editing else 'saved'}.")


@router.message(Command("setrules"))
async def set_rules(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin(message):
        return
    rules_text = _command_args(message)
    if not rules_text and message.reply_to_message:
        rules_text = message.reply_to_message.text or message.reply_to_message.caption or ""
    if not rules_text.strip():
        await message.reply("Usage: /setrules Your group rules here (or reply to a rules message).")
        return
    await db_pool.execute(
        """INSERT INTO group_rules(chat_id,rules_text) VALUES($1,$2)
           ON CONFLICT(chat_id) DO UPDATE SET rules_text=EXCLUDED.rules_text,updated_at=NOW()""",
        message.chat.id, rules_text.strip(),
    )
    _settings_cache.invalidate(("rules", message.chat.id))
    await message.reply("✅ Group rules saved. Members can use /rules to open them.")


@router.message(Command("deleterules"))
async def delete_rules(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin(message):
        return
    await db_pool.execute("DELETE FROM group_rules WHERE chat_id=$1", message.chat.id)
    _settings_cache.invalidate(("rules", message.chat.id))
    await message.reply("🗑️ Group rules deleted.")


@router.message(Command("rules"))
async def show_rules_button(message: Message, db_pool: asyncpg.Pool) -> None:
    exists = await db_pool.fetchval("SELECT EXISTS(SELECT 1 FROM group_rules WHERE chat_id=$1)", message.chat.id)
    if not exists:
        await message.reply("ℹ️ Group rules are not set yet. An admin can use /setrules.")
        return
    await message.answer("📜 Group Rules\nTap the button below to read them.", reply_markup=_rules_markup(message.chat.id))


@router.callback_query(F.data.startswith("greetings:rules:"))
async def reveal_rules(callback: CallbackQuery, db_pool: asyncpg.Pool) -> None:
    try:
        chat_id = int((callback.data or "").rsplit(":", 1)[1])
    except (ValueError, IndexError):
        await callback.answer("Invalid rules button.", show_alert=True)
        return
    if not callback.message or callback.message.chat.id != chat_id:
        await callback.answer("This rules button is not for this chat.", show_alert=True)
        return
    rules_text = await db_pool.fetchval("SELECT rules_text FROM group_rules WHERE chat_id=$1", chat_id)
    if not rules_text:
        await callback.answer("Group rules have not been set.", show_alert=True)
        return
    await callback.answer()
    await callback.bot.send_message(chat_id, f"📜 Group Rules\n\n{rules_text}")


@router.message(Command("setwelcome"))
async def set_welcome(message: Message, db_pool: asyncpg.Pool) -> None:
    await _save_greeting(message, db_pool, "welcome", False)


@router.message(Command("editwelcome"))
async def edit_welcome(message: Message, db_pool: asyncpg.Pool) -> None:
    await _save_greeting(message, db_pool, "welcome", True)


@router.message(Command("deletewelcome"))
async def delete_welcome(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin(message):
        return
    await db_pool.execute(
        "UPDATE group_greetings SET welcome_text=NULL,welcome_photo=NULL,welcome_video=NULL,welcome_button_label=NULL,welcome_button_url=NULL,updated_at=NOW() WHERE chat_id=$1",
        message.chat.id,
    )
    _settings_cache.invalidate(("greeting", message.chat.id))
    await message.reply("🗑️ Welcome message deleted.")


@router.message(Command("setgoodbye"))
async def set_goodbye(message: Message, db_pool: asyncpg.Pool) -> None:
    await _save_greeting(message, db_pool, "goodbye", False)


@router.message(Command("editgoodbye"))
async def edit_goodbye(message: Message, db_pool: asyncpg.Pool) -> None:
    await _save_greeting(message, db_pool, "goodbye", True)


@router.message(Command("deletegoodbye"))
async def delete_goodbye(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin(message):
        return
    await db_pool.execute(
        "UPDATE group_greetings SET goodbye_text=NULL,goodbye_photo=NULL,goodbye_button_label=NULL,goodbye_button_url=NULL,updated_at=NOW() WHERE chat_id=$1",
        message.chat.id,
    )
    _settings_cache.invalidate(("greeting", message.chat.id))
    await message.reply("🗑️ Goodbye message deleted.")


@router.message(F.chat.type.in_(GROUP_TYPES), F.new_chat_members)
async def welcome_new_members(message: Message, db_pool: asyncpg.Pool) -> None:
    row = await _cached_greeting(db_pool, message.chat.id)
    custom_text = row["welcome_text"] if row else None
    for member in message.new_chat_members:
        if custom_text:
            template = custom_text
        else:
            first_name = getattr(member, "first_name", "") or "friend"
            group_name = message.chat.title or "our group"
            prompt = [
                {
                    "role": "system",
                    "content": (
                        "Write one short, warm, varied Telegram group welcome message. "
                        "Use the member first name and group name. Choose naturally between Malayalam, "
                        "Manglish and English. No markdown or HTML, no claims about the person, "
                        "no more than 2 short sentences. Return only the message."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Welcome {first_name} to {group_name}. Make it friendly and not generic.",
                },
            ]
            generated = None
            if _welcome_ai_engine is not None:
                try:
                    generated = await _welcome_ai_engine._generate(prompt)
                except Exception:
                    generated = None
            if generated and generated.strip():
                template = escape(generated.strip()[:700])
            else:
                template = random.choice([
                    "🎉 Welcome {first} to {chatname}! സന്തോഷത്തോടെ ഇവിടെ കൂടിക്കോളൂ! ❤️",
                    "🌟 Hey {first}, welcome to {chatname}! പുതിയ കൂട്ടുകാരന്/കൂട്ടുകാരിക്ക് ഹൃദയം നിറഞ്ഞ സ്വാഗതം!",
                    "💐 {first}, {chatname}-ലേക്ക് സ്വാഗതം! Have fun and enjoy the community!",
                    "🤗 ഒരു വലിയ സ്വാഗതം {first}! {chatname}-ൽ നല്ല സൗഹൃദങ്ങൾ ഉണ്ടാകട്ടെ!",
                    "✨ Welcome aboard, {first}! {chatname} കുടുംബത്തിലേക്ക് സന്തോഷത്തോടെ സ്വാഗതം!",
                ])
        rendered = _render(template, member, message.chat.title or "")
        rendered, markup = _greeting_markup(rendered, row["welcome_button_label"] if row else None, row["welcome_button_url"] if row else None, message.chat.id)
        text, options, spoiler = _message_options(rendered)
        if row and row["welcome_photo"]:
            await message.answer_photo(row["welcome_photo"], caption=text, reply_markup=markup, has_spoiler=spoiler, **options)
        elif (row and row["welcome_video"]) or os.getenv("WELCOME_VIDEO_URL", "").strip():
            await message.answer_video((row["welcome_video"] if row else None) or os.getenv("WELCOME_VIDEO_URL", "").strip(), caption=text, reply_markup=markup, has_spoiler=spoiler, **options)
        else:
            await message.answer(text, reply_markup=markup, **options)


@router.message(F.chat.type.in_(GROUP_TYPES), F.left_chat_member)
async def goodbye_member(message: Message, db_pool: asyncpg.Pool) -> None:
    row = await _cached_greeting(db_pool, message.chat.id)
    if not row or not row["goodbye_text"]:
        return
    member = message.left_chat_member
    rendered = _render(row["goodbye_text"], member, message.chat.title or "")
    rendered, markup = _greeting_markup(rendered, row["goodbye_button_label"], row["goodbye_button_url"], message.chat.id)
    text, options, spoiler = _message_options(rendered)
    if row["goodbye_photo"]:
        await message.answer_photo(row["goodbye_photo"], caption=text, reply_markup=markup, has_spoiler=spoiler, **options)
    else:
        await message.answer(text, reply_markup=markup, **options)


@router.message(Command("lock"))
async def lock_commands(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin(message):
        return
    if _command_args(message).casefold() != "commands":
        await message.reply("Usage: /lock commands")
        return
    await db_pool.execute(
        """INSERT INTO group_command_locks(chat_id,commands_locked,updated_by) VALUES($1,TRUE,$2)
           ON CONFLICT(chat_id) DO UPDATE SET commands_locked=TRUE,updated_by=EXCLUDED.updated_by,updated_at=NOW()""",
        message.chat.id, message.from_user.id,
    )
    _settings_cache.invalidate(("command_lock", message.chat.id))
    await message.reply("🔒 Bot commands are now locked for regular members. Group admins can still use them.")


@router.message(Command("unlock"))
async def unlock_commands(message: Message, db_pool: asyncpg.Pool) -> None:
    if not await _admin(message):
        return
    if _command_args(message).casefold() != "commands":
        await message.reply("Usage: /unlock commands")
        return
    await db_pool.execute("UPDATE group_command_locks SET commands_locked=FALSE,updated_by=$2,updated_at=NOW() WHERE chat_id=$1", message.chat.id, message.from_user.id)
    _settings_cache.invalidate(("command_lock", message.chat.id))
    await message.reply("🔓 Bot commands are unlocked for group members.")


def register_greetings(pool: asyncpg.Pool, ai_engine: Any = None) -> Router:
    global _welcome_ai_engine
    _welcome_ai_engine = ai_engine
    router.message.middleware(PoolMiddleware(pool))
    router.callback_query.middleware(PoolMiddleware(pool))
    return router
