"""Malayalam mixed-category Daily Quiz with persistent randomized scheduling."""
from __future__ import annotations

import asyncio
import json
import logging
import random
import uuid
from datetime import date, datetime, time, timedelta, timezone
from html import escape

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

router = Router(name="daily_quiz")
IST = timezone(timedelta(hours=5, minutes=30))
QUESTION_SECONDS = 120
TICK_SECONDS = 5
QUESTIONS = [
    {"id":"q01","category":"കേരളം","question":"കേരളത്തിന്റെ തലസ്ഥാനം ഏതാണ്?","options":["കൊച്ചി","തിരുവനന്തപുരം","കോഴിക്കോട്","തൃശ്ശൂർ"],"answer":1,"explanation":"കേരളത്തിന്റെ തലസ്ഥാനം തിരുവനന്തപുരം ആണ്."},
    {"id":"q02","category":"ശാസ്ത്രം","question":"സസ്യങ്ങൾ ഭക്ഷണം നിർമ്മിക്കുന്ന പ്രക്രിയ ഏതാണ്?","options":["ശ്വസനം","പ്രകാശസംശ്ലേഷണം","ബാഷ്പീകരണം","ദഹനം"],"answer":1,"explanation":"സൂര്യപ്രകാശം ഉപയോഗിച്ച് സസ്യങ്ങൾ ഭക്ഷണം നിർമ്മിക്കുന്ന പ്രക്രിയയാണ് പ്രകാശസംശ്ലേഷണം."},
    {"id":"q03","category":"കായികം","question":"ഒരു ക്രിക്കറ്റ് ടീമിൽ കളിക്കളത്തിൽ ഒരേസമയം എത്ര കളിക്കാർ ഉണ്ടാകും?","options":["9","10","11","12"],"answer":2,"explanation":"ഒരു ക്രിക്കറ്റ് ടീമിൽ ഒരേസമയം 11 കളിക്കാരാണ് കളിക്കുന്നത്."},
    {"id":"q04","category":"സിനിമ","question":"മലയാളത്തിലെ ആദ്യ ശബ്ദചിത്രം ഏതാണ്?","options":["ബാലൻ","വിഗതകുമാരൻ","നീലക്കുയിൽ","ജീവിതനൗക"],"answer":0,"explanation":"1938-ൽ പുറത്തിറങ്ങിയ ബാലൻ ആണ് മലയാളത്തിലെ ആദ്യ ശബ്ദചിത്രം."},
    {"id":"q05","category":"പൊതുവിജ്ഞാനം","question":"ഇന്ത്യയുടെ ദേശീയ പുഷ്പം ഏതാണ്?","options":["റോസ്","ചെമ്പരത്തി","താമര","സൂര്യകാന്തി"],"answer":2,"explanation":"താമരയാണ് ഇന്ത്യയുടെ ദേശീയ പുഷ്പം."},
    {"id":"q06","category":"ഭൂമിശാസ്ത്രം","question":"ലോകത്തിലെ ഏറ്റവും വലിയ മഹാസമുദ്രം ഏതാണ്?","options":["അറ്റ്ലാന്റിക്","ഇന്ത്യൻ","ആർട്ടിക്","പസഫിക്"],"answer":3,"explanation":"വിസ്തീർണ്ണത്തിൽ ഏറ്റവും വലിയത് പസഫിക് മഹാസമുദ്രമാണ്."},
    {"id":"q07","category":"സാങ്കേതികവിദ്യ","question":"കമ്പ്യൂട്ടറിന്റെ 'മസ്തിഷ്കം' എന്ന് പൊതുവെ വിളിക്കുന്നത് ഏതിനെയാണ്?","options":["മോണിറ്റർ","സി.പി.യു.","കീബോർഡ്","മൗസ്"],"answer":1,"explanation":"നിർദ്ദേശങ്ങൾ നിർവഹിക്കുകയും കണക്കുകൂട്ടലുകൾ നടത്തുകയും ചെയ്യുന്ന പ്രധാന ഘടകമാണ് സി.പി.യു."},
    {"id":"q08","category":"ചരിത്രം","question":"ഇന്ത്യ സ്വാതന്ത്ര്യം നേടിയ വർഷം ഏതാണ്?","options":["1942","1945","1947","1950"],"answer":2,"explanation":"1947 ഓഗസ്റ്റ് 15-നാണ് ഇന്ത്യ സ്വാതന്ത്ര്യം നേടിയത്."},
    {"id":"q09","category":"ശാസ്ത്രം","question":"സൗരയൂഥത്തിലെ ഏറ്റവും വലിയ ഗ്രഹം ഏതാണ്?","options":["ഭൂമി","ശനി","വ്യാഴം","ചൊവ്വ"],"answer":2,"explanation":"വ്യാഴമാണ് സൗരയൂഥത്തിലെ ഏറ്റവും വലിയ ഗ്രഹം."},
    {"id":"q10","category":"സിനിമ","question":"കേരള സംസ്ഥാന ചലച്ചിത്ര പുരസ്കാരങ്ങൾ ആദ്യമായി നൽകിയ വർഷം ഏതാണ്?","options":["1965","1969","1972","1980"],"answer":1,"explanation":"1969-ലാണ് കേരള സംസ്ഥാന ചലച്ചിത്ര പുരസ്കാരങ്ങൾ ആദ്യമായി നൽകിയത്."},
    {"id":"q11","category":"കായികം","question":"ഒളിമ്പിക് പതാകയിൽ എത്ര വളയങ്ങളുണ്ട്?","options":["നാല്","അഞ്ച്","ആറ്","ഏഴ്"],"answer":1,"explanation":"അഞ്ച് ഭൂഖണ്ഡങ്ങളെ പ്രതിനിധീകരിക്കുന്ന അഞ്ച് വളയങ്ങളാണ് ഒളിമ്പിക് പതാകയിലുള്ളത്."},
    {"id":"q12","category":"പൊതുവിജ്ഞാനം","question":"ഐക്യരാഷ്ട്രസഭയുടെ ആസ്ഥാനം എവിടെയാണ്?","options":["ലണ്ടൻ","പാരീസ്","ന്യൂയോർക്ക്","ജനീവ"],"answer":2,"explanation":"ഐക്യരാഷ്ട്രസഭയുടെ ആസ്ഥാനം അമേരിക്കയിലെ ന്യൂയോർക്കിലാണ്."},
    {"id":"q13","category":"കേരളം","question":"കേരളത്തിലെ ഏറ്റവും നീളം കൂടിയ നദി ഏതാണ്?","options":["ഭാരതപ്പുഴ","പെരിയാർ","പമ്പ","ചാലിയാർ"],"answer":1,"explanation":"244 കിലോമീറ്റർ നീളമുള്ള പെരിയാറാണ് കേരളത്തിലെ ഏറ്റവും നീളം കൂടിയ നദി."},
    {"id":"q14","category":"ശാസ്ത്രം","question":"മനുഷ്യശരീരത്തിലെ ഏറ്റവും വലിയ അവയവം ഏതാണ്?","options":["ഹൃദയം","കരൾ","ത്വക്ക്","ശ്വാസകോശം"],"answer":2,"explanation":"മനുഷ്യശരീരത്തിലെ ഏറ്റവും വലിയ അവയവമാണ് ത്വക്ക്."},
    {"id":"q15","category":"സാങ്കേതികവിദ്യ","question":"വേൾഡ് വൈഡ് വെബ് വികസിപ്പിച്ചത് ആരാണ്?","options":["ബിൽ ഗേറ്റ്സ്","ടിം ബെർണേഴ്സ്-ലീ","സ്റ്റീവ് ജോബ്സ്","മാർക്ക് സക്കർബർഗ്"],"answer":1,"explanation":"ടിം ബെർണേഴ്സ്-ലിയാണ് വേൾഡ് വൈഡ് വെബ് വികസിപ്പിച്ചത്."},
    {"id":"q16","category":"ചരിത്രം","question":"ഇന്ത്യയുടെ ഭരണഘടന പ്രാബല്യത്തിൽ വന്നത് ഏത് ദിവസമാണ്?","options":["1947 ഓഗസ്റ്റ് 15","1949 നവംബർ 26","1950 ജനുവരി 26","1952 ജനുവരി 1"],"answer":2,"explanation":"1950 ജനുവരി 26-നാണ് ഇന്ത്യൻ ഭരണഘടന പ്രാബല്യത്തിൽ വന്നത്."},
    {"id":"q17","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിലുള്ള സ്മാരകം ഏതാണ്?","options":["ചെങ്കോട്ട","താജ്മഹൽ","ഇന്ത്യാ ഗേറ്റ്","കുത്തബ് മിനാർ"],"answer":1,"explanation":"ഇത് ആഗ്രയിലെ താജ്മഹലാണ്.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/The_Taj_Mahal_in_India.jpg"},
    {"id":"q18","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിൽ കാണുന്ന കായിക ഉപകരണം ഏതാണ്?","options":["ഫുട്ബോൾ","ക്രിക്കറ്റ് ബാറ്റ്","ടെന്നീസ് റാക്കറ്റ്","ഹോക്കി സ്റ്റിക്ക്"],"answer":1,"explanation":"ചിത്രത്തിലുള്ളത് ക്രിക്കറ്റ് ബാറ്റാണ്.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/Cricket_Bat.jpg"},
    {"id":"q19","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിൽ കാണുന്ന ഗ്രഹം ഏതാണ്?","options":["ചൊവ്വ","ശുക്രൻ","ഭൂമി","ബുധൻ"],"answer":2,"explanation":"നീലയും പച്ചയും നിറങ്ങളിൽ കാണുന്ന നമ്മുടെ ഗ്രഹമാണ് ഭൂമി.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/The_Earth_seen_from_Apollo_17.jpg"},
    {"id":"q20","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിൽ കാണുന്ന പൂവ് ഏതാണ്?","options":["താമര","റോസ്","സൂര്യകാന്തി","മുല്ല"],"answer":0,"explanation":"ചിത്രത്തിലുള്ളത് താമരപ്പൂവാണ്.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/Indian_Lotus_(Nelumbo_nucifera)_flower.jpg"},
    {"id":"q21","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിലുള്ളത് ഏത് കായിക ഇനമാണ്?","options":["ബാസ്കറ്റ്ബോൾ","ഫുട്ബോൾ","ക്രിക്കറ്റ്","വോളിബോൾ"],"answer":2,"explanation":"ബാറ്റും പന്തും ഉപയോഗിച്ച് കളിക്കുന്ന ക്രിക്കറ്റാണ് ചിത്രത്തിലുള്ളത്.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/People_playing_Cricket_01.jpg"},
    {"id":"q22","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിൽ കാണുന്ന മൃഗം ഏതാണ്?","options":["കടുവ","സിംഹം","പുലി","ചീറ്റ"],"answer":0,"explanation":"കറുത്ത വരകളുള്ള വലിയ പൂച്ചവർഗ്ഗ മൃഗമായ കടുവയാണ് ചിത്രത്തിലുള്ളത്.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/Tigress_(Panthera_tigris)_(14562791410).jpg"},
    {"id":"q23","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിൽ കാണുന്ന ഘടന ഏതാണ്?","options":["അഗ്നിപർവ്വതം","മഞ്ഞുമല","മണൽക്കുന്ന്","വെള്ളച്ചാട്ടം"],"answer":3,"explanation":"ഉയരത്തിൽ നിന്ന് താഴേക്ക് പതിക്കുന്ന വെള്ളമാണ് വെള്ളച്ചാട്ടം.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/Athirappally_Waterfalls.jpg"},
    {"id":"q24","category":"ഫോട്ടോ ക്വിസ്","question":"ചിത്രത്തിൽ കാണുന്ന ഗതാഗതമാർഗം ഏതാണ്?","options":["മെട്രോ ട്രെയിൻ","കപ്പൽ","വിമാനം","ട്രാം"],"answer":2,"explanation":"ചിത്രത്തിലുള്ളത് യാത്രാവിമാനമാണ്.","photo":"https://commons.wikimedia.org/wiki/Special:FilePath/Aero_Flight_Airbus_A320.jpg"},
]

