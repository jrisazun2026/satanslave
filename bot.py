"""SatanSlave bot entry point."""
import asyncio
import logging

import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from satanslave.config import load_settings
from satanslave.handlers import register_handlers
from satanslave.plugins.group_helper import register_group_helper, setup_database
from satanslave.plugins.connection import register_connection, setup_connection_database
from satanslave.plugins.decorators.filters import register_decorators, setup_decorators_database
from satanslave.plugins.greetings import CommandLockMiddleware, register_greetings, setup_greetings_database
from satanslave.plugins.global_ban import register_global_ban, setup_global_ban_database
from satanslave.plugins.access import register_access, setup_access_database
from satanslave.plugins.core import register_core
from satanslave.plugins.games import register_games, setup_games_database
from satanslave.plugins.inactive import InactiveActivityMiddleware, inactive_scan_loop, register_inactive, setup_inactive_database
from satanslave.plugins.chatbot import ChatbotEngine, ChatbotMiddleware, register_chatbot, setup_chatbot_database
from satanslave.plugins.mention import register_mention, setup_mention_database
from satanslave.plugins.logs import StartLogMiddleware, register_logs
from satanslave.plugins.music import MusicEngineBridge, register_music, setup_music_database
from satanslave.plugins.string_session import register_string_session
from satanslave.plugins.movie_puzzle import register_movie_puzzle
from satanslave.plugins.hide_seek import register_hide_seek
from satanslave.plugins.xp_levels import register_xp, setup_xp_database
from satanslave.plugins.daily_quiz import register_daily_quiz, setup_daily_quiz_database, daily_quiz_loop
from satanslave.plugins.tracking import TrackingMiddleware, register_tracking, setup_tracking_database
from satanslave.plugins.railway_control import register_railway_control



# Telegram's slash-command menu is registered from code on every startup.
# Keep this list in sync with the commands implemented by the plugin routers.
BOT_COMMANDS = [
    ("start", "Open SatanSlave main menu"),
    ("help", "Show all plugin commands and help"),
    ("id", "Show chat, user and message IDs"),
    ("info", "Show user or chat information"),
    ("ping", "Check bot response and latency"),
    ("pin", "Pin the replied message"),
    ("unpin", "Unpin the current message"),
    ("report", "Report a message to group admins"),
    ("ban", "Ban a member"),
    ("unban", "Unban a member"),
    ("mute", "Mute a member"),
    ("unmute", "Unmute a member"),
    ("tmute", "Temporarily mute a member"),
    ("kick", "Remove a member from the group"),
    ("promote", "Promote a member to admin"),
    ("demote", "Remove a member's admin rights"),
    ("approval", "Manage join approval settings"),
    ("unapprove", "Remove a member's approval"),
    ("purge", "Delete messages from a replied message"),
    ("cleancmd", "Clean bot command messages"),
    ("cleanservice", "Clean Telegram service messages"),
    ("access", "Show access roles and permissions"),
    ("addsudo", "Add a sudo user"),
    ("delsudo", "Remove a sudo user"),
    ("adddev", "Add a developer"),
    ("deldev", "Remove a developer"),
    ("gban", "Globally ban a user"),
    ("ungban", "Remove a global ban"),
    ("gbaninfo", "Show global ban information"),
    ("setwelcome", "Set the group welcome message"),
    ("setrules", "Save or update group rules"),
    ("rules", "Show the group rules button"),
    ("deleterules", "Delete saved group rules"),
    ("editwelcome", "Edit the welcome message"),
    ("deletewelcome", "Delete the welcome message"),
    ("setgoodbye", "Set the group goodbye message"),
    ("editgoodbye", "Edit the goodbye message"),
    ("deletegoodbye", "Delete the goodbye message"),
    ("lock", "Lock a bot command category"),
    ("unlock", "Unlock a bot command category"),
    ("connect", "Connect this group to another chat"),
    ("disconnect", "Disconnect a linked chat"),
    ("filter", "Show decorator filter help"),
    ("addfilter", "Add a text auto-reply"),
    ("addemoji", "Add an emoji auto-reply"),
    ("addcine", "Add a Malayalam cinema-style reply"),
    ("addvideo", "Save a video auto-reply"),
    ("addbutton", "Add a URL button auto-reply"),
    ("addai", "Add an AI auto-reply"),
    ("stop", "Remove an existing filter"),
    ("filters", "List saved filters"),
    ("mention", "Mention group members or admins"),
    ("all", "Mention all tracked group members"),
    ("chatbot", "Control group chatbot"),
    ("inactive", "Control inactive-member warnings"),
    ("musicsettings", "Turn the Music plugin ON or OFF"),
    ("play", "Search and play audio in voice chat"),
    ("vplay", "Search and play video in voice chat"),
    ("pause", "Pause music playback"),
    ("resume", "Resume music playback"),
    ("skip", "Skip to the next track"),
    ("end", "Stop music playback"),
    ("stringsession", "Generate a Pyrogram user session"),
    ("cancelstringsession", "Cancel session generation"),
    ("games", "List available group games"),
    ("gamehelp", "Show game rules and hints"),
    ("uno", "Start an UNO game"),
    ("kallan", "Start Kallan and Police game"),
    ("handcricket", "Start a Hand Cricket game"),
    ("moviegame", "Start Malayalam movie puzzle"),
    ("hidenseek", "Start Hide and Seek"),
    ("dailyquiz", "Control daily quiz"),
    ("quizrank", "Show daily quiz leaderboard"),
    ("myquizscore", "Show your quiz score"),
    ("level", "Show your level and XP"),
    ("xprank", "Show group XP leaderboard"),
    ("dailyreward", "Claim daily XP reward"),
    ("addxp", "Add XP to a member (admin)"),
    ("removexp", "Remove XP from a member (admin)"),
    ("resetxp", "Reset a member XP (admin)"),
    ("achievements", "Show XP badges and achievements"),
    ("history", "Show a member profile change history"),
    ("allhistory", "Show recent group profile changes"),
    ("tracking", "Configure profile change alerts"),
    ("deploy", "Deploy latest GitHub main commit to Railway (owner)"),
    ("railway", "Show Railway workspace information (owner)"),
    ("railwaystatus", "Show Railway project deployment status (owner)"),
]

