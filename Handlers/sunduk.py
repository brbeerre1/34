import logging
import random
import time

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import conn, cursor, db_get_rig, db_record_game
from Handlers.bet_picker import open_bet_picker, register_start_handler
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()

CHEST_COOLDOWN: dict[int, float] = {}
CHEST_COOLDOWN_SEC = 2

MODES = {
    "normal":  {"name": "Обычный", "emoji": "📦", "chests": 3,  "multiplier": 1.0,
                "pool": [2.0, 0.0, 0.5]},
    "extreme": {"name": "Экстрим", "emoji": "🔥", "chests": 5,  "multiplier": 2.0,
                "pool": [5.0, 2.0, 0.0, 0.5, 1.5]},
    "mega":    {"name": "Мега",    "emoji": "💎", "chests": 10, "multiplier": 3.0,
                "pool": [10.0, 5.0, 2.0, 0.5, 0.2, 0.0, 1.0, 3.0, 1.5, 0.8]},
}


def _mode_kb(bet: int, user_id: int) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, info in MODES.items():
        kb.button(
            text=f"{info['emoji']} {info['name']} · {info['chests']} шт · ×{info['multiplier']}",
            callback_data=f"chest_mode:{bet}:{key}:{user_id}",
        )
    kb.adjust(1)
    return kb.as_markup()


def _open_kb(bet: int, mode: str, user_id: int) -> types.InlineKeyboardMarkup:
    info = MODES[mode]
    kb = InlineKeyboardBuilder()
    for i in range(info["chests"]):
        kb.button(text=info["emoji"], callback_data=f"chest_op:{bet}:{i}:{user_id}:{mode}")
    if info["chests"] <= 3:
        kb.adjust(3)
    elif info["chests"] <= 5:
        kb.adjust(3, 2)
    else:
        kb.adjust(4, 3, 3)
    return kb.as_markup()


async def _start_chests(target, bet: int) -> None:
    user_id = target.from_user.id
    text = (
        f"🎁 <b>Сундуки</b>\n"
        f"Ставка: <b>{bet:,}</b> 💎\n"
        f"Выбери режим — больше сундуков, выше риск и множители."
    )
    kb = _mode_kb(bet, user_id)
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
            return
        except TelegramBadRequest:
            pass
        await target.message.answer(text, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(Command("chests"))
async def chests_start(message: types.Message):
    user_data = await check_user(message)
    if not user_data:
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        return await open_bet_picker(message, "chests")
    bet = int(args[1])
    if bet < 10:
        return await message.reply("Минимум 10 💎.")
    if bet > user_data[0]:
        return await message.reply(f"Не хватает на счету ({user_data[0]:,} 💎).")
    await _start_chests(message, bet)


register_start_handler("chests", _start_chests)


@router.callback_query(F.data.startswith("chest_mode:"))
async def chest_pick_mode(call: types.CallbackQuery):
    parts = call.data.split(":")
    if len(parts) < 4:
        return await call.answer()
    try:
        bet = int(parts[1])
        owner = int(parts[3])
    except ValueError:
        return await call.answer()
    mode = parts[2]
    if call.from_user.id != owner:
        return await call.answer("Это не твоя игра.", show_alert=True)
    if mode not in MODES:
        return await call.answer("Режим не найден.", show_alert=True)
    info = MODES[mode]
    text = (
        f"{info['emoji']} <b>{info['name'].upper()} СУНДУКИ</b>\n"
        f"Ставка: <b>{bet:,}</b> 💎 · Сундуков: {info['chests']} · ×{info['multiplier']}\n"
        f"Открой один."
    )
    try:
        await call.message.edit_text(text, reply_markup=_open_kb(bet, mode, owner), parse_mode="HTML")
    except TelegramBadRequest:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("chest_op:"))
async def chest_open(call: types.CallbackQuery):
    user_id = call.from_user.id
    now = time.time()
    if now - CHEST_COOLDOWN.get(user_id, 0) < CHEST_COOLDOWN_SEC:
        return await call.answer("Слишком быстро.", show_alert=True)
    CHEST_COOLDOWN[user_id] = now

    parts = call.data.split(":")
    try:
        bet = int(parts[1])
        choice = int(parts[2])
        owner = int(parts[3])
    except (ValueError, IndexError):
        return await call.answer("Кривая кнопка.", show_alert=True)
    mode = parts[4] if len(parts) > 4 else "normal"
    if user_id != owner:
        return await call.answer("Это не твоя игра.", show_alert=True)
    if mode not in MODES:
        return await call.answer("Режим не найден.", show_alert=True)
    info = MODES[mode]

    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
            (bet, user_id, bet),
        )
        if cursor.rowcount == 0:
            cursor.execute("ROLLBACK")
            return await call.message.edit_text("Не хватает на счету.")

        rig = db_get_rig(user_id)
        if rig == "win":
            outcomes = [max(info["pool"]) * 1.5] * info["chests"]
        elif rig == "lose":
            outcomes = [0.0] * info["chests"]
        else:
            pool = info["pool"][:]
            if len(pool) < info["chests"]:
                while len(pool) < info["chests"]:
                    pool.append(round(random.uniform(0.1, 2.5), 1))
            outcomes = random.sample(pool, info["chests"])
        random.shuffle(outcomes)

        mult = outcomes[choice] * info["multiplier"]
        win = int(bet * mult)
        if win > 0:
            cursor.execute(
                "UPDATE users SET balance = balance + ?, total_wins = total_wins + ? WHERE id = ?",
                (win, win, user_id),
            )
        cursor.execute("UPDATE users SET total_bets = total_bets + ? WHERE id = ?", (bet, user_id))
        cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
        balance = cursor.fetchone()[0]
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("chest_open")
        try:
            await call.message.edit_text("Не получилось открыть.")
        except TelegramBadRequest:
            pass
        return

    db_record_game(user_id, "chests", bet, win)

    profit = win - bet
    profit_text = f"+{profit:,}" if profit >= 0 else f"{profit:,}"
    head = (
        f"{info['emoji']} <b>{info['name'].upper()}</b>\n"
        f"Сундук №{choice + 1} → ×{mult:.1f}\n"
        f"Итог: {profit_text} 💎 · Баланс: {balance:,} 💎"
    )
    body = "\n\n🔍 Раскрываем все:\n" + "\n".join(
        f"{info['emoji']} №{i + 1}: ×{m:.1f}{' ← твой' if i == choice else ''}"
        for i, m in enumerate(outcomes)
    )
    try:
        await call.message.edit_text(head + body, parse_mode="HTML")
    except TelegramBadRequest:
        await call.message.answer(head + body, parse_mode="HTML")
    await call.answer()