def _json(value):
    return json.loads(value) if isinstance(value, str) else value

def _now():
    return datetime.now(IST)

def _make_schedule(now: datetime) -> dict:
    start_day = now.date() if now.hour < 14 else now.date() + timedelta(days=1)
    start = datetime.combine(start_day, time(9, 0), IST)
    end = datetime.combine(start_day, time(22, 0), IST)
    if start_day == now.date():
        start = max(start, now + timedelta(minutes=10))
    if (end - start).total_seconds() < 7 * 3600:
        start_day += timedelta(days=1)
        start = datetime.combine(start_day, time(9, 0), IST)
        end = datetime.combine(start_day, time(22, 0), IST)
    span = (end - start).total_seconds()
    slots = []
    for i in range(5):
        center = (i + 0.5) * span / 5
        jitter = random.uniform(-min(1500, span / 20), min(1500, span / 20))
        slots.append((start + timedelta(seconds=max(0, min(span, center + jitter)))).isoformat())
    slots.sort()
    return {"date": start_day.isoformat(), "slots": slots, "index": 0}

def _new_questions():
    photo = random.sample([q for q in QUESTIONS if q.get("photo")], 2)
    text = random.sample([q for q in QUESTIONS if not q.get("photo")], 3)
    chosen = photo + text
    random.shuffle(chosen)
    return chosen

