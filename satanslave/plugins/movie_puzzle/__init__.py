"""Malayalam cinema title guessing game for Telegram groups."""
from __future__ import annotations

import asyncio
import json
import random
import re
import uuid
import time
from html import escape

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

router = Router(name="movie_puzzle")
_timeout_tasks: dict[str, asyncio.Task] = {}
ROUND_SECONDS = 60

MOVIES = [
    ("ദൃശ്യം", "മോഹൻലാൽ അഭിനയിച്ച കുടുംബ ത്രില്ലർ.", "2013"),
    ("മണിച്ചിത്രത്താഴ്", "നാഗവല്ലി എന്ന കഥാപാത്രം പ്രധാനമാണ്.", "1993"),
    ("പ്രേമം", "ജോർജ്, മേരി, മലർ എന്നിവരുടെ കഥ.", "2015"),
    ("ബാംഗ്ലൂർ ഡേയ്സ്", "മൂന്ന് ബന്ധുക്കളുടെ നഗരജീവിതം.", "2014"),
    ("ഉസ്താദ് ഹോട്ടൽ", "ദുൽഖർ സൽമാനും ഭക്ഷണവും.", "2012"),
    ("കുമ്പളങ്ങി നൈറ്റ്സ്", "നാല് സഹോദരന്മാരുടെ കഥ.", "2019"),
    ("ആവേശം", "രംഗണ്ണനും കോളേജ് പിള്ളേരും.", "2024"),
    ("മഞ്ഞുമ്മൽ ബോയ്സ്", "ഒരു ഗുഹയും സുഹൃത്തുക്കളും.", "2024"),
    ("കിലുക്കം", "ജോജിയും നന്ദിനിയും.", "1991"),
    ("നാടോടിക്കാറ്റ്", "ദാസനും വിജയനും.", "1987"),
    ("ചിത്രം", "വിഷ്ണുവും കല്യാണിയും.", "1988"),
    ("വരവേൽപ്പ്", "മുരളിയുടെ ബസ് ബിസിനസ്.", "1989"),
    ("ഇൻ ഹരിഹർ നഗർ", "നാല് സുഹൃത്തുക്കളുടെ കോമഡി.", "1990"),
    ("ഗോഡ്ഫാദർ", "അഞ്ഞൂറാനും അഞ്ജുവും.", "1991"),
    ("സ്പടികം", "ആടുതോമയുടെ കഥ.", "1995"),
    ("കമ്മട്ടിപ്പാടം", "കൊച്ചിയിലെ സൗഹൃദവും മാറ്റങ്ങളും.", "2016"),
    ("ആക്ഷൻ ഹീറോ ബിജു", "ഒരു പോലീസ് സ്റ്റേഷനിലെ സംഭവങ്ങൾ.", "2016"),
    ("തൊണ്ടിമുതലും ദൃക്സാക്ഷിയും", "ഒരു മോഷണവും പോലീസ് സ്റ്റേഷനും.", "2017"),
    ("ജോജി", "ഒരു കുടുംബത്തിലെ അധികാര പോരാട്ടം.", "2021"),
    ("ഹോം", "ഇന്ദ്രൻസ് അവതരിപ്പിക്കുന്ന ഒലിവർ ട്വിസ്റ്റ്.", "2021"),
    ("നൻപകൽ നേരത്ത് മയക്കം", "ഉറക്കത്തിനിടയിലെ വിചിത്ര യാത്ര.", "2023"),
    ("കാതൽ", "മാത്യുവിന്റെയും ഓമനയുടെയും കഥ.", "2023"),
    ("പ്രേമലു", "സച്ചിനും റീനുവും.", "2024"),
    ("ആട്", "ഷാജി പാപ്പനും പിള്ളേരും.", "2015"),
    ("വെള്ളിമൂങ്ങ", "മാമച്ചൻ എന്ന രാഷ്ട്രീയക്കാരൻ.", "2014"),
    ("മഹേഷിന്റെ പ്രതികാരം", "ഫോട്ടോഗ്രാഫറുടെ പ്രതികാരം.", "2016"),
    ("സുഡാനി ഫ്രം നൈജീരിയ", "ഫുട്ബോളും സൗഹൃദവും.", "2018"),
    ("അങ്കമാലി ഡയറീസ്", "അങ്കമാലിയിലെ യുവാക്കളുടെ കഥ.", "2017"),
    ("പുലിമുരുകൻ", "കടുവ വേട്ടക്കാരനായ മുരുകൻ.", "2016"),
    ("ലൂസിഫർ", "സ്റ്റീഫൻ നെടുമ്പള്ളി.", "2019"),
    ("മിന്നൽ മുരളി", "മലയാളത്തിലെ സൂപ്പർഹീറോ.", "2021"),
    ("ജന ഗണ മന", "കോടതിയും രാഷ്ട്രീയവും.", "2022"),
    ("2018", "കേരളത്തിലെ പ്രളയത്തെ ആസ്പദമാക്കിയ സിനിമ.", "2023"),
    ("ആടുജീവിതം", "നജീബിന്റെ മരുഭൂമിജീവിതം.", "2024"),
    ("ക്യാപ്റ്റൻ", "ഫുട്ബോൾ താരം വി പി സത്യന്റെ ജീവിതം.", "2018"),
    ("എന്ന് നിന്റെ മൊയ്തീൻ", "മൊയ്തീനും കാഞ്ചനമാലയും.", "2015"),
    ("ഉയരെ", "പല്ലവിയുടെ സ്വപ്നവും പോരാട്ടവും.", "2019"),
    ("ഹൃദയം", "അരുൺ നീലകണ്ഠന്റെ ജീവിതയാത്ര.", "2022"),
    ("ദി ഗ്രേറ്റ് ഇന്ത്യൻ കിച്ചൺ", "വീട്ടുജോലിയും സ്ത്രീജീവിതവും.", "2021"),
    ("ക്ലാസ്‌മേറ്റ്സ്", "പഴയ കോളേജ് സുഹൃത്തുക്കളുടെ കൂടിച്ചേരൽ.", "2006"),
    ("റോമാഞ്ചം", "ബെംഗളൂരുവിലെ സുഹൃത്തുക്കളും ഓജോ ബോർഡും.", "2023"),
]

