"""Команда ``/history`` — последние операции игрока: ставки, выплаты,
покупки, депозиты и активации промокодов.
"""
from __future__ import annotations

import time
from typing import Tuple

from aiogram import Router, types
from aiogram.filters import Command

from database import db_history
from Handlers.common import check_user

router = Router()


KIND_LABEL = {
    "game":        "🎰 Игра",
    "shop_buy":    "🛒 Магазин",
    "shop_sell":   "♻️ Возврат",
    "bonus":       "🎁 Бонус",
    "bank_open":   "💰 Депозит",
    "bank_claim":  "💵 Выплата",
    "promo":       "🎟 Промокод",
    "transfer":    "🔁 Перевод",
    "admin":       "🛠 Админ",
    "lottery":     "🎫 Лотерея",
    "wheel":       "🎁 Колесо",
    "scratch":     "🎟 Скретч",
    "mining":      "⛏ Майнинг",
    "duel":        "⚔ Дуэль",
}


def _format_row(row: Tuple[int, str, int, int, str], now: int) -> str:
    ts, kind, delta, balance_after, source = row
    delta = int(delta)
    delta_str = f"<b>{delta:+,}</b> 💎" if delta else "0 💎"
    label = KIND_LABEL.get(kind, kind)
    extra = f" · <i>{source}</i>" if source else ""
    age = now - int(ts)
    if age < 60:
        when = f"{age}с"
    elif age < 3600:
        when = f"{age // 60}м"
    elif age < 86400:
        when = f"{age // 3600}ч"
    else:
        when = f"{age // 86400}д"
    return f"<code>{when:>4}</code> {label}: {delta_str}{extra} → {balance_after:,}"


@router.message(Command("history"))
async def cmd_history(message: types.Message):
    if not await check_user(message):
        return
    rows = db_history(message.from_user.id, limit=30)
    if not rows:
        return await message.answer("📜 Выписка пуста — сыграй пару раундов.")
    now = int(time.time())
    body = "📜 <b>Последние операции</b>\n━━━━━━━━━━━━━━━━━━\n"
    body += "\n".join(_format_row(r, now) for r in rows)
    body += "\n━━━━━━━━━━━━━━━━━━\n<i>Показаны последние 30 событий.</i>"
    await message.answer(body, parse_mode="HTML")
