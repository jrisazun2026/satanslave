"""UNO and Kallan & Police group games, persisted in PostgreSQL."""
from __future__ import annotations

import json
import random
import uuid
from html import escape
from typing import Any

import asyncpg
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.dispatcher.middlewares.base import BaseMiddleware

router = Router(name="games")
GAME_NAMES = {"uno": "UNO", "kallan": "കള്ളനും പോലീസും", "handcricket": "Hand Cricket"}
UNO_COLORS = ["🔴", "🟡", "🟢", "🔵"]
UNO_VALUES = ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "Skip", "Reverse", "+2"]

# Court roles are taken from the linked game's published description. Kallan and
# Police are always included, giving 4–16 roles in total.
COURT_ROLES = [
    "Raja", "Rani", "Yuvaraja", "Mantri", "Senapathi", "Rajaguru",
    "Rajakumari", "Vaidyan", "Asthana Kavi", "Khajanji", "Dhoothan",
    "Kaavalkaran", "Paachakan", "Vidooshakan",
]
DEFAULT_POINTS = {
    "Raja": 1000, "Rani": 900, "Yuvaraja": 800, "Mantri": 700,
    "Senapathi": 600, "Rajaguru": 500, "Rajakumari": 400,
    "Vaidyan": 300, "Asthana Kavi": 200, "Khajanji": 150,
    "Dhoothan": 100, "Kaavalkaran": 75, "Paachakan": 50,
    "Vidooshakan": 25, "Police": 500, "Kallan": 0,
}


async def setup_games_database(pool: asyncpg.Pool) -> None:
    await pool.execute("""
        CREATE TABLE IF NOT EXISTS games_sessions (
            game_id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL, message_id BIGINT,
            game_type TEXT NOT NULL, state JSONB NOT NULL,
            status TEXT NOT NULL DEFAULT 'lobby',
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """)
    await pool.execute("CREATE INDEX IF NOT EXISTS idx_games_active ON games_sessions(chat_id,status)")
    await pool.execute("UPDATE games_sessions SET status='retired',updated_at=NOW() WHERE game_type IN ('chess','rummy','ludo') AND status IN ('lobby','active')")


def _state(value: Any) -> dict:
    return json.loads(value) if isinstance(value, str) else value


async def _save(pool, game_id: str, state: dict, status: str | None = None) -> None:
    await pool.execute(
        """UPDATE games_sessions SET state=$2::jsonb,
        status=COALESCE($3,status),updated_at=NOW() WHERE game_id=$1""",
        game_id, json.dumps(state), status,
    )


async def _load(pool, game_id: str):
    row = await pool.fetchrow("SELECT * FROM games_sessions WHERE game_id=$1", game_id)
    return (row, _state(row["state"])) if row else None


def _label(p: dict) -> str:
    return escape(p.get("name") or str(p["id"]))


def _lobby_text(kind: str, state: dict) -> str:
    lo, hi = (4, 16) if kind == "kallan" else ((2, 2) if kind == "handcricket" else (2, 10))
    return (
        f"🎮 <b>{GAME_NAMES[kind]} — Lobby</b>\n\n"
        f"Host: {_label(state['players'][0])}\n"
        f"Players ({len(state['players'])}/{hi}):\n"
        + "\n".join("• " + _label(p) for p in state["players"])
        + f"\n\nNeed {lo}–{hi} players. Join below; host presses Start."
    )


def _lobby_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Join", callback_data=f"game:join:{game_id}")],
        [InlineKeyboardButton(text="▶️ Start", callback_data=f"game:start:{game_id}")],
        [InlineKeyboardButton(text="❌ Cancel", callback_data=f"game:cancel:{game_id}")],
    ])


def _uno_deck() -> list[dict]:
    deck = []
    for color in UNO_COLORS:
        deck.append({"c": color, "v": "0"})
        for value in UNO_VALUES[1:]:
            deck.extend([{"c": color, "v": value}, {"c": color, "v": value}])
    for _ in range(4):
        deck.extend([{"c": "🌈", "v": "Wild"}, {"c": "🌈", "v": "+4"}])
    random.shuffle(deck)
    return deck


def _uno_status(state: dict) -> str:
    current = state["players"][state["turn"]]
    top = state["discard"][-1]
    return (
        f"🎮 <b>UNO — In progress</b>\n"
        f"👥 Players: {len(state['players'])}\n"
        f"➡️ Turn: {_label(current)}\n"
        f"🃏 Top card: {top['c']} {top['v']} | Colour: {state['color']}"
    )