def _normal(value: str) -> str:
    value = value.casefold().strip()
    value = re.sub(r"[\s\W_]+", "", value, flags=re.UNICODE)
    return value


# Common Manglish spellings accepted alongside the original Malayalam titles.
MANGLISH_ALIASES = {
    "ദൃശ്യം": ["drishyam", "drishyam 1", "drushyam"],
    "മണിച്ചിത്രത്താഴ്": ["manichitrathazhu", "manichithrathazhu", "manichithrathazh"],
    "പ്രേമം": ["premam"],
    "ബാംഗ്ലൂർ ഡേയ്സ്": ["bangalore days", "banglore days", "bangloor days"],
    "ഉസ്താദ് ഹോട്ടൽ": ["ustad hotel", "usthad hotel"],
    "കുമ്പളങ്ങി നൈറ്റ്സ്": ["kumbalangi nights", "kumbalangi night"],
    "ആവേശം": ["avesham"],
    "മഞ്ഞുമ്മൽ ബോയ്സ്": ["manjummel boys", "manjumel boys"],
    "കിലുക്കം": ["kilukkam"],
    "നാടോടിക്കാറ്റ്": ["nadodikkattu", "nadodikattu", "nadodikattu"],
    "ചിത്രം": ["chithram", "chitram"],
    "വരവേൽപ്പ്": ["varavelppu", "varavelp"],
    "ഇൻ ഹരിഹർ നഗർ": ["in harihar nagar", "in harihar nagar"],
    "ഗോഡ്ഫാദർ": ["godfather", "god father"],
    "സ്പടികം": ["spadikam", "spadikkam", "സ്ഫടികം"],
    "കമ്മട്ടിപ്പാടം": ["kammatipaadam", "kammattipadam", "kammattipaadam"],
    "ആക്ഷൻ ഹീറോ ബിജു": ["action hero biju"],
    "തൊണ്ടിമുതലും ദൃക്സാക്ഷിയും": ["thondimuthalum driksakshiyum", "thondimuthalum drik sakshiyum"],
    "ജോജി": ["joji"],
    "ഹോം": ["home"],
    "നൻപകൽ നേരത്ത് മയക്കം": ["nanpakal nerathu mayakkam", "nanpakal nerath mayakkam"],
    "കാതൽ": ["kaathal", "kaathal the core", "kathal"],
    "പ്രേമലു": ["premalu"],
    "ആട്": ["aadu"],
    "വെള്ളിമൂങ്ങ": ["vellimoonga", "velli moonga"],
    "മഹേഷിന്റെ പ്രതികാരം": ["maheshinte prathikaram", "maheshinte prathikaaram"],
    "സുഡാനി ഫ്രം നൈജീരിയ": ["sudani from nigeria", "sudani from naigeria"],
    "അങ്കമാലി ഡയറീസ്": ["angamaly diaries", "ankamali diaries"],
    "പുലിമുരുകൻ": ["pulimurugan", "puli murugan"],
    "ലൂസിഫർ": ["lucifer"],
    "മിന്നൽ മുരളി": ["minnal murali"],
    "ജന ഗണ മന": ["jana gana mana", "janaganamana"],
    "2018": ["2018"],
    "ആടുജീവിതം": ["aadujeevitham", "goat life", "aatujeevitham"],
    "ക്യാപ്റ്റൻ": ["captain"],
    "എന്ന് നിന്റെ മൊയ്തീൻ": ["ennu ninte moideen", "enn ninte moideen", "ennu ninte moytheen"],
    "ഉയരെ": ["uyare"],
    "ഹൃദയം": ["hridayam", "hrudayam"],
    "ദി ഗ്രേറ്റ് ഇന്ത്യൻ കിച്ചൺ": ["the great indian kitchen", "great indian kitchen"],
    "ക്ലാസ്‌മേറ്റ്സ്": ["classmates", "class mates"],
    "റോമാഞ്ചം": ["romancham", "romancham"],
}

