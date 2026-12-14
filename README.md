# SatanSlave

An advanced Telegram group-management bot. Current modules: bilingual Start Menu, **LOGS**, **ACCESS**, **Group Helper**, **Connection**, **Decorators**, **Greetings**, **Global Ban**, **Core**, **Games**, **Inactive Members**, **MENTION**, **Chatbot**, **Tracking**, and **Pyrogram String Session**. No music playback code is included.

## Start Menu

- Bot introduction, Owner, Support and Our Family links
- Management menu → ACCESS, Group Helper, Connection, Decorators, Greetings, Global Ban, Core, Games, Mention, Inactive Members, Chatbot and Tracking
- Music button displays “Music features will be added soon!”
- Help lists installed plugin commands

## ACCESS — Sudo Management

ACCESS provides three protected permission levels:

- **Kings** — built-in IDs `8166700254`, `5660824579`, and `1254508607`. They receive Owner-equivalent bot-level access and are not shown by `/access`. These IDs are hardcoded and cannot be added or removed through staff commands.
- **Devs** — can use Global Ban plus all Sudoer moderation commands, including `/approval` and `/unapprove`.
- **Sudoers** — can use `/ban`, `/unban`, `/mute`, `/unmute`, `/tmute`, `/kick`, `/promote`, and `/demote`.

Commands (Owner and Kings only):
- `/addsudo USER_ID` or reply to a user with `/addsudo`
- `/delsudo USER_ID`
- `/adddev USER_ID` or reply to a user with `/adddev`
- `/deldev USER_ID`
- `/access` — lists Devs and Sudoers; built-in Kings are intentionally hidden.

Sudoer and Dev assignments are stored in PostgreSQL. No additional Railway variables are required; configure `OWNER_ID` with the bot owner's numeric Telegram ID. ACCESS roles do not bypass Telegram's permissions assigned to the bot itself: the bot still needs the relevant group admin rights to carry out moderation. Kings are hidden only from SatanSlave's own staff controller list; Telegram's native administrator list cannot be hidden by a bot.

## Group Helper

### Member management

| Command | Usage |
|---|---|
| /ban | Reply to a member, or /ban USER_ID |
| /unban | /unban USER_ID |
| /mute | Reply to a member, or /mute USER_ID |
| /unmute | Reply to a member, or /unmute USER_ID |
| /tmute | Reply to a member: /tmute 30m (s/m/h/d) |
| /kick | Reply to a member, or /kick USER_ID |
| /promote | Reply to a member, or /promote USER_ID |
| /demote | Reply to an admin, or /demote USER_ID |
| /approval | Reply to a restricted member to remove restrictions |
| /unapprove | Restore saved restrictions; if none were saved, applies a full mute |

Approval stores the member's previous restriction permissions in PostgreSQL so /unapprove can restore them. For a member who was not restricted before approval, /unapprove applies a full mute.

### Chat cleaning

- /purge: reply to the first message to delete; removes up to the latest 100 messages in that range.
- /cleancmd all: deletes tracked command messages.
- /cleancmd service: deletes tracked group/service-management command messages (pin, title, invite/link and similar).
- /cleancmd ban: deletes tracked ban/unban commands.
- /cleancmd mute: deletes tracked mute/unmute/tmute commands.
- /cleanservice all: deletes tracked Telegram service messages (joins/leaves, title/photo changes, pins, video-chat events and supported service updates).

Telegram only allows deletion of messages within its deletion time limit. The bot cannot clean service messages from before it was added or before it received those updates. Tracking begins after this plugin is deployed and the bot receives messages.