def _bar(seconds_left: int) -> str:
    remaining = max(0, min(120, seconds_left))
    filled = (remaining + 9) // 10
    if remaining > 15:
        icon = "🟩"
    elif remaining > 5:
        icon = "🟨"
    else:
        icon = "🟥"
    return icon * filled + "⬜" * (12 - filled)

def _question_caption(question: dict, number: int, left: int) -> str:
    options = "\n".join(f"{['🅰️','🅱️','🅲️','🅳️'][i]} {escape(option)}" for i, option in enumerate(question["options"]))
    return (
        f"🧠 <b>ദിവസത്തെ ക്വിസ് · ചോദ്യം {number}/5</b>\n"
        f"🏷️ വിഭാഗം: <b>{escape(question['category'])}</b>\n\n"
        f"{escape(question['question'])}\n\n{options}\n\n"
        f"⏳ <b>{left:02d} സെക്കൻഡ്</b>  {_bar(left)}\n"
        "ശരിയായ ഒരു ഓപ്ഷൻ മാത്രം തിരഞ്ഞെടുക്കുക. ഓരോ അംഗത്തിനും ഒരു അവസരം."
    )

def _keyboard(qid: str, options: list[str]) -> InlineKeyboardMarkup:
    labels = ["🅰️","🅱️","🅲️","🅳️"]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{labels[i]} {options[i]}", callback_data=f"dq:{qid}:{i}")]
        for i in range(4)
    ])

