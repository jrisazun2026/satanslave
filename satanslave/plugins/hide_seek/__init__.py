"""Player-vs-player Hide & Seek for Telegram groups."""
from __future__ import annotations

import asyncio
import json
import random
import time
import uuid
from html import escape

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

router = Router(name="hide_seek")
_round_tasks: dict[str, asyncio.Task] = {}
ROUND_SECONDS = 90
HIDE_SECONDS = 45
SPOTS = [
    "🌳 വലിയ മരത്തിന്റെ പിന്നിൽ", "🏠 പഴയ വീടിനുള്ളിൽ", "🚗 കാറിന്റെ പിന്നിൽ",
    "🪨 വലിയ പാറയുടെ അടുത്ത്", "🌉 പാലത്തിനടിയിൽ", "🏪 കടയ്ക്കുള്ളിൽ",
    "🌾 പാടത്ത്", "🛝 കളിസ്ഥലത്തിന്റെ പിന്നിൽ", "🚪 വാതിലിന്റെ പിന്നിൽ",
    "🛶 വള്ളത്തിന്റെ അടുത്ത്", "🏖️ ബീച്ച് കുടിലിന്റെ പിന്നിൽ", "🏰 കൊട്ടാരത്തിനുള്ളിൽ",
]


def _state(raw):
    return json.loads(raw) if isinstance(raw, str) else raw


def _label(player: dict) -> str:
    return escape(player.get("name") or str(player["id"]))


def _lobby_text(state: dict) -> str:
    return (
        "🙈 <b>ഒളിച്ചുകളി — കളിക്കാരുടെ പട്ടിക</b>\n\n"
        f"കളി തുടങ്ങുന്നയാൾ: {_label(state['players'][0])}\n"
        f"കളിക്കാർ: <b>{len(state['players'])}/20</b> (കുറഞ്ഞത് 3 പേർ)\n"
        + "\n".join(f"• {_label(p)}" for p in state["players"])
        + "\n\nകളിയിൽ ചേരാൻ താഴെയുള്ള ബട്ടൺ അമർത്തുക. കുറഞ്ഞത് 3 പേർ ചേർന്നാൽ കളി തുടങ്ങാം. "
          "എല്ലാവരും ബോട്ടിന്റെ സ്വകാര്യ ചാറ്റിൽ /start അയച്ചിരിക്കണം; അപ്പോഴാണ് രഹസ്യ വിവരങ്ങൾ ലഭിക്കുക."
    )


def _lobby_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ ചേരുക", callback_data=f"hs:join:{game_id}")],
        [InlineKeyboardButton(text="▶️ കളി തുടങ്ങുക", callback_data=f"hs:start:{game_id}")],
        [InlineKeyboardButton(text="❌ റദ്ദാക്കുക", callback_data=f"hs:cancel:{game_id}")],
    ])


def _spot_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=SPOTS[i], callback_data=f"hs:hide:{game_id}:{i}")]
        for i in range(len(SPOTS))
    ])


def _guess_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=SPOTS[i], callback_data=f"hs:guess:{game_id}:{i}")]
        for i in range(len(SPOTS))
    ])


def _scores(state: dict) -> str:
    rows = sorted(state.get("scores", {}).items(), key=lambda item: int(item[1]), reverse=True)
    if not rows:
        return "ഇതുവരെ പോയിന്റുകളൊന്നും ലഭിച്ചിട്ടില്ല."
    names = state.get("names", {})
    return "🏆 <b>ഒളിച്ചുകളി പോയിന്റ് പട്ടിക</b>\n" + "\n".join(
        f"{i}. {escape(names.get(uid, uid))} — <b>{score}</b>"
        for i, (uid, score) in enumerate(rows[:15], 1)
    )


