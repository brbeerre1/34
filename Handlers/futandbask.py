import asyncio
import logging
import random

from aiogram import F, Router, types
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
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

# Защита от spam
FOOTBALL_COOLDOWN = {}

class FootballState(StatesGroup):
    choosing_difficulty = State()
    playing_series = State()

class BasketState(StatesGroup):
    choosing_difficulty = State()
    playing_series = State()

DIFFICULTY_SETTINGS = {
    "1": {"name": "🟢 Легко", "wins": [3, 4, 5], "coeff": 1.5, "color": "🟢"},
    "2": {"name": "🔵 Нормально", "wins": [4, 5], "coeff": 1.8, "color": "🔵"},
    "3": {"name": "🟠 Сложно", "wins": [5], "coeff": 2.5, "color": "🟠"},
    "4": {"name": "🔴 Сложнейше", "wins": [4, 5], "coeff": 3.0, "color": "🔴"},
    "5": {"name": "⚫ ЭКСТРИМ", "wins": [5], "coeff": 5.0, "color": "⚫"},
}

DIFFICULTY_SETTINGS_BASKET = {
    "1": {"name": "🟢 Легко", "wins": [4, 5], "coeff": 1.5, "color": "🟢"},
    "2": {"name": "🔵 Нормально", "wins": [4, 5], "coeff": 1.8, "color": "🔵"},
    "3": {"name": "🟠 Сложно", "wins": [5], "coeff": 2.5, "color": "🟠"},
    "4": {"name": "🔴 Сложнейше", "wins": [5], "coeff": 3.0, "color": "🔴"},
    "5": {"name": "⚫ ЭКСТРИМ", "wins": [5], "coeff": 5.0, "color": "⚫"},
}

FOOTBALL_PAYOUTS = {0: 0.0, 1: 0.0, 2: 0.5, 3: 1.2, 4: 1.8, 5: 3.5}
BASKET_PAYOUTS = {0: 0.0, 1: 0.0, 2: 0.5, 3: 1.5, 4: 3.0, 5: 10.0}
FOOTBALL_WINS = [3, 4, 5]
BASKET_WINS = [4, 5]


@router.message(Command("football"))
async def football_start(message: types.Message, state: FSMContext):
    user_data = await check_user(message)
    if not user_data:
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        return await open_bet_picker(message, "football")
    bet = int(args[1])
    is_no_limit = user_data[9] == 777
    if not is_no_limit and bet > 1_000_000:
        return await message.reply("Максимальная ставка — 1 000 000 💎.")
    if bet < 10 or bet > user_data[0]:
        return await message.reply(f"Кривая ставка. Баланс: {user_data[0]:,} 💎.")
    await _start_football(message, bet, state)


async def _start_football(target, bet: int, state: FSMContext) -> None:
    settings = {"wins": FOOTBALL_WINS, "payouts": FOOTBALL_PAYOUTS}
    await state.update_data(bet=bet, game_type="football", settings=settings)
    await state.set_state(FootballState.playing_series)
    text = (
        "⚽ <b>Серия пенальти (5 попыток)</b>\n"
        "Выплаты: 2 гола ×0.5 · 3 ×1.2 · 4 ×1.8 · 5 ×3.5\n"
        f"Ставка: <b>{bet:,}</b> 💎\n"
        "Бьём!"
    )
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, parse_mode="HTML")
        except Exception:
            await target.message.answer(text, parse_mode="HTML")
        msg = target.message
    else:
        await target.answer(text, parse_mode="HTML")
        msg = target
    await asyncio.sleep(1.5)
    await football_penalty_series(_FakeEvent(msg, target.from_user.id), state)


register_start_handler("football", _start_football)


class _FakeEvent:
    """Лёгкая обёртка: даёт хендлерам ``message`` и ``from_user.id`` без FSM."""

    def __init__(self, message: types.Message, user_id: int):
        self.message = message
        self.from_user = type("_U", (), {"id": user_id})()