async def setup_daily_quiz_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS daily_quiz_groups (
            chat_id BIGINT PRIMARY KEY,
            enabled BOOLEAN NOT NULL DEFAULT TRUE,
            state JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS daily_quiz_scores (
            chat_id BIGINT NOT NULL, user_id BIGINT NOT NULL, user_name TEXT NOT NULL,
            total_points INTEGER NOT NULL DEFAULT 0, daily_points INTEGER NOT NULL DEFAULT 0,
            weekly_points INTEGER NOT NULL DEFAULT 0, score_day DATE, score_week DATE,
            PRIMARY KEY(chat_id,user_id)
        )
    """)
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS daily_quiz_answers (
            chat_id BIGINT NOT NULL, question_key TEXT NOT NULL, user_id BIGINT NOT NULL,
            option_index SMALLINT NOT NULL, is_correct BOOLEAN NOT NULL,
            answered_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            PRIMARY KEY(chat_id,question_key,user_id)
        )
    """)
    await pool.execute("CREATE INDEX IF NOT EXISTS idx_daily_quiz_scores ON daily_quiz_scores(chat_id,daily_points DESC,weekly_points DESC)")

class _PoolMiddleware(BaseMiddleware):
    def __init__(self, pool):
        self.pool = pool
    async def __call__(self, handler, event, data):
        data["db_pool"] = self.pool
        return await handler(event, data)

async def _is_admin(message: Message) -> bool:
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP} or not message.from_user:
        return False
    try:
        member = await message.bot.get_chat_member(message.chat.id, message.from_user.id)
        return member.status in {"administrator", "creator"}
    except Exception:
        return False

