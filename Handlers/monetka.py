import logging
import random
import time

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import conn, cursor, db_get_rig, db_get_user, db_record_game
from Handlers.bet_picker import open_bet_picker, register_start_handler
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()

FLIP_COOLDOWN: dict[int, float] = {}
FLIP_COOLDOWN_SEC = 2


def _side_kb(bet: int) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🦅 Орёл", callback_data=f"flip_choice:{bet}:heads")
    kb.button(text="🪙 Решка", callback_data=f"flip_choice:{bet}:tails")
    kb.button(text="🎯 ×5 (50/50)", callback_data=f"flip_choice:{bet}:heads:risky")
    kb.adjust(2, 1)
    return kb.as_markup()


async def _start_flip(target, bet: int) -> None:
    text = (
        f"🪙 <b>Орёл / Решка</b>\n"
        f"Ставка: <b>{bet:,}</b> 💎\n"
        f"Обычная — ×1.9. Режим «×5» делит шанс пополам."
    )
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=_side_kb(bet), parse_mode="HTML")
            return
        except TelegramBadRequest:
            pass
        await target.message.answer(text, reply_markup=_side_kb(bet), parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=_side_kb(bet), parse_mode="HTML")


@router.message(Command("flip"))
async def flip_start(message: types.Message):
    user_data = await check_user(message)
    if not user_data:
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        return await open_bet_picker(message, "flip")
    bet = int(args[1])
    if bet < 10:
        return await message.reply("Минимальная ставка — 10 💎.")
    if bet > user_data[0]:
        return await message.reply(f"Не хватает на счету. Баланс: {user_data[0]:,} 💎.")
    await _start_flip(message, bet)


register_start_handler("flip", _start_flip)


@router.callback_query(F.data.startswith("flip_choice:"))
async def flip_result(call: types.CallbackQuery):
    user_id = call.from_user.id
    now = time.time()
    if now - FLIP_COOLDOWN.get(user_id, 0) < FLIP_COOLDOWN_SEC:
        return await call.answer("Слишком быстро, подожди секунду.", show_alert=True)
    FLIP_COOLDOWN[user_id] = now

    await call.answer()
    parts = call.data.split(":")
    try:
        bet = int(parts[1])
    except ValueError:
        return await call.answer("Кривая ставка.", show_alert=True)
    choice = parts[2]
    risky = len(parts) > 3 and parts[3] == "risky"

    user = db_get_user(user_id)
    if not user or user[0] < bet:
        try:
            await call.message.edit_text("Не хватает на счету.")
        except TelegramBadRequest:
            pass
        return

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
            outcome = choice
        elif rig == "lose":
            outcome = "tails" if choice == "heads" else "heads"
        else:
            outcome = random.choice(["heads", "tails"])

        side_text = "Орёл 🦅" if outcome == "heads" else "Решка 🪙"
        won = choice == outcome
        if won and risky:
            won = random.random() < 0.5

        if won:
            mult = 5 if risky else 1.9
            payout = int(bet * mult)
            cursor.execute(
                "UPDATE users SET balance = balance + ?, total_wins = total_wins + ? WHERE id = ?",
                (payout, payout, user_id),
            )
            cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
            new_balance = cursor.fetchone()[0]
            text = (
                f"🎉 ВЫИГРЫШ\n\n"
                f"Выпало: {side_text}\n"
                f"Прибыль: +{payout - bet:,} 💎\n"
                f"Баланс: {new_balance:,} 💎"
            )
            net_win = payout
        else:
            cursor.execute("UPDATE users SET total_bets = total_bets + ? WHERE id = ?", (bet, user_id))
            cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
            new_balance = cursor.fetchone()[0]
            text = (
                f"💀 Мимо.\n\n"
                f"Выпало: {side_text}\n"
                f"Убыток: -{bet:,} 💎\n"
                f"Баланс: {new_balance:,} 💎"
            )
            net_win = 0
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("flip_result")
        try:
            await call.message.edit_text("Не получилось обработать раунд.")
        except TelegramBadRequest:
            pass
        return

    db_record_game(user_id, "flip", bet, net_win)

    try:
        await call.message.edit_text(text)
    except TelegramBadRequest:
        await call.message.answer(text)
