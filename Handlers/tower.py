"""Игра «Башня».

Поток: ``/tower`` → меню ставки → выбор сложности → подъём по этажам.

На каждом этаже несколько ячеек, одна или несколько из них «провалы».
Игрок выбирает ячейку: попал в безопасную — поднимается выше с
увеличенным множителем, можно забрать выигрыш в любой момент.
Попал в провал — ставка сгорает.

Учитывает:

* Подкрут ``rig_force`` (``win`` / ``lose`` / ``off``).
* Глобальные ивенты ``win_mult`` / ``bet_discount`` через
  ``Handlers.events``.
* Атомарное списание ставки (``BEGIN IMMEDIATE`` + проверка
  ``cursor.rowcount``), чтобы быстрое двойное нажатие не открывало
  два игровых поля одновременно.
"""
from __future__ import annotations

import logging
import random
from typing import Dict, List, Tuple

from aiogram import F, Router, types
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import conn, cursor, db_get_rig, db_get_user, db_record_game, db_update_stats
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()


class TowerState(StatesGroup):
    choosing_diff = State()
    playing = State()


# Конфиг сложностей: количество ячеек в ряду и количество ловушек.
# 8 этажей фиксировано — игрок поднимается до самого верха.
DIFFICULTIES: Dict[str, Dict] = {
    "easy":   {"label": "🟢 Лёгкая",  "cols": 4, "traps": 1, "edge": 0.97},
    "normal": {"label": "🟡 Обычная", "cols": 3, "traps": 1, "edge": 0.95},
    "hard":   {"label": "🔴 Сложная", "cols": 4, "traps": 2, "edge": 0.92},
    "extreme": {"label": "💀 Экстрим", "cols": 3, "traps": 2, "edge": 0.85},
}
LEVELS = 8

# Активные игры: user_id → состояние.
_GAMES: Dict[int, Dict] = {}


def _multiplier(diff: Dict, step: int) -> float:
    """Множитель на ``step``-м этаже (0..LEVELS).

    Расчёт честный: ``(cols / safe_cells)^step`` * edge.
    """
    cols = diff["cols"]
    safe = cols - diff["traps"]
    if step <= 0:
        return 1.0
    raw = (cols / safe) ** step
    return round(raw * diff["edge"], 2)


def _full_payouts(diff: Dict) -> List[float]:
    """Список множителей на каждом этаже (включая нулевой = 1.0)."""
    return [_multiplier(diff, i) for i in range(LEVELS + 1)]


def _format_progress(level: int, mult: float) -> str:
    bar = "▓" * level + "░" * (LEVELS - level)
    return f"[<code>{bar}</code>] этаж <b>{level}/{LEVELS}</b> · ×{mult:.2f}"


def _build_floor_kb(state: Dict) -> types.InlineKeyboardMarkup:
    diff = DIFFICULTIES[state["diff"]]
    cols = diff["cols"]
    kb = InlineKeyboardBuilder()
    if state["finished"]:
        # показываем все ячейки с подсветкой результата
        for row in range(LEVELS - 1, -1, -1):
            traps = state["traps_per_row"][row]
            chosen = state["chosen"].get(row)
            for c in range(cols):
                if chosen == c:
                    text = "💥" if c in traps else "✅"
                elif row > state["level"] - 1 and chosen is None:
                    text = "💣" if c in traps else "·"
                else:
                    text = "💣" if c in traps else "·"
                kb.button(text=text, callback_data="tw:noop")
        kb.adjust(*[cols] * LEVELS)
        return kb.as_markup()

    cur_row = state["level"]
    for c in range(cols):
        kb.button(text="❓", callback_data=f"tw:pick:{c}")
    kb.adjust(cols)
    next_mult = _multiplier(diff, cur_row + 1)
    cur_mult = _multiplier(diff, cur_row)
    kb.row(
        types.InlineKeyboardButton(
            text=f"💰 Забрать ×{cur_mult:.2f}",
            callback_data="tw:cashout",
        )
    )
    kb.row(
        types.InlineKeyboardButton(
            text=f"➡️ дальше → ×{next_mult:.2f}",
            callback_data="tw:noop",
        )
    )
    return kb.as_markup()


def _build_diff_kb(bet: int) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, diff in DIFFICULTIES.items():
        kb.button(
            text=f"{diff['label']} · ×{_multiplier(diff, LEVELS):.1f} макс",
            callback_data=f"tw:diff:{key}:{bet}",
        )
    kb.button(text="❌ Отмена", callback_data="tw:cancel")
    kb.adjust(1)
    return kb.as_markup()


