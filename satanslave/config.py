"""Environment configuration for SatanSlave."""
from __future__ import annotations

import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class Settings:
    bot_token: str
    bot_name: str
    bot_description: str
    owner_url: str
    support_url: str
    family_links: tuple[tuple[str, str], ...]
    database_url: str
    start_image_url: str
    help_image_url: str
    ping_image_url: str
    ban_image_url: str


def _parse_family_links(raw: str) -> tuple[tuple[str, str], ...]:
    links: list[tuple[str, str]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        label, separator, url = line.partition("|")
        label, url = label.strip(), url.strip()
        if separator and label and url.startswith(("https://", "http://")):
            links.append((label, url))
    return tuple(links)


def get_bot_name() -> str:
    """Return the single configurable display name used across all plugins."""
    return os.getenv("BOT_NAME", "SatanSlave").strip() or "SatanSlave"


def load_settings() -> Settings:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN is required. Add it to the Railway variables or .env file.")
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required. Attach a Railway PostgreSQL database and expose DATABASE_URL.")
    return Settings(
        bot_token=token,
        bot_name=get_bot_name(),
        bot_description=os.getenv("BOT_DESCRIPTION", "An advanced Telegram group management assistant.").strip() or "An advanced Telegram group management assistant.",
        owner_url=os.getenv("OWNER_URL", "").strip(),
        support_url=os.getenv("SUPPORT_URL", "").strip(),
        family_links=_parse_family_links(os.getenv("FAMILY_LINKS", "")),
        database_url=database_url,
        start_image_url=os.getenv("START_IMAGE_URL", "").strip(),
        help_image_url=os.getenv("HELP_IMAGE_URL", "").strip(),
        ping_image_url=os.getenv("PING_IMAGE_URL", "").strip(),
        ban_image_url=os.getenv("BAN_IMAGE_URL", "").strip(),
    )