def _uno_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📩 Send / refresh my cards", callback_data=f"game:hand:{game_id}")],
        [InlineKeyboardButton(text="🙋 UNO!", callback_data=f"game:uno:{game_id}")],
        [InlineKeyboardButton(text="🚪 Leave lobby", callback_data=f"game:leave:{game_id}")],
    ])


async def _send_uno_hand(bot, player: dict, game_id: str) -> bool:
    rows = [[InlineKeyboardButton(text=f"{c['c']} {c['v']}", callback_data=f"game:card:{game_id}:{i}")]
            for i, c in enumerate(player.get("hand", []))]
    rows.append([InlineKeyboardButton(text="➕ Draw card", callback_data=f"game:draw:{game_id}")])
    try:
        await bot.send_message(int(player["id"]), "🃏 <b>Your UNO cards</b>\nChoose a card:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
        return True
    except Exception:
        return False


async def _post_uno(bot, row, state, pool, game_id):
    text = _uno_status(state)
    try:
        if row["message_id"]:
            await bot.edit_message_text(text, int(row["chat_id"]), int(row["message_id"]), reply_markup=_uno_keyboard(game_id))
        else:
            msg = await bot.send_message(int(row["chat_id"]), text, reply_markup=_uno_keyboard(game_id))
            await pool.execute("UPDATE games_sessions SET message_id=$2 WHERE game_id=$1", game_id, msg.message_id)
    except Exception:
        msg = await bot.send_message(int(row["chat_id"]), text, reply_markup=_uno_keyboard(game_id))
        await pool.execute("UPDATE games_sessions SET message_id=$2 WHERE game_id=$1", game_id, msg.message_id)


@router.message(Command("games"))
async def games_help(message: Message):
    await message.reply(
        "🎮 <b>SatanSlave Games</b>\n\n"
        "/uno — create UNO lobby\n"
        "/kallan — create Kallan & Police lobby (4–16 players)\n"
        "/handcricket — create a 1v1 Hand Cricket lobby\n"
        "/moviegame — start Malayalam cinema name puzzle\n"
        "/hidenseek — start Player Hide & Seek (3–20 players)\n"
        "/dailyquiz on|off|status — ദിവസത്തെ ക്വിസ് നിയന്ത്രിക്കുക\n"
        "/quizrank [daily|weekly|all] — ക്വിസ് പോയിന്റ് പട്ടിക\n"
        "/myquizscore — സ്വന്തം ക്വിസ് സ്കോർ\n"
        "/gamehelp — show game rules\n"
        "/kallanpoints ROLE POINTS — edit role points in your latest Kallan lobby/game"
    )


@router.message(Command("gamehelp"))
async def game_help(message: Message):
    await message.answer(
        "🃏 <b>UNO</b>\nEach player receives 7 private cards. Match the top card by colour or symbol, or play a Wild. Draw if you cannot play. First to empty their hand wins.\n\n"
        "🏏 <b>Hand Cricket</b>\nTwo players choose a number from 1–6 secretly for each ball. If the numbers match, the batter is out; otherwise the batter scores that many runs. Each player bats once; the second player chases the target.\n\n"
        "🎬 <b>Malayalam Movie Puzzle</b>\n/moviegame — start a group puzzle. Guess the hidden Malayalam movie title in the group. Hint and reveal-letter buttons are available; correct answers earn points, with a persistent session leaderboard.\n\n"
        "🙈 <b>Player Hide & Seek</b>\n/hidenseek — start a 3–20 player game. One player is privately selected as the hider and chooses a secret location; the others search by guessing locations. First correct seeker earns 5 points; if the hider survives the round, they earn 3 points. Everyone must /start the bot to receive their private role.\n\n"
        "🧠 <b>ദിവസത്തെ ക്വിസ്</b>\n/dailyquiz on — ഗ്രൂപ്പിൽ ദിവസവും 5 മലയാളം ചോദ്യങ്ങൾ സ്വയം ലഭിക്കാൻ പ്രവർത്തനക്ഷമമാക്കുക. ഫോട്ടോ ചോദ്യങ്ങളും 30 സെക്കൻഡ് കൗണ്ട്ഡൗണും ഉൾപ്പെടും. /dailyquiz off — നിർത്തുക. /quizrank — ആഴ്ചയിലെ പട്ടിക. /myquizscore — സ്വന്തം പോയിന്റുകൾ.\n\n"
        "👮 <b>കള്ളനും പോലീസും</b>\n"
        "4–16 players. Each round assigns one secret role to every player. There is exactly one Kallan and one Police; remaining players receive court roles. "
        "Each player privately reveals their role to themselves. The Police gets ONE guess in the group. "
        "Correct guess: Police catches the Kallan and earns the Kallan-capture bonus. Wrong guess: Kallan escapes and earns the escape bonus. "
        "Role points accumulate on a scoreboard over multiple rounds."
    )


async def _create_lobby(message: Message, pool, kind: str):
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP} or not message.from_user:
        await message.reply("Start games inside a group.")
        return
    game_id = uuid.uuid4().hex[:8]
    state = {"players": [{"id": message.from_user.id, "name": message.from_user.full_name, "left": False}], "creator_id": message.from_user.id, "turn": 0, "scores": {}}
    await pool.execute(
        "INSERT INTO games_sessions(game_id,chat_id,game_type,state,status) VALUES($1,$2,$3,$4::jsonb,'lobby')",
        game_id, message.chat.id, kind, json.dumps(state),
    )
    msg = await message.answer(_lobby_text(kind, state), reply_markup=_hc_lobby_keyboard(game_id) if kind == "handcricket" else _lobby_keyboard(game_id))
    await pool.execute("UPDATE games_sessions SET message_id=$2 WHERE game_id=$1", game_id, msg.message_id)