# ─────────── команда ───────────


@router.message(Command("tower"))
async def tower_cmd(message: types.Message, command: CommandObject, state: FSMContext):
    if not await check_user(message):
        return
    args = (command.args or "").strip()
    if not args.isdigit():
        from Handlers.bet_picker import open_bet_picker
        return await open_bet_picker(message, "tower")
    bet = int(args)
    if bet < 100:
        return await message.answer("Минимальная ставка — 100 💎.")
    user = db_get_user(message.from_user.id)
    if not user or user[0] < bet:
        return await message.answer("Не хватает на счету.")
    if message.from_user.id in _GAMES:
        return await message.answer("У тебя уже идёт партия в башне.")
    await _enter_tower_diff(message, bet, state)


async def _enter_tower_diff(target, bet: int, state: FSMContext) -> None:
    await state.set_state(TowerState.choosing_diff)
    text = (
        f"🗼 <b>Башня</b>\n"
        f"Ставка: <b>{bet:,}</b> 💎\n"
        f"Выбери сложность."
    )
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=_build_diff_kb(bet), parse_mode="HTML")
        except Exception:
            await target.message.answer(text, reply_markup=_build_diff_kb(bet), parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=_build_diff_kb(bet), parse_mode="HTML")


from Handlers.bet_picker import register_start_handler as _bp_register
_bp_register("tower", _enter_tower_diff)


@router.callback_query(F.data == "tw:cancel")
async def tower_cancel(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    try:
        await call.message.edit_text("Отменено.")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("tw:diff:"))
