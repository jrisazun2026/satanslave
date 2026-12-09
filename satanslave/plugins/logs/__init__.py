"""Centralized audit logs for moderation and bot lifecycle events."""
from __future__ import annotations

import logging
import os
from html import escape
from typing import Any

from aiogram import Router
from aiogram.enums import ChatType
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.types import ChatMemberUpdated, Message, User
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError

log = logging.getLogger(__name__)
router = Router(name="audit-logs")
GROUP_TYPES = {ChatType.GROUP, ChatType.SUPERGROUP}


def _destination() -> int | str | None:
    raw = os.getenv("LOG_CHANNEL_ID", "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return raw if raw.startswith("@") else None


def user_link(user: User | None) -> str:
    if not user:
        return "<i>Unknown</i>"
    label = escape(user.full_name or str(user.id))
    return f'<a href="tg://user?id={user.id}">{label}</a> (<code>{user.id}</code>)'


async def send_log(bot: Any, text: str) -> None:
    """Send one audit event; logging must never break the moderation action."""
    destination = _destination()
    if destination is None:
        return
    try:
        await bot.send_message(destination, text, disable_web_page_preview=True)
    except TelegramBadRequest as exc:
        log.warning(
            "Audit log delivery failed: Telegram rejected LOG_CHANNEL_ID (%s). "
            "Verify the numeric chat ID and ensure the bot is a member of that chat.",
            exc,
        )
    except TelegramForbiddenError as exc:
        log.warning(
            "Audit log delivery forbidden for LOG_CHANNEL_ID. Add the bot to the "
            "destination and grant permission to send messages. Details: %s",
            exc,
        )
    except Exception:
        log.exception("Unexpected error while sending audit log to LOG_CHANNEL_ID")


class StartLogMiddleware(BaseMiddleware):
    async def __call__(self, handler: Any, event: Message, data: dict[str, Any]) -> Any:
        if (
            event.chat.type == ChatType.PRIVATE
            and event.from_user
            and event.text
            and event.text.split(maxsplit=1)[0].split("@", 1)[0].lower() == "/start"
        ):
            await send_log(
                event.bot,
                "🚀 <b>BOT STARTED</b>\n\n"
                f"👤 Started by: {user_link(event.from_user)}\n"
                f"🆔 Private chat: <code>{event.chat.id}</code>",
            )
        return await handler(event, data)


@router.my_chat_member()
async def bot_membership_log(event: ChatMemberUpdated) -> None:
    if event.chat.type not in GROUP_TYPES:
        return
    old_status = event.old_chat_member.status
    new_status = event.new_chat_member.status
    if old_status in {"left", "kicked"} and new_status in {"member", "administrator"}:
        heading = "➕ <b>BOT ADDED TO GROUP</b>"
        detail = "The bot joined this group."
    elif new_status in {"left", "kicked"} and old_status not in {"left", "kicked"}:
        heading = "➖ <b>BOT REMOVED FROM GROUP</b>"
        detail = "The bot was removed or left this group."
    else:
        return
    title = escape(event.chat.title or "Unknown group")
    await send_log(
        event.bot,
        f"{heading}\n\n"
        f"🏷 Group: <b>{title}</b>\n"
        f"🆔 Group ID: <code>{event.chat.id}</code>\n"
        f"👤 Action by: {user_link(event.from_user)}\n"
        f"📌 {detail}",
    )


def register_logs() -> Router:
    return router