@router.message(Command("uno"))
async def uno_handler(message: Message, db_pool):
    await _create_lobby(message, db_pool, "uno")


@router.message(Command("kallan"))
async def kallan_handler(message: Message, db_pool):
    await _create_lobby(message, db_pool, "kallan")

@router.message(Command("handcricket"))
async def handcricket_handler(message: Message, db_pool):
    await _create_lobby(message, db_pool, "handcricket")


@router.message(Command("kallanpoints"))
async def kallan_points(message: Message, command: CommandObject, db_pool):
    if message.chat.type not in {ChatType.GROUP, ChatType.SUPERGROUP} or not message.from_user:
        return
    args = (command.args or "").rsplit(" ", 1)
    if len(args) != 2:
        await message.reply("Usage: /kallanpoints ROLE POINTS\nExample: /kallanpoints Raja 1200")
        return
    role, raw_points = args[0].strip(), args[1].strip()
    try:
        points = int(raw_points)
    except ValueError:
        await message.reply("Points must be a whole number.")
        return
    if not 0 <= points <= 100000:
        await message.reply("Points must be between 0 and 100000.")
        return
    row = await db_pool.fetchrow(
        "SELECT game_id,state FROM games_sessions WHERE chat_id=$1 AND game_type='kallan' AND status IN ('lobby','active') ORDER BY created_at DESC LIMIT 1",
        message.chat.id,
    )
    if not row:
        await message.reply("Create a Kallan & Police game first with /kallan.")
        return
    state = _state(row["state"])
    if int(state["players"][0]["id"]) != message.from_user.id:
        await message.reply("Only the game host can edit role points.")
        return
    key = next((r for r in DEFAULT_POINTS if r.casefold() == role.casefold()), None)
    if not key:
        await message.reply("Unknown role. Use one of: " + ", ".join(DEFAULT_POINTS))
        return
    state.setdefault("points", DEFAULT_POINTS.copy())[key] = points
    await _save(db_pool, row["game_id"], state)
    await message.reply(f"Updated <b>{key}</b> to <b>{points}</b> points.")