def _is_correct_answer(answer: str, title: str) -> bool:
    candidate = _normal(answer)
    accepted = {_normal(title)}
    accepted.update(_normal(alias) for alias in MANGLISH_ALIASES.get(title, []))
    return candidate in accepted

def _mask(title: str, revealed: list[int]) -> str:
    return "".join(ch if ch == " " or not ch.isalnum() or i in revealed else "_" for i, ch in enumerate(title))

def _keyboard(game_id: str, state: dict, solved: bool = False) -> InlineKeyboardMarkup:
    if solved:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎬 Next Puzzle", callback_data=f"mp:next:{game_id}")],
            [InlineKeyboardButton(text="🏆 Leaderboard", callback_data=f"mp:scores:{game_id}")],
            [InlineKeyboardButton(text="🛑 End Game", callback_data=f"mp:end:{game_id}")],
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💡 Hint", callback_data=f"mp:hint:{game_id}"),
         InlineKeyboardButton(text="🔎 Reveal Letter (-1)", callback_data=f"mp:letter:{game_id}")],
        [InlineKeyboardButton(text="⏭ Skip", callback_data=f"mp:skip:{game_id}"),
         InlineKeyboardButton(text="🏆 Scores", callback_data=f"mp:scores:{game_id}")],
        [InlineKeyboardButton(text="🛑 End Game", callback_data=f"mp:end:{game_id}")],
    ])

def _puzzle_text(state: dict, intro: str = "") -> str:
    title, hint, year = state["movie"]
    shown = _mask(title, state.get("revealed", []))
    prefix = f"{intro}\n\n" if intro else ""
    return (
        f"🎬 <b>മലയാളം സിനിമ കണ്ടെത്തൂ!</b>\n\n{prefix}"
        f"<code>{escape(shown)}</code>\n\n"
        f"📅 റിലീസ് വർഷം: {year}\n"
        "⏳ സമയം: 60 seconds\n"
        f"💡 Hint: {escape(hint) if state.get('hint_used') else 'Hint ബട്ടൺ അമർത്താം.'}\n\n"
        "സിനിമയുടെ പേര് ഗ്രൂപ്പിൽ അയക്കൂ! ശരിയുത്തരത്തിന് 10 പോയിന്റ്."
    )

def _score_text(state: dict) -> str:
    rows = sorted(state.get("scores", {}).items(), key=lambda x: int(x[1]), reverse=True)
    if not rows:
        return "ഇതുവരെ ആരും പോയിന്റ് നേടിയിട്ടില്ല."
    return "🏆 <b>Leaderboard</b>\n" + "\n".join(
        f"{i}. {escape(state.get('names', {}).get(uid, uid))} — <b>{score}</b>"
        for i, (uid, score) in enumerate(rows[:15], 1)
    )