@router.message(Command("dailyquiz"))
async def daily_quiz_command(message: Message, command: CommandObject, db_pool: asyncpg.Pool):
    if not await _is_admin(message):
        await message.reply("ഈ ക്രമീകരണം മാറ്റാൻ ഗ്രൂപ്പ് അഡ്മിനുകൾക്ക് മാത്രമേ കഴിയൂ.")
        return
    action = (command.args or "status").strip().lower()
    if action == "on":
        state = {"schedule": _make_schedule(_now()), "questions": _new_questions(), "question_index": 0, "active": None}
        await db_pool.execute(
            """INSERT INTO daily_quiz_groups(chat_id,enabled,state) VALUES($1,TRUE,$2::jsonb)
            ON CONFLICT(chat_id) DO UPDATE SET enabled=TRUE,state=EXCLUDED.state,updated_at=NOW()""",
            message.chat.id, json.dumps(state),
        )
        await message.reply(
            "✅ <b>ദിവസത്തെ ക്വിസ് പ്രവർത്തനക്ഷമമാക്കി!</b>\n"
            "ദിവസവും 5 ചോദ്യങ്ങൾ വ്യത്യസ്ത സമയങ്ങളിൽ സ്വയം വരും. ഓരോ ദിവസത്തെയും സമയങ്ങൾ മാറിക്കൊണ്ടിരിക്കും.\n"
            "ഓരോ ചോദ്യത്തിനും 2 മിനിറ്റ്; ബട്ടൺ, A/B/C/D, 1–4, അല്ലെങ്കിൽ ഉത്തരമായി ടെക്സ്റ്റ് അയക്കാം. ശരിയുത്തരത്തിന് 10 പോയിന്റ്.\n"
            "ഫോട്ടോയും പൊതുവിജ്ഞാനവും ഉൾപ്പെടുന്ന ചോദ്യങ്ങൾ മലയാളത്തിൽ മാത്രം."
        )
    elif action == "off":
        row = await db_pool.fetchrow("SELECT state FROM daily_quiz_groups WHERE chat_id=$1", message.chat.id)
        if row:
            state = _json(row["state"])
            active = state.get("active")
            if active and active.get("message_id"):
                try:
                    paused = "⏸️ <b>ദിവസത്തെ ക്വിസ് നിർത്തിവച്ചു.</b>\nഈ ചോദ്യത്തിനുള്ള സമയം അവസാനിപ്പിച്ചു."
                    if active.get("photo"):
                        await message.bot.edit_message_caption(chat_id=message.chat.id, message_id=int(active["message_id"]), caption=paused, reply_markup=None)
                    else:
                        await message.bot.edit_message_text(chat_id=message.chat.id, message_id=int(active["message_id"]), text=paused, reply_markup=None)
                except Exception:
                    pass
            state["active"] = None
            await db_pool.execute(
                "UPDATE daily_quiz_groups SET enabled=FALSE,state=$2::jsonb,updated_at=NOW() WHERE chat_id=$1",
                message.chat.id, json.dumps(state, ensure_ascii=False),
            )
        await message.reply("⏸️ ഈ ഗ്രൂപ്പിലെ ദിവസത്തെ ക്വിസ് നിർത്തിവച്ചു. പോയിന്റുകൾ സുരക്ഷിതമാണ്.")
    elif action == "status":
        row = await db_pool.fetchrow("SELECT enabled,state FROM daily_quiz_groups WHERE chat_id=$1", message.chat.id)
        if not row:
            await message.reply("ഈ ഗ്രൂപ്പിൽ ദിവസത്തെ ക്വിസ് ഇതുവരെ സജ്ജമാക്കിയിട്ടില്ല. ആരംഭിക്കാൻ /dailyquiz on അയക്കുക.")
        else:
            await message.reply("✅ ക്വിസ് പ്രവർത്തിക്കുന്നു." if row["enabled"] else "⏸️ ക്വിസ് നിർത്തിവച്ചിരിക്കുന്നു.")
    else:
        await message.reply("ഉപയോഗം: /dailyquiz on, /dailyquiz off, /dailyquiz status")

@router.message(Command("myquizscore"))
async def my_quiz_score(message: Message, db_pool: asyncpg.Pool):
    if not message.from_user or message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        await message.reply("ഈ കമാൻഡ് ഗ്രൂപ്പിൽ ഉപയോഗിക്കുക.")
        return
    row = await db_pool.fetchrow(
        """SELECT total_points,CASE WHEN score_day=$3 THEN daily_points ELSE 0 END AS daily_points,
        CASE WHEN score_week=$4 THEN weekly_points ELSE 0 END AS weekly_points
        FROM daily_quiz_scores WHERE chat_id=$1 AND user_id=$2""",
        message.chat.id, message.from_user.id, _now().date(), _now().date()-timedelta(days=_now().weekday()),
    )
    if not row:
        await message.reply("ഇതുവരെ പോയിന്റുകളൊന്നും ലഭിച്ചിട്ടില്ല. അടുത്ത ചോദ്യത്തിന് കാത്തിരിക്കൂ!")
        return
    await message.reply(
        f"🏅 <b>{escape(message.from_user.full_name)}യുടെ ക്വിസ് സ്കോർ</b>\n"
        f"ഇന്നത്തെ പോയിന്റ്: <b>{row['daily_points']}</b>\n"
        f"ഈ ആഴ്ച: <b>{row['weekly_points']}</b>\n"
        f"ആകെ: <b>{row['total_points']}</b>"
    )

@router.message(Command("quizrank"))
async def quiz_rank(message: Message, command: CommandObject, db_pool: asyncpg.Pool):
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        await message.reply("ഈ കമാൻഡ് ഗ്രൂപ്പിൽ ഉപയോഗിക്കുക.")
        return
    mode = (command.args or "weekly").strip().lower()
    if mode not in {"daily", "weekly", "all"}:
        mode = "weekly"
    column = {"daily":"daily_points","weekly":"weekly_points","all":"total_points"}[mode]
    today = _now().date()
    week_start = today - timedelta(days=today.weekday())
    period_filter = " AND score_day=$2" if mode == "daily" else (
        " AND score_week=$2" if mode == "weekly" else ""
    )
    args = (message.chat.id, today if mode == "daily" else week_start) if mode in {"daily","weekly"} else (message.chat.id,)
    rows = await db_pool.fetch(
        f"SELECT user_name,{column} AS points FROM daily_quiz_scores WHERE chat_id=$1 AND {column}>0{period_filter} ORDER BY {column} DESC,user_name ASC LIMIT 10",
        *args,
    )
    title = {"daily":"ഇന്നത്തെ","weekly":"ഈ ആഴ്ചയിലെ","all":"ആകെ"}[mode]
    if not rows:
        await message.reply(f"{title} ക്വിസ് പോയിന്റുകൾ ഇതുവരെ ലഭ്യമല്ല.")
        return
    lines = [f"{i}. {escape(row['user_name'])} — <b>{row['points']}</b>" for i,row in enumerate(rows,1)]
    await message.reply(f"🏆 <b>{title} ക്വിസ് ലീഡർബോർഡ്</b>\n\n" + "\n".join(lines))