@router.callback_query(F.data.startswith("game:"))
async def uno_callback(callback: CallbackQuery, db_pool):
    parts = (callback.data or "").split(":")
    action, game_id = parts[1], parts[2]
    found = await _load(db_pool, game_id)
    if not found:
        await callback.answer("Game not found.", show_alert=True)
        return
    row, state = found
    if row["game_type"] == "kallan":
        user = callback.from_user
        player = next((p for p in state["players"] if int(p["id"]) == user.id), None)
        if action == "join":
            if row["status"] != "lobby" or player or len(state["players"]) >= 16:
                await callback.answer("Cannot join this lobby.", show_alert=True); return
            state["players"].append({"id": user.id, "name": user.full_name, "left": False})
            await _save(db_pool, game_id, state)
            await callback.message.edit_text(_lobby_text("kallan", state), reply_markup=_lobby_keyboard(game_id))
            await callback.answer("Joined!"); return
        if action in {"cancel", "start"}:
            if not state["players"] or int(state["players"][0]["id"]) != user.id:
                await callback.answer("Only the host can do that.", show_alert=True); return
            if action == "cancel":
                await _save(db_pool, game_id, state, "cancelled")
                await callback.message.edit_text("❌ Lobby cancelled."); await callback.answer(); return
            if row["status"] != "lobby" or len(state["players"]) < 4:
                await callback.answer("At least 4 players are required.", show_alert=True); return
            try:
                await _start_kallan_round(callback.bot, row, state, db_pool, game_id)
            except RuntimeError as exc:
                await callback.answer(str(exc), show_alert=True); return
            await callback.message.edit_text("👑 <b>കള്ളനും പോലീസും started!</b> Secret roles have been sent privately. The Police can make one guess in the group.")
            await callback.answer("Game started!"); return
        await callback.answer("Unsupported action.", show_alert=True); return
    if row["game_type"] != "uno":
        await callback.answer("Unsupported game action.", show_alert=True)
        return
    user = callback.from_user
    player = next((p for p in state["players"] if int(p["id"]) == user.id), None)
    if action == "join":
        if row["status"] != "lobby" or player:
            await callback.answer("Cannot join this lobby.", show_alert=True); return
        if len(state["players"]) >= 10:
            await callback.answer("UNO lobby is full.", show_alert=True); return
        state["players"].append({"id": user.id, "name": user.full_name})
        await _save(db_pool, game_id, state)
        await callback.message.edit_text(_lobby_text("uno", state), reply_markup=_lobby_keyboard(game_id))
        await callback.answer("Joined!"); return
    if action == "cancel":
        if int(state["players"][0]["id"]) != user.id:
            await callback.answer("Only host can cancel.", show_alert=True); return
        await _save(db_pool, game_id, state, "cancelled")
        await callback.message.edit_text("❌ Lobby cancelled."); await callback.answer(); return
    if action == "start":
        if int(state["players"][0]["id"]) != user.id or row["status"] != "lobby" or len(state["players"]) < 2:
            await callback.answer("Host only; at least 2 players needed.", show_alert=True); return
        deck = _uno_deck()
        for p in state["players"]:
            p["hand"] = [deck.pop() for _ in range(7)]
        opening = deck.pop()
        while opening["c"] == "🌈":
            deck.insert(0, opening); opening = deck.pop()
        state.update({"deck": deck, "discard": [opening], "color": opening["c"], "turn": 0, "direction": 1})
        await _save(db_pool, game_id, state, "active")
        await callback.message.edit_text("🃏 <b>UNO started!</b>")
        msg = await callback.message.answer(_uno_status(state), reply_markup=_uno_keyboard(game_id))
        await db_pool.execute("UPDATE games_sessions SET message_id=$2 WHERE game_id=$1", game_id, msg.message_id)
        failed = [ _label(p) for p in state["players"] if not await _send_uno_hand(callback.bot, p, game_id) ]
        if failed:
            await callback.message.answer("⚠️ These players must open the bot and press /start to receive their cards: " + ", ".join(failed))
        await callback.answer("Game started!"); return
    if row["status"] != "active":
        await callback.answer("Game is not active.", show_alert=True); return
    if action == "hand":
        if not player: await callback.answer("You are not a player.", show_alert=True); return
        await _send_uno_hand(callback.bot, player, game_id); await callback.answer("Check your private chat."); return
    if action == "uno":
        if not player or len(player.get("hand", [])) != 1:
            await callback.answer("Call UNO when you have one card.", show_alert=True)
        else: await callback.answer("UNO!")
        return
    if action == "leave":
        await callback.answer("Leaving active UNO games is disabled.", show_alert=True); return
    if not player or int(state["players"][state["turn"]]["id"]) != user.id:
        await callback.answer("It is not your turn.", show_alert=True); return
    if action == "draw":
        if state["deck"]: player["hand"].append(state["deck"].pop())
        state["turn"] = (state["turn"] + state["direction"]) % len(state["players"])
    elif action == "card":
        idx = int(parts[3])
        if idx >= len(player["hand"]): await callback.answer("Card no longer available.", show_alert=True); return
        card = player["hand"][idx]; top = state["discard"][-1]
        if card["c"] not in {state["color"], "🌈"} and card["v"] != top["v"]:
            await callback.answer("Match colour or symbol, or use Wild.", show_alert=True); return
        player["hand"].pop(idx); state["discard"].append(card)
        state["color"] = random.choice(UNO_COLORS) if card["c"] == "🌈" else card["c"]
        direction = state["direction"]; count = len(state["players"])
        next_turn = (state["turn"] + direction) % count
        if card["v"] == "Reverse":
            direction *= -1; state["direction"] = direction
            next_turn = state["turn"] if count == 2 else (state["turn"] + direction) % count
        if card["v"] in {"Skip", "+2", "+4"}:
            if card["v"] in {"+2", "+4"}:
                target = state["players"][next_turn]
                for _ in range(2 if card["v"] == "+2" else 4):
                    if state["deck"]: target["hand"].append(state["deck"].pop())
            next_turn = (next_turn + direction) % count
        state["turn"] = next_turn
        if not player["hand"]:
            await _save(db_pool, game_id, state, "finished")
            await callback.bot.send_message(int(row["chat_id"]), f"🏆 {_label(player)} wins UNO!")
            await callback.answer("You won!"); return
    else:
        await callback.answer("Unsupported action.", show_alert=True); return
    await _save(db_pool, game_id, state)
    await _post_uno(callback.bot, row, state, db_pool, game_id)
    await _send_uno_hand(callback.bot, state["players"][state["turn"]], game_id)
    await callback.answer("Done.")


