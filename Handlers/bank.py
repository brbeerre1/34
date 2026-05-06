"""Банк: депозиты с фиксированным сроком и процентной ставкой.

Вклад нельзя снять до истечения срока. После окончания срока
игрок забирает сумму с процентами вручную через `/bank`.
"""
from __future__ import annotations

import logging
import time
from typing import Dict, List, Tuple

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    db_bank_claim,
    db_bank_list,
    db_bank_open,
    db_get_user,
)
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()


# (метка, часов, ставка в bp = 1/100 процента)
TERMS: List[Tuple[str, int, int]] = [
    ("⚡ 24 часа · +1.5%",  24,   150),
    ("📆 72 часа · +5%",    72,   500),
    ("🏛 7 дней · +12%",    168, 1200),
]
MAX_OPEN_DEPOSITS = 5


class BankState(StatesGroup):
    waiting_amount = State()


def _term_kb() -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for label, hours, rate_bp in TERMS:
        kb.button(text=label, callback_data=f"bank:term:{hours}:{rate_bp}")
    kb.button(text="📜 Мои вклады", callback_data="bank:list")
    kb.button(text="❌ Закрыть", callback_data="bank:close")
    kb.adjust(1, 1, 1, 1, 1)
    return kb.as_markup()


def _list_kb(deposits) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    now = int(time.time())
    has_ready = False
    for dep_id, amount, hours, rate_bp, _created, ends_at, claimed in deposits:
        if claimed:
            continue
        if ends_at <= now:
            payout = amount + amount * rate_bp // 10000
            kb.button(
                text=f"💵 Забрать #{dep_id} · {payout:,} 💎",
                callback_data=f"bank:claim:{dep_id}",
            )
            has_ready = True
    kb.button(text="⬅ Назад", callback_data="bank:back")
    kb.adjust(1)
    if not has_ready:
        return kb.as_markup()
    return kb.as_markup()


def _format_deposits(deposits) -> str:
    if not deposits:
        return "У тебя нет открытых вкладов."
    now = int(time.time())
    lines = []
    for dep_id, amount, hours, rate_bp, _created, ends_at, claimed in deposits:
        if claimed:
            continue
        payout = amount + amount * rate_bp // 10000
        if ends_at <= now:
            status = "✅ готов к забору"
        else:
            left = ends_at - now
            if left >= 3600:
                status = f"⏳ {left // 3600}ч {(left % 3600) // 60}м"
            else:
                status = f"⏳ {left // 60}м"
        lines.append(
            f"#{dep_id} · {amount:,} 💎 на {hours}ч · "
            f"к выплате {payout:,} 💎 · {status}"
        )
    return "\n".join(lines) if lines else "Все вклады уже закрыты."


@router.message(Command("bank"))
async def cmd_bank(message: types.Message):
    if not await check_user(message):
        return
    user = db_get_user(message.from_user.id)
    bal = int(user[0]) if user else 0
    text = (
        "🏦 <b>Банк</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Баланс: <b>{bal:,}</b> 💎\n\n"
        "Положи монеты на срок и забери с процентами после окончания.\n"
        "До срока вклад снять нельзя.\n"
        f"Можно держать до {MAX_OPEN_DEPOSITS} активных вкладов одновременно."
    )
    await message.answer(text, reply_markup=_term_kb(), parse_mode="HTML")


@router.callback_query(F.data == "bank:close")
async def bank_close(call: types.CallbackQuery):
    try:
        await call.message.edit_text("Банк закрыт.")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "bank:back")
async def bank_back(call: types.CallbackQuery):
    user = db_get_user(call.from_user.id)
    bal = int(user[0]) if user else 0
    text = (
        "🏦 <b>Банк</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Баланс: <b>{bal:,}</b> 💎"
    )
    try:
        await call.message.edit_text(text, reply_markup=_term_kb(), parse_mode="HTML")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "bank:list")
async def bank_list(call: types.CallbackQuery):
    deposits = db_bank_list(call.from_user.id)
    body = "📜 <b>Мои вклады</b>\n━━━━━━━━━━━━━━━━━━\n" + _format_deposits(deposits)
    try:
        await call.message.edit_text(body, reply_markup=_list_kb(deposits), parse_mode="HTML")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("bank:claim:"))
async def bank_claim(call: types.CallbackQuery):
    try:
        dep_id = int(call.data.split(":")[-1])
    except ValueError:
        return await call.answer()
    ok, payout, msg = db_bank_claim(call.from_user.id, dep_id)
    if not ok:
        return await call.answer(msg, show_alert=True)
    await call.answer(f"+{payout:,} 💎", show_alert=True)
    deposits = db_bank_list(call.from_user.id)
    body = "📜 <b>Мои вклады</b>\n━━━━━━━━━━━━━━━━━━\n" + _format_deposits(deposits)
    try:
        await call.message.edit_text(body, reply_markup=_list_kb(deposits), parse_mode="HTML")
    except Exception:
        pass


_PENDING: Dict[int, Tuple[int, int]] = {}  # user_id → (hours, rate_bp)


@router.callback_query(F.data.startswith("bank:term:"))
async def bank_term(call: types.CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    if len(parts) != 4:
        return await call.answer()
    try:
        hours, rate_bp = int(parts[2]), int(parts[3])
    except ValueError:
        return await call.answer()
    deposits = db_bank_list(call.from_user.id)
    open_count = sum(1 for d in deposits if not d[6])
    if open_count >= MAX_OPEN_DEPOSITS:
        return await call.answer(
            f"Максимум {MAX_OPEN_DEPOSITS} активных вкладов. Закрой старые.",
            show_alert=True,
        )
    _PENDING[call.from_user.id] = (hours, rate_bp)
    await state.set_state(BankState.waiting_amount)
    body = (
        f"💰 Сколько кладёшь на <b>{hours}ч</b> "
        f"под <b>{rate_bp/100:.1f}%</b>?\n"
        "Просто ответь числом в этот чат. Минимум — 1000 💎."
    )
    try:
        await call.message.edit_text(body, parse_mode="HTML")
    except Exception:
        await call.message.answer(body, parse_mode="HTML")
    await call.answer()


@router.message(BankState.waiting_amount)
async def bank_amount(message: types.Message, state: FSMContext):
    text = (message.text or "").strip().replace(" ", "").replace("_", "")
    if not text.isdigit():
        return await message.answer("Введи число без букв.")
    amount = int(text)
    if amount < 1000:
        return await message.answer("Минимум — 1000 💎.")
    pending = _PENDING.pop(message.from_user.id, None)
    if not pending:
        await state.clear()
        return await message.answer("Сначала открой /bank.")
    hours, rate_bp = pending
    user = db_get_user(message.from_user.id)
    if not user or int(user[0]) < amount:
        await state.clear()
        return await message.answer("Не хватает на счету.")
    dep_id = db_bank_open(message.from_user.id, amount, hours, rate_bp)
    await state.clear()
    if dep_id is None:
        return await message.answer("Не удалось открыть вклад.")
    payout = amount + amount * rate_bp // 10000
    await message.answer(
        f"🏦 Вклад #{dep_id} открыт.\n"
        f"Сумма: <b>{amount:,}</b> 💎 · срок: <b>{hours}ч</b> · "
        f"к выплате: <b>{payout:,}</b> 💎\n"
        f"Загляни в /bank → «Мои вклады», когда срок выйдет.",
        parse_mode="HTML",
    )
