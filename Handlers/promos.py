"""Промокоды.

Владелец (роль ``owner``) создаёт промокоды на любую награду —
монеты, буст, золотой билет, скретч-пак, токен колеса. У игрока
вариант один: реф-промокод с фиксированным «приветственным»
пакетом, и только если выполнены пороги по выигрышам / балансу
или есть офицерская роль в клане.
"""
from __future__ import annotations

import logging
import random
import string
import time
from typing import Dict

from aiogram import F, Router, types
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    conn,
    cursor,
    db_get_role,
    db_promo_create,
    db_promo_list,
    db_promo_redeem,
    db_promo_user_can_create,
)
from Handlers.common import check_user

logger = logging.getLogger(__name__)
router = Router()


# Шаблоны наград, которые видит OWNER при создании промокода.
OWNER_KINDS: Dict[str, Dict] = {
    "money_50k":   {"label": "💰 50 000 💎",     "kind": "money",   "payload": "50000"},
    "money_250k":  {"label": "💰 250 000 💎",    "kind": "money",   "payload": "250000"},
    "money_1m":    {"label": "💰 1 000 000 💎",  "kind": "money",   "payload": "1000000"},
    "money_5m":    {"label": "💰 5 000 000 💎",  "kind": "money",   "payload": "5000000"},
    "boost_24":    {"label": "🚀 Буст ×2 на 24ч","kind": "boost",   "payload": "86400"},
    "boost_72":    {"label": "🚀 Буст ×2 на 72ч","kind": "boost",   "payload": "259200"},
    "gold_ticket": {"label": "🎟 Золотой билет", "kind": "gold_ticket", "payload": "1"},
    "scratch":     {"label": "🎟 Пак скретчей x5","kind": "scratch", "payload": "5"},
    "wheel_token": {"label": "🎁 Жетон колеса",  "kind": "wheel_token","payload": "1"},
    "lotto_pack":  {"label": "🎫 Лото-пак",      "kind": "lotto_pack","payload": "1"},
}

# Награда у реферального промокода игрока — фиксированно.
REF_PROMO = {"kind": "money", "payload": "10000", "label": "💰 10 000 💎"}

CODE_ALPHABET = string.ascii_uppercase + string.digits


def _gen_code(length: int = 8) -> str:
    return "".join(random.choices(CODE_ALPHABET, k=length))


class PromoState(StatesGroup):
    waiting_uses = State()
    waiting_code = State()


_PENDING: Dict[int, Dict] = {}  # user_id → {kind, payload, label}


def _root_kb(role: str) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🎯 Активировать", callback_data="pr:redeem")
    kb.button(text="➕ Создать промокод", callback_data="pr:new")
    kb.button(text="📋 Мои промокоды", callback_data="pr:mine")
    if role == "owner":
        kb.button(text="📜 Все промокоды", callback_data="pr:all")
    kb.button(text="❌ Закрыть", callback_data="pr:close")
    kb.adjust(2, 1, 1, 1)
    return kb.as_markup()


def _kinds_kb() -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for key, meta in OWNER_KINDS.items():
        kb.button(text=meta["label"], callback_data=f"pr:kind:{key}")
    kb.button(text="⬅ Назад", callback_data="pr:back")
    kb.adjust(2)
    return kb.as_markup()


@router.message(Command("promo"))
async def cmd_promo(message: types.Message, command: CommandObject):
    if not await check_user(message):
        return
    args = (command.args or "").strip()
    if args:
        # Быстрая активация: /promo CODE
        return await _redeem_code(message, args)
    role = db_get_role(message.from_user.id)
    body = (
        "🎟 <b>Промокоды</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Активировать — обменять код на награду.\n"
        "Создать — выпустить свой код для других игроков.\n"
        "У владельца есть полный набор типов награды; "
        "обычный игрок выпускает только реферальные коды."
    )
    await message.answer(body, reply_markup=_root_kb(role), parse_mode="HTML")


@router.callback_query(F.data == "pr:close")
async def pr_close(call: types.CallbackQuery):
    try:
        await call.message.edit_text("Закрыто.")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "pr:back")
async def pr_back(call: types.CallbackQuery, state: FSMContext):
    await state.clear()
    _PENDING.pop(call.from_user.id, None)
    role = db_get_role(call.from_user.id)
    body = "🎟 <b>Промокоды</b>\n━━━━━━━━━━━━━━━━━━"
    try:
        await call.message.edit_text(body, reply_markup=_root_kb(role), parse_mode="HTML")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "pr:redeem")