async def _round_timeout(bot, pool: asyncpg.Pool, game_id: str, chat_id: int, deadline: float):
    try:
        await asyncio.sleep(max(0, deadline - time.time()))
        row = await pool.fetchrow(
            "SELECT state,status FROM games_sessions WHERE game_id=$1 AND game_type='hidenseek'",
            game_id,
        )
        if not row or row["status"] != "active":
            return
        state = _state(row["state"])
        if float(state.get("deadline", 0)) > time.time():
            return
        hider_id = str(state["hider_id"])
        if state.get("phase") == "hiding" or state.get("spot") is None:
            state["phase"] = "missed_hide"
            result = "⌛ ഒളിക്കുന്നയാൾ സമയത്തിനുള്ളിൽ സ്ഥലം തിരഞ്ഞെടുത്തില്ല. പോയിന്റ് ലഭിക്കില്ല."
        else:
            state.setdefault("scores", {})[hider_id] = int(state.get("scores", {}).get(hider_id, 0)) + 3
            result = "⏰ <b>സമയം കഴിഞ്ഞു! ഒളിച്ചയാളെ കണ്ടെത്താനായില്ല!</b>\nഒളിച്ചയാൾക്ക് 3 പോയിന്റ്."
        await pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,status='solved',updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        hider = next(p for p in state["players"] if int(p["id"]) == int(hider_id))
        await bot.send_message(
            chat_id,
            f"{result}\n"
            f"🙈 ഒളിച്ചയാൾ: {_label(hider)}\n"
            + (f"📍 ഒളിച്ച സ്ഥലം: <b>{escape(SPOTS[int(state['spot'])])}</b>\n" if state.get("spot") is not None else "")
            + "\n" + _scores(state),
            reply_markup=_round_end_keyboard(game_id),
        )
    except asyncio.CancelledError:
        raise
    except Exception:
        import logging
        logging.exception("Hide & Seek timer failed for game %s", game_id)
    finally:
        if _round_tasks.get(game_id) is asyncio.current_task():
            _round_tasks.pop(game_id, None)


def _round_end_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔁 അടുത്ത റൗണ്ട്", callback_data=f"hs:next:{game_id}")],
        [InlineKeyboardButton(text="🏆 പോയിന്റുകൾ", callback_data=f"hs:scores:{game_id}"),
         InlineKeyboardButton(text="🛑 കളി അവസാനിപ്പിക്കുക", callback_data=f"hs:end:{game_id}")],
    ])


def _schedule(bot, pool, game_id: str, chat_id: int, deadline: float):
    old = _round_tasks.get(game_id)
    if old and not old.done():
        old.cancel()
    _round_tasks[game_id] = asyncio.create_task(_round_timeout(bot, pool, game_id, chat_id, deadline))


async def _restore(bot, pool):
    rows = await pool.fetch(
        "SELECT game_id,chat_id,state FROM games_sessions WHERE game_type='hidenseek' AND status='active'"
    )
    for row in rows:
        state = _state(row["state"])
        _schedule(bot, pool, row["game_id"], int(row["chat_id"]), float(state.get("deadline", time.time())))