def _kallan_roles(count: int) -> list[str]:
    return COURT_ROLES[:count - 2] + ["Police", "Kallan"]


def _kallan_lobby_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return _lobby_keyboard(game_id)


def _kallan_guess_keyboard(game_id: str, players: list[dict], police_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=p["name"][:30], callback_data=f"kallan:guess:{game_id}:{p['id']}")]
        for p in players if int(p["id"]) != police_id
    ])


def _kallan_status(state: dict) -> str:
    scores = state.get("scores", {})
    lines = sorted(state["players"], key=lambda p: int(scores.get(str(p["id"]), 0)), reverse=True)
    scoreboard = "\n".join(
        f"• {_label(p)} — {scores.get(str(p['id']), 0)}" + (" (left)" if p.get("left") else "")
        for p in lines
    )
    police = next((p for p in state["players"] if int(p["id"]) == state.get("police_id")), None)
    return (
        f"👑 <b>കള്ളനും പോലീസും — Round {state['round']}</b>\n"
        f"👮 Police: {_label(police) if police else '—'}\n"
        f"🕵️ Police: make ONE guess below.\n\n<b>🏆 Leaderboard</b>\n{scoreboard}"
    )


def _kallan_controls_keyboard(game_id: str, state: dict, *, include_next: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(text="🚪 Leave", callback_data=f"kallan:leave:{game_id}"),
            InlineKeyboardButton(text="🔄 Rejoin", callback_data=f"kallan:rejoin:{game_id}"),
        ],
        [InlineKeyboardButton(text="🏆 Leaderboard", callback_data=f"kallan:leaderboard:{game_id}")],
        [InlineKeyboardButton(text="🛑 End Game", callback_data=f"kallan:end:{game_id}")],
    ]
    if include_next:
        rows.insert(0, [InlineKeyboardButton(text="🔁 Next Round", callback_data=f"kallan:next:{game_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _kallan_can_end(bot, chat_id: int, user_id: int, state: dict) -> bool:
    if user_id == int(state.get("creator_id", state["players"][0]["id"])):
        return True
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        return str(member.status) in {"administrator", "creator"}
    except Exception:
        return False


async def _start_kallan_round(bot, row, state, pool, game_id: str):
    active_players = [p for p in state["players"] if not p.get("left")]
    if len(active_players) < 4:
        raise RuntimeError("At least 4 active players are required. Players can use Rejoin.")
    roles = _kallan_roles(len(active_players))
    random.shuffle(roles)
    state["roles"] = {str(p["id"]): role for p, role in zip(active_players, roles)}
    state["police_id"] = next(int(uid) for uid, role in state["roles"].items() if role == "Police")
    state["kallan_id"] = next(int(uid) for uid, role in state["roles"].items() if role == "Kallan")
    state["round"] = int(state.get("round", 0)) + 1
    state["guessed"] = False
    state.setdefault("points", DEFAULT_POINTS.copy())
    for p in active_players:
        role = state["roles"][str(p["id"])]
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="🔒 Reveal my secret role", callback_data=f"kallan:reveal:{game_id}:{state['round']}")
        ]])
        try:
            await bot.send_message(int(p["id"]), "🎭 <b>Your secret role is ready.</b> Only you can reveal it.", reply_markup=markup)
        except Exception:
            # Player must have started the bot in private before receiving a role.
            raise RuntimeError(f"Cannot privately message player {p.get('name') or p['id']}. Ask them to /start the bot, then restart this round.")
    await _save(pool, game_id, state, "active")
    text = _kallan_status(state)
    msg = await bot.send_message(int(row["chat_id"]), text, reply_markup=_kallan_controls_keyboard(game_id, state))
    guess_markup = _kallan_guess_keyboard(game_id, active_players, state["police_id"])
    await bot.send_message(int(row["chat_id"]), "👮 Police-ന് ഒരു ആളെ തിരഞ്ഞെടുക്കാം:", reply_markup=guess_markup)
    await pool.execute("UPDATE games_sessions SET message_id=$2 WHERE game_id=$1", game_id, msg.message_id)


