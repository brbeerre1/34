"""Plinko: шарик скачет по сетке колышков и попадает в одну из ячеек.

Поток: ``/plinko`` → bet-picker → выбор уровня риска → бросок → результат.
Каждый «отскок» — независимая монетка. На 12 рядов сумма отскоков влево/вправо
определяет столбец-приёмник (биномиальное распределение). Множители заданы
вручную, симметрично, ориентируясь на низкое EV у центральных и высокое — у
крайних ячеек.
"""
from __future__ import annotations

import logging
import random
from typing import Dict, List

from aiogram import F, Router, types
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import conn, cursor, db_get_rig, db_get_user, db_record_game, db_update_stats
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()

ROWS = 12
SLOTS = ROWS + 1  # 13 ячеек

RISK_TABLES: Dict[str, List[float]] = {
    # Симметричные множители для 13 ячеек: [крайняя ... центр ... крайняя]
    "low":    [3.0, 1.4, 1.2, 1.1, 1.0, 0.9, 0.5, 0.9, 1.0, 1.1, 1.2, 1.4, 3.0],
    "medium": [13.0, 5.0, 2.0, 1.4, 1.0, 0.7, 0.3, 0.7, 1.0, 1.4, 2.0, 5.0, 13.0],
    "high":   [60.0, 14.0, 5.0, 2.0, 0.5, 0.2, 0.0, 0.2, 0.5, 2.0, 5.0, 14.0, 60.0],
}

RISK_LABELS = {
    "low":    "🟢 Низкий риск",
    "medium": "🟡 Средний риск",
    "high":   "🔴 Высокий риск",
}


def _risk_kb(bet: int) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, label in RISK_LABELS.items():
        max_mult = max(RISK_TABLES[key])
        kb.button(
            text=f"{label} · max ×{max_mult:g}",
            callback_data=f"plk:risk:{key}:{bet}",
        )
    kb.button(text="❌ Отмена", callback_data="plk:cancel")
    kb.adjust(1)
    return kb.as_markup()


def _drop_path(rig: str) -> List[int]:
    """Возвращает список из ROWS отскоков (0/1)."""
    if rig == "win":
        # все вправо или все влево — попадает в крайнюю ячейку
        side = random.choice([0, 1])
        return [side] * ROWS
    if rig == "lose":
        # стремимся к центру (ровно половина 1 и половина 0)
        path = [0] * (ROWS // 2) + [1] * (ROWS - ROWS // 2)
        random.shuffle(path)
        return path
    return [random.randint(0, 1) for _ in range(ROWS)]


def _slot_for(path: List[int]) -> int:
    return sum(path)


def _ascii_field(path: List[int], slot: int) -> str:
    """Простая визуализация траектории + ряд ячеек."""
    width = SLOTS
    rows: List[str] = []
    pos = ROWS // 2
    for step, side in enumerate(path):
        line = [" "] * width
        line[pos] = "●"
        rows.append("".join(line))
        pos += 1 if side == 1 else -1
        pos = max(0, min(width - 1, pos))
    bottom = ["·"] * width
    bottom[slot] = "▣"
    rows.append("".join(bottom))
    return "<code>" + "\n".join(rows) + "</code>"


async def _enter_plinko(target, bet: int, state: FSMContext) -> None:
    text = (
        f"🎯 <b>Plinko</b>\n"
        f"Ставка: <b>{bet:,}</b> 💎\n"
        f"Выбери уровень риска. Чем выше риск — тем толще края и тоньше центр."
    )
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=_risk_kb(bet), parse_mode="HTML")
        except Exception:
            await target.message.answer(text, reply_markup=_risk_kb(bet), parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=_risk_kb(bet), parse_mode="HTML")


@router.message(Command("plinko"))
async def plinko_cmd(message: types.Message, command: CommandObject, state: FSMContext):
    if not await check_user(message):
        return
    args = (command.args or "").strip()
    if not args.isdigit():
        from Handlers.bet_picker import open_bet_picker
        return await open_bet_picker(message, "plinko")
    bet = int(args)
    if bet < 100:
        return await message.answer("Минимальная ставка — 100 💎.")
    user = db_get_user(message.from_user.id)
    if not user or user[0] < bet:
        return await message.answer("Не хватает на счету.")
    await _enter_plinko(message, bet, state)


from Handlers.bet_picker import register_start_handler as _bp_register
_bp_register("plinko", _enter_plinko)


@router.callback_query(F.data == "plk:cancel")
async def plinko_cancel(call: types.CallbackQuery):
    try:
        await call.message.edit_text("Отменено.")
    except Exception:
        pass
    await call.answer()


async def _plinko_drop(call: types.CallbackQuery, risk: str, bet: int) -> None:
    if risk not in RISK_TABLES:
        return await call.answer()
    uid = call.from_user.id

    bet_effective = bet
    try:
        from Handlers.events import active_bet_discount
        disc = active_bet_discount("plinko")
        if disc > 0:
            bet_effective = max(1, int(bet * (1 - disc)))
    except Exception:
        pass

    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
            (bet_effective, uid, bet_effective),
        )
        if cursor.rowcount == 0:
            cursor.execute("ROLLBACK")
            return await call.answer("Не хватает баланса.", show_alert=True)
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("plinko:bet")
        return await call.answer("Ошибка списания ставки.", show_alert=True)

    rig = db_get_rig(uid)
    path = _drop_path(rig)
    slot = _slot_for(path)
    coeff = RISK_TABLES[risk][slot]
    win = int(bet * coeff)

    new_balance = db_update_stats(uid, bet=bet, win=win, deducted=True, source="plinko")
    db_record_game(uid, "plinko", bet, win)

    field = _ascii_field(path, slot)
    verdict = (
        f"🎉 +{win:,} 💎 (×{coeff:g})" if win > bet
        else f"💀 −{bet - win:,} 💎 (×{coeff:g})" if win < bet
        else f"🤝 возврат ставки (×{coeff:g})"
    )
    text = (
        f"🎯 <b>Plinko</b> · {RISK_LABELS[risk]}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"{field}\n\n"
        f"Ячейка <b>{slot + 1}/{SLOTS}</b> → ×{coeff:g}\n"
        f"{verdict}\n"
        f"Баланс: <b>{new_balance:,}</b> 💎"
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🔁 Ещё раз", callback_data=f"plk:again:{risk}:{bet}")
    kb.button(text="🏠 В меню", callback_data="plk:cancel")
    kb.adjust(2)
    try:
        await call.message.edit_text(text, reply_markup=kb.as_markup(), parse_mode="HTML")
    except Exception:
        await call.message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")
    await call.answer()


@router.callback_query(F.data.startswith("plk:risk:"))
async def plinko_drop(call: types.CallbackQuery):
    parts = call.data.split(":")
    if len(parts) != 4:
        return await call.answer()
    risk, bet_str = parts[2], parts[3]
    try:
        bet = int(bet_str)
    except ValueError:
        return await call.answer()
    await _plinko_drop(call, risk, bet)


@router.callback_query(F.data.startswith("plk:again:"))
async def plinko_again(call: types.CallbackQuery):
    parts = call.data.split(":")
    if len(parts) != 4:
        return await call.answer()
    risk, bet_str = parts[2], parts[3]
    try:
        bet = int(bet_str)
    except ValueError:
        return await call.answer()
    user = db_get_user(call.from_user.id)
    if not user or user[0] < bet:
        return await call.answer("Не хватает на счету.", show_alert=True)
    await _plinko_drop(call, risk, bet)