async def register_bot_commands(bot: Bot) -> None:
    commands = [BotCommand(command=name, description=description) for name, description in BOT_COMMANDS]
    # Telegram allows up to 100 commands per command scope.
    await bot.set_my_commands(commands)
    logging.info("Registered %s Telegram bot commands.", len(commands))


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    settings = load_settings()
    db_pool = await asyncpg.create_pool(
        settings.database_url,
        min_size=1,
        max_size=10,
        command_timeout=30,
        max_inactive_connection_lifetime=300,
        server_settings={"application_name": "SatanSlave"},
    )
    await db_pool.fetchval("SELECT 1")
    logging.info("PostgreSQL connection pool is ready.")
    await setup_database(db_pool)
    await setup_connection_database(db_pool)
    await setup_decorators_database(db_pool)
    await setup_greetings_database(db_pool)
    await setup_global_ban_database(db_pool)
    await setup_access_database(db_pool)
    await setup_games_database(db_pool)
    await setup_daily_quiz_database(db_pool)
    await setup_xp_database(db_pool)
    await setup_tracking_database(db_pool)
    await setup_inactive_database(db_pool)
    await setup_mention_database(db_pool)
    await setup_chatbot_database(db_pool)
    await setup_music_database(db_pool)
    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    try:
        await register_bot_commands(bot)
    except Exception:
        logging.exception("Could not register Telegram bot command menu; continuing startup.")
    chatbot_engine = ChatbotEngine(db_pool)
    music_bridge = MusicEngineBridge()
    try:
        await music_bridge.start()  # Optional worker: music failure must not stop group management.
    except Exception:
        logging.exception("Music worker startup failed; group management will continue.")
    dispatcher = Dispatcher()
    dispatcher.message.outer_middleware(InactiveActivityMiddleware(db_pool))
    dispatcher.message.outer_middleware(StartLogMiddleware())
    dispatcher.message.outer_middleware(TrackingMiddleware(db_pool))
    dispatcher.message.outer_middleware(CommandLockMiddleware(db_pool))
    dispatcher.message.outer_middleware(ChatbotMiddleware(chatbot_engine))
    dispatcher.include_router(register_logs())
    dispatcher.include_router(register_access(db_pool))
    dispatcher.include_router(register_global_ban(db_pool))
    dispatcher.include_router(register_core(settings))
    dispatcher.include_router(register_games(db_pool))
    dispatcher.include_router(register_movie_puzzle(db_pool, bot))
    dispatcher.include_router(register_hide_seek(db_pool, bot))
    dispatcher.include_router(register_daily_quiz(db_pool))
    dispatcher.include_router(register_xp(db_pool))
    dispatcher.include_router(register_tracking(db_pool))
    dispatcher.include_router(register_railway_control())
    dispatcher.include_router(register_inactive(db_pool))
    dispatcher.include_router(register_mention(db_pool))
    dispatcher.include_router(register_chatbot(db_pool))
    dispatcher.include_router(register_music(bot, music_bridge, db_pool))
    dispatcher.include_router(register_string_session())
    dispatcher.include_router(register_handlers(settings))
    dispatcher.include_router(register_group_helper(db_pool))
    dispatcher.include_router(register_connection(db_pool))
    dispatcher.include_router(register_decorators(db_pool))
    dispatcher.include_router(register_greetings(db_pool, chatbot_engine))
    logging.info("%s is starting; polling enabled.", settings.bot_name)
    scan_task = asyncio.create_task(inactive_scan_loop(bot, db_pool))
    quiz_task = asyncio.create_task(daily_quiz_loop(bot, db_pool))
    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dispatcher.start_polling(bot)
    finally:
        scan_task.cancel()
        quiz_task.cancel()
        try:
            await scan_task
        except asyncio.CancelledError:
            pass
        try:
            await quiz_task
        except asyncio.CancelledError:
            pass
        await music_bridge.close()
        await chatbot_engine.close()
        await bot.session.close()
        await db_pool.close()


if __name__ == "__main__":
    asyncio.run(main())