@router.callback_query(F.data.startswith("kallan:"))
async def kallan_callback(callback: CallbackQuery, db_pool):
    parts = (callback.data or "").split(":")
    action, game_id = parts[1], parts[2]
    found = await _load(db_pool, game_id)
    if not found:
        await callback.answer("Game not found.", show_alert=True); return
    row, state = found
    if row["game_type"] != "kallan":
        await callback.answer("Invalid game.", show_alert=True); return
    user = callback.from_user
    if action == "reveal":
        if callback.message.chat.type != ChatType.PRIVATE or str(user.id) not in state.get("roles", {}):
            await callback.answer("This secret card is not yours.", show_alert=True); return
        role = state["roles"][str(user.id)]
        await callback.message.edit_text(f"🎭 <b>Your secret role</b>\n\n{escape(role)}\n\nKeep it secret!")
        await callback.answer("Role revealed privately."); return
    if action == "leaderboard":
        scores = state.get("scores", {})
        ranked = sorted(state["players"], key=lambda p: int(scores.get(str(p["id"]), 0)), reverse=True)
        lines = [f"{i}. {_label(p)} — <b>{scores.get(str(p['id']), 0)}</b>" for i, p in enumerate(ranked, 1)]
        await callback.answer("Leaderboard updated.")
        await callback.message.answer("🏆 <b>Kallan & Police Leaderboard</b>\n\n" + "\n".join(lines))
        return
    if action == "leave":
        if row["status"] != "active" or str(user.id) not in state.get("roles", {}):
            await callback.answer("Active game players only.", show_alert=True); return
        player = next((p for p in state["players"] if int(p["id"]) == user.id), None)
        if not player or player.get("left"):
            await callback.answer("You have already left.", show_alert=True); return
        player["left"] = True
        await _save(db_pool, game_id, state)
        await callback.answer("You left the game. Use Rejoin to return.", show_alert=True)
        await callback.message.answer(f"🚪 {_label(player)} left the game.", reply_markup=_kallan_controls_keyboard(game_id, state))
        return
    if action == "rejoin":
        if row["status"] != "active" or str(user.id) not in state.get("roles", {}):
            await callback.answer("You cannot rejoin this game.", show_alert=True); return
        player = next((p for p in state["players"] if int(p["id"]) == user.id), None)
        if not player or not player.get("left"):
            await callback.answer("You are already in the game.", show_alert=True); return
        player["left"] = False
        await _save(db_pool, game_id, state)
        await callback.answer("Rejoined! Your role and score are preserved.", show_alert=True)
        await callback.message.answer(f"🔄 {_label(player)} rejoined the game.", reply_markup=_kallan_controls_keyboard(game_id, state))
        return
    if action == "end":
        if row["status"] != "active" or not await _kallan_can_end(callback.bot, int(row["chat_id"]), user.id, state):
            await callback.answer("Only the game creator or a group admin can end this game.", show_alert=True); return
        await _save(db_pool, game_id, state, "finished")
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer("🛑 <b>Kallan & Police game ended.</b>\n\n" + _kallan_status(state))
        await callback.answer("Game ended.")
        return
    if action == "next":
        if int(state["players"][0]["id"]) != user.id:
            await callback.answer("Only the host can start the next round.", show_alert=True); return
        try:
            await _start_kallan_round(callback.bot, row, state, db_pool, game_id)
        except RuntimeError as exc:
            await callback.answer(str(exc), show_alert=True); return
        await callback.message.answer(f"🔁 Round {state['round']} started. Check your private message for your secret role.")
        await callback.answer("Next round started."); return
    if row["status"] != "active" or state.get("guessed"):
        await callback.answer("This round is not accepting guesses.", show_alert=True); return
    if user.id != int(state["police_id"]) or next((p for p in state["players"] if int(p["id"]) == user.id), {}).get("left"):
        await callback.answer("Only the active Police can make the one guess.", show_alert=True); return
    target_id = int(parts[3])
    if target_id == user.id or str(target_id) not in state["roles"] or next((p for p in state["players"] if int(p["id"]) == target_id), {}).get("left"):
        await callback.answer("Invalid target.", show_alert=True); return
    state["guessed"] = True
    caught = target_id == int(state["kallan_id"])
    police = next(p for p in state["players"] if int(p["id"]) == user.id)
    thief = next(p for p in state["players"] if int(p["id"]) == int(state["kallan_id"]))
    points = state.get("points", DEFAULT_POINTS)
    # All court-role points are added each round. The capture/escape bonus
    # transfers the Kallan/Police bonus to the winning side.
    for p in state["players"]:
        if p.get("left"):
            continue
        role = state["roles"][str(p["id"])]
        state["scores"][str(p["id"])] = int(state["scores"].get(str(p["id"]), 0)) + int(points.get(role, 0))
    bonus = 1000
    winner = police if caught else thief
    state["scores"][str(winner["id"])] = int(state["scores"].get(str(winner["id"]), 0)) + bonus
    await _save(db_pool, game_id, state)
    target = next(p for p in state["players"] if int(p["id"]) == target_id)
    result = "🎉 <b>Police caught the Kallan!</b>" if caught else "💨 <b>Wrong guess! The Kallan escaped.</b>"
    await callback.message.edit_text(
        result + f"\n\nPolice guessed: {_label(target)}\nKallan: {_label(thief)}\n"
        f"Bonus +{bonus}: {_label(winner)}\n\n" + _kallan_status(state),
        reply_markup=_kallan_controls_keyboard(game_id, state, include_next=True)
    )
    await callback.answer("Guess locked.")