## Daily Quiz plugin (മലയാളം)\n\n- ഗ്രൂപ്പ് അഡ്മിൻ /dailyquiz on അയച്ചാൽ ദിവസവും 5 ചോദ്യങ്ങൾ സ്വയം വരും; /dailyquiz off വഴി നിർത്താം.\n- ഓരോ ദിവസവും സമയങ്ങൾ ക്രമരഹിതമായി മാറും; അംഗങ്ങൾ സജീവമല്ലെങ്കിലും ചോദ്യങ്ങൾ നിശ്ചയിച്ച സമയത്ത് വരും.\n- 3 എഴുത്ത് ചോദ്യങ്ങളും 2 ഫോട്ടോ ചോദ്യങ്ങളും; കേരളം, മലയാള സിനിമ, പൊതുവിജ്ഞാനം, ചരിത്രം, കായികം, ശാസ്ത്രം, സാങ്കേതികവിദ്യ തുടങ്ങിയ വിഭാഗങ്ങൾ.\n- ചോദ്യങ്ങൾ, നാല് ഓപ്ഷനുകൾ, ശരിയുത്തരം, വിശദീകരണം എന്നിവ മലയാളത്തിൽ മാത്രം.\n- ഓരോ ചോദ്യത്തിനും 30 സെക്കൻഡ്; 5 സെക്കൻഡ് ഇടവേളയിൽ ടൈമർ പുതുക്കുന്നു. ശരിയുത്തരത്തിന് 10 പോയിന്റ്.\n- /quizrank daily, /quizrank weekly, /quizrank all, /myquizscore എന്നിവ ഉപയോഗിച്ച് പോയിന്റുകൾ കാണാം.\n- ഷെഡ്യൂളും നിലവിലെ ചോദ്യവും ഉത്തരങ്ങളും സ്കോറുകളും PostgreSQL-ൽ സൂക്ഷിക്കുന്നു; restart/redeploy കഴിഞ്ഞും തുടരും. പുതിയ Railway variable അല്ലെങ്കിൽ database migration ആവശ്യമില്ല.\n\n## Malayalam Movie Puzzle plugin

- `/moviegame` — start a Malayalam cinema title guessing game in a group.
- Guess the hidden title by sending the movie name in the group.
- Hint and reveal-letter buttons are available; revealing letters and using a hint reduce the points for that answer.
- Correct answers award points and the session leaderboard is stored in the existing PostgreSQL `games_sessions` table.
- Skip, next-puzzle, leaderboard and end-game controls are included.
- The game uses a curated built-in list of Malayalam movie titles and clues; no additional Railway variables or database migrations are required.

## Player Hide & Seek plugin (മലയാളം)

- `/hidenseek` — ഗ്രൂപ്പിൽ 3–20 പേർക്ക് ഒളിച്ചുകളി ആരംഭിക്കാം.
- പട്ടികയിൽ **ചേരുക** അമർത്തി കളിക്കാർ പങ്കെടുക്കുക. കളി തുടങ്ങുന്നയാൾ **കളി തുടങ്ങുക** അമർത്തണം.
- ഓരോ റൗണ്ടിലും ഒരാളെ രഹസ്യമായി **ഒളിക്കുന്നയാൾ** ആയി തിരഞ്ഞെടുക്കും. അയാൾക്ക് 45 സെക്കൻഡിനുള്ളിൽ ഒരു ഒളിസ്ഥലം തിരഞ്ഞെടുക്കാം.
- ബാക്കിയുള്ളവർ **അന്വേഷകർ** ആണ്. ഗ്രൂപ്പിൽ ലഭിക്കുന്ന സ്ഥലങ്ങളുടെ ബട്ടണുകളിൽ നിന്ന് ഓരോരുത്തർക്കും ഒരു ഉത്തരം തിരഞ്ഞെടുക്കാം.
- ആദ്യം ശരിയായ സ്ഥലം കണ്ടെത്തുന്ന അന്വേഷകന് 5 പോയിന്റ്. 90 സെക്കൻഡിനുള്ളിൽ ആരും കണ്ടെത്തിയില്ലെങ്കിൽ ഒളിക്കുന്നയാൾക്ക് 3 പോയിന്റ്.
- ഒളിക്കുന്നയാൾക്ക് സമയത്തിനുള്ളിൽ സ്ഥലം തിരഞ്ഞെടുക്കാനായില്ലെങ്കിൽ ആ റൗണ്ടിൽ പോയിന്റ് ലഭിക്കില്ല.
- കളി തുടങ്ങുന്നയാൾക്ക് അടുത്ത റൗണ്ട് തുടങ്ങാനും പോയിന്റുകൾ കാണാനും കളി അവസാനിപ്പിക്കാനും കഴിയും.
- എല്ലാവരും ബോട്ടിന്റെ സ്വകാര്യ ചാറ്റിൽ `/start` അയച്ചിരിക്കണം. രഹസ്യ റോൾ സ്വകാര്യ സന്ദേശമായാണ് ലഭിക്കുക.
- സ്കോറും കളിയുടെ നിലയും നിലവിലുള്ള PostgreSQL `games_sessions` പട്ടികയിൽ സൂക്ഷിക്കുന്നു. പുതിയ Railway variable-ഓ database migration-ഓ ആവശ്യമില്ല.

## Pyrogram v2 String Session plugin

Open Management → **Pyrogram String Session**, or use these commands in the bot's private chat:

- `/stringsession` — start a guided Pyrogram v2 user-account login and generate a session string.
- `/cancelstringsession` — cancel the current flow and close the temporary client.

The plugin asks for API ID, API hash, phone number, Telegram login code, and the 2-step verification password if enabled. It sends the generated `STRING_SESSION` only to the requesting user's private chat. Add that value to Railway → SatanSlave service → Variables as `STRING_SESSION`, then redeploy.

**Security warning:** credentials and login codes are sent to the bot process. Use this only with a bot instance you personally trust and control, preferably with a dedicated assistant account. The plugin does not write credentials or sessions to PostgreSQL, files, or logs; it uses an in-memory Pyrogram client and attempts best-effort deletion of sensitive incoming messages. Telegram may reject deletion, so this is not a security guarantee. Revoke an exposed session from Telegram → Settings → Devices.

## Required Railway variables

- BOT_TOKEN: Telegram bot token.
- DATABASE_URL: PostgreSQL connection URL. Attach a Railway PostgreSQL database and expose its connection URL to the service.

`BOT_NAME` — the bot's display name used throughout plugin messages, menus, help text and bot-generated replies. Defaults to `SatanSlave` when unset. Change this one Railway variable to rebrand the bot internally; it does not change the Telegram name or @username set through BotFather.

Optional menu variables: BOT_DESCRIPTION, OWNER_URL, SUPPORT_URL, FAMILY_LINKS.

## Media configuration (Catbox direct URLs)

Add these optional Railway Variables to customize the bot's media. Upload the file to Catbox and paste the **direct file URL** (usually `https://files.catbox.moe/...`), not a Catbox album/page URL.

- `START_IMAGE_URL` — photo attached to the private `/start` menu.
- `HELP_IMAGE_URL` — photo attached to `/help`.
- `PING_IMAGE_URL` — photo used by `/ping`; the caption shows response time.
- `BAN_IMAGE_URL` — photo used in successful `/ban` and `/gban` confirmations.
- `WELCOME_VIDEO_URL` — default video sent with welcome messages in groups that have a welcome message configured. A group-specific video saved with `/setwelcome` takes priority; a group-specific welcome photo takes priority over the global video.

All five variables are optional. Leave a value empty to use the normal text response/no global video. If a configured image URL cannot be sent, the bot falls back to its text response.

### Group-specific welcome video

For best Telegram playback compatibility, use an MP4 video (H.264 video with AAC audio). A group admin can reply to a Telegram video with `/setwelcome Welcome {mention} to {chatname}!` (or `/editwelcome ...`) to save that video for that group. The video file ID and welcome text are stored in PostgreSQL. A reply to a photo continues to configure a welcome photo. `/deletewelcome` clears the saved welcome text, photo, and video for that group.

Use a direct Catbox media link for the environment variables. Catbox's anonymous uploads may be removed after two years without access; consult its current FAQ if long-term retention is important.

## Bot permissions

Add the bot as a group administrator with:
- Delete messages
- Ban users / Restrict members
- Promote members (only for /promote and /demote)

Commands also check the invoking administrator's permissions. Telegram group defaults and admin privileges can affect whether an action succeeds.

## Connection plugin (remote group management)

Open the bot's Management menu → **Connection**, or use these commands in the bot's private chat:

- `/connect -1001234567890` — connect by numeric chat ID.
- `/connect @publicgroup` — connect a public group username.
- `/connect https://t.me/publicgroup` — connect by public group link.
- `/mygroups` — show the active connected group.
- `/disconnect` — remove the active connection.

Each user can have one active group connection at a time. Connecting another group replaces the previous selection. The user must be an administrator of that group, and the bot must already be a group administrator. Remote Group Helper commands are permission-checked against the connected group; use numeric target user IDs in PM, for example `/ban 123456789`, `/mute 123456789`, or `/tmute 30m 123456789`. Responses are sent privately. `/purge` requires replying to a message in the group and therefore remains group-only. Cleanup commands act on messages tracked by the bot in the connected group.

**Private invite links** (such as `https://t.me/+...`) cannot be converted to a chat ID by Telegram's Bot API. Add the bot to that group and connect using its numeric chat ID, or use its public username/link.

## Database and persistence

PostgreSQL is the single source of truth for all group settings, plugin configuration, access roles, activity records, game sessions, chatbot history and other persistent data. SQLite and Railway's temporary application filesystem are not used for persistent state.

