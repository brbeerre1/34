"""Универсальный инлайн-выбор ставки для всех игр.

Каждая игра при пустой команде вызывает ``open_bet_picker(message, game)``.
Меню само ведёт диалог: быстрые суммы, +/-, max/half, кнопка «▶ Играть».
По клику «Играть» хендлер игры получает финальную сумму через
``register_start_handler(game, callback)``.
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Awaitable, Callable, Dict, Optional

from aiogram import F, Router, types
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import db_get_user

router = Router()


# game → callback(call, bet, state) — вызывается при нажатии «▶ Играть».
StartFn = Callable[..., Awaitable[None]]
_starters: Dict[str, StartFn] = {}


def register_start_handler(game: str, fn: StartFn) -> None:
    _starters[game] = fn


@dataclass
class _Session:
    bet: int
    balance: int
    min_bet: int
    max_bet: int  # 0 = без потолка
    title: str
    subtitle: str


# (chat_id, message_id) → состояние меню (in-memory: при рестарте теряется,
# но игроку всё равно проще пересоздать меню).
_SESSIONS: Dict[tuple[int, int], _Session] = {}


GAMES_META: Dict[str, Dict] = {
    "slot":     {"title": "🎰 Слоты",            "min": 50,  "max": 1_000_000, "subtitle": "777 — джекпот, дайс берётся у Telegram."},
    "roulette": {"title": "🎡 Рулетка",          "min": 100, "max": 2_000_000, "subtitle": "Набирай ставки и крути колесо."},
    "mines":    {"title": "💣 Мины",             "min": 100, "max": 1_000_000, "subtitle": "Поле и количество бомб выберешь дальше."},
    "flip":     {"title": "🪙 Орёл/Решка",       "min": 10,  "max": 1_000_000, "subtitle": "Обычно ×1.9, рискованно ×5."},
    "chests":   {"title": "🎁 Сундуки",          "min": 100, "max": 1_000_000, "subtitle": "Пять сундуков, один с призом."},
    "crash":    {"title": "🚀 Краш",             "min": 100, "max": 1_000_000, "subtitle": "Множитель растёт — забери до взрыва."},
    "tower":    {"title": "🗼 Башня",            "min": 100, "max": 1_000_000, "subtitle": "Поднимайся выше — забирай больше."},
    "wheel":    {"title": "🎁 Колесо фортуны",   "min": 0,   "max": 0,         "subtitle": "Бесплатно раз в сутки, потом за токен."},
    "dice":     {"title": "🎲 Кости",            "min": 100, "max": 1_000_000, "subtitle": "Ваш кубик против бота."},
    "darts":    {"title": "🎯 Дартс",            "min": 100, "max": 1_000_000, "subtitle": "Бросок дротика против бота."},
    "football": {"title": "⚽ Пенальти",         "min": 100, "max": 1_000_000, "subtitle": "Серия пенальти против бота."},
    "basket":   {"title": "🏀 Баскетбол",        "min": 100, "max": 1_000_000, "subtitle": "Броски в кольцо против бота."},
    "scratch":  {"title": "🎟 Мгновенная лотерея", "min": 100, "max": 1_000_000, "subtitle": "Сотрёшь — увидишь множитель."},
    "plinko":   {"title": "🎯 Plinko",            "min": 100, "max": 1_000_000, "subtitle": "Шарик скачет по сетке. Чем дальше от центра — тем выше выплата."},
    "hilo":     {"title": "🃏 Hi-Lo",             "min": 100, "max": 1_000_000, "subtitle": "Угадай: следующая карта выше или ниже текущей."},
}


# Сетка быстрых добавок и сетов.
QUICK_ADD = [100, 500, 1_000, 5_000, 10_000, 50_000]
QUICK_SET = [1_000, 10_000, 100_000, 1_000_000]


def _kb(game: str, sess: _Session) -> types.InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    # быстрое добавление
    for v in QUICK_ADD:
        kb.button(text=f"+{_short(v)}", callback_data=f"bp:{game}:add:{v}")
    kb.adjust(3, 3)
    kb.row(
        types.InlineKeyboardButton(text="× 2", callback_data=f"bp:{game}:mul:2"),
        types.InlineKeyboardButton(text="½", callback_data=f"bp:{game}:mul:0"),
        types.InlineKeyboardButton(text="🗑", callback_data=f"bp:{game}:reset"),
    )
    kb.row(
        types.InlineKeyboardButton(text="½ от баланса", callback_data=f"bp:{game}:half"),
        types.InlineKeyboardButton(text="🆙 ALL-IN", callback_data=f"bp:{game}:max"),
    )
    kb.row(
        types.InlineKeyboardButton(
            text=f"▶ Играть ({_short(sess.bet)} 💎)",
            callback_data=f"bp:{game}:go",
        )
    )
    kb.row(types.InlineKeyboardButton(text="❌ Отмена", callback_data=f"bp:{game}:cancel"))
    return kb.as_markup()


def _short(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        return f"{n // 1000}k"
    return str(n)


def _render(sess: _Session, game: str) -> str:
    cap = (
        f"\nМакс. ставка: {sess.max_bet:,} 💎"
        if sess.max_bet > 0
        else ""
    )
    return (
        f"<b>{sess.title}</b>\n"
        f"<i>{sess.subtitle}</i>\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"Баланс: <b>{sess.balance:,}</b> 💎\n"
        f"Ставка: <b>{sess.bet:,}</b> 💎\n"
        f"Мин. ставка: {sess.min_bet:,} 💎"
        f"{cap}"
    )


async def open_bet_picker(message: types.Message, game: str) -> None:
    """Открывает универсальный пикер для указанной игры."""
    meta = GAMES_META.get(game)
    if meta is None:
        await message.answer("Неизвестная игра.")
        return
    user = db_get_user(message.from_user.id)
    if not user:
        await message.answer("❌ Профиль не найден. Жми /start.")
        return
    balance = int(user[0])
    no_limit = len(user) > 9 and user[9] == 777
    max_bet = 0 if no_limit else int(meta.get("max", 0) or 0)
    bet = max(meta["min"], min(balance, 1_000))
    sess = _Session(
        bet=bet,
        balance=balance,
        min_bet=int(meta["min"]),
        max_bet=max_bet,
        title=meta["title"],
        subtitle=meta["subtitle"],
    )
    sent = await message.answer(_render(sess, game), reply_markup=_kb(game, sess), parse_mode="HTML")
    _SESSIONS[(sent.chat.id, sent.message_id)] = sess


def _resolve(call: types.CallbackQuery) -> Optional[_Session]:
    return _SESSIONS.get((call.message.chat.id, call.message.message_id))


@router.callback_query(F.data.startswith("bp:"))
async def _bp_router(call: types.CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    if len(parts) < 3:
        return await call.answer()
    _, game, action, *rest = parts
    sess = _resolve(call)
    if sess is None:
        await call.answer("Меню устарело. Открой /" + game + " заново.", show_alert=True)
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    # обновляем баланс пользователя на каждом действии — иначе ALL-IN врёт
    user = db_get_user(call.from_user.id)
    if user:
        sess.balance = int(user[0])

    if action == "add" and rest:
        try:
            sess.bet = max(sess.min_bet, min(sess.balance, sess.bet + int(rest[0])))
        except ValueError:
            pass
    elif action == "mul" and rest:
        try:
            mult = int(rest[0])
            if mult == 2:
                sess.bet = min(sess.balance, sess.bet * 2)
            elif mult == 0:
                sess.bet = max(sess.min_bet, sess.bet // 2)
        except ValueError:
            pass
    elif action == "reset":
        sess.bet = sess.min_bet
    elif action == "half":
        sess.bet = max(sess.min_bet, min(sess.balance, sess.balance // 2))
    elif action == "max":
        sess.bet = max(sess.min_bet, sess.balance)
    elif action == "cancel":
        _SESSIONS.pop((call.message.chat.id, call.message.message_id), None)
        try:
            await call.message.edit_text("Отменено.")
        except Exception:
            pass
        return await call.answer()
    elif action == "go":
        if sess.bet < sess.min_bet:
            return await call.answer(f"Минимум {sess.min_bet:,} 💎", show_alert=True)
        if sess.bet > sess.balance:
            return await call.answer("Не хватает на счету.", show_alert=True)
        if sess.max_bet > 0 and sess.bet > sess.max_bet:
            return await call.answer(
                f"Максимум {sess.max_bet:,} 💎. Купи «Безлимит» в магазине, чтобы снять потолок.",
                show_alert=True,
            )
        starter = _starters.get(game)
        if starter is None:
            return await call.answer("Игра не подключена.", show_alert=True)
        _SESSIONS.pop((call.message.chat.id, call.message.message_id), None)
        await call.answer()
        try:
            sig = inspect.signature(starter)
            if len(sig.parameters) >= 3:
                await starter(call, sess.bet, state)
            else:
                await starter(call, sess.bet)
        except (TypeError, ValueError):
            await starter(call, sess.bet)
        return
    else:
        return await call.answer()

    if sess.max_bet > 0 and sess.bet > sess.max_bet:
        sess.bet = sess.max_bet
    if sess.bet > sess.balance:
        sess.bet = max(sess.min_bet, sess.balance)

    try:
        await call.message.edit_text(_render(sess, game), reply_markup=_kb(game, sess), parse_mode="HTML")
    except Exception:
        pass
    await call.answer()