async def pr_redeem(call: types.CallbackQuery, state: FSMContext):
    await state.set_state(PromoState.waiting_code)
    body = "🎯 Пришли код одним сообщением (буквы и цифры)."
    try:
        await call.message.edit_text(body)
    except Exception:
        await call.message.answer(body)
    await call.answer()


@router.message(PromoState.waiting_code)
async def pr_redeem_input(message: types.Message, state: FSMContext):
    await state.clear()
    code = (message.text or "").strip()
    await _redeem_code(message, code)


async def _redeem_code(message: types.Message, code: str) -> None:
    code = (code or "").strip().upper()
    if not code:
        return await message.answer("Промокод пуст.")
    ok, kind, payload, msg = db_promo_redeem(code, message.from_user.id)
    if not ok:
        return await message.answer(f"❌ {msg}")
    desc = await _apply_reward(message.from_user.id, kind, payload)
    await message.answer(f"✅ Промокод <code>{code}</code> применён.\nНаграда: {desc}", parse_mode="HTML")


async def _apply_reward(user_id: int, kind: str, payload: str) -> str:
    """Начисляет награду по промокоду и возвращает человекочитаемое описание."""
    try:
        if kind == "money":
            amount = int(payload)
            cursor.execute(
                "UPDATE users SET balance = balance + ? WHERE id = ?",
                (amount, user_id),
            )
            cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
            bal = int(cursor.fetchone()[0])
            cursor.execute(
                "INSERT INTO tx_history (user_id, ts, kind, delta, balance_after, source) "
                "VALUES (?, strftime('%s','now'), 'promo', ?, ?, 'money')",
                (user_id, amount, bal),
            )
            conn.commit()
            return f"💰 +{amount:,} 💎"
        if kind == "boost":
            seconds = int(payload)
            now = int(time.time())
            cursor.execute(
                "UPDATE users SET boost_end = MAX(COALESCE(boost_end, 0), ?) + ? WHERE id = ?",
                (now, seconds, user_id),
            )
            conn.commit()
            return f"🚀 буст ×2 на {seconds // 3600}ч"
        if kind == "gold_ticket":
            n = int(payload)
            cursor.execute(
                "UPDATE users SET gold_ticket = COALESCE(gold_ticket,0) + ? WHERE id = ?",
                (n, user_id),
            )
            conn.commit()
            return f"🎟 золотой билет ×{n}"
        if kind == "scratch":
            n = int(payload)
            cursor.execute(
                "UPDATE users SET scratch_pack = COALESCE(scratch_pack,0) + ? WHERE id = ?",
                (n, user_id),
            )
            conn.commit()
            return f"🎟 скретчей ×{n}"
        if kind == "wheel_token":
            n = int(payload)
            cursor.execute(
                "UPDATE users SET wheel_token = COALESCE(wheel_token,0) + ? WHERE id = ?",
                (n, user_id),
            )
            conn.commit()
            return f"🎁 жетон колеса ×{n}"
        if kind == "lotto_pack":
            n = int(payload)
            cursor.execute(
                "UPDATE users SET lotto_pack = COALESCE(lotto_pack,0) + ? WHERE id = ?",
                (n, user_id),
            )
            conn.commit()
            return f"🎫 лото-пак ×{n}"
    except Exception:
        logger.exception("apply_reward")
    return "награда выдана"


@router.callback_query(F.data == "pr:new")
async def pr_new(call: types.CallbackQuery):
    role = db_get_role(call.from_user.id)
    if role == "owner":
        body = (
            "➕ <b>Создание промокода</b>\n"
            "Выбери, что внутри:"
        )
        try:
            await call.message.edit_text(body, reply_markup=_kinds_kb(), parse_mode="HTML")
        except Exception:
            pass
        return await call.answer()
    can, msg = db_promo_user_can_create(call.from_user.id)
    if not can:
        return await call.answer(msg, show_alert=True)
    # Игроку — фиксированный реф-промокод на одну активацию.
    code = _gen_code(8)
    while True:
        if db_promo_create(
            code=code,
            creator_id=call.from_user.id,
            kind=REF_PROMO["kind"],
            payload=REF_PROMO["payload"],
            scope="user",
            max_uses=1,
        ):
            break
        code = _gen_code(8)
    body = (
        f"🎟 Реф-промокод создан.\n"
        f"Код: <code>{code}</code>\n"
        f"Награда: {REF_PROMO['label']}\n"
        f"Активаций: 1.\n"
        f"Передай его другу — активирует через /promo."
    )
    try:
        await call.message.edit_text(body, parse_mode="HTML")
    except Exception:
        await call.message.answer(body, parse_mode="HTML")
    await call.answer()


