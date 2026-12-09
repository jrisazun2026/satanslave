# Pyrogram v2 String Session Generator

This is a standalone local utility for generating the **Pyrogram 2.x user-account**
session string used by SatanSlave's C++ music assistant. It does not change the
aiogram bot runtime and is not imported by the bot.

## Requirements

- Python 3.10+
- A Telegram API ID and API hash from https://my.telegram.org
- Access to the Telegram account that will act as the music assistant

## Windows setup

Open PowerShell in the repository folder:

```powershell
py -m venv .venv-session
.\.venv-session\Scripts\Activate.ps1
py -m pip install -r string_session/requirements.txt
py string_session/generate.py
```

The script asks for API ID and API hash if `API_ID` and `API_HASH` are not
already set in the environment. Pyrogram then asks for the phone number, login
code, and two-step verification password (if enabled).

## Optional environment variables

```powershell
$env:API_ID="123456"
$env:API_HASH="your_api_hash"
py string_session/generate.py
```

## Configure SatanSlave

1. Copy the generated string from the terminal.
2. Open the SatanSlave service variables in Railway.
3. Set `STRING_SESSION` to the full generated value.
4. Save and redeploy the service.

Do not add the session string to `.env.example`, source code, logs, screenshots,
or Git commits. Anyone who obtains it may control the Telegram user account.
Use a dedicated assistant account rather than your personal account when possible.
If it is exposed, revoke that Telegram session from Telegram's **Devices** settings.