async def _start_round(callback: CallbackQuery, pool, row, state: dict, game_id: str):
    hider = random.choice(state["players"])
    state.update({
        "hider_id": int(hider["id"]),
        "spot": None,
        "phase": "hiding",
        "hide_deadline": time.time() + HIDE_SECONDS,
        "deadline": time.time() + HIDE_SECONDS,
    })
    try:
        for player in state["players"]:
            if int(player["id"]) == int(hider["id"]):
                await callback.bot.send_message(
                    int(player["id"]),
                    "🙈 <b>നിങ്ങളാണ് ഒളിക്കുന്നയാൾ!</b>\nതാഴെയുള്ള സ്ഥലങ്ങളിൽ ഒന്ന് രഹസ്യമായി തിരഞ്ഞെടുക്കുക. "
                    "മറ്റുള്ളവർക്ക് സ്ഥലങ്ങളുടെ പട്ടിക കാണാം; നിങ്ങൾ തിരഞ്ഞെടുത്ത സ്ഥലം കാണാൻ കഴിയില്ല.",
                    reply_markup=_spot_keyboard(game_id),
                )
            else:
                await callback.bot.send_message(
                    int(player["id"]),
                    "🔎 <b>നിങ്ങളാണ് അന്വേഷകൻ!</b>\nഗ്രൂപ്പിലേക്ക് മടങ്ങി സമയം തീരുന്നതിന് മുമ്പ് ഒളിച്ച സ്ഥലം കണ്ടെത്തുക.",
                )
    except Exception as exc:
        raise RuntimeError(
            "എല്ലാവർക്കും സ്വകാര്യ സന്ദേശം അയക്കാൻ കഴിഞ്ഞില്ല. എല്ലാവരും ബോട്ടിന് /start അയച്ചെന്ന് ഉറപ്പാക്കി വീണ്ടും ശ്രമിക്കുക."
        ) from exc
    await pool.execute(
        "UPDATE games_sessions SET state=$2::jsonb,status='active',updated_at=NOW() WHERE game_id=$1",
        game_id, json.dumps(state, ensure_ascii=False),
    )
    await callback.message.edit_text(
        "🙈 <b>ഒളിച്ചുകളി തുടങ്ങി!</b>\n\n"
        "ഒരു കളിക്കാരനെ രഹസ്യമായി ഒളിക്കുന്നയാളായി തിരഞ്ഞെടുത്തു. സ്ഥലം തിരഞ്ഞെടുക്കാൻ 45 സെക്കൻഡ് ലഭിക്കും. "
        "തുടർന്ന് അന്വേഷകർക്ക് സ്ഥലം കണ്ടെത്താൻ 90 സെക്കൻഡ് ലഭിക്കും.\n\n"
        "🔎 അന്വേഷകരേ, ഗ്രൂപ്പിൽ വരുന്ന സ്ഥലങ്ങളുടെ ബട്ടണുകൾ ഉപയോഗിച്ച് ഉത്തരം തിരഞ്ഞെടുക്കുക!",
    )
    _schedule(callback.bot, pool, game_id, int(row["chat_id"]), state["deadline"])


@router.message(Command("hidenseek"))
async def start_hide_seek(message: Message, db_pool: asyncpg.Pool):
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP} or not message.from_user:
        await message.answer("ഒളിച്ചുകളി തുടങ്ങാൻ ഗ്രൂപ്പിൽ /hidenseek അയക്കുക.")
        return
    active = await db_pool.fetchrow(
        "SELECT game_id FROM games_sessions WHERE chat_id=$1 AND game_type='hidenseek' AND status IN ('lobby','active','solved') LIMIT 1",
        message.chat.id,
    )
    if active:
        await message.answer("ഈ ഗ്രൂപ്പിൽ ഒരു ഒളിച്ചുകളി ഇതിനകം നടക്കുന്നുണ്ട്. ആദ്യം അത് പൂർത്തിയാക്കുകയോ അവസാനിപ്പിക്കുകയോ ചെയ്യുക.")
        return
    game_id = uuid.uuid4().hex[:8]
    state = {
        "players": [{"id": message.from_user.id, "name": message.from_user.full_name}],
        "scores": {}, "names": {str(message.from_user.id): message.from_user.full_name},
    }
    await db_pool.execute(
        "INSERT INTO games_sessions(game_id,chat_id,game_type,state,status) VALUES($1,$2,'hidenseek',$3::jsonb,'lobby')",
        game_id, message.chat.id, json.dumps(state, ensure_ascii=False),
    )
    msg = await message.answer(_lobby_text(state), reply_markup=_lobby_keyboard(game_id))
    await db_pool.execute("UPDATE games_sessions SET message_id=$2 WHERE game_id=$1", game_id, msg.message_id)


