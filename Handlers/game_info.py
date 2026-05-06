"""Описания игр (`/info <game>`) и поигровые топы (`/top <game>`).

Тексты — короткие и человеческие, без ИИ-стиля. Если игроку нужна
полная справка по командам — есть `/help`.
"""
from __future__ import annotations

from typing import Dict, List

from aiogram import Router, types
from aiogram.filters import Command, CommandObject

from database import db_top_for_game

router = Router()


GAME_DOCS: Dict[str, Dict[str, str]] = {
    "slot": {
        "title": "🎰 Слоты",
        "rules": (
            "Крутишь барабан — Telegram сам выдаёт результат, бот не подкручивает.\n"
            "Выплаты: 777 ×77, три лимона ×30, три вишни ×20, три шоколадки ×10,\n"
            "две семёрки ×5, два лимона ×2."
        ),
    },
    "roulette": {
        "title": "🎡 Рулетка",
        "rules": (
            "Европейская рулетка. Можно набрать до 8 ставок одновременно:\n"
            "красное/чёрное (×2), чёт/нечет (×2), 1–18 / 19–36 (×2),\n"
            "дюжины 1-12 / 13-24 / 25-36 (×3), прямая ставка на число (×36).\n"
            "Ноль выпадает 1/37 — все внешние ставки сгорают."
        ),
    },
    "mines": {
        "title": "💣 Мины",
        "rules": (
            "Сапёр. Выбираешь размер поля (5×5…8×8) и количество мин.\n"
            "Открываешь ячейки — копится множитель. В любой момент можно\n"
            "забрать выигрыш. Подрыв — ставка сгорает. Щит и сканер из магазина."
        ),
    },
    "flip": {
        "title": "🪙 Орёл/Решка",
        "rules": (
            "Простая монетка. Угадал сторону — ×1.9. Режим «Множитель» — ×5\n"
            "при удаче (50/50, без помощи бота)."
        ),
    },
    "chests": {
        "title": "🎁 Сундуки",
        "rules": (
            "Перед тобой 5 сундуков: один пустой, остальные с разными\n"
            "выплатами. Сначала открываешь — потом решаешь, забирать или\n"
            "пробовать другой."
        ),
    },
    "crash": {
        "title": "🚀 Краш",
        "rules": (
            "Множитель растёт от ×1 — забирай раньше, чем взорвётся.\n"
            "Чем дольше держишь, тем выше риск. Авто-кэшаут можно поставить\n"
            "в меню."
        ),
    },
    "tower": {
        "title": "🗼 Башня",
        "rules": (
            "Поднимайся по 8 этажам. На каждом — несколько ячеек, одна или\n"
            "несколько с провалами. Сложности задают ширину ряда и число ловушек.\n"
            "Можно забрать выигрыш на любом этаже."
        ),
    },
    "wheel": {
        "title": "🎁 Колесо фортуны",
        "rules": (
            "Раз в сутки бесплатно. Дальше — за жетон (магазин) или\n"
            "5000 💎 со счёта. Шанс на джекпот, бусты и предметы."
        ),
    },
    "dice": {
        "title": "🎲 Кости",
        "rules": "Ваш кубик против бота. Выше число — победа. Ничья возвращает ставку.",
    },
    "darts": {
        "title": "🎯 Дартс",
        "rules": "Один бросок против бота. Бычий глаз ×3 к выплате.",
    },
    "football": {
        "title": "⚽ Пенальти",
        "rules": "Серия из 5 пенальти. У кого больше попаданий — победил.",
    },
    "basket": {
        "title": "🏀 Баскетбол",
        "rules": "Серия из 5 бросков. Кольцо засчитывает только чистое попадание.",
    },
    "scratch": {
        "title": "🎟 Мгновенная лотерея",
        "rules": (
            "Купил билет — сразу видишь результат. Множители: 0 (промах), ×0.5,\n"
            "×1.5, ×2, ×5, ×10, ×100 (редко)."
        ),
    },
    "lottery": {
        "title": "🎫 Лотерейный центр",
        "rules": (
            "Часовая (4 из 40), недельная (5 из 45), мега (6 из 50). Покупаешь билет,\n"
            "ждёшь тираж, по совпадениям получаешь приз. Использованные билеты\n"
            "лежат в корзине."
        ),
    },
    "online": {
        "title": "🌐 Онлайн-дуэли",
        "rules": (
            "1×1 с другим игроком: кости / дартс / монетка / рулетка.\n"
            "Создаёшь заявку — оппонент присоединяется."
        ),
    },
    "mining": {
        "title": "⛏️ Майнинг",
        "rules": (
            "Покупаешь устройства, расширяешь ферму, продаёшь хешрейт за 💎.\n"
            "Доступны рынок (продажа другим игрокам, 5% комиссии) и крафты."
        ),
    },
    "plinko": {
        "title": "🎯 Plinko",
        "rules": (
            "Шарик падает через 12 рядов колышков и попадает в одну из 13 ячеек.\n"
            "Уровни риска: low / medium / high. Чем выше риск — тем больше\n"
            "крайних ячеек и сильнее провал в центре. Максимальные выплаты:\n"
            "low ×3, medium ×13, high ×60."
        ),
    },
    "hilo": {
        "title": "🃏 Hi-Lo",
        "rules": (
            "Перед тобой карта 1–13. Угадай, следующая выше или ниже.\n"
            "Множитель за угадывание = шанс_проигрыша / шанс_выигрыша × 0.97.\n"
            "Серия — множители перемножаются. Можно забрать в любой момент.\n"
            "Вариант «равно» отдельно — ×12.6."
        ),
    },
}


