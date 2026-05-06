"""Hi-Lo: угадай, какая карта будет выше или ниже текущей.

Каждый верный ответ умножает выигрыш на коэффициент, обратно
пропорциональный шансу (минус edge). Игрок может забрать ставку с
накопленным множителем в любой момент.
"""
from __future__ import annotations

import logging
import random
from typing import Dict, Tuple

from aiogram import F, Router, types
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import conn, cursor, db_get_rig, db_get_user, db_record_game, db_update_stats
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()


SUITS = ["♠", "♥", "♦", "♣"]
RANK_NAMES = {1: "A", 11: "J", 12: "Q", 13: "K"}
EDGE = 0.97  # 3% house edge

_GAMES: Dict[int, Dict] = {}


def _card_label(rank: int, suit: str) -> str:
    name = RANK_NAMES.get(rank, str(rank))
    return f"{name}{suit}"


def _new_card() -> Tuple[int, str]:
    return random.randint(1, 13), random.choice(SUITS)


def _next_card_rigged(current: int, choice: str, rig: str) -> Tuple[int, str]:
    if rig == "win":
        if choice == "higher":
            options = list(range(current + 1, 14)) or [current]
        elif choice == "lower":
            options = list(range(1, current)) or [current]
        else:  # equal
            options = [current]
        return random.choice(options), random.choice(SUITS)
    if rig == "lose":
        if choice == "higher":
            options = list(range(1, current + 1))
        elif choice == "lower":
            options = list(range(current, 14))
        else:
            options = [r for r in range(1, 14) if r != current]
        return random.choice(options) if options else current, random.choice(SUITS)
    return _new_card()


def _odds(current: int, choice: str) -> float:
    """Шанс победы при текущей карте и выборе. Без учёта edge."""
    if choice == "higher":
        outs = 13 - current  # карты выше
        total = 12  # 13 рангов минус совпадение (равенство — отдельный исход)
        return outs / total if total > 0 else 0.0
    if choice == "lower":
        outs = current - 1
        total = 12
        return outs / total if total > 0 else 0.0
    if choice == "equal":
        return 1 / 13
    return 0.0


def _step_multiplier(current: int, choice: str) -> float:
    p = _odds(current, choice)
    if p <= 0:
        return 0.0
    return round(EDGE / p, 2)


def _kb_play(state: Dict) -> types.InlineKeyboardMarkup:
    cur_rank = state["current"][0]
    mult = state["mult"]
    kb = InlineKeyboardBuilder()
    higher_mult = _step_multiplier(cur_rank, "higher")
    lower_mult = _step_multiplier(cur_rank, "lower")
    if higher_mult > 0:
        kb.button(
            text=f"⬆ Выше · ×{higher_mult:.2f}",
            callback_data="hilo:guess:higher",
        )
    if lower_mult > 0:
        kb.button(
            text=f"⬇ Ниже · ×{lower_mult:.2f}",
            callback_data="hilo:guess:lower",
        )
    kb.button(text="🟰 Ровно та же · ×12.6", callback_data="hilo:guess:equal")
    kb.adjust(2, 1)
    if mult > 1.0:
        kb.row(
            types.InlineKeyboardButton(
                text=f"💰 Забрать ×{mult:.2f}",
                callback_data="hilo:cashout",
            )
        )
    kb.row(types.InlineKeyboardButton(text="❌ Сдаться", callback_data="hilo:cancel"))
    return kb.as_markup()


def _render(state: Dict, footer: str = "") -> str:
    rank, suit = state["current"]
    return (
        f"🃏 <b>Hi-Lo</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Текущая карта: <b>{_card_label(rank, suit)}</b>\n"
        f"Ставка: <b>{state['bet']:,}</b> 💎 · Множитель: <b>×{state['mult']:.2f}</b>\n"
        f"Серия: <b>{state['streak']}</b>\n"
        f"{footer}"
    )


@router.message(Command("hilo"))
async def hilo_cmd(message: types.Message, command: CommandObject, state: FSMContext):
    if not await check_user(message):
        return
    args = (command.args or "").strip()
    if not args.isdigit():
        from Handlers.bet_picker import open_bet_picker
        return await open_bet_picker(message, "hilo")
    bet = int(args)
    if bet < 100:
        return await message.answer("Минимальная ставка — 100 💎.")
    user = db_get_user(message.from_user.id)
    if not user or user[0] < bet:
        return await message.answer("Не хватает на счету.")
    await _start_round(message, bet, state)