@router.callback_query(F.data.startswith("hs:"))
async def hide_seek_callback(callback: CallbackQuery, db_pool: asyncpg.Pool):
    parts = (callback.data or "").split(":")
    action, game_id = parts[1], parts[2]
    row = await db_pool.fetchrow(
        "SELECT * FROM games_sessions WHERE game_id=$1 AND game_type='hidenseek'", game_id
    )
    if not row:
        await callback.answer("കളി കണ്ടെത്താനായില്ല.", show_alert=True)
        return
    state = _state(row["state"])
    user_id = callback.from_user.id
    if callback.message and int(row["chat_id"]) != callback.message.chat.id and action not in {"hide"}:
        await callback.answer("ഈ കളി മറ്റൊരു ഗ്രൂപ്പിനുള്ളതാണ്.", show_alert=True)
        return
    player = next((p for p in state["players"] if int(p["id"]) == user_id), None)

    if action == "join":
        if row["status"] != "lobby" or player or len(state["players"]) >= 20:
            await callback.answer("ഇപ്പോൾ ഈ കളിയിൽ ചേരാൻ കഴിയില്ല.", show_alert=True); return
        state["players"].append({"id": user_id, "name": callback.from_user.full_name})
        state.setdefault("names", {})[str(user_id)] = callback.from_user.full_name
        await db_pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        await callback.message.edit_text(_lobby_text(state), reply_markup=_lobby_keyboard(game_id))
        await callback.answer("കളിയിൽ ചേർന്നു!"); return

    if action == "cancel":
        if row["status"] != "lobby" or not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("കളി തുടങ്ങുന്നയാൾക്ക് മാത്രമേ ഈ പട്ടിക റദ്ദാക്കാൻ കഴിയൂ.", show_alert=True); return
        await db_pool.execute("UPDATE games_sessions SET status='cancelled',updated_at=NOW() WHERE game_id=$1", game_id)
        await callback.message.edit_text("❌ ഒളിച്ചുകളി റദ്ദാക്കി.")
        await callback.answer(); return

    if action == "start":
        if not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("കളി തുടങ്ങുന്നയാൾക്ക് മാത്രമേ കളി ആരംഭിക്കാൻ കഴിയൂ.", show_alert=True); return
        if row["status"] != "lobby" or len(state["players"]) < 3:
            await callback.answer("കളി തുടങ്ങാൻ കുറഞ്ഞത് 3 കളിക്കാർ വേണം.", show_alert=True); return
        try:
            await _start_round(callback, db_pool, row, state, game_id)
        except RuntimeError as exc:
            await callback.answer(str(exc), show_alert=True); return
        await callback.answer("കളി തുടങ്ങി!"); return

    if action == "hide":
        if row["status"] != "active" or state.get("phase") != "hiding" or user_id != int(state.get("hider_id", 0)):
            await callback.answer("നിങ്ങൾ ഒളിക്കുന്നയാളല്ല, അല്ലെങ്കിൽ ഒളിക്കാനുള്ള സമയം കഴിഞ്ഞു.", show_alert=True); return
        try:
            spot = int(parts[3])
            if not 0 <= spot < len(SPOTS):
                raise ValueError
        except (IndexError, ValueError):
            await callback.answer("തെറ്റായ ഒളിസ്ഥലം.", show_alert=True); return
        state["spot"] = spot
        state["phase"] = "seeking"
        state["deadline"] = time.time() + ROUND_SECONDS
        await db_pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        await callback.bot.send_message(
            int(row["chat_id"]),
            "🔎 <b>അന്വേഷകരേ, തിരച്ചിൽ തുടങ്ങാം!</b>\nഒളിക്കുന്നയാൾ സ്ഥലം തിരഞ്ഞെടുത്തു. "
            "താഴെയുള്ള സ്ഥലങ്ങളിൽ നിന്ന് ഒന്ന് തിരഞ്ഞെടുക്കുക. ആദ്യം ശരിയായ സ്ഥലം കണ്ടെത്തുന്നയാൾക്ക് 5 പോയിന്റ്!",
            reply_markup=_guess_keyboard(game_id),
        )
        _schedule(callback.bot, db_pool, game_id, int(row["chat_id"]), state["deadline"])
        await callback.answer("നിങ്ങൾ ഒളിച്ചു!"); return

    if action == "guess":
        if row["status"] != "active" or state.get("phase") != "seeking" or not player:
            await callback.answer("കളിയിൽ ചേർന്നിട്ടുള്ളവർക്കു മാത്രമേ ഉത്തരം തിരഞ്ഞെടുക്കാനാകൂ.", show_alert=True); return
        if user_id == int(state["hider_id"]):
            await callback.answer("ഒളിക്കുന്നയാൾക്ക് സ്വയം അന്വേഷിക്കാൻ കഴിയില്ല!", show_alert=True); return
        if str(user_id) in state.get("guessed", {}):
            await callback.answer("നിങ്ങൾ ഇതിനകം ഒരു ഉത്തരം തിരഞ്ഞെടുത്തു.", show_alert=True); return
        try:
            spot = int(parts[3])
            if not 0 <= spot < len(SPOTS):
                raise ValueError
        except (IndexError, ValueError):
            await callback.answer("തെറ്റായ സ്ഥലം.", show_alert=True); return
        state.setdefault("guessed", {})[str(user_id)] = spot
        if spot == int(state["spot"]):
            state.setdefault("scores", {})[str(user_id)] = int(state.get("scores", {}).get(str(user_id), 0)) + 5
            await db_pool.execute(
                "UPDATE games_sessions SET state=$2::jsonb,status='solved',updated_at=NOW() WHERE game_id=$1",
                game_id, json.dumps(state, ensure_ascii=False),
            )
            task = _round_tasks.pop(game_id, None)
            if task and not task.done():
                task.cancel()
            hider = next(p for p in state["players"] if int(p["id"]) == int(state["hider_id"]))
            await callback.message.edit_text(
                f"🎉 <b>{_label(player)} ഒളിച്ചയാളെ കണ്ടെത്തി!</b>\n"
                f"🙈 ഒളിച്ചയാൾ: {_label(hider)}\n📍 സ്ഥലം: <b>{escape(SPOTS[spot])}</b>\n"
                "അന്വേഷകന് 5 പോയിന്റ്!\n\n" + _scores(state),
                reply_markup=_round_end_keyboard(game_id),
            )
            await callback.answer("ശരിയാണ്! ഒളിച്ച സ്ഥലം കണ്ടെത്തി!"); return
        await db_pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        await callback.answer("ഇവിടെയല്ല! നിങ്ങളുടെ ഈ റൗണ്ടിലെ ഉത്തരം രേഖപ്പെടുത്തി.", show_alert=True); return

    if action == "next":
        if row["status"] != "solved" or not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("അടുത്ത റൗണ്ട് തുടങ്ങാൻ കളി തുടങ്ങുന്നയാൾക്ക് മാത്രമേ കഴിയൂ.", show_alert=True); return
        state.pop("hider_id", None); state.pop("spot", None); state.pop("phase", None)
        state.pop("guessed", None)
        try:
            await _start_round(callback, db_pool, row, state, game_id)
        except RuntimeError as exc:
            await callback.answer(str(exc), show_alert=True); return
        await callback.answer("അടുത്ത റൗണ്ട് തുടങ്ങി!"); return

    if action == "scores":
        await callback.answer()
        await callback.message.answer(_scores(state)); return

    if action == "end":
        if not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("കളി അവസാനിപ്പിക്കാൻ കളി തുടങ്ങുന്നയാൾക്ക് മാത്രമേ കഴിയൂ.", show_alert=True); return
        await db_pool.execute("UPDATE games_sessions SET status='finished',updated_at=NOW() WHERE game_id=$1", game_id)
        task = _round_tasks.pop(game_id, None)
        if task and not task.done():
            task.cancel()
        await callback.message.edit_text("🛑 <b>ഒളിച്ചുകളി അവസാനിപ്പിച്ചു.</b>\n\n" + _scores(state))
        await callback.answer(); return

    await callback.answer("അറിയാത്ത പ്രവർത്തനം.", show_alert=True)


class _PoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def __call__(self, handler, event, data):
        data["db_pool"] = self.pool
        return await handler(event, data)


def register_hide_seek(pool: asyncpg.Pool, bot) -> Router:
    router.message.middleware(_PoolMiddleware(pool))
    router.callback_query.middleware(_PoolMiddleware(pool))
    asyncio.create_task(_restore(bot, pool))
    return router