async def tower_pick_diff(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    parts = call.data.split(":")
    if len(parts) != 4:
        return
    diff_key, bet_str = parts[2], parts[3]
    if diff_key not in DIFFICULTIES:
        return
    try:
        bet = int(bet_str)
    except ValueError:
        return
    uid = call.from_user.id
    if uid in _GAMES:
        return await call.message.answer("⚠️ Партия уже идёт.")

    # Скидка от ивентов на ставки
    bet_effective = bet
    try:
        from Handlers.events import active_bet_discount
        disc = active_bet_discount("tower")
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
            return await call.message.answer("❌ Не хватает баланса.")
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("tower:bet")
        return await call.message.answer("❌ Не удалось списать ставку.")

    diff = DIFFICULTIES[diff_key]
    traps_per_row = [
        random.sample(range(diff["cols"]), diff["traps"]) for _ in range(LEVELS)
    ]

    rig = db_get_rig(uid)
    if rig == "win":
        traps_per_row = _force_safe_path(diff)
    elif rig == "lose":
        traps_per_row = _force_lose_path(diff)

    _GAMES[uid] = {
        "bet": bet,
        "bet_effective": bet_effective,
        "diff": diff_key,
        "level": 0,
        "chosen": {},
        "traps_per_row": traps_per_row,
        "finished": False,
        "rig": rig,
    }
    await state.set_state(TowerState.playing)
    await _render_state(call, _GAMES[uid])


def _force_safe_path(diff: Dict) -> List[List[int]]:
    """Подкрут «всегда победа»: ловушки расставлены так, чтобы первый кубик слева был безопасен."""
    rows = []
    for _ in range(LEVELS):
        traps = []
        candidates = list(range(1, diff["cols"]))
        random.shuffle(candidates)
        traps = candidates[: diff["traps"]]
        rows.append(traps)
    return rows


def _force_lose_path(diff: Dict) -> List[List[int]]:
    """Подкрут «всегда проигрыш»: каждая ячейка — ловушка."""
    return [list(range(diff["cols"])) for _ in range(LEVELS)]


async def _render_state(call: types.CallbackQuery, st: Dict) -> None:
    diff = DIFFICULTIES[st["diff"]]
    mult = _multiplier(diff, st["level"])
    body = (
        f"🗼 <b>БАШНЯ</b> · {diff['label']}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Ставка: <b>{st['bet']:,}</b> 💎\n"
        f"Текущий множитель: <b>×{mult:.2f}</b>\n"
        f"Если заберёшь сейчас — выигрыш {int(st['bet'] * mult):,} 💎.\n\n"
        f"{_format_progress(st['level'], mult)}"
    )
    try:
        await call.message.edit_text(
            body, reply_markup=_build_floor_kb(st), parse_mode="HTML"
        )
    except Exception:
        await call.message.answer(
            body, reply_markup=_build_floor_kb(st), parse_mode="HTML"
        )


@router.callback_query(F.data.startswith("tw:pick:"))
async def tower_pick(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    uid = call.from_user.id
    st = _GAMES.get(uid)
    if not st or st["finished"]:
        return await call.message.answer("Партия уже завершена.")
    try:
        choice = int(call.data.split(":")[2])
    except ValueError:
        return
    diff = DIFFICULTIES[st["diff"]]
    if not (0 <= choice < diff["cols"]):
        return
    row = st["level"]
    traps = st["traps_per_row"][row]
    st["chosen"][row] = choice

    if choice in traps:
        st["finished"] = True
        st["result"] = "lose"
        # ставка уже списана; обновим статистику
        try:
            db_update_stats(uid, st["bet_effective"], 0, deducted=True)
            db_record_game(uid, "tower", st["bet_effective"], 0)
        except Exception:
            logger.exception("tower:lose:stats")
        await _render_finish(call, st)
        _GAMES.pop(uid, None)
        await state.clear()
        return

    st["level"] += 1
    if st["level"] >= LEVELS:
        # дошёл до самого верха — автоматически забираем максимум
        await _cash_out(call, state, st, auto=True)
        return
    await _render_state(call, st)


@router.callback_query(F.data == "tw:cashout")
async def tower_cashout(call: types.CallbackQuery, state: FSMContext):
    await call.answer()
    uid = call.from_user.id
    st = _GAMES.get(uid)
    if not st or st["finished"]:
        return
    if st["level"] == 0:
        return await call.answer("Нужно подняться хотя бы на один этаж.", show_alert=True)
    await _cash_out(call, state, st, auto=False)


async def _cash_out(
    call: types.CallbackQuery, state: FSMContext, st: Dict, *, auto: bool
) -> None:
    diff = DIFFICULTIES[st["diff"]]
    mult = _multiplier(diff, st["level"])
    win = int(st["bet"] * mult)

    # Глобальный ивент-множитель уже применит db_update_stats; здесь только
    # засчитываем выигрыш.
    try:
        db_update_stats(call.from_user.id, st["bet_effective"], win, deducted=True)
        db_record_game(call.from_user.id, "tower", st["bet_effective"], win)
    except Exception:
        logger.exception("tower:cashout:stats")

    st["finished"] = True
    st["result"] = "win"
    st["win"] = win

    await _render_finish(call, st, auto=auto)
    _GAMES.pop(call.from_user.id, None)
    await state.clear()


async def _render_finish(
    call: types.CallbackQuery, st: Dict, *, auto: bool = False
) -> None:
    diff = DIFFICULTIES[st["diff"]]
    if st.get("result") == "win":
        mult = _multiplier(diff, st["level"])
        body = (
            f"🗼 <b>БАШНЯ — ВЫИГРЫШ</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"{'🏆 Вершина! ' if auto else ''}"
            f"Этаж <b>{st['level']}/{LEVELS}</b>, множитель ×{mult:.2f}.\n"
            f"К начислению: <b>{st['win']:,}</b> 💎."
        )
    else:
        body = (
            f"🗼 <b>БАШНЯ — ПРОВАЛ</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Дошёл до этажа <b>{st['level']}/{LEVELS}</b>.\n"
            f"Ставка <b>{st['bet']:,}</b> 💎 сгорела."
        )
    try:
        await call.message.edit_text(body, reply_markup=_build_floor_kb(st), parse_mode="HTML")
    except Exception:
        await call.message.answer(body, reply_markup=_build_floor_kb(st), parse_mode="HTML")


@router.callback_query(F.data == "tw:noop")
async def tower_noop(call: types.CallbackQuery):
    await call.answer()


# ─────────── команда статистики ───────────


@router.message(Command("tower_stats"))
async def tower_stats_cmd(message: types.Message):
    """Показывает таблицу множителей по сложностям."""
    lines = ["🗼 <b>Множители башни</b>", "━" * 18]
    for key, diff in DIFFICULTIES.items():
        payouts = _full_payouts(diff)
        steps = " → ".join(f"×{m:.2f}" for m in payouts[1:])
        lines.append(f"{diff['label']}: {steps}")
    await message.answer("\n".join(lines), parse_mode="HTML")


__all__: Tuple[str, ...] = ("router",)
