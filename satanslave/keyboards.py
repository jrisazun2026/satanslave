"""Inline keyboards used by the bot."""
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from satanslave.config import Settings


def start_keyboard(settings: Settings) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    owner_button = (
        InlineKeyboardButton(text="👑 Owner", url=settings.owner_url)
        if settings.owner_url.startswith(("https://", "http://"))
        else InlineKeyboardButton(text="👑 Owner", callback_data="info:owner")
    )
    support_button = (
        InlineKeyboardButton(text="🆘 Support", url=settings.support_url)
        if settings.support_url.startswith(("https://", "http://"))
        else InlineKeyboardButton(text="🆘 Support", callback_data="info:support")
    )
    builder.row(owner_button, support_button)
    builder.row(InlineKeyboardButton(text="👨‍👩‍👧‍👦 Our Family", callback_data="family:open"))
    builder.row(
        InlineKeyboardButton(text="🛡 Management", callback_data="management:open"),
        InlineKeyboardButton(text="🎵 Music", callback_data="music:open"),
    )
    builder.row(InlineKeyboardButton(text="📚 Help", callback_data="help:open"))
    return builder.as_markup()


def management_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛡 Group Helper", callback_data="grouphelper:open")],
        [InlineKeyboardButton(text="🔗 Connection", callback_data="connection:open")],
        [InlineKeyboardButton(text="🎭 Decorators", callback_data="decorators:open")],
        [InlineKeyboardButton(text="👋 Greetings", callback_data="greetings:open")],
        [InlineKeyboardButton(text="🌐 Global Ban", callback_data="globalban:open")],
        [InlineKeyboardButton(text="🔐 ACCESS", callback_data="access:open")],
        [InlineKeyboardButton(text="⚙️ Core", callback_data="core:open")],
        [InlineKeyboardButton(text="🎮 Games", callback_data="games:open")],
        [InlineKeyboardButton(text="💤 Inactive Members", callback_data="inactive:open")],
        [InlineKeyboardButton(text="💬 Chatbot", callback_data="chatbot:open")],
        [InlineKeyboardButton(text="📣 Mention", callback_data="mention:open")],
        [InlineKeyboardButton(text="🕵️ Tracking", callback_data="tracking:open")],
        [InlineKeyboardButton(text="🔑 Pyrogram String Session", callback_data="stringsession:open")],
        [InlineKeyboardButton(text="⬅️ Back to Start", callback_data="menu:back")],
    ])


def group_helper_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Commands & Usage", callback_data="grouphelper:commands")],
        [InlineKeyboardButton(text="⬅️ Back to Management", callback_data="management:open")],
    ])


def family_keyboard(settings: Settings) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for label, url in settings.family_links:
        builder.row(InlineKeyboardButton(text=label, url=url))
    builder.row(InlineKeyboardButton(text="⬅️ Back", callback_data="menu:back"))
    return builder.as_markup()


def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Back to Start", callback_data="menu:back")]
    ])
