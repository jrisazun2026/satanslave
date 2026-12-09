# Chatbot Plugin

KAVERI-inspired Malayalam/Manglish conversational character for Telegram groups.

## Telegram behaviour

SatanSlave’s Telegram Bot API account receives addressed group messages and sends Kaveri replies. The same bot account handles `/chatbot on|off|status` and all group-management commands. The fictional Kaveri character must not claim to be a real person and should be transparent about being an AI character if directly asked.

The chatbot only processes a group message when:
- A member replies to one of the bot’s messages.
- A member mentions the bot’s Telegram username.
- A member addresses one of the configured trigger names.

Ordinary group messages are not stored. Only explicit chatbot conversations are retained in PostgreSQL, separately for each group and member, with a rolling history of at most 20 messages.

For trigger-name detection (for example, “Kaveri”), disable Telegram privacy mode for the bot in BotFather or make the bot a group administrator. Mentions and replies can work with privacy mode enabled.

## Commands

Group admins:
- `/chatbot on` — enable this group.
- `/chatbot off` — disable this group.
- `/chatbot status` — view status and configured AI providers.

The plugin is disabled by default in each group.

## Railway variables

Configure at least one AI provider key. No separate Telegram user account, API ID, API Hash, or string session is required.

Required Railway variables:
The plugin accepts either the CHATBOT-prefixed provider names below or the original KAVERI names (`GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`), so existing provider variables can be reused:

| Variable | Provider | Where to get the key |
|---|---|---|
| `CHATBOT_GROQ_API_KEY` | Groq | https://console.groq.com/keys |
| `CHATBOT_GEMINI_API_KEY` | Google Gemini | https://aistudio.google.com/apikey |
| `CHATBOT_OPENROUTER_API_KEY` | OpenRouter | https://openrouter.ai/keys |

Optional tuning:
- `CHATBOT_TRIGGER_NAMES=Kaveri,കാവേരി,SatanSlave`
- `CHATBOT_MAX_INPUT_CHARS=1800`
- `CHATBOT_MAX_OUTPUT_TOKENS=120`
- `CHATBOT_MAX_CONCURRENT_REQUESTS=2`
- `CHATBOT_QUOTA_REQUEST_LIMIT=120`
- `CHATBOT_QUOTA_TOKEN_LIMIT=62200`
- `CHATBOT_QUOTA_RESERVE_PERCENT=15`
- `CHATBOT_ERROR_COOLDOWN=60`
- `CHATBOT_RATE_LIMIT_COOLDOWN=300`

The internal quota guard uses Asia/Kolkata windows beginning at 01:00 and 13:00. These are local safeguards only; provider-side quota and billing limits remain authoritative. A provider rate-limit response triggers cooldown and fallback to another configured provider.

## Storage and dependencies

- PostgreSQL stores per-group enablement, explicit chatbot conversation history, request cooldowns, internal quota counters and provider cooldowns.
- HTTPX sends requests to OpenAI-compatible provider endpoints.
- Aiogram middleware listens for addressed group messages and sends chatbot replies through the Telegram Bot API.
- No MongoDB or Redis service is required.
- No additional Railway database or service is required beyond SatanSlave's existing PostgreSQL database.