- All plugins share one asynchronous PostgreSQL connection pool. The pool is configured for up to 10 concurrent connections, a 30-second command timeout and connection recycling.
- Startup verifies the database connection and creates missing plugin tables/indexes with non-destructive `CREATE TABLE/INDEX IF NOT EXISTS` statements.
- Frequently-read group settings (greetings, command locks, decorator filters and chatbot enabled state) use a short-lived in-process cache. PostgreSQL remains authoritative; writes invalidate the corresponding cache, and cached values naturally expire within 3–10 seconds.
- Primary keys and query-specific indexes support group/user lookups. An additional partial index accelerates pending inactive-member scans.
- A Railway service restart or code redeploy does not erase PostgreSQL data, provided the attached PostgreSQL service and its volume are retained. Do not delete/recreate the database service when redeploying the bot.
- Configure Railway backups/PITR for the PostgreSQL service where available. Application code cannot recover data if the database service/volume itself is deleted or corrupted.

Keep the same `DATABASE_URL` attached to the bot service across deployments. Do not replace it with a local file path.

## Development rule

All changes and plugins are committed directly to the main branch; no feature or fix branches.

## Run locally

    python -m pip install -r requirements.txt
    cp .env.example .env
    # Set BOT_TOKEN and DATABASE_URL
    python bot.py


## Decorators plugin

Decorators stores independent filters for each group in PostgreSQL. Group administrators can manage them:

| Command | Usage |
|---|---|
| /filter | Show command guide |
| /addfilter | `/addfilter trigger | reply text` |
| /addemoji | `/addemoji trigger | 😍` |
| /addcine | `/addcine trigger | short dialogue` |
| /addvideo | Reply to a Telegram video with `/addvideo trigger` |
| /addbutton | `/addbutton trigger | reply text | Button label | https://example.com` |
| /addai | `/addai trigger | instructions` |
| /stop | `/stop trigger` |
| /filters | List this group's filters |

A filter triggers when its phrase appears in a normal group text or caption. The longest matching trigger is preferred. A trigger can have one active filter per group; adding the same trigger replaces its previous filter. Video filters store Telegram file IDs, so the source video must remain accessible to Telegram.

AI filters use an OpenAI-compatible Chat Completions API. Optional Railway variables:
- `AI_API_KEY` — required only for AI filters.
- `AI_BASE_URL` — optional; defaults to `https://api.openai.com/v1`.
- `AI_MODEL` — optional; defaults to `gpt-4o-mini`.

AI calls are not made unless an AI filter matches. Without `AI_API_KEY`, AI filters remain stored but return a configuration notice when triggered.

Cinema-style filters use a group-admin-managed collection of short responses added with `/addcine`. This version does not scrape copyrighted movie dialogue websites or automatically download dialogue collections; admins add and curate the phrases they have permission to use. The plugin does not bundle a third-party AI or dialogue API.

Decorators currently runs on group messages. Admin commands are group-only; remote PM management through Connection is not enabled for this plugin yet.


## Greetings plugin

The Greetings plugin stores group-specific welcome and goodbye templates in PostgreSQL. Group admins can configure text-only messages or reply to a photo with the setup command to use that photo. An optional inline URL button can be included.

Commands:
- `/setwelcome Message text` or reply to a photo with `/setwelcome Message text`
- `/editwelcome Message text`
- `/deletewelcome`
- `/setgoodbye Message text`
- `/editgoodbye Message text`
- `/deletegoodbye`
- `/lock commands` — blocks bot commands from regular members; admins remain exempt.
- `/unlock commands` — removes that restriction.

Optional button format: `Message text | Button label | https://example.com`.
Supported placeholders: `{first}`, `{last}`, `{username}`, `{mention}`, `{chatname}`.


## Global Ban plugin

Global Ban is a bot-wide ban registry backed by PostgreSQL. ACCESS Owners, Kings and Devs (plus any legacy GBAN_ADMINS) can operate it. It requires both a non-empty reason and screenshot evidence for every new Global Ban. The screenshot is stored as a Telegram file reference and can be reviewed with `/gbaninfo`.

Commands (only the configured bot owner and Global Ban admins and ACCESS Devs/Kings can use these):
- Reply to a target user's message with a screenshot attached and caption/command `/gban REASON`.
- Or send `/gban USER_ID REASON` with a screenshot attached.
- `/ungban USER_ID` — revoke the active Global Ban.
- `/gbaninfo USER_ID` — view the reason and saved screenshot.