def _doc_text(game: str) -> str:
    doc = GAME_DOCS.get(game)
    if not doc:
        return "Неизвестная игра. Список: " + ", ".join(sorted(GAME_DOCS))
    return f"<b>{doc['title']}</b>\n━━━━━━━━━━━━━━━━━━\n{doc['rules']}"


@router.message(Command("info"))
async def info_cmd(message: types.Message, command: CommandObject):
    arg = (command.args or "").strip().lower()
    if not arg:
        names = ", ".join(sorted(GAME_DOCS))
        await message.answer(
            "📖 <b>Справочник игр</b>\n"
            f"Использование: <code>/info &lt;игра&gt;</code>\n"
            f"Доступно: <i>{names}</i>",
            parse_mode="HTML",
        )
        return
    await message.answer(_doc_text(arg), parse_mode="HTML")


def _render_top(game: str, rows: List) -> str:
    doc = GAME_DOCS.get(game, {"title": game})
    if not rows:
        return f"🏆 <b>Топ — {doc['title']}</b>\nПока пусто. Сыграйте раунд!"
    lines = [f"🏆 <b>Топ — {doc['title']}</b>", "━" * 18]
    medals = ["🥇", "🥈", "🥉"]
    for i, row in enumerate(rows):
        user_id, plays, wins, total_bet, total_win, biggest = row
        medal = medals[i] if i < 3 else f"{i + 1}."
        lines.append(
            f"{medal} <code>{user_id}</code> · ⚔ {plays} · 💰 {total_win:,} 💎 · max +{biggest:,}"
        )
    return "\n".join(lines)


@router.message(Command("top"))
async def top_cmd(message: types.Message, command: CommandObject):
    arg = (command.args or "").strip().lower()
    if not arg:
        names = ", ".join(sorted(GAME_DOCS))
        await message.answer(
            "🏆 <b>Топы</b>\n"
            f"Использование: <code>/top &lt;игра&gt;</code>\n"
            f"Доступно: <i>{names}</i>",
            parse_mode="HTML",
        )
        return
    if arg not in GAME_DOCS:
        return await message.answer(f"Игра не найдена: {arg}")
    rows = db_top_for_game(arg, by="total_win", limit=10)
    await message.answer(_render_top(arg, rows), parse_mode="HTML")


@router.message(Command("rich"))
async def top_richest(message: types.Message):
    """Топ по самому большому единичному выигрышу через все игры."""
    from database import cursor as _c
    _c.execute(
        """
        SELECT user_id, game, biggest_win
        FROM game_stats
        WHERE biggest_win > 0
        ORDER BY biggest_win DESC
        LIMIT 10
        """
    )
    rows = list(_c.fetchall())
    if not rows:
        return await message.answer("Пока никто не сорвал куша.")
    lines = ["💎 <b>Самые большие выигрыши</b>", "━" * 18]
    medals = ["🥇", "🥈", "🥉"]
    for i, (uid, game, big) in enumerate(rows):
        m = medals[i] if i < 3 else f"{i + 1}."
        title = GAME_DOCS.get(game, {"title": game})["title"]
        lines.append(f"{m} <code>{uid}</code> · {title} · +{big:,} 💎")
    await message.answer("\n".join(lines), parse_mode="HTML")
