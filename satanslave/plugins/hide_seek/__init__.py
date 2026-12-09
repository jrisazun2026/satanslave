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
    "🌳 Behind the big tree", "🏠 Inside the old house", "🚗 Behind the car",
    "🪨 Near the big rock", "🌉 Under the bridge", "🏪 Inside the shop",
    "🌾 In the field", "🛝 Behind the playground", "🚪 Behind the door",
    "🛶 Near the boat", "🏖️ Behind the beach hut", "🏰 Inside the castle",
]


def _state(raw):
    return json.loads(raw) if isinstance(raw, str) else raw


def _label(player: dict) -> str:
    return escape(player.get("name") or str(player["id"]))


def _lobby_text(state: dict) -> str:
    return (
        "🙈 <b>PLAYER HIDE & SEEK — Lobby</b>\n\n"
        f"Host: {_label(state['players'][0])}\n"
        f"Players: <b>{len(state['players'])}/20</b> (minimum 3)\n"
        + "\n".join(f"• {_label(p)}" for p in state["players"])
        + "\n\nJoin the game. The host starts when at least 3 players have joined. "
          "Every player must open the bot and send /start so private game messages can be delivered."
    )


def _lobby_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Join", callback_data=f"hs:join:{game_id}")],
        [InlineKeyboardButton(text="▶️ Start Game", callback_data=f"hs:start:{game_id}")],
        [InlineKeyboardButton(text="❌ Cancel", callback_data=f"hs:cancel:{game_id}")],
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
        return "No points scored yet."
    names = state.get("names", {})
    return "🏆 <b>Hide & Seek Scores</b>\n" + "\n".join(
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
            result = "⌛ The hider did not choose a hiding place in time. No points awarded."
        else:
            state.setdefault("scores", {})[hider_id] = int(state.get("scores", {}).get(hider_id, 0)) + 3
            result = "⏰ <b>Time's up! The hider escaped!</b>\nHider earns 3 points."
        await pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,status='solved',updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        hider = next(p for p in state["players"] if int(p["id"]) == int(hider_id))
        await bot.send_message(
            chat_id,
            f"⏰ <b>Time's up! The hider escaped!</b>\n"
            f"🙈 Hider: {_label(hider)}\n"
            f"📍 Hiding place: <b>{escape(SPOTS[int(state['spot'])])}</b>\n"
            "Hider earns 3 points.\n\n" + _scores(state),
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
        [InlineKeyboardButton(text="🔁 Next Round", callback_data=f"hs:next:{game_id}")],
        [InlineKeyboardButton(text="🏆 Scores", callback_data=f"hs:scores:{game_id}"),
         InlineKeyboardButton(text="🛑 End Game", callback_data=f"hs:end:{game_id}")],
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
                    "🙈 <b>You are the HIDER!</b>\nChoose one secret hiding place. "
                    "Seekers will see the locations but not your choice.",
                    reply_markup=_spot_keyboard(game_id),
                )
            else:
                await callback.bot.send_message(
                    int(player["id"]),
                    "🔎 <b>You are a SEEKER!</b>\nReturn to the group and find the hiding place before time runs out.",
                )
    except Exception as exc:
        raise RuntimeError(
            "Cannot DM every player. Ask all players to open the bot and send /start, then try again."
        ) from exc
    await pool.execute(
        "UPDATE games_sessions SET state=$2::jsonb,status='active',updated_at=NOW() WHERE game_id=$1",
        game_id, json.dumps(state, ensure_ascii=False),
    )
    await callback.message.edit_text(
        "🙈 <b>Hide & Seek started!</b>\n\n"
        "One player is secretly hiding. The hider has 45 seconds to choose a place. "
        "Then seekers get 90 seconds to find it.\n\n"
        "🔎 Seekers: wait for the location buttons below!",
    )
    _schedule(callback.bot, pool, game_id, int(row["chat_id"]), state["deadline"])


@router.message(Command("hidenseek"))
async def start_hide_seek(message: Message, db_pool: asyncpg.Pool):
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP} or not message.from_user:
        await message.answer("Start Hide & Seek inside a group.")
        return
    active = await db_pool.fetchrow(
        "SELECT game_id FROM games_sessions WHERE chat_id=$1 AND game_type='hidenseek' AND status IN ('lobby','active','solved') LIMIT 1",
        message.chat.id,
    )
    if active:
        await message.answer("A Hide & Seek game is already running here. Finish or end it first.")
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
        await callback.answer("Game not found.", show_alert=True)
        return
    state = _state(row["state"])
    user_id = callback.from_user.id
    if callback.message and int(row["chat_id"]) != callback.message.chat.id and action not in {"hide"}:
        await callback.answer("This belongs to another group.", show_alert=True)
        return
    player = next((p for p in state["players"] if int(p["id"]) == user_id), None)

    if action == "join":
        if row["status"] != "lobby" or player or len(state["players"]) >= 20:
            await callback.answer("You cannot join this lobby.", show_alert=True); return
        state["players"].append({"id": user_id, "name": callback.from_user.full_name})
        state.setdefault("names", {})[str(user_id)] = callback.from_user.full_name
        await db_pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        await callback.message.edit_text(_lobby_text(state), reply_markup=_lobby_keyboard(game_id))
        await callback.answer("Joined!"); return

    if action == "cancel":
        if row["status"] != "lobby" or not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("Only the host can cancel this lobby.", show_alert=True); return
        await db_pool.execute("UPDATE games_sessions SET status='cancelled',updated_at=NOW() WHERE game_id=$1", game_id)
        await callback.message.edit_text("❌ Hide & Seek lobby cancelled.")
        await callback.answer(); return

    if action == "start":
        if not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("Only the host can start.", show_alert=True); return
        if row["status"] != "lobby" or len(state["players"]) < 3:
            await callback.answer("At least 3 players are required.", show_alert=True); return
        try:
            await _start_round(callback, db_pool, row, state, game_id)
        except RuntimeError as exc:
            await callback.answer(str(exc), show_alert=True); return
        await callback.answer("Game started!"); return

    if action == "hide":
        if row["status"] != "active" or state.get("phase") != "hiding" or user_id != int(state.get("hider_id", 0)):
            await callback.answer("You are not the hider, or the hiding phase has ended.", show_alert=True); return
        try:
            spot = int(parts[3])
            if not 0 <= spot < len(SPOTS):
                raise ValueError
        except (IndexError, ValueError):
            await callback.answer("Invalid hiding place.", show_alert=True); return
        state["spot"] = spot
        state["phase"] = "seeking"
        state["deadline"] = time.time() + ROUND_SECONDS
        await db_pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        await callback.bot.send_message(
            int(row["chat_id"]),
            "🔎 <b>Seekers, start searching!</b>\nThe hider has chosen a secret place. "
            "Choose a location below. First correct guess wins 5 points!",
            reply_markup=_guess_keyboard(game_id),
        )
        _schedule(callback.bot, db_pool, game_id, int(row["chat_id"]), state["deadline"])
        await callback.answer("You are hidden!"); return

    if action == "guess":
        if row["status"] != "active" or state.get("phase") != "seeking" or not player:
            await callback.answer("Only active players can guess.", show_alert=True); return
        if user_id == int(state["hider_id"]):
            await callback.answer("The hider cannot search!", show_alert=True); return
        if str(user_id) in state.get("guessed", {}):
            await callback.answer("You have already made your guess.", show_alert=True); return
        try:
            spot = int(parts[3])
            if not 0 <= spot < len(SPOTS):
                raise ValueError
        except (IndexError, ValueError):
            await callback.answer("Invalid location.", show_alert=True); return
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
                f"🎉 <b>{_label(player)} found the hider!</b>\n"
                f"🙈 Hider: {_label(hider)}\n📍 Place: <b>{escape(SPOTS[spot])}</b>\n"
                "Seeker earns 5 points!\n\n" + _scores(state),
                reply_markup=_round_end_keyboard(game_id),
            )
            await callback.answer("Correct! You found the hiding place!"); return
        await db_pool.execute(
            "UPDATE games_sessions SET state=$2::jsonb,updated_at=NOW() WHERE game_id=$1",
            game_id, json.dumps(state, ensure_ascii=False),
        )
        await callback.answer("Not here! Your guess is locked.", show_alert=True); return

    if action == "next":
        if row["status"] != "solved" or not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("Only the host can start the next round.", show_alert=True); return
        state.pop("hider_id", None); state.pop("spot", None); state.pop("phase", None)
        state.pop("guessed", None)
        try:
            await _start_round(callback, db_pool, row, state, game_id)
        except RuntimeError as exc:
            await callback.answer(str(exc), show_alert=True); return
        await callback.answer("Next round!"); return

    if action == "scores":
        await callback.answer()
        await callback.message.answer(_scores(state)); return

    if action == "end":
        if not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("Only the host can end this game.", show_alert=True); return
        await db_pool.execute("UPDATE games_sessions SET status='finished',updated_at=NOW() WHERE game_id=$1", game_id)
        task = _round_tasks.pop(game_id, None)
        if task and not task.done():
            task.cancel()
        await callback.message.edit_text("🛑 <b>Hide & Seek ended.</b>\n\n" + _scores(state))
        await callback.answer(); return

    await callback.answer("Unknown action.", show_alert=True)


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