def register_games(pool: asyncpg.Pool) -> Router:
    router.message.middleware(_PoolMiddleware(pool))
    router.callback_query.middleware(_PoolMiddleware(pool))
    return router


class _PoolMiddleware(BaseMiddleware):
    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool

    async def __call__(self, handler, event, data):
        data["db_pool"] = self.pool
        return await handler(event, data)


# Hand Cricket: two players make simultaneous private 1–6 choices.
def _hc_lobby_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Join", callback_data=f"hc:join:{game_id}")],
        [InlineKeyboardButton(text="▶️ Start Match", callback_data=f"hc:start:{game_id}")],
        [InlineKeyboardButton(text="❌ Cancel", callback_data=f"hc:cancel:{game_id}")],
    ])


def _hc_keyboard(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=str(n), callback_data=f"hc:pick:{game_id}:{n}") for n in range(1, 4)],
        [InlineKeyboardButton(text=str(n), callback_data=f"hc:pick:{game_id}:{n}") for n in range(4, 7)],
    ])


async def _hc_prompt(bot, state: dict, game_id: str) -> None:
    batter = next(p for p in state["players"] if int(p["id"]) == int(state["batter_id"]))
    bowler = next(p for p in state["players"] if int(p["id"]) != int(state["batter_id"]))
    for player in (batter, bowler):
        role = "BATTER 🏏" if int(player["id"]) == int(state["batter_id"]) else "BOWLER 🎯"
        try:
            await bot.send_message(
                int(player["id"]),
                f"🏏 <b>Hand Cricket — {role}</b>\nInnings: {state['innings']} | Your runs: {state['runs']}\nChoose your number secretly:",
                reply_markup=_hc_keyboard(game_id),
            )
        except Exception as exc:
            raise RuntimeError(f"Cannot DM {player.get('name') or player['id']}. Both players must /start the bot first.") from exc


async def _hc_group_status(bot, chat_id: int, state: dict, note: str = "") -> None:
    batter = next(p for p in state["players"] if int(p["id"]) == int(state["batter_id"]))
    bowler = next(p for p in state["players"] if int(p["id"]) != int(state["batter_id"]))
    await bot.send_message(
        chat_id,
        f"🏏 <b>Hand Cricket — Innings {state['innings']}</b>\n"
        f"🏏 Batting: {_label(batter)}\n🎯 Bowling: {_label(bowler)}\n"
        f"Score: <b>{state['runs']}</b> | Target: {state.get('target', '—')}\n{note}",
    )


