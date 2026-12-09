"""SatanSlave bot entry point."""
import asyncio
import logging

import asyncpg
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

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
from satanslave.plugins.daily_quiz import register_daily_quiz, setup_daily_quiz_database, daily_quiz_loop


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
    await setup_inactive_database(db_pool)
    await setup_mention_database(db_pool)
    await setup_chatbot_database(db_pool)
    await setup_music_database(db_pool)
    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    chatbot_engine = ChatbotEngine(db_pool)
    music_bridge = MusicEngineBridge()
    try:
        await music_bridge.start()  # Optional worker: music failure must not stop group management.
    except Exception:
        logging.exception("Music worker startup failed; group management will continue.")
    dispatcher = Dispatcher()
    dispatcher.message.outer_middleware(InactiveActivityMiddleware(db_pool))
    dispatcher.message.outer_middleware(StartLogMiddleware())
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
    dispatcher.include_router(register_inactive(db_pool))
    dispatcher.include_router(register_mention(db_pool))
    dispatcher.include_router(register_chatbot(db_pool))
    dispatcher.include_router(register_music(bot, music_bridge, db_pool))
    dispatcher.include_router(register_string_session())
    dispatcher.include_router(register_handlers(settings))
    dispatcher.include_router(register_group_helper(db_pool))
    dispatcher.include_router(register_connection(db_pool))
    dispatcher.include_router(register_decorators(db_pool))
    dispatcher.include_router(register_greetings(db_pool))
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
