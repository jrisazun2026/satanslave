"""Generate a Pyrogram v2 user-account session string for the music assistant.

Run locally in a trusted terminal. Never run this on a public server or share
the generated string: it grants access to the Telegram account.
"""
import asyncio
import getpass
import os
import sys

from pyrogram import Client


def read_api_id() -> int:
    raw = os.getenv("API_ID") or input("Telegram API ID: ").strip()
    try:
        value = int(raw)
        if value <= 0:
            raise ValueError
        return value
    except ValueError:
        raise SystemExit("API_ID must be a positive integer.")


def read_api_hash() -> str:
    value = os.getenv("API_HASH") or getpass.getpass("Telegram API hash: ").strip()
    if not value:
        raise SystemExit("API_HASH cannot be empty.")
    return value


async def main() -> None:
    print("Pyrogram v2 String Session Generator")
    print("------------------------------------")
    print("Use your own Telegram account. Telegram will ask for your login code")
    print("and, if enabled, your two-step verification password.\n")

    api_id = read_api_id()
    api_hash = read_api_hash()
    client = Client(
        name="satanslave_session_generator",
        api_id=api_id,
        api_hash=api_hash,
        in_memory=True,
    )

    try:
        await client.start()
        session_string = await client.export_session_string()
        print("\nSUCCESS — copy the session string below into Railway as STRING_SESSION.")
        print("Do not send it to anyone or commit it to GitHub.\n")
        print(session_string)
    except Exception as exc:
        print(f"\nSession generation failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
    finally:
        if client.is_connected:
            await client.stop()


if __name__ == "__main__":
    asyncio.run(main())
