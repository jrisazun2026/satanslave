"""Telegram command and callback handlers."""
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message

from satanslave.config import Settings
from satanslave.keyboards import back_keyboard, family_keyboard, group_helper_keyboard, management_keyboard, start_keyboard

router = Router()


async def _safe_edit_text(message: Message, text: str, **kwargs) -> None:
    """Edit text or the caption of a media-backed menu message."""
    try:
        if message.photo or message.video or message.animation:
            await message.edit_caption(caption=text, **kwargs)
        else:
            await message.edit_text(text, **kwargs)
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


def _intro(settings: Settings, first_name: str) -> str:
    return (
        f"👋 Hello, <b>{escape(first_name)}</b>!\n\n"
        f"🔥 <b>{escape(settings.bot_name)}</b>\n{escape(settings.bot_description)}\n\n"
        "🛡️ Powerful tools for safer, cleaner and better-managed Telegram communities.\n"
        "🌐 Interface: English + മലയാളം\n\n<i>Choose an option below to get started.</i>"
    )


def register_handlers(settings: Settings) -> Router:
    @router.message(CommandStart())
    async def start_handler(message: Message) -> None:
        first_name = message.from_user.first_name if message.from_user else "there"
        text = _intro(settings, first_name)
        if settings.start_image_url:
            try:
                await message.answer_photo(settings.start_image_url, caption=text, reply_markup=start_keyboard(settings))
                return
            except Exception:
                pass
        await message.answer(text, reply_markup=start_keyboard(settings))

    @router.message(Command("help"))
    async def help_command_handler(message: Message) -> None:
        text = (
            f"📚 <b>{escape(settings.bot_name)} Help</b>\n\n<b>Core</b>\n/id /info /pin /unpin /report /ping\n\n<b>Group Helper</b>\n"
            "/ban /unban /mute /unmute /tmute /kick\n"
            "/promote /demote /approval /unapprove\n/purge /cleancmd /cleanservice\n\n<b>ACCESS</b>\n/access /addsudo /delsudo /adddev /deldev\n\n<b>Greetings</b>\n/setwelcome /editwelcome /deletewelcome\n/setgoodbye /editgoodbye /deletegoodbye\n/lock commands /unlock commands\n\n<b>Global Ban</b>\n/gban /ungban /gbaninfo\n\n<b>Music</b>\n/play /vplay /pause /resume /skip /end\n\n<b>Games</b>\n/games /gamehelp /uno /kallan /handcricket /moviegame /hidenseek /dailyquiz /quizrank /myquizscore\n\n<b>XP & Levels</b>\n/level /xprank /dailyreward /achievements\n/addxp /removexp /resetxp (admins)\n/inactive on /off /status /report\n/chatbot on /off /status\n\n<b>MENTION</b>\n/mention all [message] /mention all w/o [message]\n/mention adm [message] /mention stop\n\n<b>Tracking</b>\n/history — member profile history\n/allhistory — recent group changes\n/tracking on|off|status — alerts\n\n<b>Pyrogram String Session</b>\n/stringsession — generate session in private chat\n/cancelstringsession — cancel generation\n\n<b>Decorators</b>\n/filter /addfilter /addemoji /addcine /addvideo /addbutton /addai /stop /filters"
        )
        if settings.help_image_url:
            try:
                await message.answer_photo(settings.help_image_url, caption=text, reply_markup=back_keyboard())
                return
            except Exception:
                pass
        await message.answer(text, reply_markup=back_keyboard())

    @router.callback_query(F.data.in_({"info:owner", "info:support"}))
    async def info_link_handler(callback: CallbackQuery) -> None:
        text = "👑 Owner contact link will be added soon." if callback.data == "info:owner" else "🆘 Support link will be added soon."
        await callback.answer(text, show_alert=True)

    @router.callback_query(F.data == "family:open")
    async def family_handler(callback: CallbackQuery) -> None:
        text = (
            "👨‍👩‍👧‍👦 <b>Our Family</b>\n\nChoose one of our official community groups or channels below. ❤️"
            if settings.family_links else
            "👨‍👩‍👧‍👦 <b>Our Family</b>\n\nFamily group links will be added soon. ❤️"
        )
        if callback.message:
            await _safe_edit_text(callback.message,text, reply_markup=family_keyboard(settings))
        await callback.answer()

    @router.callback_query(F.data == "music:open")
    async def music_menu_handler(callback: CallbackQuery) -> None:
        text = (
            "🎧 <b>SATANSLAVE MUSIC PLAYER</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n\n"
            "🎵 <b>PLAY AUDIO</b>\n"
            " /play <code>song name</code>\n"
            " └ YouTube song / link വഴി ഗ്രൂപ്പ് Voice Chat-ൽ പാട്ട് പ്ലേ ചെയ്യാം.\n\n"
            "🎬 <b>PLAY VIDEO</b>\n"
            " /vplay <code>video name</code>\n"
            " └ വീഡിയോയും ഓഡിയോയും Voice Chat-ൽ സ്ട്രീം ചെയ്യാം.\n\n"
            "🎛️ <b>PLAYER CONTROLS</b>\n"
            " /pause — Pause\n"
            " /resume — Resume\n"
            " /skip — അടുത്ത പാട്ട്\n"
            " /end — Player നിർത്തുക\n\n"
            "📜 <b>PLAYER BUTTONS</b>\n"
            "Pause / Resume · Skip · Queue\n"
            "Volume 1–10 · Bass 0–10\n\n"
            "⚙️ <b>REQUIREMENTS</b>\n"
            "• Group-ൽ Voice Chat active ആയിരിക്കണം.\n"
            "• Assistant user account ഗ്രൂപ്പിൽ ഉണ്ടായിരിക്കണം.\n"
            "• Player controls ഉപയോഗിക്കാൻ group admin permission വേണം.\n\n"
            "<i>Music Engine C++ worker ഉപയോഗിക്കുന്നു. Radio player വേറിട്ട സംവിധാനമായി തുടരും.</i>"
        )
        if callback.message:
            await _safe_edit_text(callback.message, text, reply_markup=back_keyboard())
        await callback.answer()

    @router.callback_query(F.data == "stringsession:open")
    async def string_session_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(
                callback.message,
                "🔑 <b>Pyrogram v2 String Session</b>\n\n"
                "/stringsession — generate a user-account session in this private chat.\n"
                "/cancelstringsession — cancel the current login flow.\n\n"
                "You will be asked for API_ID, API_HASH, phone number, Telegram login code, "
                "and 2-step password if enabled. The session is sent only to your private chat "
                "and is not stored in PostgreSQL.\n\n"
                "⚠️ Use only a bot instance you personally trust: credentials and login codes "
                "are sent to the bot process. Prefer a dedicated assistant account.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "management:open")
    async def management_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,"🛡️ <b>Management</b>\n\nChoose a management plugin.", reply_markup=management_keyboard())
        await callback.answer()

    @router.callback_query(F.data == "decorators:open")
    async def decorators_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "🎭 <b>Decorators</b>\n\nAutomatic group replies with text, emoji, Malayalam cinema-style dialogue, video, URL buttons and optional AI replies.\n\n"
                "<b>Commands</b>\n/filter — usage guide\n/addfilter — text reply\n/addemoji — emoji reply\n/addcine — cinema-style reply\n"
                "/addvideo — reply to a video to save it\n/addbutton — reply with a URL button\n/addai — AI reply\n/stop — remove filter\n/filters — list filters\n\n"
                "Only group admins can add or remove filters. Each group has a separate filter list.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "greetings:open")
    async def greetings_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "👋 <b>Greetings</b>\n\n"
                "<b>Welcome</b>\n/setwelcome, /editwelcome, /deletewelcome\n\n"
                "<b>Goodbye</b>\n/setgoodbye, /editgoodbye, /deletegoodbye\n\n"
                "<b>Command Lock</b>\n/lock commands — restrict bot commands to admins\n/unlock commands — allow members again\n\n"
                "Set a message with text, or reply to a photo/video with the command. Optional button format: "
                "<code>Message text | Button label | https://example.com</code>. "
                "Placeholders: {first}, {last}, {username}, {mention}, {chatname}.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "games:open")
    async def games_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "🎮 <b>Games</b>\n\n"
                "/games — list games\n/uno — create UNO lobby\n/kallan — create Kallan & Police lobby (4–16 players)\n"
                "/handcricket — create a 1v1 Hand Cricket lobby\n/moviegame — start Malayalam cinema name puzzle\n/hidenseek — 3–20 പേർക്ക് ഒളിച്ചുകളി തുടങ്ങാം\n/dailyquiz on|off|status — ദിവസത്തെ ക്വിസ് നിയന്ത്രിക്കുക\n/quizrank — പോയിന്റ് പട്ടിക\n/myquizscore — സ്വന്തം സ്കോർ\n/gamehelp — show step-by-step rules\n\n"
                "ഗ്രൂപ്പിലെ പട്ടികയിൽ നിന്ന് കളിയിൽ ചേരുക. കള്ളനും പോലീസും, ഹാൻഡ് ക്രിക്കറ്റ്, ഒളിച്ചുകളി എന്നിവയുടെ രഹസ്യ വിവരങ്ങൾ സ്വകാര്യ സന്ദേശമായി ലഭിക്കും. അതിനാൽ എല്ലാവരും ആദ്യം ബോട്ടിന് /start അയക്കണം.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "mention:open")
    async def mention_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "📣 <b>MENTION</b>\n\n"
                "/mention all [message] — tag members recorded from group messages and join events.\n"
                "/mention all w/o [message] — tag members using invisible names.\n"
                "/mention adm [message] — tag the current group administrators.\n"
                "/mention stop — stop an ongoing mention activity.\n\n"
                "Only group administrators can start mentions. The bot can tag only members it has observed and stored; "
                "Telegram does not provide bots with a complete member list. Large lists are sent in batches.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()


    @router.callback_query(F.data == "tracking:open")
    async def tracking_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(
                callback.message,
                "🕵️ <b>Tracking</b>\\n\\n"
                "SangMata-style group member profile history. The bot records visible name and username changes when a member next sends a message.\\n\\n"
                "<b>Commands</b>\\n"
                "/history — show your history; reply to a member or add USER_ID to view theirs.\\n"
                "/allhistory — show the latest 20 changes in this group.\\n"
                "/tracking status — show alert status.\\n"
                "/tracking on|off — enable or silence change alerts (admins).\\n\\n"
                "<i>Telegram Bot API does not provide live profile-change events or profile bio/photo history. Changes are detected on the member's next group message; collection continues when alerts are off.</i>",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "chatbot:open")
    async def chatbot_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "💬 <b>Chatbot</b>\n\n"
                "KAVERI-style Malayalam/Manglish conversational character. The bot replies naturally only when a member mentions it, replies to it, or calls it by name. Ordinary group messages are not stored.\n\n"
                "<b>Admin commands</b>\n"
                "/chatbot on — enable in this group\n"
                "/chatbot off — disable in this group\n"
                "/chatbot status — show current status\n\n"
                "The Telegram account remains a bot; it does not use a personal user account. Configure at least one CHATBOT AI provider key in Railway Variables.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "inactive:open")
    async def inactive_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "💤 <b>Inactive Members</b>\n\n"
                "Automatically tracks group message activity and warns members who have not sent a message for more than 7 days. "
                "Group admins and bots are excluded. An admin report is posted when warnings are sent.\n\n"
                "<b>Admin commands</b>\n"
                "/inactive on — enable warnings\n"
                "/inactive off — disable warnings\n"
                "/inactive status — show current settings\n"
                "/inactive report — list currently unreported inactive members\n\n"
                "The scan runs automatically every 6 hours. Activity tracking starts when the bot is deployed; "
                "existing members are added to tracking when they next send a message.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "core:open")
    async def core_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "⚙️ <b>Core</b>\n\n"
                "<b>Commands</b>\n"
                "/id — get the ID of this chat, a replied user/chat, or a username\n"
                "/info — get available public information about a user\n"
                "/pin — reply to a message with /pin\n"
                "/unpin — reply to unpin one message, or use alone to unpin all\n"
                "/report [reason] — reply to a message to report it to admins\n\n"
                "Pin commands require the relevant Telegram admin permissions. "
                "Reports are delivered to REPORT_CHAT_ID when configured; otherwise an admin alert is posted in the group.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "globalban:open")
    async def globalban_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "🌐 <b>Global Ban</b>\n\n"
                "<b>Commands</b>\n"
                "/gban USER_ID REASON — Global Ban with attached screenshot\n"
                "/ungban USER_ID — remove Global Ban\n"
                "/gbaninfo USER_ID — view reason and saved evidence\n\n"
                "<b>Mandatory rules</b>\n"
                "1. Reason is compulsory.\n"
                "2. Screenshot evidence is compulsory.\n"
                "3. Owner, Kings, Devs and legacy GBAN_ADMINS can use these commands.\n"
                "4. The bot must be admin with Ban Users permission in each group.\n\n"
                "For a reply-based ban, reply to the target user's message and attach the screenshot with /gban REASON. "
                "Or send /gban USER_ID REASON with the screenshot attached.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "access:open")
    async def access_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "🔐 <b>ACCESS — Sudo Management</b>\n\n"
                "<b>Roles</b>\n"
                "👑 Kings — protected full bot access; hidden from the staff controller list.\n"
                "💻 Devs — Global Ban and moderation, including approval controls.\n"
                "🛡 Sudoers — group moderation controls.\n\n"
                "<b>Owner / Kings only</b>\n"
                "/addsudo USER_ID or reply — add Sudoer\n"
                "/delsudo USER_ID — remove Sudoer\n"
                "/adddev USER_ID or reply — add Dev\n"
                "/deldev USER_ID — remove Dev\n"
                "/access — view listed staff (Kings are intentionally hidden).",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "connection:open")
    async def connection_menu_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "🔗 <b>Connection</b>\n\n"
                "Connect one group to your private chat and manage it remotely.\n\n"
                "<b>Commands</b>\n"
                "/connect CHAT_ID — connect by numeric ID\n"
                "/connect @username — connect public group\n"
                "/connect https://t.me/username — connect by public link\n"
                "/mygroups — show active connection\n"
                "/disconnect — remove active connection\n\n"
                "After connecting, use Group Helper commands in PM with numeric user IDs. "
                "You must be a group admin and I must be a group admin. "
                "Private invite links cannot be resolved directly by Telegram's Bot API.",
                reply_markup=management_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "grouphelper:open")
    async def group_helper_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "🛡️ <b>Group Helper</b>\n\nMember moderation and chat-cleaning tools.\n"
                "Use commands in a group, or connect one group through Management → Connection to run supported commands from PM.",
                reply_markup=group_helper_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "grouphelper:commands")
    async def group_helper_commands_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                "📋 <b>Group Helper — Commands</b>\n\n<b>Members</b>\n"
                "/ban, /unban, /mute, /unmute, /tmute 30m, /kick\n"
                "/promote, /demote, /approval, /unapprove\n\n<b>Cleaning</b>\n"
                "/purge (reply to first message)\n"
                "/cleancmd all | service | ban | mute\n/cleanservice all\n\n"
                "<i>Most member commands require a reply to the target. Numeric user IDs are accepted where shown. "
                "Temporary mute duration: 30s–366d. For PM control, use numeric target IDs after connecting a group.</i>",
                reply_markup=group_helper_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "help:open")
    async def help_handler(callback: CallbackQuery) -> None:
        if callback.message:
            await _safe_edit_text(callback.message,
                f"📚 <b>{escape(settings.bot_name)} Help</b>\n\n<b>Core</b>\n/id /info /pin /unpin /report\n\n<b>Group Helper</b>\n"
                "/ban /unban /mute /unmute /tmute /kick\n"
                "/promote /demote /approval /unapprove\n/purge /cleancmd /cleanservice\n\n<b>ACCESS</b>\n/access /addsudo /delsudo /adddev /deldev\n\n<b>Greetings</b>\n/setwelcome /editwelcome /deletewelcome\n/setgoodbye /editgoodbye /deletegoodbye\n/lock commands /unlock commands\n\n<b>Global Ban</b>\n/gban /ungban /gbaninfo\n\n<b>Music</b>\n/play /vplay /pause /resume /skip /end\n\n<b>Games</b>\n/games /gamehelp /uno /kallan /handcricket\n/inactive on /off /status /report\n/chatbot on /off /status\n\n<b>MENTION</b>\n/mention all [message] /mention all w/o [message]\n/mention adm [message] /mention stop\n\n<b>Pyrogram String Session</b>\n/stringsession /cancelstringsession\n\n<b>Decorators</b>\n/filter /addfilter /addemoji /addcine /addvideo /addbutton /addai /stop /filters",
                reply_markup=back_keyboard(),
            )
        await callback.answer()

    @router.callback_query(F.data == "menu:back")
    async def back_handler(callback: CallbackQuery) -> None:
        first_name = callback.from_user.first_name if callback.from_user else "there"
        if callback.message:
            await _safe_edit_text(callback.message,_intro(settings, first_name), reply_markup=start_keyboard(settings))
        await callback.answer()

    return router