def _normalize_answer(value: str) -> str:
    import re
    value = value.casefold().strip()
    value = re.sub(r"[\\s\\W_]+", "", value, flags=re.UNICODE)
    return value


# Common Manglish spellings for the correct answers in the built-in question bank.
_MANGLISH_CORRECT = {
    "thiruvananthapuram": 1, "trivandrum": 1,
    "prakashasamsleshanam": 1, "prakashasamshleshanam": 1, "photosynthesis": 1,
    "11": 2, "pathinonnu": 2, "pathinon": 2,
    "baalan": 0, "bala": 0, "balan": 0,
    "thamara": 2, "lotus": 2,
    "pacific": 3, "pasific": 3,
    "cpu": 1, "seepee-yu": 1, "seepiyu": 1,
    "1947": 2, "vyazham": 2, "vyazham": 2, "jupiter": 2,
    "1969": 1, "anchu": 1, "5": 1,
    "newyork": 2, "newyork": 2,
    "periyar": 1, "skin": 2, "tholi": 2,
    "timburnerslee": 1, "timbernerslee": 1,
    "1950january26": 2, "tajmahal": 1, "cricketbat": 1,
    "earth": 2, "bhoomi": 2, "athirappally": 3, "vellachattam": 3,
    "airplane": 2, "vimanam": 2, "tiger": 0, "kaduva": 0,
    "cricket": 2,
}


def _parse_typed_option(text: str, question: dict) -> int | None:
    value = _normalize_answer(text)
    if not value:
        return None
    aliases = {
        "a": 0, "1": 0, "optiona": 0, "ഒന്ന്": 0,
        "b": 1, "2": 1, "optionb": 1, "രണ്ട്": 1,
        "c": 2, "3": 2, "optionc": 2, "മൂന്ന്": 2,
        "d": 3, "4": 3, "optiond": 3, "നാല്": 3,
    }
    if value in aliases:
        return aliases[value]
    for index, option in enumerate(question["options"]):
        if value == _normalize_answer(option):
            return index
    correct_index = int(question["answer"])
    if value in _MANGLISH_CORRECT and _MANGLISH_CORRECT[value] == correct_index:
        return correct_index
    return None


async def _record_quiz_answer(pool, chat_id: int, user_id: int, user_name: str, qid: str, option: int):
    row = await pool.fetchrow("SELECT state,enabled FROM daily_quiz_groups WHERE chat_id=$1", chat_id)
    if not row or not row["enabled"]:
        return "inactive"
    state = _json(row["state"])
    active = state.get("active")
    if not active or active.get("qid") != qid or datetime.fromisoformat(active["deadline"]) <= _now():
        return "expired"
    question = active["question"]
    if option not in range(4):
        return "invalid"
    correct = option == int(question["answer"])
    inserted = await pool.fetchval(
        """INSERT INTO daily_quiz_answers(chat_id,question_key,user_id,option_index,is_correct)
        VALUES($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING RETURNING TRUE""",
        chat_id, qid, user_id, option, correct,
    )
    if not inserted:
        return "duplicate"
    if correct:
        today = _now().date()
        week = today - timedelta(days=today.weekday())
        await pool.execute(
            """INSERT INTO daily_quiz_scores(chat_id,user_id,user_name,total_points,daily_points,weekly_points,score_day,score_week)
            VALUES($1,$2,$3,10,10,10,$4,$5)
            ON CONFLICT(chat_id,user_id) DO UPDATE SET
            user_name=EXCLUDED.user_name,
            total_points=daily_quiz_scores.total_points+10,
            daily_points=CASE WHEN daily_quiz_scores.score_day=EXCLUDED.score_day THEN daily_quiz_scores.daily_points+10 ELSE 10 END,
            weekly_points=CASE WHEN daily_quiz_scores.score_week=EXCLUDED.score_week THEN daily_quiz_scores.weekly_points+10 ELSE 10 END,
            score_day=EXCLUDED.score_day,score_week=EXCLUDED.score_week""",
            chat_id, user_id, user_name, today, week,
        )
    return "correct" if correct else "wrong"