@router.callback_query(F.data.startswith("hc:"))
async def handcricket_callback(callback: CallbackQuery, db_pool):
    parts = (callback.data or "").split(":")
    action, game_id = parts[1], parts[2]
    found = await _load(db_pool, game_id)
    if not found:
        await callback.answer("Game not found.", show_alert=True)
        return
    row, state = found
    if row["game_type"] != "handcricket":
        await callback.answer("Invalid game.", show_alert=True)
        return
    user_id = callback.from_user.id
    if action == "join":
        if row["status"] != "lobby" or any(int(p["id"]) == user_id for p in state["players"]):
            await callback.answer("Cannot join this lobby.", show_alert=True); return
        if len(state["players"]) >= 2:
            await callback.answer("This is a 1v1 game; lobby is full.", show_alert=True); return
        state["players"].append({"id": user_id, "name": callback.from_user.full_name})
        await _save(db_pool, game_id, state)
        await callback.message.edit_text(_lobby_text("handcricket", state), reply_markup=_hc_lobby_keyboard(game_id))
        await callback.answer("Joined!"); return
    if action == "cancel":
        if not state["players"] or int(state["players"][0]["id"]) != user_id or row["status"] != "lobby":
            await callback.answer("Only the host can cancel this lobby.", show_alert=True); return
        await _save(db_pool, game_id, state, "cancelled")
        await callback.message.edit_text("❌ Hand Cricket lobby cancelled.")
        await callback.answer(); return
    if action == "start":
        if not state["players"] or int(state["players"][0]["id"]) != user_id:
            await callback.answer("Only the host can start.", show_alert=True); return
        if row["status"] != "lobby" or len(state["players"]) != 2:
            await callback.answer("Exactly 2 players are required.", show_alert=True); return
        state.update({"innings": 1, "batter_id": int(state["players"][0]["id"]), "runs": 0, "target": None, "pending": {}})
        await _save(db_pool, game_id, state, "active")
        await callback.message.edit_text("🏏 <b>Hand Cricket started!</b> Both players: check your private messages and choose 1–6.")
        try:
            await _hc_prompt(callback.bot, state, game_id)
        except RuntimeError as exc:
            await _save(db_pool, game_id, state, "lobby")
            await callback.answer(str(exc), show_alert=True); return
        await callback.answer("Match started!"); return
    if action != "pick" or row["status"] != "active":
        await callback.answer("Match is not accepting a choice.", show_alert=True); return
    if callback.message.chat.type != ChatType.PRIVATE:
        await callback.answer("Make your choice in the bot's private chat.", show_alert=True); return
    if user_id not in [int(p["id"]) for p in state["players"]]:
        await callback.answer("You are not playing this match.", show_alert=True); return
    if str(user_id) in state.get("pending", {}):
        await callback.answer("Your choice is already locked for this ball.", show_alert=True); return
    try:
        choice = int(parts[3])
    except (IndexError, ValueError):
        await callback.answer("Invalid choice.", show_alert=True); return
    if choice not in range(1, 7):
        await callback.answer("Choose a number from 1 to 6.", show_alert=True); return
    state.setdefault("pending", {})[str(user_id)] = choice
    await _save(db_pool, game_id, state)
    await callback.message.edit_text("🔒 Your choice is locked. Waiting for the other player…")
    await callback.answer("Choice locked.")
    if len(state["pending"]) < 2:
        return
    batter_id = int(state["batter_id"])
    bowler_id = next(int(p["id"]) for p in state["players"] if int(p["id"]) != batter_id)
    bat_choice, bowl_choice = int(state["pending"][str(batter_id)]), int(state["pending"][str(bowler_id)])
    batter = next(p for p in state["players"] if int(p["id"]) == batter_id)
    bowler = next(p for p in state["players"] if int(p["id"]) == bowler_id)
    if bat_choice == bowl_choice:
        note = f"💥 Both chose {bat_choice}. {_label(batter)} is OUT with {state['runs']} runs!"
        if state["innings"] == 1:
            state.update({"innings": 2, "batter_id": bowler_id, "target": int(state["runs"]) + 1, "runs": 0, "pending": {}})
            await _save(db_pool, game_id, state)
            await _hc_group_status(callback.bot, int(row["chat_id"]), state, note + f"\n🎯 Target: {state['target']}")
            try:
                await _hc_prompt(callback.bot, state, game_id)
            except RuntimeError as exc:
                await callback.bot.send_message(int(row["chat_id"]), f"⚠️ {escape(str(exc))}")
            return
        winner = bowler
        await _save(db_pool, game_id, state, "finished")
        await callback.bot.send_message(int(row["chat_id"]), note + f"\n🏆 {_label(winner)} wins the match!")
        return
    state["runs"] = int(state["runs"]) + bat_choice
    state["pending"] = {}
    if state["innings"] == 2 and state["runs"] >= int(state["target"]):
        await _save(db_pool, game_id, state, "finished")
        await callback.bot.send_message(int(row["chat_id"]), f"🏏 {_label(batter)} scored {state['runs']} and chased the target of {state['target']}!\n🏆 {_label(batter)} wins Hand Cricket!")
        return
    await _save(db_pool, game_id, state)
    await _hc_group_status(callback.bot, int(row["chat_id"]), state, f"Ball: {bat_choice} runs. Both players chose different numbers.")
    try:
        await _hc_prompt(callback.bot, state, game_id)
    except RuntimeError as exc:
        await callback.bot.send_message(int(row["chat_id"]), f"⚠️ {escape(str(exc))}")