async def football_penalty_series(event, state: FSMContext):
    if isinstance(event, types.Message):
        message = event
    else:
        message = event.message
    user_id = event.from_user.id

    data = await state.get_data()
    bet = data['bet']
    settings = data['settings']
    win_values = settings['wins']
    
    # ИСПОЛЬЗУЕМ ТРАНЗАКЦИЮ для защиты от дюпов
    try:
        cursor.execute("BEGIN IMMEDIATE")
        
        # Проверяем баланс внутри транзакции
        cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
        res = cursor.fetchone()
        if not res or res[0] < bet:
            cursor.execute("ROLLBACK")
            await message.answer("❌ Недостаточно средств!")
            await state.clear()
            return
        
        # Списываем ставку АТОМАРНО
        cursor.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (bet, user_id))
        conn.commit()
        
    except Exception as e:
        cursor.execute("ROLLBACK")
        logger.error(f"Error in football_penalty_series transaction: {e}")
        await message.answer("❌ Ошибка при запуске игры.")
        await state.clear()
        return
    
    wins = 0
    losses = 0
    results_text = "⚽ **РЕЗУЛЬТАТЫ СЕРИИ:**\n\n"
    rig = db_get_rig(user_id)
    
    try:
        for attempt in range(1, 6):
            if rig == "off":
                msg = await message.answer_dice(emoji="⚽")
                val = msg.dice.value
                await asyncio.sleep(3.5)
            else:
                if rig == "win":
                    val = random.choice([v for v in range(1, 6) if v in win_values])
                else:  # lose
                    misses = [v for v in range(1, 6) if v not in win_values] or [1]
                    val = random.choice(misses)
                await asyncio.sleep(1.2)
            
            if val in win_values:
                wins += 1
                results_text += f"✅ Попытка {attempt}: **ГОЛ!** ({val})\n"
            else:
                losses += 1
                results_text += f"❌ Попытка {attempt}: Мимо ({val})\n"
        
        # Расчет прибыли
        final_coeff = settings.get('payouts', {}).get(wins, 0)
        win_payout = int(bet * final_coeff)
        
        # ФИНАЛЬНАЯ ТРАНЗАКЦИЯ: добавляем выигрыш
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (win_payout, user_id))
        
        if win_payout > 0:
            cursor.execute("UPDATE users SET total_wins = total_wins + ? WHERE id = ?", (win_payout, user_id))
        cursor.execute("UPDATE users SET total_bets = total_bets + ? WHERE id = ?", (bet, user_id))
        
        cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
        new_balance = cursor.fetchone()[0]
        conn.commit()
        
        results_text += f"\n📊 Забито: {wins}/5\n"
        results_text += f"💰 Множитель: x{final_coeff:.2f}\n"
        results_text += f"🎁 Выигрыш: {win_payout:,} 💎\n"
        results_text += f"💳 Баланс: {new_balance:,} 💎"
        db_record_game(user_id, "football", bet, win_payout)

    except Exception as e:
        cursor.execute("ROLLBACK")
        logger.error(f"Error in football_penalty_series game: {e}")
        # Возвращаем ставку если произошла ошибка
        cursor.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (bet, user_id))
        conn.commit()
        await message.answer(f"❌ Ошибка во время игры! Ставка возвращена.")
        await state.clear()
        return
    
    # Кнопка переиграть
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Переиграть", callback_data=f"replay_football:{bet}")
    builder.button(text="🏠 В меню", callback_data="go:start")
    
    try:
        await message.answer(results_text, reply_markup=builder.as_markup(), parse_mode="Markdown")
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after)
        await message.answer(results_text, reply_markup=builder.as_markup(), parse_mode="Markdown")