@router.callback_query(F.data.startswith("dq:"))
async def daily_quiz_answer(callback: CallbackQuery, db_pool: asyncpg.Pool):
    if not callback.message or callback.message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP}:
        await callback.answer("ഗ്രൂപ്പിലെ ചോദ്യത്തിൽ നിന്ന് മാത്രം ഉത്തരം നൽകാം.", show_alert=True)
        return
    try:
        _, qid, raw_option = (callback.data or "").split(":")
        option = int(raw_option)
    except (ValueError, TypeError):
        await callback.answer("ഈ ചോദ്യത്തിന്റെ ബട്ടൺ ശരിയല്ല.", show_alert=True)
        return
    status = await _record_quiz_answer(
        db_pool, callback.message.chat.id, callback.from_user.id,
        callback.from_user.full_name, qid, option,
    )
    messages = {
        "inactive": "ഈ ഗ്രൂപ്പിൽ ഇപ്പോൾ ക്വിസ് പ്രവർത്തിക്കുന്നില്ല.",
        "expired": "ഈ ചോദ്യത്തിന്റെ സമയം കഴിഞ്ഞു.",
        "invalid": "ഓപ്ഷൻ ശരിയല്ല.",
        "duplicate": "ഈ ചോദ്യത്തിന് നിങ്ങൾ ഇതിനകം ഉത്തരം നൽകി.",
        "correct": "🎉 ശരിയുത്തരം! 10 പോയിന്റ് നേടി.",
        "wrong": "ഉത്തരം രേഖപ്പെടുത്തി. അടുത്ത തവണ ശ്രമിക്കൂ!",
    }
    await callback.answer(messages[status], show_alert=status in {"inactive", "expired", "invalid", "duplicate"})


@router.message(F.chat.type.in_({"group", "supergroup"}), F.text, ~F.text.startswith("/"))
async def daily_quiz_typed_answer(message: Message, db_pool: asyncpg.Pool):
    if not message.from_user or message.from_user.is_bot:
        return
    row = await db_pool.fetchrow(
        "SELECT state,enabled FROM daily_quiz_groups WHERE chat_id=$1", message.chat.id
    )
    if not row or not row["enabled"]:
        return
    state = _json(row["state"])
    active = state.get("active")
    if not active or datetime.fromisoformat(active["deadline"]) <= _now():
        return
    option = _parse_typed_option(message.text or "", active["question"])
    if option is None:
        return
    status = await _record_quiz_answer(
        db_pool, message.chat.id, message.from_user.id,
        message.from_user.full_name, active["qid"], option,
    )
    if status == "correct":
        await message.reply("🎉 ശരിയുത്തരം! +10 പോയിന്റ് നേടി.")
    elif status == "wrong":
        await message.reply("ഉത്തരം രേഖപ്പെടുത്തി. അടുത്ത തവണ ശ്രമിക്കൂ!")
    elif status == "duplicate":
        await message.reply("ഈ ചോദ്യത്തിന് നിങ്ങൾ ഇതിനകം ഉത്തരം നൽകി.")


async def _finish_question(bot, pool, chat_id: int, state: dict):
    active = state.get("active")
    if not active:
        return
    question = active["question"]
    answer = ["🅰️","🅱️","🅲️","🅳️"][int(question["answer"])]
    result = (
        f"\n\n✅ <b>ശരിയുത്തരം: {answer} {escape(question['options'][int(question['answer'])])}</b>"
        f"\n💡 {escape(question['explanation'])}"
    )
    message_id = active.get("message_id")
    if message_id:
        try:
            if active.get("photo"):
                await bot.edit_message_caption(
                    chat_id=chat_id, message_id=int(message_id),
                    caption=_question_caption(question, int(active["number"]), 0) + result,
                    reply_markup=None,
                )
            else:
                await bot.edit_message_text(
                    chat_id=chat_id, message_id=int(message_id),
                    text=_question_caption(question, int(active["number"]), 0) + result,
                    reply_markup=None,
                )
        except Exception:
            logging.exception("Could not reveal Daily Quiz answer in chat %s", chat_id)
    state["active"] = None
    await pool.execute(
        "UPDATE daily_quiz_groups SET state=$2::jsonb,updated_at=NOW() WHERE chat_id=$1",
        chat_id, json.dumps(state, ensure_ascii=False),
    )

