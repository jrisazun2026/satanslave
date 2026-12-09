# Pyrogram v2 String Session plugin

This is a native SatanSlave bot plugin, not a standalone terminal script.

## Commands

- `/stringsession` — start generating a Pyrogram v2 user-account session in the bot's private chat.
- `/cancelstringsession` — cancel the current flow and close the temporary client.

The plugin asks for Telegram API ID, API hash, phone number, login code, and (if enabled) the 2-step verification password. The generated string is delivered only in the requesting user's private chat. Add it to Railway as `STRING_SESSION` and redeploy.

## Security

**Important:** the user sends API credentials, login code and possibly their 2-step password to the bot. The bot operator and running process can technically access those messages. Use this only with a SatanSlave instance you personally trust/control, and preferably use a dedicated assistant account rather than your personal Telegram account.

The plugin does not write credentials or generated sessions to PostgreSQL, files, or logs. It uses Pyrogram's in-memory session mode and attempts to delete sensitive incoming messages where Telegram permits it. Message deletion is best-effort and is not a security guarantee. Session data is held in process memory only for the active flow and is discarded after delivery, cancellation, error, or timeout.

If a session is exposed, revoke it from Telegram → Settings → Devices.