@router.callback_query(F.data.startswith("replay_football:"))
async def replay_football(call: types.CallbackQuery, state: FSMContext):
    bet = int(call.data.split(":")[1])
    user_data = db_get_user(call.from_user.id)
    if not user_data or user_data[0] < bet:
        return await call.answer("Не хватает на счету.", show_alert=True)
    await call.answer()
    settings = {"wins": FOOTBALL_WINS, "payouts": FOOTBALL_PAYOUTS}
    await state.update_data(bet=bet, game_type="football", settings=settings)
    await state.set_state(FootballState.playing_series)
    try:
        await call.message.edit_text(
            f"⚽ <b>Переигровка</b>\nСтавка: <b>{bet:,}</b> 💎.",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await asyncio.sleep(1.5)
    await football_penalty_series(_FakeEvent(call.message, call.from_user.id), state)

@router.message(Command("basket"))
async def basket_start(message: types.Message, state: FSMContext):
    user_data = await check_user(message)
    if not user_data:
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        return await open_bet_picker(message, "basket")
    bet = int(args[1])
    is_no_limit = user_data[9] == 777
    if not is_no_limit and bet > 1_000_000:
        return await message.reply("Максимальная ставка — 1 000 000 💎.")
    if bet < 10 or bet > user_data[0]:
        return await message.reply(f"Кривая ставка. Баланс: {user_data[0]:,} 💎.")
    await _start_basket(message, bet, state)


async def _start_basket(target, bet: int, state: FSMContext) -> None:
    settings = {"wins": BASKET_WINS, "payouts": BASKET_PAYOUTS}
    await state.update_data(bet=bet, game_type="basket", settings=settings)
    await state.set_state(BasketState.playing_series)
    text = (
        "🏀 <b>Бросок в кольцо (5 попыток)</b>\n"
        "Выплаты: 2 попад. ×0.5 · 3 ×1.5 · 4 ×3.0 · 5 ×10.0\n"
        f"Ставка: <b>{bet:,}</b> 💎."
    )
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, parse_mode="HTML")
        except Exception:
            await target.message.answer(text, parse_mode="HTML")
        msg = target.message
    else:
        await target.answer(text, parse_mode="HTML")
        msg = target
    await asyncio.sleep(1.5)
    await basket_penalty_series(_FakeEvent(msg, target.from_user.id), state)


register_start_handler("basket", _start_basket)

async def basket_penalty_series(event, state: FSMContext):
    if isinstance(event, types.Message):
        message = event
    else:
        message = event.message
    user_id = event.from_user.id

    data = await state.get_data()
    bet = data['bet']
    settings = data['settings']
    win_values = settings['wins']
    
    # Проверяем баланс перед игрой
    user_data = db_get_user(user_id)
    if not user_data or user_data[0] < bet:
        await message.answer("❌ Недостаточно средств!")
        await state.clear()
        return
    
    # Вычитаем ставку со счета ДО игры
    cursor.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (bet, user_id))
    conn.commit()
    
    wins = 0
    losses = 0
    results_text = "🏀 **РЕЗУЛЬТАТЫ СЕРИИ:**\n\n"
    rig = db_get_rig(user_id)
    
    for attempt in range(1, 6):
        if rig == "off":
            msg = await message.answer_dice(emoji="🏀")
            val = msg.dice.value
            await asyncio.sleep(3.5)
        else:
            if rig == "win":
                val = random.choice([v for v in range(1, 6) if v in win_values])
            else:  # lose
                misses = [v for v in range(1, 6) if v not in win_values] or [1]
                val = random.choice(misses)
            await asyncio.sleep(1.2)
        
        if val in win_values:
            wins += 1
            results_text += f"✅ Попытка {attempt}: **ПОПАДАНИЕ!** ({val})\n"
        else:
            losses += 1
            results_text += f"❌ Попытка {attempt}: Мимо ({val})\n"
    
    final_coeff = settings.get('payouts', {}).get(wins, 0)
    win_payout = int(bet * final_coeff)
    
    db_update_stats(user_id, bet, win_payout, deducted=True)
    db_record_game(user_id, "basket", bet, win_payout)
    new_balance = db_get_user(user_id)[0]
    
    results_text += f"\n📊 Попадания: {wins}/5\n"
    results_text += f"💰 Множитель: x{final_coeff:.2f}\n"
    results_text += f"🎁 Выигрыш: {win_payout:,} 💎\n"
    results_text += f"💳 Баланс: {new_balance:,} 💎"
    
    builder = InlineKeyboardBuilder()
    builder.button(text="🔄 Переиграть", callback_data=f"replay_basket:{bet}")
    builder.button(text="🏠 В меню", callback_data="go:start")
    
    try:
        await message.answer(results_text, reply_markup=builder.as_markup(), parse_mode="Markdown")
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after)
        await message.answer(results_text, reply_markup=builder.as_markup(), parse_mode="Markdown")