async def _post_question(bot, pool, chat_id: int, state: dict):
    questions = state.get("questions") or _new_questions()
    index = int(state.get("question_index", 0))
    if index >= 5:
        state["schedule"] = _make_schedule(_now())
        state["questions"] = _new_questions()
        state["question_index"] = 0
        index = 0
    question = questions[index]
    qid = uuid.uuid4().hex[:10]
    deadline = _now() + timedelta(seconds=QUESTION_SECONDS)
    active = {
        "qid":qid, "question":question, "number":index+1,
        "deadline":deadline.isoformat(), "started_at":_now().isoformat(),
        "message_id":None, "photo":bool(question.get("photo")),
    }
    state["active"] = active
    state["questions"] = questions
    state["question_index"] = index + 1
    await pool.execute(
        "UPDATE daily_quiz_groups SET state=$2::jsonb,updated_at=NOW() WHERE chat_id=$1",
        chat_id, json.dumps(state, ensure_ascii=False),
    )
    caption = _question_caption(question,index+1,QUESTION_SECONDS)
    markup = _keyboard(qid,question["options"])
    try:
        if question.get("photo"):
            msg = await bot.send_photo(chat_id, question["photo"], caption=caption, reply_markup=markup)
        else:
            msg = await bot.send_message(chat_id, caption, reply_markup=markup)
    except Exception:
        logging.exception("Daily Quiz post failed in chat %s; retrying as text", chat_id)
        msg = await bot.send_message(chat_id, caption + "\n\n🖼️ ചിത്രം ലഭ്യമല്ലാത്തതിനാൽ ഈ ചോദ്യം ടെക്സ്റ്റായി നൽകുന്നു.", reply_markup=markup)
        active["photo"] = False
    active["message_id"] = msg.message_id
    state["active"] = active
    await pool.execute(
        "UPDATE daily_quiz_groups SET state=$2::jsonb,updated_at=NOW() WHERE chat_id=$1",
        chat_id, json.dumps(state, ensure_ascii=False),
    )

async def daily_quiz_loop(bot, pool: asyncpg.Pool):
    """Persistent scheduler; randomized daily slots survive process restarts."""
    while True:
        try:
            rows = await pool.fetch("SELECT chat_id,state FROM daily_quiz_groups WHERE enabled=TRUE")
            now = _now()
            for row in rows:
                chat_id = int(row["chat_id"])
                state = _json(row["state"])
                if state.get("active"):
                    active = state["active"]
                    deadline = datetime.fromisoformat(active["deadline"])
                    if now >= deadline:
                        await _finish_question(bot,pool,chat_id,state)
                        continue
                    if active.get("message_id"):
                        left = max(0,int((deadline-now).total_seconds()))
                        question = active["question"]
                        text = _question_caption(question,int(active["number"]),left)
                        try:
                            if active.get("photo"):
                                await bot.edit_message_caption(chat_id=chat_id,message_id=int(active["message_id"]),caption=text)
                            else:
                                await bot.edit_message_text(chat_id=chat_id,message_id=int(active["message_id"]),text=text)
                        except Exception:
                            pass
                    continue
                schedule = state.get("schedule")
                if not schedule:
                    schedule = _make_schedule(now)
                    state["schedule"] = schedule
                    state["questions"] = _new_questions()
                    state["question_index"] = 0
                    await pool.execute("UPDATE daily_quiz_groups SET state=$2::jsonb,updated_at=NOW() WHERE chat_id=$1",chat_id,json.dumps(state))
                slot_date = date.fromisoformat(schedule["date"])
                if slot_date < now.date() or (slot_date == now.date() and now.hour >= 22 and int(schedule.get("index",0)) < 5):
                    state["schedule"] = _make_schedule(now)
                    state["questions"] = _new_questions()
                    state["question_index"] = 0
                    schedule = state["schedule"]
                    await pool.execute("UPDATE daily_quiz_groups SET state=$2::jsonb,updated_at=NOW() WHERE chat_id=$1",chat_id,json.dumps(state))
                slots = schedule["slots"]
                slot_index = int(schedule.get("index",0))
                if slot_index >= len(slots):
                    if slot_date < now.date():
                        state["schedule"] = _make_schedule(now)
                        state["questions"] = _new_questions()
                        state["question_index"] = 0
                        await pool.execute("UPDATE daily_quiz_groups SET state=$2::jsonb,updated_at=NOW() WHERE chat_id=$1",chat_id,json.dumps(state))
                    continue
                due = datetime.fromisoformat(slots[slot_index])
                if now >= due:
                    state["schedule"]["index"] = slot_index + 1
                    await _post_question(bot,pool,chat_id,state)
        except asyncio.CancelledError:
            raise
        except Exception:
            logging.exception("Daily Quiz scheduler loop failed")
        await asyncio.sleep(TICK_SECONDS)

def register_daily_quiz(pool: asyncpg.Pool) -> Router:
    router.message.middleware(_PoolMiddleware(pool))
    router.callback_query.middleware(_PoolMiddleware(pool))
    return router