Set these Railway variables:
- `OWNER_ID` — numeric Telegram user ID of the bot owner.
- `GBAN_ADMINS` — optional comma-separated Telegram user IDs allowed to use Global Ban, e.g. `123456789,987654321`.

The plugin records groups where the bot receives messages, bans the target in those groups when Telegram permissions allow, and checks new group members against the active Global Ban registry. The bot must be an administrator with Ban Users permission in each group. Groups the bot has never observed are not included in the immediate ban sweep; enforcement happens when a banned user joins a group where the bot is present and receives the join update.

On unban, only group bans recorded as performed by this Global Ban plugin are lifted, so an unrelated pre-existing local ban is not intentionally removed. Unbanning does not re-add a user to groups.


Submitted screenshot files are retained as evidence and shown by `/gbaninfo`; the bot does not independently verify whether a screenshot is authentic. Global Ban enforcement is limited by Telegram's admin permissions and the groups the bot has observed or receives a new-member update from.


## Core plugin

| Command | Usage |
|---|---|
| /id | Show the current chat ID; reply to a user/chat or provide a username / ID to look it up. |
| /info | Show available public information about a user; reply to a user or use a username / ID. |
| /pin | Reply to the message to pin, then send /pin. |
| /unpin | Reply to unpin one message; use /unpin without a reply to unpin all pinned messages. |
| /report | Reply to a message with /report [reason] to report it to admins. |
| /ping | Show a Pong response and approximate response time, optionally with `PING_IMAGE_URL`. |

Pinning requires the invoking admin and bot to have the relevant pin permission. In channels, Telegram's edit-messages permission is accepted. User details are limited to information the Telegram Bot API makes available to this bot; private data such as phone numbers is not exposed.

Reports are sent to `REPORT_CHAT_ID` when set. Configure this as the numeric ID of an admin log group/channel where the bot can post. If it is not set, the bot posts a report card in the source group and tags available human admins. The bot copies the reported message into the configured report destination so admins can inspect the content.

## Games plugin

The Games plugin stores active sessions and scores in PostgreSQL.

Commands:
- `/games` — list available games.
- `/uno` — create a UNO lobby (2–10 players).
- `/kallan` — create a Kallan & Police lobby (4–16 players).\n- `/handcricket` — create a 1v1 Hand Cricket lobby.
- `/gamehelp` — show the rules.
- `/kallanpoints ROLE POINTS` — host changes a role's score in the latest Kallan & Police game (0–100000).

### Kallan & Police

The classic Raja–Mantri–Kallan–Police party game is adapted for Telegram groups. A lobby supports 4–16 players. Every round randomly assigns one secret role per player, including exactly one Police and one Kallan; the remaining players receive court roles (Raja, Rani, Yuvaraja, Mantri, Senapathi, Rajaguru, Rajakumari, Vaidyan, Asthana Kavi, Khajanji, Dhoothan, Kaavalkaran, Paachakan and Vidooshakan). Each player receives a private message with a button to reveal their own role. The Police gets exactly one guess in the group. A correct guess catches the Kallan; a wrong guess lets the Kallan escape. Scores carry across rounds, and the host can start another round. The default role points can be customized with `/kallanpoints ROLE POINTS`. Every participant must open the bot and press `/start` before the game starts so secret roles can be delivered privately.

### UNO

Each player receives 7 private cards. Match the top discard by colour or symbol, or play a Wild. Draw when you cannot play. First player to empty their hand wins. Private cards are delivered through the bot, so every participant must press `/start` first.

Chess, Indian Rummy and Ludo have been removed from the Games menu and command handlers.

## Inactive Members plugin

The plugin tracks group message activity in PostgreSQL and warns members who have not sent a message for more than 7 days. Group admins and bots are excluded. After warning members, the bot posts an inactivity report in the group for admins.

Admin commands (group-only):
- `/inactive on` — enable warnings (enabled by default for groups the bot tracks).
- `/inactive off` — disable warnings for this group.
- `/inactive status` — show the current setting.
- `/inactive report` — list currently unreported inactive members.

The background scan runs every 6 hours. A member is warned once for each inactivity period; sending a new message resets their warning state. Activity tracking begins after deployment, so existing members are added when they next send a message. The bot must be able to read group messages (disable privacy mode or make it an admin) and send messages in the group. No extra Railway environment variables are required.


## MENTION plugin

Group administrators can start controlled member-tagging activity:

- `/mention all [message]` — mention all recorded human members.
- `/mention all w/o [message]` — mention recorded human members with invisible link text (names are not displayed).
- `/all [message]` or `@all [message]` — shortcut to mention all recorded human members.
- `/mention adm [message]` — mention the current group administrators.
- `/mention stop` — cancel the active mention activity in this group.

There is no fixed 5-member (or other arbitrary member-count) cap. The plugin uses the PostgreSQL `inactive_member_activity` roster, and adds every current human group administrator—including the owner—even if the bot has not yet observed their messages. Bots are excluded. Telegram's Bot API does not expose a complete member list for ordinary groups, so regular members are mentionable after the bot has observed their messages or join events; members it has never observed cannot be discovered automatically. Long runs are split into Telegram-safe message batches and paced with a delay to reduce flood-limit errors. Only group administrators can start a mention run; any member can use `/mention stop` to stop an ongoing run.

## Chatbot plugin

SatanSlave includes a KAVERI-inspired, Malayalam/Manglish-first fictional group character. The Telegram identity remains the bot account (not a personal userbot). The chatbot only responds when a member replies to the bot, mentions its @username, or addresses it by a configured trigger name. It does not process or save ordinary group messages.

Group admins can control it independently in each group:
- `/chatbot on` — enable the chatbot.
- `/chatbot off` — disable it.
- `/chatbot status` — view status and configured providers.

At least one provider key is required. Existing KAVERI variables (GROQ_API_KEY, GEMINI_API_KEY, OPENROUTER_API_KEY) are also accepted, so the same provider keys can be reused:
- `CHATBOT_GROQ_API_KEY`
- `CHATBOT_GEMINI_API_KEY`
- `CHATBOT_OPENROUTER_API_KEY`

Optional settings: `CHATBOT_TRIGGER_NAMES`, `CHATBOT_MAX_INPUT_CHARS`, `CHATBOT_MAX_OUTPUT_TOKENS`, `CHATBOT_MAX_CONCURRENT_REQUESTS`, `CHATBOT_QUOTA_REQUEST_LIMIT`, `CHATBOT_QUOTA_TOKEN_LIMIT`, `CHATBOT_QUOTA_RESERVE_PERCENT`, `CHATBOT_ERROR_COOLDOWN`, and `CHATBOT_RATE_LIMIT_COOLDOWN`. Defaults are documented in `.env.example`.

For name-based triggers such as “Kaveri”, Telegram privacy mode must be disabled or the bot must be an admin; @mentions and replies to the bot can work with privacy mode enabled. The plugin uses HTTPX and PostgreSQL only; it does not require KAVERI's MongoDB or Redis services. Only conversations that explicitly address the chatbot are retained, separately per group and member, with a rolling limit of 20 messages. Internal quota windows use Asia/Kolkata 01:00 and 13:00 boundaries; these are guardrails and do not reset provider-side quotas. Provider 429 and error responses trigger cooldown and fallback to another configured provider.


## LOGS — centralized audit channel/group

Set the optional Railway variable `LOG_CHANNEL_ID` to a destination chat ID (private supergroup IDs normally start with `-100`). The destination can be a private group or private channel. Add the bot to that destination; make it an administrator in a channel with permission to post messages. In a group, allow it to send messages. Leave the variable empty to disable audit logs.

The plugin logs successful ordinary `/ban` and `/unban` actions, Global Ban and Global Unban actions (including the reason and group sweep result), users who send `/start` to the bot in private chat, and bot join/removal events in groups. For group membership events Telegram supplies the actor where available; otherwise the actor may be shown as unknown. Failed moderation attempts are not reported as successful actions.


## Tracking plugin

Tracking is a SangMata-style, per-group history of members' visible display-name and username changes.

Commands:
- `/history` — show your recorded changes.
- Reply to a member's message with `/history`, or use `/history USER_ID`, to view that member's history.
- `/allhistory` — show the latest 20 profile changes recorded in this group.
- `/tracking status` — show whether change alerts are enabled.
- `/tracking on` or `/tracking off` — group admins can enable or silence change alerts. Turning alerts off does not stop history collection.

**Telegram limitation:** The Telegram Bot API does not send bots live profile-change events and does not expose a member's profile bio history. Tracking therefore compares the visible name and username whenever that member next sends a message in the group (or appears in a join event). A change is recorded and, if alerts are enabled, announced at that point—not at the instant the member edits their profile. Profile-photo and bio history are not included. No second userbot or Music Assistant session is created.

Tracking records and group alert settings are stored in PostgreSQL and survive bot restarts/redeployments.