@router.callback_query(F.data.startswith("replay_basket:"))
async def replay_basket(call: types.CallbackQuery, state: FSMContext):
    bet = int(call.data.split(":")[1])
    user_data = db_get_user(call.from_user.id)
    if not user_data or user_data[0] < bet:
        return await call.answer("Не хватает на счету.", show_alert=True)
    await call.answer()
    settings = {"wins": BASKET_WINS, "payouts": BASKET_PAYOUTS}
    await state.update_data(bet=bet, game_type="basket", settings=settings)
    await state.set_state(BasketState.playing_series)
    try:
        await call.message.edit_text(
            f"🏀 <b>Переигровка</b>\nСтавка: <b>{bet:,}</b> 💎.",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await asyncio.sleep(1.5)
    await basket_penalty_series(_FakeEvent(call.message, call.from_user.id), state)


SLOT_SYMBOLS = {
    1: "🍫", 2: "🍫", 3: "🍫", 4: "🍒",
    5: "🍫", 6: "🍫", 7: "🍒", 8: "🍋",
    9: "🍫", 10: "🍫", 11: "🍋", 12: "🍫",
    13: "🍫", 14: "🍋", 15: "🍒", 16: "🍫",
    17: "🍋", 18: "🍫", 19: "🍒", 20: "🍫",
    21: "🍫", 22: "🍒", 23: "🍫", 24: "🍫",
    25: "🍫", 26: "🍒", 27: "🍋", 28: "🍫",
    29: "🍫", 30: "🍋", 31: "🍒", 32: "🍫",
    33: "🍒", 34: "🍫", 35: "🍫", 36: "🍫",
    37: "🍫", 38: "🍋", 39: "🍋", 40: "🍫",
    41: "🍫", 42: "🍒", 43: "🍋", 44: "🍫",
    45: "🍫", 46: "🍋", 47: "🍫", 48: "🍒",
    49: "🍫", 50: "🍫", 51: "🍫", 52: "🍒",
    53: "🍫", 54: "🍫", 55: "🍒", 56: "🍋",
    57: "🍫", 58: "🍫", 59: "🍋", 60: "🍫",
    61: "🍫", 62: "🍫", 63: "🍋", 64: "7️⃣",
}

SLOT_TRIPLES = {
    1:  {"reels": "🍫🍫🍫", "name": "Три шоколадки",   "coeff": 10},
    22: {"reels": "🍒🍒🍒", "name": "Три вишни",       "coeff": 20},
    43: {"reels": "🍋🍋🍋", "name": "Три лимона",      "coeff": 30},
    64: {"reels": "7️⃣7️⃣7️⃣", "name": "Джекпот 777",  "coeff": 77},
}


def slot_result(value: int) -> dict:
    """Раскладывает значение Telegram-дайса 🎰 (1..64) в результат слота."""
    if value in SLOT_TRIPLES:
        data = SLOT_TRIPLES[value]
        return {"reels": data["reels"], "name": data["name"], "coeff": data["coeff"]}

    v = value - 1
    reels = [SLOT_SYMBOLS[(v % 4) + 1],
             SLOT_SYMBOLS[((v // 4) % 4) + 1],
             SLOT_SYMBOLS[((v // 16) % 4) + 1]]
    counts = {s: reels.count(s) for s in reels}

    if counts.get("7️⃣", 0) == 2:
        return {"reels": "".join(reels), "name": "Два семёрки", "coeff": 5}
    if counts.get("🍒", 0) == 2:
        return {"reels": "".join(reels), "name": "Две вишни", "coeff": 3}
    if counts.get("🍋", 0) == 2:
        return {"reels": "".join(reels), "name": "Два лимона", "coeff": 2}
    if counts.get("🍫", 0) == 2:
        return {"reels": "".join(reels), "name": "Две шоколадки", "coeff": 1}
    return {"reels": "".join(reels), "name": "Мимо", "coeff": 0}


@router.message(Command("slot", "slots"))
async def play_slots(message: types.Message):
    user_data = await check_user(message)
    if not user_data:
        return
    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        return await open_bet_picker(message, "slot")
    bet = int(args[1])
    is_no_limit = user_data[9] == 777
    if not is_no_limit and bet > 1_000_000:
        return await message.reply("Максимальная ставка — 1 000 000 💎.")
    if bet < 10 or bet > user_data[0]:
        return await message.reply(f"Кривая ставка. Баланс: {user_data[0]:,} 💎.")
    await play_single_slot(message, bet)


async def _start_slot(target, bet: int) -> None:
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.delete()
        except Exception:
            pass
        await play_single_slot(target.message, bet, user_id=target.from_user.id)
    else:
        await play_single_slot(target, bet)


register_start_handler("slot", _start_slot)


async def play_single_slot(message: types.Message, bet: int, *, user_id: int | None = None):
    if user_id is None:
        user_id = message.from_user.id
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        if not row or row[0] < bet:
            cursor.execute("ROLLBACK")
            return await message.reply("❌ Недостаточно средств.")
        cursor.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (bet, user_id))
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("Слоты: не удалось списать ставку")
        return await message.reply("❌ Ошибка. Попробуй ещё раз.")

    rig = db_get_rig(user_id)
    if rig == "off":
        dice_msg = await message.answer_dice(emoji="🎰")
        await asyncio.sleep(2.5)
        result = slot_result(dice_msg.dice.value)
    else:
        if rig == "win":
            forced = random.choice(list(SLOT_TRIPLES))
        else:  # lose
            losing = [v for v in range(1, 65) if v not in SLOT_TRIPLES]
            forced = random.choice(losing)
        await asyncio.sleep(1.5)
        result = slot_result(forced)
        await message.answer(f"🎰 {result['reels']}")
    payout = int(bet * result["coeff"])
    db_update_stats(user_id, bet, payout, deducted=True)
    db_record_game(user_id, "slot", bet, payout)

    new_balance = db_get_user(user_id)[0]

    if result["coeff"] >= 2:
        header = "🎉 <b>ВЫИГРЫШ</b>"
    elif result["coeff"] == 1:
        header = "↩️ <b>ВОЗВРАТ</b>"
    else:
        header = "❌ <b>Мимо</b>"

    text = (
        f"{header}\n\n"
        f"🎰 {result['reels']}\n"
        f"▶️ {result['name']}  •  x{result['coeff']}\n"
        f"{'+' if payout - bet >= 0 else ''}{payout - bet:,} 💎\n\n"
        f"💳 Баланс: {new_balance:,} 💎"
    )

    kb = InlineKeyboardBuilder()
    kb.button(text=f"🔄 Ещё за {bet:,}", callback_data=f"replay_slot:{bet}")
    kb.button(text="✖️ x2 ставку", callback_data=f"replay_slot:{bet * 2}")
    kb.button(text="🏠 В меню", callback_data="go:start")
    kb.adjust(1, 1, 1)

    try:
        await message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")
    except TelegramRetryAfter as e:
        await asyncio.sleep(e.retry_after)
        await message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")


@router.callback_query(F.data.startswith("replay_slot:"))
async def replay_slot(call: types.CallbackQuery):
    await call.answer()
    bet = int(call.data.split(":")[1])
    user_data = db_get_user(call.from_user.id)
    if not user_data or user_data[0] < bet:
        return await call.message.answer("Не хватает на повтор.")
    await play_single_slot(call.message, bet, user_id=call.from_user.id)

@router.callback_query(F.data == "back_to_profile")
async def go_back_to_profile(call: types.CallbackQuery, state: FSMContext):
    """Возврат в профиль и удаление игрового сообщения"""
    await state.clear()
    await call.answer("Возвращаемся в профиль...")
    
    try:
        await call.message.delete()
    except Exception:
        pass

    from Handlers.common import _profile_text
    text = _profile_text(call.from_user.id)
    await call.message.answer(text, parse_mode="Markdown")