async def _timeout_round(bot, pool: asyncpg.Pool, game_id: str, chat_id: int, deadline: float):
    try:
        await asyncio.sleep(max(0, deadline - time.time()))
        row = await pool.fetchrow(
            "SELECT state,status FROM games_sessions WHERE game_id=$1 AND game_type='moviepuzzle'",
            game_id,
        )
        if not row or row["status"] != "active":
            return
        state = json.loads(row["state"]) if isinstance(row["state"], str) else row["state"]
        if float(state.get("deadline", 0)) > time.time():
            return
        await pool.execute(
            "UPDATE games_sessions SET status='finished',updated_at=NOW() WHERE game_id=$1 AND status='active'",
            game_id,
        )
        await bot.send_message(
            chat_id,
            f"⏰ സമയം കഴിഞ്ഞു! ഉത്തരം: <b>{escape(state['movie'][0])}</b>\\n\\n{_score_text(state)}",
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        import logging
        logging.exception("Movie Puzzle timer failed for game %s", game_id)
    finally:
        _timeout_tasks.pop(game_id, None)


def _schedule_timeout(bot, pool: asyncpg.Pool, game_id: str, chat_id: int, deadline: float):
    previous = _timeout_tasks.get(game_id)
    if previous and not previous.done():
        previous.cancel()
    _timeout_tasks[game_id] = asyncio.create_task(_timeout_round(bot, pool, game_id, chat_id, deadline))


async def _restore_timers(bot, pool: asyncpg.Pool):
    rows = await pool.fetch(
        "SELECT game_id,chat_id,state FROM games_sessions WHERE game_type='moviepuzzle' AND status='active'"
    )
    for row in rows:
        state = json.loads(row["state"]) if isinstance(row["state"], str) else row["state"]
        deadline = float(state.get("deadline", time.time() + ROUND_SECONDS))
        _schedule_timeout(bot, pool, row["game_id"], int(row["chat_id"]), deadline)


async def _active(pool: asyncpg.Pool, chat_id: int):
    row = await pool.fetchrow(
        "SELECT * FROM games_sessions WHERE chat_id=$1 AND game_type='moviepuzzle' AND status='active' ORDER BY created_at DESC LIMIT 1",
        chat_id,
    )
    if not row:
        return None
    raw = row["state"]
    return row, json.loads(raw) if isinstance(raw, str) else raw

class _PoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
    async def __call__(self, handler, event, data):
        data["db_pool"] = self.pool
        return await handler(event, data)

class _MovieAnswerFilter:
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
    async def __call__(self, message: Message):
        if not message.text or message.text.startswith("/") or message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
            return False
        found = await _active(self.pool, message.chat.id)
        if not found:
            return False
        return {"movie_game": found}

@router.message(Command("moviegame"))
async def start_movie_game(message: Message, db_pool: asyncpg.Pool):
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        await message.answer("ഈ ഗെയിം ഗ്രൂപ്പിൽ ആരംഭിക്കണം.")
        return
    existing = await _active(db_pool, message.chat.id)
    if existing:
        await message.answer("ഈ ഗ്രൂപ്പിൽ ഒരു Movie Puzzle ഇതിനകം നടക്കുന്നു. അത് തീർക്കുക അല്ലെങ്കിൽ End Game അമർത്തുക.")
        return
    movie = random.choice(MOVIES)
    state = {"movie": list(movie), "revealed": [], "hint_used": False, "scores": {}, "names": {}, "deadline": time.time() + ROUND_SECONDS}
    game_id = uuid.uuid4().hex[:8]
    await db_pool.execute(
        "INSERT INTO games_sessions(game_id,chat_id,game_type,state,status) VALUES($1,$2,'moviepuzzle',$3::jsonb,'active')",
        game_id, message.chat.id, json.dumps(state, ensure_ascii=False),
    )
    await message.answer(_puzzle_text(state), reply_markup=_keyboard(game_id, state))
    _schedule_timeout(message.bot, db_pool, game_id, message.chat.id, state["deadline"])

@router.callback_query(F.data.startswith("mp:"))
async def movie_callback(callback: CallbackQuery, db_pool: asyncpg.Pool):
    parts = (callback.data or "").split(":")
    action, game_id = parts[1], parts[2]
    row = await db_pool.fetchrow("SELECT * FROM games_sessions WHERE game_id=$1 AND game_type='moviepuzzle'", game_id)
    if not row:
        await callback.answer("Game not found.", show_alert=True)
        return
    state = json.loads(row["state"]) if isinstance(row["state"], str) else row["state"]
    if int(row["chat_id"]) != callback.message.chat.id:
        await callback.answer("ഇത് മറ്റൊരു ഗ്രൂപ്പിന്റെ ഗെയിമാണ്.", show_alert=True)
        return
    if row["status"] not in {"active", "solved"}:
        await callback.answer("Game is over.", show_alert=True)
        return
    if row["status"] == "solved" and action not in {"next", "scores", "end"}:
        await callback.answer("ഈ റൗണ്ട് കഴിഞ്ഞു. Next Puzzle അമർത്തൂ.", show_alert=True)
        return
    if action == "hint":
        state["hint_used"] = True
        await db_pool.execute("UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1", game_id, json.dumps(state, ensure_ascii=False))
        await callback.message.edit_text(_puzzle_text(state), reply_markup=_keyboard(game_id, state))
        await callback.answer("Hint തുറന്നു!")
    elif action == "letter":
        title = state["movie"][0]
        hidden = [i for i, ch in enumerate(title) if ch.isalnum() and i not in state.get("revealed", [])]
        if not hidden:
            await callback.answer("എല്ലാ അക്ഷരങ്ങളും കാണാം.", show_alert=True)
            return
        state.setdefault("revealed", []).append(random.choice(hidden))
        await db_pool.execute("UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1", game_id, json.dumps(state, ensure_ascii=False))
        await callback.message.edit_text(_puzzle_text(state, "ഒരു അക്ഷരം തുറന്നു! ശരിയുത്തരത്തിന് ഇനി 9 പോയിന്റ്."), reply_markup=_keyboard(game_id, state))
        await callback.answer("ഒരു അക്ഷരം തുറന്നു.")
    elif action == "skip":
        await db_pool.execute("UPDATE games_sessions SET status='finished',updated_at=NOW() WHERE game_id=$1", game_id)
        await callback.message.edit_text(f"⏭ ഉത്തരം: <b>{escape(state['movie'][0])}</b>\n\n{_score_text(state)}")
        await callback.answer("Puzzle skipped.")
    elif action == "scores":
        await callback.answer()
        await callback.message.answer(_score_text(state))
    elif action == "end":
        await db_pool.execute("UPDATE games_sessions SET status='finished',updated_at=NOW() WHERE game_id=$1", game_id)
        await callback.message.edit_text("🛑 <b>Movie Puzzle അവസാനിപ്പിച്ചു.</b>\n\n" + _score_text(state))
        await callback.answer("Game ended.")
    elif action == "next":
        movie = random.choice([m for m in MOVIES if m[0] != state["movie"][0]])
        state.update({"movie": list(movie), "revealed": [], "hint_used": False, "deadline": time.time() + ROUND_SECONDS})
        await db_pool.execute("UPDATE games_sessions SET state=$2::jsonb,status='active',updated_at=NOW() WHERE game_id=$1", game_id, json.dumps(state, ensure_ascii=False))
        await callback.message.edit_text(_puzzle_text(state), reply_markup=_keyboard(game_id, state))
        _schedule_timeout(callback.bot, db_pool, game_id, int(row["chat_id"]), state["deadline"])
        await callback.answer("Next puzzle!")
    else:
        await callback.answer("Unknown action.", show_alert=True)

async def _answer_handler(message: Message, movie_game, db_pool: asyncpg.Pool):
    row, state = movie_game
    answer = message.text or ""
    if not _is_correct_answer(answer, state["movie"][0]):
        return
    uid = str(message.from_user.id)
    revealed_count = len(state.get("revealed", []))
    points = max(3, 10 - revealed_count - (2 if state.get("hint_used") else 0))
    state.setdefault("scores", {})[uid] = int(state["scores"].get(uid, 0)) + points
    state.setdefault("names", {})[uid] = message.from_user.full_name
    await db_pool.execute(
        "UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1",
        row["game_id"], json.dumps(state, ensure_ascii=False),
    )
    await message.reply(
        f"🎉 ശരിയുത്തരം! <b>{escape(state['movie'][0])}</b> ({state['movie'][2]})\n"
        f"👏 {escape(message.from_user.full_name)} നേടി <b>+{points}</b> പോയിന്റ്!\n\n{_score_text(state)}",
        reply_markup=_keyboard(row["game_id"], state, solved=True),
    )
    await db_pool.execute("UPDATE games_sessions SET status='solved',updated_at=NOW() WHERE game_id=$1", row["game_id"])

def register_movie_puzzle(pool: asyncpg.Pool, bot) -> Router:
    router.message.middleware(_PoolMiddleware(pool))
    router.callback_query.middleware(_PoolMiddleware(pool))
    asyncio.create_task(_restore_timers(bot, pool))
    # Register a pool-aware filter so ordinary group messages pass through when no puzzle is active.
    router.message.register(_answer_handler, _MovieAnswerFilter(pool))
    return router
