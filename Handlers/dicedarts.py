import asyncio
import logging
import random
import re
import time

from aiogram import F, Router, types
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    conn,
    cursor,
    db_get_rig,
    db_get_user,
    db_record_game,
    db_update_stats,
)
from Handlers.bet_picker import open_bet_picker, register_start_handler
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()

REROLL_COOLDOWN: dict[int, float] = {}


@router.message(Command("dice", "darts"))
async def dual_games(message: types.Message):
    user_data = await check_user(message)
    if not user_data:
        return
    cmd = "dice" if "dice" in message.text.lower() else "darts"
    args = message.text.split()
    if len(args) < 2:
        return await open_bet_picker(message, cmd)
    try:
        bet = int(args[1])
    except ValueError:
        return await message.reply("Ставка должна быть числом.")
    if bet < 100:
        return await message.reply("Минимум 100 💎.")
    if bet > user_data[0]:
        return await message.reply(f"Не хватает на счету ({user_data[0]:,} 💎).")
    await play_dice_logic(message, bet, cmd, user_id=message.from_user.id)


async def _start_dice(target, bet: int) -> None:
    msg = target.message if isinstance(target, types.CallbackQuery) else target
    user_id = target.from_user.id
    await play_dice_logic(msg, bet, "dice", user_id=user_id)


async def _start_darts(target, bet: int) -> None:
    msg = target.message if isinstance(target, types.CallbackQuery) else target
    user_id = target.from_user.id
    await play_dice_logic(msg, bet, "darts", user_id=user_id)


register_start_handler("dice", _start_dice)
register_start_handler("darts", _start_darts)


async def play_dice_logic(message: types.Message, bet: int, game_type: str, *,
                          user_id: int | None = None, is_reroll: bool = False):
    if user_id is None:
        user_id = message.from_user.id
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
            (bet, user_id, bet),
        )
        if cursor.rowcount == 0:
            cursor.execute("ROLLBACK")
            return await message.reply("Не хватает на счету.")
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("dice/darts: deduction failed")
        return await message.reply("Не получилось снять ставку.")

    emoji = "🎲" if game_type == "dice" else "🎯"
    rig = db_get_rig(user_id)

    if is_reroll:
        await message.answer(f"🔁 Переброс. Ставка {bet:,} 💎.")
    else:
        await message.answer("Бросает бот…")

    if rig == "off":
        bot_msg = await message.answer_dice(emoji=emoji)
        bot_value = bot_msg.dice.value
        await asyncio.sleep(4)
        if not is_reroll:
            await message.answer("Теперь твой бросок.")
        user_msg = await message.answer_dice(emoji=emoji)
        user_value = user_msg.dice.value
        await asyncio.sleep(4)
    else:
        # Под подкрутом: раскрываем «случайные» значения текстом, не используя
        # реальные кубики Telegram, чтобы гарантированно соблюсти результат.
        if rig == "win":
            bot_value = random.randint(1, 5)
            user_value = random.randint(bot_value + 1, 6)
        else:  # lose
            bot_value = random.randint(2, 6)
            user_value = random.randint(1, bot_value - 1)
        await asyncio.sleep(1)
        await message.answer(f"{emoji} Бот выбросил <b>{bot_value}</b>.", parse_mode="HTML")
        if not is_reroll:
            await asyncio.sleep(0.7)
            await message.answer("Теперь твой бросок.")
        await asyncio.sleep(1)
        await message.answer(f"{emoji} Ты выбросил <b>{user_value}</b>.", parse_mode="HTML")

    if user_value > bot_value:
        win = bet * 2
    elif user_value == bot_value:
        win = bet
    else:
        win = 0

    db_update_stats(user_id, bet, win, deducted=True)
    db_record_game(user_id, game_type, bet, win)
    new_balance = db_get_user(user_id)[0]

    markup = None
    if user_value > bot_value:
        head = f"🏆 Победа.\nПрибыль: +{win - bet:,} 💎"
    elif user_value == bot_value:
        head = "🤝 Ничья. Ставка возвращена."
    else:
        head = f"💀 Проигрыш.\nУбыток: -{bet:,} 💎"
        cursor.execute("SELECT rerolls FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        rerolls = row[0] if row else 0
        if rerolls > 0:
            kb = InlineKeyboardBuilder()
            kb.button(text=f"🔁 Переброс ({rerolls})", callback_data=f"reroll:{bet}:{game_type}")
            markup = kb.as_markup()

    await message.reply(
        f"{head}\n\n"
        f"🤖 Бот: {bot_value} · 👤 Ты: {user_value}\n"
        f"Баланс: {new_balance:,} 💎",
        reply_markup=markup,
    )


@router.callback_query(F.data.startswith("reroll:"))
async def reroll_callback(call: types.CallbackQuery):
    user_id = call.from_user.id
    now = time.time()
    if now - REROLL_COOLDOWN.get(user_id, 0) < 2:
        return await call.answer("Слишком быстро.", show_alert=True)
    REROLL_COOLDOWN[user_id] = now

    parts = call.data.split(":")
    try:
        bet = int(parts[1])
    except (ValueError, IndexError):
        return await call.answer("Кривая кнопка.", show_alert=True)
    game_type = parts[2] if len(parts) > 2 else "dice"

    msg_text = call.message.text or call.message.caption or ""
    match = re.search(r"-([\d\s.,]+)\s*💎", msg_text)
    if match:
        digits = "".join(c for c in match.group(1) if c.isdigit())
        if digits:
            real = int(digits)
            if real != bet:
                logger.warning("reroll forged: %s != %s by %s", bet, real, user_id)
                bet = real

    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT rerolls FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        if not row or row[0] < 1:
            cursor.execute("ROLLBACK")
            return await call.answer("Перебросов нет.", show_alert=True)
        cursor.execute(
            "UPDATE users SET rerolls = rerolls - 1, balance = balance + ? WHERE id = ?",
            (bet, user_id),
        )
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("reroll")
        return await call.answer("Ошибка.", show_alert=True)

    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest:
        pass
    await call.answer("Бросаем заново.")
    await play_dice_logic(call.message, bet, game_type, user_id=user_id, is_reroll=True)