async def _start_round(target, bet: int, state: FSMContext) -> None:
    uid = target.from_user.id
    if uid in _GAMES:
        msg = "У тебя уже идёт раздача в Hi-Lo."
        if isinstance(target, types.CallbackQuery):
            return await target.answer(msg, show_alert=True)
        return await target.answer(msg)

    bet_effective = bet
    try:
        from Handlers.events import active_bet_discount
        disc = active_bet_discount("hilo")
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
            msg = "Не хватает баланса."
            if isinstance(target, types.CallbackQuery):
                return await target.answer(msg, show_alert=True)
            return await target.answer(msg)
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("hilo:bet")
        return

    rig = db_get_rig(uid)
    _GAMES[uid] = {
        "bet": bet,
        "current": _new_card(),
        "mult": 1.0,
        "streak": 0,
        "rig": rig,
    }

    body = _render(_GAMES[uid], "Угадай: следующая карта будет выше, ниже или такая же?")
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(body, reply_markup=_kb_play(_GAMES[uid]), parse_mode="HTML")
        except Exception:
            await target.message.answer(body, reply_markup=_kb_play(_GAMES[uid]), parse_mode="HTML")
    else:
        await target.answer(body, reply_markup=_kb_play(_GAMES[uid]), parse_mode="HTML")


from Handlers.bet_picker import register_start_handler as _bp_register
_bp_register("hilo", _start_round)


@router.callback_query(F.data == "hilo:cancel")
async def hilo_cancel(call: types.CallbackQuery):
    uid = call.from_user.id
    st = _GAMES.pop(uid, None)
    if st:
        # ставка уже списана — фиксируем как проигранную раздачу
        db_update_stats(uid, bet=st["bet"], win=0, deducted=True, source="hilo")
        db_record_game(uid, "hilo", st["bet"], 0)
    try:
        await call.message.edit_text("Раздача завершена.")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "hilo:cashout")
async def hilo_cashout(call: types.CallbackQuery):
    uid = call.from_user.id
    st = _GAMES.pop(uid, None)
    if not st:
        return await call.answer("Нет активной раздачи.", show_alert=True)
    payout = int(st["bet"] * st["mult"])
    new_balance = db_update_stats(uid, bet=st["bet"], win=payout, deducted=True, source="hilo")
    db_record_game(uid, "hilo", st["bet"], payout)
    body = (
        f"💰 Забрал на ×{st['mult']:.2f}\n"
        f"Серия: {st['streak']} · выплата: <b>+{payout:,}</b> 💎\n"
        f"Баланс: <b>{new_balance:,}</b> 💎"
    )
    try:
        await call.message.edit_text(body, parse_mode="HTML")
    except Exception:
        await call.message.answer(body, parse_mode="HTML")
    await call.answer()


@router.callback_query(F.data.startswith("hilo:guess:"))
async def hilo_guess(call: types.CallbackQuery):
    uid = call.from_user.id
    st = _GAMES.get(uid)
    if not st:
        return await call.answer("Нет активной раздачи.", show_alert=True)
    choice = call.data.split(":")[-1]
    if choice not in {"higher", "lower", "equal"}:
        return await call.answer()

    cur_rank = st["current"][0]
    step_mult = _step_multiplier(cur_rank, choice)
    if step_mult <= 0:
        return await call.answer("Этот вариант недоступен на этой карте.", show_alert=True)

    next_rank, next_suit = _next_card_rigged(cur_rank, choice, st["rig"])
    win = False
    if choice == "higher":
        win = next_rank > cur_rank
    elif choice == "lower":
        win = next_rank < cur_rank
    elif choice == "equal":
        win = next_rank == cur_rank

    if not win:
        _GAMES.pop(uid, None)
        db_update_stats(uid, bet=st["bet"], win=0, deducted=True, source="hilo")
        db_record_game(uid, "hilo", st["bet"], 0)
        body = (
            f"🃏 <b>Hi-Lo</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Было: <b>{_card_label(cur_rank, st['current'][1])}</b>\n"
            f"Стало: <b>{_card_label(next_rank, next_suit)}</b>\n"
            f"💀 Не угадал — ставка {st['bet']:,} 💎 сгорела."
        )
        try:
            await call.message.edit_text(body, parse_mode="HTML")
        except Exception:
            await call.message.answer(body, parse_mode="HTML")
        return await call.answer()

    st["mult"] = round(st["mult"] * step_mult, 2)
    st["streak"] += 1
    st["current"] = (next_rank, next_suit)

    body = _render(
        st,
        f"✅ Угадал! Карта стала <b>{_card_label(next_rank, next_suit)}</b>. "
        f"Жми «Забрать» или продолжай.",
    )
    try:
        await call.message.edit_text(body, reply_markup=_kb_play(st), parse_mode="HTML")
    except Exception:
        await call.message.answer(body, reply_markup=_kb_play(st), parse_mode="HTML")
    await call.answer()