@router.callback_query(F.data.startswith("pr:kind:"))
async def pr_kind(call: types.CallbackQuery, state: FSMContext):
    if db_get_role(call.from_user.id) != "owner":
        return await call.answer("Только для владельца.", show_alert=True)
    key = call.data.split(":")[-1]
    meta = OWNER_KINDS.get(key)
    if not meta:
        return await call.answer()
    _PENDING[call.from_user.id] = {
        "kind": meta["kind"],
        "payload": meta["payload"],
        "label": meta["label"],
    }
    await state.set_state(PromoState.waiting_uses)
    body = (
        f"Награда: <b>{meta['label']}</b>\n"
        "Сколько активаций? Ответь числом в чат (1–100000)."
    )
    try:
        await call.message.edit_text(body, parse_mode="HTML")
    except Exception:
        await call.message.answer(body, parse_mode="HTML")
    await call.answer()


@router.message(PromoState.waiting_uses)
async def pr_uses(message: types.Message, state: FSMContext):
    if db_get_role(message.from_user.id) != "owner":
        await state.clear()
        return
    text = (message.text or "").strip()
    if not text.isdigit():
        return await message.answer("Введи число активаций.")
    uses = int(text)
    if uses < 1 or uses > 100000:
        return await message.answer("Допустимо 1–100000.")
    pending = _PENDING.pop(message.from_user.id, None)
    if not pending:
        await state.clear()
        return await message.answer("Контекст потерян. Открой /promo заново.")
    await state.clear()

    code = _gen_code(10)
    for _ in range(20):
        if db_promo_create(
            code=code,
            creator_id=message.from_user.id,
            kind=pending["kind"],
            payload=pending["payload"],
            scope="owner",
            max_uses=uses,
        ):
            break
        code = _gen_code(10)
    else:
        return await message.answer("Не удалось сгенерировать уникальный код.")

    await message.answer(
        f"🎟 Промокод создан.\n"
        f"Код: <code>{code}</code>\n"
        f"Награда: {pending['label']}\n"
        f"Активаций: {uses}.",
        parse_mode="HTML",
    )


def _format_promos(rows) -> str:
    if not rows:
        return "Промокодов нет."
    lines = []
    for code, creator_id, kind, payload, scope, uses_left, max_uses, expires_at in rows:
        scope_lbl = {"owner": "👑", "user": "👥", "ref": "🔗"}.get(scope, "?")
        exp = ""
        if expires_at:
            exp = f" · до {time.strftime('%d.%m %H:%M', time.localtime(int(expires_at)))}"
        lines.append(
            f"{scope_lbl} <code>{code}</code> · {kind}={payload} · "
            f"{uses_left}/{max_uses}{exp}"
        )
    return "\n".join(lines)


@router.callback_query(F.data == "pr:mine")
async def pr_mine(call: types.CallbackQuery):
    rows = db_promo_list(creator_id=call.from_user.id, limit=30)
    body = "📋 <b>Мои промокоды</b>\n━━━━━━━━━━━━━━━━━━\n" + _format_promos(rows)
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅ Назад", callback_data="pr:back")
    try:
        await call.message.edit_text(body, reply_markup=kb.as_markup(), parse_mode="HTML")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "pr:all")
async def pr_all(call: types.CallbackQuery):
    if db_get_role(call.from_user.id) != "owner":
        return await call.answer("Только для владельца.", show_alert=True)
    rows = db_promo_list(creator_id=None, limit=50)
    body = "📜 <b>Все промокоды</b>\n━━━━━━━━━━━━━━━━━━\n" + _format_promos(rows)
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅ Назад", callback_data="pr:back")
    try:
        await call.message.edit_text(body, reply_markup=kb.as_markup(), parse_mode="HTML")
    except Exception:
        pass
    await call.answer()
