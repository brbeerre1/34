import logging
import random
import time

from aiogram import F, Router, types
from aiogram.filters import Command
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database import (
    ROLE_LABELS,
    conn,
    cursor,
    db_get_role,
    db_get_user,
)
from utils import safe_reply_message

logger = logging.getLogger(__name__)
router = Router()


async def check_user(message: types.Message):
    """Возвращает профиль игрока, или ``None``, если он забанен."""
    data = db_get_user(message.from_user.id)
    if data and data[2] == 1:
        await message.reply("🚫 Вы заблокированы администрацией.")
        return None
    return data

@router.message(Command("help", "qhelp"))
async def cmd_help(message: types.Message):
    if not await check_user(message): return
    
    help_text = (
        "📚 **СПРАВОЧНИК КОМАНД**\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "👤 **ОСНОВНОЕ:**\n"
        "• `/start` — Мой профиль и статистика\n"
        "• `/shop` — Магазин улучшений и бонусов\n"
        "• `/bonus` — Ежедневная награда\n"
        "• `/top` — Рейтинги и поигровые топы\n"
        "• `/info` — Описание правил игр\n"
        "• `/newid` — Установить уникальный ник\n"
        "• `/games` — Меню выбора игр\n\n"

        "🎰 **АЗАРТНЫЕ ИГРЫ:**\n"
        "• `/slot` — Слоты\n"
        "• `/roulette` — Европейская рулетка\n"
        "• `/mines` — Сапёр\n"
        "• `/flip` — Орёл или решка\n"
        "• `/chests` — Сундуки удачи\n"
        "• `/crash` — Краш\n"
        "• `/wheel` — Колесо фортуны\n"
        "• `/tower` — Башня\n"
        "• `/lottery` — Лотерейный центр\n"
        "• `/scratch` — Мгновенная лотерея\n\n"

        "🌐 **ОНЛАЙН-ДУЭЛИ 1×1:**\n"
        "• `/online` — Дуэли с другими игроками (все режимы)\n"
        "• `/dice` — Кости против бота\n"
        "• `/darts` — Дартс против бота\n"
        "• `/football` — Серия пенальти\n"
        "• `/basket` — Броски в кольцо\n\n"

        "🎯 **НОВЫЕ ИГРЫ:**\n"
        "• `/plinko` — Шарик по сетке колышков\n"
        "• `/hilo` — Угадай: выше или ниже\n\n"

        "💰 **ЭКОНОМИКА:**\n"
        "• `/bank` — Депозиты на 24/72/168 ч\n"
        "• `/history` — Последние 30 операций\n"
        "• `/promo` — Активировать или создать промокод\n\n"

        "🧭 **СОЦИАЛЬНОЕ:**\n"
        "• `/clan` — Кланы, роли, общий банк, чат, теги, топ\n"
        "• `/ref` — Рефералка: личная ссылка и бонусы\n"
        "• `/rooms` — Чат-комнаты ставочников (до 10 человек)\n\n"

        "_Ставку выбираешь в меню после команды._"
    )
    await message.answer(help_text, parse_mode="Markdown")

def _render_profile(u: dict, user_id: int) -> str:

    profit = u['total_wins'] - u['total_bets']
    now = int(time.time())
    
    aura = "✨" if u.get('aura_active') == 1 else ""
    vip = "👑" if u['rigged_mode'] == 'vip' else ""
    tag = u.get('cosmetic_tag') or ""
    try:
        from Handlers.clans import clan_tag_for
        clan_tag = clan_tag_for(user_id)
        if clan_tag:
            tag = clan_tag
    except Exception:
        pass
    role_label = ROLE_LABELS.get(db_get_role(user_id), "")
    priv = (u.get('privilege') or 'none')
    priv_badge = {"bronze": "🥉 VIP-Bronze", "silver": "🥈 VIP-Silver", "gold": "🥇 VIP-Gold"}.get(priv, "")
    header_badges = " ".join(x for x in (role_label, priv_badge, tag) if x)

    if u['boost_end'] > now:
        boost_time = (u['boost_end'] - now) // 3600
        boost_status = f"🔥 x2 ({boost_time}ч)"
    else:
        boost_status = "💤"

    limit_text = "♾ Безлимит" if u['luck_end'] == 777 else "Standard (1M)"
    incognito_status = (
        "👁‍🗨 Скрыт" if u.get('incognito_mode') == 1 else "🌍 Публичный"
    )

    safe_lvl = u.get('safe_box_level', 0)
    safe_info = f"{safe_lvl} ур." if safe_lvl > 0 else "❌"

    lvl = u['games_played'] // 50
    progress = min(10, (u['games_played'] % 50) // 5)
    bar = "▰" * progress + "▱" * (10 - progress)

    inv_items = []
    if u.get('gold_ticket'): inv_items.append("🎟")
    if u.get('mine_shield'): inv_items.append(f"🛡x{u['mine_shield']}")
    if u.get('mine_scan'): inv_items.append(f"🔍x{u['mine_scan']}")
    if u.get('energy_drink'): inv_items.append(f"⚡x{u['energy_drink']}")
    if u.get('rerolls'): inv_items.append(f"🔄x{u['rerolls']}")
    
    inv_str = " | ".join(inv_items) if inv_items else "Пусто"

    pvp_wins = u.get('pvp_wins', 0)
    free_games_status = "🏆" if u.get('free_games_unlocked', 0) == 1 else "📊"
    pvp_status = f"{free_games_status} {pvp_wins}/50 побед" if pvp_wins < 50 else f"🏆 {pvp_wins} побед - ВИП!"

    badges_line = f"{header_badges}\n" if header_badges else ""
    return (
        f"{aura} **ЛИЧНЫЙ КАБИНЕТ** {vip}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"{badges_line}"
        f"👤 **Игрок:** `{u['custom_id'] or u['id']}`\n"
        f"🔢 **ID:** `{user_id}`\n"
        f"💳 **Баланс:** `{u['balance']:,}` 💎\n"
        f"🏆 **Уровень {lvl}:**\n"
        f"`[{bar}]` ({u['games_played']} игр)\n\n"
        f"📊 **СТАТИСТИКА:**\n"
        f"• Выигрыши: `{u['total_wins']:,}`\n"
        f"• Ставки: `{u['total_bets']:,}`\n"
        f"• Профит: `{profit:+,}`\n"
        f"• Буст: {boost_status}\n"
        f"• Лимит: `{limit_text}`\n"
        f"• Статус: `{incognito_status}`\n"
        f"• Сейф: `{safe_info}`\n"
        f"• Онлайн: `{pvp_status}`\n\n"
        f"🎒 **ИНВЕНТАРЬ:**\n"
        f"{inv_str}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"🎮 **Меню:** /games  |  🛒 **Магазин:** /shop"
    )


def _profile_text(user_id: int) -> str:
    db_get_user(user_id)
    cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
    row = cursor.fetchone()
    if not row:
        return "❌ Не удалось создать профиль. Попробуй ещё раз через минуту."
    columns = [description[0] for description in cursor.description]
    u = dict(zip(columns, row))
    return _render_profile(u, user_id)


@router.message(Command("start"))
async def cmd_start(message: types.Message):
    if not await check_user(message):
        return

    # Если это переход по реферальной ссылке — связываем и выдаём бонусы.
    try:
        from Handlers.referrals import handle_start_referral
        await handle_start_referral(message)
    except Exception:
        pass

    text = _profile_text(message.from_user.id)
    await safe_reply_message(message, text, parse_mode="Markdown")


@router.callback_query(F.data == "go:start")
async def cb_go_start(call: types.CallbackQuery):
    """Единая кнопка «🏠 В меню» из любых внутренних меню."""
    await call.answer()
    text = _profile_text(call.from_user.id)
    try:
        await call.message.edit_text(text, parse_mode="Markdown")
    except Exception:
        await call.message.answer(text, parse_mode="Markdown")

SHOP_CATALOG = {
    # Бусты и удача
    "boost_x2":     {"cat": "boosts", "price": 100_000,   "title": "🔥 X2 Буст 24ч",       "desc": "Все выигрыши удваиваются на 24 часа."},
    "boost_x3":     {"cat": "boosts", "price": 250_000,   "title": "⚡️ X3 Буст 3ч",        "desc": "Выигрыши утраиваются на 3 часа."},
    "clover":       {"cat": "boosts", "price": 500_000,   "title": "🍀 Клевер удачи",       "desc": "+5% к базовому шансу выигрыша (стакается, максимум 95%)."},
    "lucky_roll":   {"cat": "boosts", "price": 80_000,    "title": "🎯 Лаки-ролл +2%",      "desc": "+2% к шансу. Можно докупить до 5 штук (+10% суммарно)."},
    "no_limit":     {"cat": "boosts", "price": 500_000,   "title": "📈 Безлимит ставок",    "desc": "Снимает потолок ставки в 1 млн. Один раз."},

    # Инвентарь
    "mine_shield":  {"cat": "inv", "price": 50_000,   "title": "🛡 Саперный щит",       "desc": "Спасает один взрыв в /mines. До 10 шт."},
    "mine_scan":    {"cat": "inv", "price": 80_000,   "title": "🔍 Сканер мин",         "desc": "Подсвечивает одну мину в /mines. Пачка из 3. До 15 шт."},
    "dice_reroll":  {"cat": "inv", "price": 40_000,   "title": "🔄 Переброс кубика",    "desc": "Перекинуть результат в /dice и /darts. До 10 шт."},
    "bet_insure":   {"cat": "inv", "price": 150_000,  "title": "🃏 Страховка ставки",   "desc": "При проигрыше возвращает 50% ставки. До 10 шт."},
    "safe_box":     {"cat": "inv", "price": 400_000,  "title": "🏦 Сейф (уровень +1)",  "desc": "Защищает 20% баланса за уровень. До 5 уровней."},
    "gold_ticket":  {"cat": "inv", "price": 120_000,  "title": "🎟 Золотой билет",      "desc": "Утраивает джекпот, если выпал в лотерее. До 5 шт."},
    "energy_drink": {"cat": "inv", "price": 60_000,   "title": "⚡️ Энергетик",          "desc": "Сбрасывает КД на /bonus. До 10 шт."},
    "wheel_token":  {"cat": "inv", "price": 40_000,   "title": "🎡 Жетон колеса",       "desc": "Даёт один бесплатный спин на /wheel. До 10 шт."},
    "auto_collect": {"cat": "inv", "price": 300_000,  "title": "🤖 Автосбор 24ч",       "desc": "Раз в час авто-забирает доход на ферме 24 часа."},

    # Привилегии
    "vip_bronze":   {"cat": "priv", "price": 500_000,    "title": "🥉 VIP-BRONZE",   "desc": "Бейдж + +2% к кэшбэку на всех играх."},
    "vip_silver":   {"cat": "priv", "price": 2_500_000,  "title": "🥈 VIP-SILVER",   "desc": "Бейдж + +5% кэшбэк, повышает предел ежедневного бонуса."},
    "vip_gold":     {"cat": "priv", "price": 10_000_000, "title": "🥇 VIP-GOLD",     "desc": "Бейдж + +10% кэшбэк, ежедневный бонус x2, особый ник."},
    "vip":          {"cat": "priv", "price": 1_000_000,  "title": "💎 VIP-классик",   "desc": "Старый пожизненный VIP-бейдж без процентов."},
    "incognito":    {"cat": "priv", "price": 180_000,   "title": "🕵️ Режим невидимки",  "desc": "Прячет тебя из /top. Включается один раз."},

    # Косметика (теги)
    "tag_flame":    {"cat": "cosm", "price": 200_000,   "title": "🔥 Тег «Flame»",        "desc": "Декоративный тег у ника в /start."},
    "tag_diamond":  {"cat": "cosm", "price": 500_000,   "title": "💎 Тег «Diamond»",      "desc": "Декоративный тег у ника в /start."},
    "tag_shark":    {"cat": "cosm", "price": 1_500_000, "title": "🦈 Тег «Shark»",        "desc": "Для серьёзных катал."},
    "tag_star":     {"cat": "cosm", "price": 3_000_000, "title": "⭐ Тег «Star»",         "desc": "Светится ярче остальных."},
    "aura":         {"cat": "cosm", "price": 800_000,   "title": "✨ Аура",               "desc": "Включает префикс «✨» в профиле."},

    # Сюрпризы
    "lootbox":      {"cat": "fun", "price": 150_000,   "title": "🎁 Лут-бокс",          "desc": "Случайный приз: монеты, бусты или предметы."},
    "scratch_pack": {"cat": "fun", "price": 25_000,    "title": "🎟 Пачка скретчей x3",  "desc": "Три мгновенных скретч-билета по цене двух."},
    "starter_pack": {"cat": "fun", "price": 120_000,   "title": "🎒 Набор новичка",      "desc": "2 щита + 3 сканера + 2 скретча + 1 энергетик. Один раз."},
    "mystery_box":  {"cat": "fun", "price": 1_000_000, "title": "🕶 Тёмный ящик",        "desc": "Случайный приз от 100 000 до 3 000 000 💎."},
    "lotto_pack":   {"cat": "fun", "price": 5_000,     "title": "🎫 Лото-пак",           "desc": "3 часовых билета одним свёртком (дешевле, чем поштучно)."},
}

CATEGORY_LABELS = {
    "boosts": "🔥 Бусты",
    "inv":    "🎒 Инвентарь",
    "priv":   "👑 Привилегии",
    "cosm":   "🎨 Косметика",
    "fun":    "🎁 Сюрпризы",
}

PRIVILEGE_RANK = {"none": 0, "bronze": 1, "silver": 2, "gold": 3}
PRIVILEGE_LABEL = {"none": "—", "bronze": "🥉 Bronze", "silver": "🥈 Silver", "gold": "🥇 Gold"}

STACK_LIMITS = {
    "mine_shield": 10,
    "mine_scan": 15,
    "dice_reroll": 10,
    "bet_insure": 10,
    "safe_box": 5,
    "gold_ticket": 5,
    "energy_drink": 10,
    "scratch_pack": 20,
    "wheel_token": 10,
    "lucky_roll": 5,
}

ONE_TIME = {"tag_flame", "tag_diamond", "tag_shark", "tag_star", "aura", "starter_pack", "auto_collect"}
TAG_EMOJI = {
    "tag_flame": "🔥",
    "tag_diamond": "💎",
    "tag_shark": "🦈",
    "tag_star": "⭐",
}


def _render_shop(balance: int, cat: str | None = None) -> tuple[str, types.InlineKeyboardMarkup]:
    builder = InlineKeyboardBuilder()
    if cat is None:
        for key, label in CATEGORY_LABELS.items():
            builder.button(text=label, callback_data=f"shop:cat:{key}")
        builder.adjust(2, 2)
        text = (
            "🛒 <b>МАГАЗИН</b>\n"
            f"💳 Баланс: <b>{balance:,}</b> 💎\n\n"
            "Выбери раздел."
        )
        return text, builder.as_markup()

    for key, meta in SHOP_CATALOG.items():
        if meta["cat"] != cat:
            continue
        builder.button(
            text=f"{meta['title']} · {meta['price']:,} 💎",
            callback_data=f"buy:{key}",
        )
    builder.button(text="⬅️ К разделам", callback_data="shop:back")
    builder.adjust(1)
    text = (
        f"🛒 <b>{CATEGORY_LABELS.get(cat, 'Магазин')}</b>\n"
        f"💳 Баланс: <b>{balance:,}</b> 💎\n\n"
        "Нажми на предмет — покажу описание и предложу купить."
    )
    return text, builder.as_markup()


@router.message(Command("shop"))
@router.callback_query(F.data == "shop:back")
async def shop_cmd(event: types.Message | types.CallbackQuery):
    uid = event.from_user.id
    u = db_get_user(uid)
    if not u:
        if isinstance(event, types.CallbackQuery):
            return await event.answer("Не удалось загрузить профиль.", show_alert=True)
        return await event.answer("❌ Не удалось загрузить профиль.")
    text, markup = _render_shop(u[0])

    if isinstance(event, types.CallbackQuery):
        await event.answer()
        try:
            await event.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            await event.message.answer(text, reply_markup=markup, parse_mode="HTML")
    else:
        await event.answer(text, reply_markup=markup, parse_mode="HTML")


LOOTBOX_POOL = [
    ("coins",        20, (30_000, 80_000)),
    ("coins_big",     8, (150_000, 400_000)),
    ("jackpot",       1, (800_000, 1_500_000)),
    ("boost",         8, None),
    ("mine_shield",  12, None),
    ("mine_scan",    10, None),
    ("energy",       12, None),
    ("reroll",       10, None),
    ("insure",        8, None),
    ("gold_ticket",   6, None),
    ("scratch",       5, None),
]

BONUS_POOL = [
    ("coins",        35, (3_000, 7_000)),
    ("coins_mid",    20, (10_000, 25_000)),
    ("coins_big",     8, (40_000, 90_000)),
    ("jackpot",       2, (200_000, 600_000)),
    ("boost",         6, None),
    ("mine_shield",  10, None),
    ("energy",        8, None),
    ("scratch",       6, None),
    ("gold_ticket",   3, None),
    ("reroll",        2, None),
]


def _pick_weighted(pool):
    total = sum(w for _, w, _ in pool)
    roll = random.uniform(0, total)
    acc = 0
    for key, weight, rng in pool:
        acc += weight
        if roll <= acc:
            return key, rng
    return pool[-1][0], pool[-1][2]


def _award_prize(uid: int, key: str, rng) -> str:
    """Начисляет выигрыш из пула и возвращает текст приза."""
    if key in ("coins", "coins_mid", "coins_big", "jackpot"):
        amount = random.randint(*rng)
        cursor.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, uid))
        return f"💎 {amount:,} монет"
    if key == "boost":
        now = int(time.time())
        cursor.execute(
            "UPDATE users SET boost_end = MAX(COALESCE(boost_end, 0), ?) + 12 * 3600 "
            "WHERE id = ?",
            (now, uid),
        )
        return "🔥 Буст x2 на 12 часов"
    if key == "mine_shield":
        cursor.execute("UPDATE users SET mine_shield = COALESCE(mine_shield, 0) + 1 WHERE id = ?", (uid,))
        return "🛡 Саперный щит"
    if key == "mine_scan":
        cursor.execute("UPDATE users SET mine_scan = COALESCE(mine_scan, 0) + 2 WHERE id = ?", (uid,))
        return "🔍 2× Сканер мин"
    if key == "energy":
        cursor.execute("UPDATE users SET energy_drink = COALESCE(energy_drink, 0) + 1 WHERE id = ?", (uid,))
        return "⚡️ Энергетик"
    if key == "reroll":
        cursor.execute("UPDATE users SET rerolls = COALESCE(rerolls, 0) + 1 WHERE id = ?", (uid,))
        return "🔄 Переброс кубика"
    if key == "insure":
        cursor.execute("UPDATE users SET bet_insure = COALESCE(bet_insure, 0) + 1 WHERE id = ?", (uid,))
        return "🃏 Страховка ставки"
    if key == "gold_ticket":
        cursor.execute("UPDATE users SET gold_ticket = COALESCE(gold_ticket, 0) + 1 WHERE id = ?", (uid,))
        return "🎟 Золотой билет"
    if key == "scratch":
        cursor.execute("UPDATE users SET scratch_pack = COALESCE(scratch_pack, 0) + 1 WHERE id = ?", (uid,))
        return "🎟 Скретч-билет"
    return "пустой приз"


def _open_lootbox(uid: int) -> str:
    key, rng = _pick_weighted(LOOTBOX_POOL)
    return _award_prize(uid, key, rng)


@router.callback_query(F.data.startswith("shop:cat:"))
async def shop_category(call: types.CallbackQuery):
    await call.answer()
    cat = call.data.split(":")[2]
    if cat not in CATEGORY_LABELS:
        return
    u = db_get_user(call.from_user.id)
    if not u:
        return
    text, markup = _render_shop(u[0], cat=cat)
    try:
        await call.message.edit_text(text, reply_markup=markup, parse_mode="HTML")
    except Exception:
        await call.message.answer(text, reply_markup=markup, parse_mode="HTML")


@router.callback_query(F.data.startswith("buy:"))
async def buy_preview(call: types.CallbackQuery):
    await call.answer()
    item = call.data.split(":", 1)[1]
    meta = SHOP_CATALOG.get(item)
    if not meta:
        return await call.answer("❌ Такого предмета нет.", show_alert=True)

    uid = call.from_user.id
    u = db_get_user(uid)
    if not u:
        return await call.answer("Ошибка загрузки профиля.", show_alert=True)

    status_hint = _check_already_owns(item, uid)
    text = (
        f"<b>{meta['title']}</b>\n"
        f"Цена: <b>{meta['price']:,}</b> 💎\n\n"
        f"{meta['desc']}\n"
    )
    if status_hint:
        text += f"\n⚠️ {status_hint}"
    text += f"\n💳 Твой баланс: {u[0]:,} 💎"

    kb = InlineKeyboardBuilder()
    if not status_hint or status_hint.startswith("У тебя уже"):
        kb.button(text="💸 Купить", callback_data=f"confirm_buy:{item}")
    kb.button(text="⬅️ Назад", callback_data="shop:back")
    kb.adjust(1)
    try:
        await call.message.edit_text(text, reply_markup=kb.as_markup(), parse_mode="HTML")
    except Exception:
        await call.message.answer(text, reply_markup=kb.as_markup(), parse_mode="HTML")


def _check_already_owns(item: str, uid: int) -> str | None:
    """Вернёт предупреждение, если предмет уже нельзя покупать (или достигнут предел стэка)."""
    cursor.execute("SELECT * FROM users WHERE id = ?", (uid,))
    row = cursor.fetchone()
    if not row:
        return None
    cols = [d[0] for d in cursor.description]
    u = dict(zip(cols, row))

    if item == "vip" and u.get("rigged_mode") == "vip":
        return "У тебя уже VIP-статус — покупка заблокирована."
    if item == "no_limit" and u.get("luck_end") == 777:
        return "Безлимит уже активирован — покупка заблокирована."
    if item == "incognito" and u.get("incognito_mode") == 1:
        return "Режим невидимки уже включён — покупка заблокирована."
    if item == "aura" and u.get("aura_active") == 1:
        return "Аура уже активна — покупка заблокирована."
    if item in TAG_EMOJI and (u.get("cosmetic_tag") or "") == TAG_EMOJI[item]:
        return "Этот тег уже установлен."
    if item == "starter_pack" and u.get("starter_pack_used", 0) == 1:
        return "Набор новичка можно купить только один раз."
    if item == "auto_collect":
        if (u.get("auto_collect_end", 0) or 0) > int(time.time()):
            return "Автосбор ещё активен. Можно купить после истечения."
    if item in ("vip_bronze", "vip_silver", "vip_gold"):
        tier = item.split("_", 1)[1]
        current = u.get("privilege", "none") or "none"
        if PRIVILEGE_RANK.get(current, 0) >= PRIVILEGE_RANK[tier]:
            return f"У тебя уже {PRIVILEGE_LABEL[current]} — покупка заблокирована."
    if item == "boost_x2":
        now = int(time.time())
        boost_end = u.get("boost_end", 0) or 0
        if boost_end > now:
            left = (boost_end - now) // 3600
            return f"Буст ещё активен (~{left} ч). Можно купить ещё — таймер сбросится на 24 ч."

    limit = STACK_LIMITS.get(item)
    if limit is not None:
        have = u.get(item if item != "safe_box" else "safe_box_level", 0) or 0
        if have >= limit:
            return f"Достигнут лимит ({limit} шт.) — покупка недоступна."
    return None


def _apply_purchase(item: str, uid: int) -> tuple[bool, str]:
    """Атомарное списание баланса + эффект. Возвращает (успех, сообщение)."""
    meta = SHOP_CATALOG[item]
    price = meta["price"]

    blocker = _check_already_owns(item, uid)
    if blocker and not blocker.startswith("Буст ещё активен"):
        return False, f"⚠️ {blocker}"

    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ? AND balance >= ?",
            (price, uid, price),
        )
        if cursor.rowcount == 0:
            cursor.execute("ROLLBACK")
            return False, f"❌ Недостаточно средств. Нужно {price:,} 💎."

        if item == "boost_x2":
            boost_until = int(time.time()) + 24 * 3600
            cursor.execute(
                "UPDATE users SET boost_end = ?, boost_mult = 2 WHERE id = ?",
                (boost_until, uid),
            )
            msg = "🔥 Буст x2 активирован на 24 часа."
        elif item == "boost_x3":
            boost_until = int(time.time()) + 3 * 3600
            cursor.execute(
                "UPDATE users SET boost_end = ?, boost_mult = 3 WHERE id = ?",
                (boost_until, uid),
            )
            msg = "⚡️ Буст x3 активирован на 3 часа."
        elif item == "clover":
            cursor.execute("UPDATE users SET rig_prob = MIN(rig_prob + 5, 95) WHERE id = ?", (uid,))
            msg = "🍀 Клевер применён. Удача +5% (макс 95%)."
        elif item == "lucky_roll":
            cursor.execute("UPDATE users SET rig_prob = MIN(rig_prob + 2, 95) WHERE id = ?", (uid,))
            msg = "🎯 Лаки-ролл применён. Удача +2%."
        elif item == "vip":
            cursor.execute("UPDATE users SET rigged_mode = 'vip' WHERE id = ?", (uid,))
            msg = "💎 Тебе выдан VIP-статус."
        elif item == "no_limit":
            cursor.execute("UPDATE users SET luck_end = 777 WHERE id = ?", (uid,))
            msg = "📈 Безлимит ставок активирован."
        elif item == "mine_shield":
            cursor.execute("UPDATE users SET mine_shield = COALESCE(mine_shield, 0) + 1 WHERE id = ?", (uid,))
            msg = "🛡 Саперный щит добавлен в инвентарь."
        elif item == "mine_scan":
            cursor.execute("UPDATE users SET mine_scan = COALESCE(mine_scan, 0) + 3 WHERE id = ?", (uid,))
            msg = "🔍 В инвентарь добавлено 3 сканера мин."
        elif item == "dice_reroll":
            cursor.execute("UPDATE users SET rerolls = COALESCE(rerolls, 0) + 1 WHERE id = ?", (uid,))
            msg = "🔄 Переброс кубика добавлен."
        elif item == "bet_insure":
            cursor.execute("UPDATE users SET bet_insure = COALESCE(bet_insure, 0) + 1 WHERE id = ?", (uid,))
            msg = "🃏 Страховка ставки добавлена."
        elif item == "safe_box":
            cursor.execute(
                "UPDATE users SET safe_box_level = COALESCE(safe_box_level, 0) + 1 WHERE id = ?",
                (uid,),
            )
            msg = "🏦 Уровень сейфа повышен."
        elif item == "gold_ticket":
            cursor.execute("UPDATE users SET gold_ticket = COALESCE(gold_ticket, 0) + 1 WHERE id = ?", (uid,))
            msg = "🎟 Золотой билет добавлен."
        elif item == "energy_drink":
            cursor.execute("UPDATE users SET energy_drink = COALESCE(energy_drink, 0) + 1 WHERE id = ?", (uid,))
            msg = "⚡️ Энергетик добавлен."
        elif item == "incognito":
            cursor.execute("UPDATE users SET incognito_mode = 1 WHERE id = ?", (uid,))
            msg = "🕵️ Режим невидимки включён."
        elif item in ("vip_bronze", "vip_silver", "vip_gold"):
            tier = item.split("_", 1)[1]
            cursor.execute("UPDATE users SET privilege = ? WHERE id = ?", (tier, uid))
            msg = f"👑 Теперь у тебя {PRIVILEGE_LABEL[tier]}."
        elif item == "scratch_pack":
            cursor.execute(
                "UPDATE users SET scratch_pack = COALESCE(scratch_pack, 0) + 3 WHERE id = ?",
                (uid,),
            )
            msg = "🎟 В инвентарь добавлено 3 скретч-билета."
        elif item == "lootbox":
            prize_msg = _open_lootbox(uid)
            msg = f"🎁 Лут-бокс вскрыт: {prize_msg}"
        elif item == "wheel_token":
            cursor.execute("UPDATE users SET wheel_token = COALESCE(wheel_token, 0) + 1 WHERE id = ?", (uid,))
            msg = "🎡 Жетон колеса добавлен."
        elif item == "auto_collect":
            until = int(time.time()) + 24 * 3600
            cursor.execute("UPDATE users SET auto_collect_end = ? WHERE id = ?", (until, uid))
            msg = "🤖 Автосбор активен 24 часа. Доход будет сниматься автоматически."
        elif item in TAG_EMOJI:
            cursor.execute("UPDATE users SET cosmetic_tag = ? WHERE id = ?", (TAG_EMOJI[item], uid))
            msg = f"{TAG_EMOJI[item]} Тег установлен. Будет отображаться в профиле."
        elif item == "aura":
            cursor.execute("UPDATE users SET aura_active = 1 WHERE id = ?", (uid,))
            msg = "✨ Аура активирована — префикс появится в профиле."
        elif item == "starter_pack":
            cursor.execute(
                "UPDATE users SET "
                "mine_shield = COALESCE(mine_shield, 0) + 2, "
                "mine_scan = COALESCE(mine_scan, 0) + 3, "
                "scratch_pack = COALESCE(scratch_pack, 0) + 2, "
                "energy_drink = COALESCE(energy_drink, 0) + 1, "
                "starter_pack_used = 1 "
                "WHERE id = ?",
                (uid,),
            )
            msg = "🎒 Набор новичка выдан: 2 щита, 3 сканера, 2 скретча, 1 энергетик."
        elif item == "mystery_box":
            import random as _r
            amount = _r.randint(100_000, 3_000_000)
            cursor.execute("UPDATE users SET balance = balance + ? WHERE id = ?", (amount, uid))
            msg = f"🕶 Внутри оказалось: {amount:,} 💎."
        elif item == "lotto_pack":
            cursor.execute("UPDATE users SET lotto_pack = COALESCE(lotto_pack, 0) + 3 WHERE id = ?", (uid,))
            msg = "🎫 3 часовых лотерейных билета добавлены (см. /lottery)."
        else:
            cursor.execute("ROLLBACK")
            return False, "❌ Неизвестный предмет."

        conn.commit()
        return True, f"✅ {msg}"
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("shop: ошибка покупки %s", item)
        return False, "❌ Ошибка при покупке, попробуй ещё раз."


@router.callback_query(F.data.startswith("confirm_buy:"))
async def buy_confirm(call: types.CallbackQuery):
    await call.answer()
    item = call.data.split(":", 1)[1]
    if item not in SHOP_CATALOG:
        return await call.answer("❌ Неизвестный предмет.", show_alert=True)

    ok, msg = _apply_purchase(item, call.from_user.id)

    u = db_get_user(call.from_user.id)
    balance_line = f"\n💳 Баланс: {u[0]:,} 💎" if u else ""

    kb = InlineKeyboardBuilder()
    kb.button(text="⬅️ В магазин", callback_data="shop:back")
    kb.adjust(1)

    try:
        await call.message.edit_text(
            msg + balance_line, reply_markup=kb.as_markup(), parse_mode="HTML"
        )
    except Exception:
        await call.message.answer(msg + balance_line, reply_markup=kb.as_markup(), parse_mode="HTML")


@router.message(Command("bonus"))
async def get_bonus(message: types.Message):
    user_id = message.from_user.id
    now = int(time.time())
    cooldown = 86400

    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "SELECT last_bonus, energy_drink, privilege FROM users WHERE id = ?",
            (user_id,),
        )
        row = cursor.fetchone() or (0, 0, "none")
        last_bonus, drinks, privilege = row[0] or 0, row[1] or 0, row[2] or "none"

        if (now - last_bonus) < cooldown:
            cursor.execute("ROLLBACK")
            kb = InlineKeyboardBuilder()
            if drinks > 0:
                kb.button(text=f"⚡️ Выпить энергетик ({drinks})", callback_data="use:energy")
            remains = max(0, cooldown - (now - last_bonus)) // 3600
            return await message.answer(
                f"⏳ Ежедневный бонус ещё в КД. Осталось: ~{remains} ч.",
                reply_markup=kb.as_markup(),
            )

        pool = BONUS_POOL
        rolls = 2 if privilege == "gold" else 1
        prizes: list[str] = []
        for _ in range(rolls):
            key, rng = _pick_weighted(pool)
            prizes.append(_award_prize(user_id, key, rng))

        cursor.execute(
            "UPDATE users SET last_bonus = ? WHERE id = ?",
            (now, user_id),
        )
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("bonus: failed")
        return await message.answer("❌ Ошибка, попробуй ещё раз.")

    tier_badge = PRIVILEGE_LABEL.get(privilege, "—")
    await message.answer(
        "🎁 <b>Ежедневный бонус</b>\n"
        f"Привилегия: {tier_badge}\n\n"
        + "\n".join(f"• {p}" for p in prizes),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "use:energy")
async def use_energy_logic(call: types.CallbackQuery):
    user_id = call.from_user.id
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "UPDATE users SET energy_drink = energy_drink - 1, last_bonus = 0 "
            "WHERE id = ? AND COALESCE(energy_drink, 0) > 0",
            (user_id,),
        )
        if cursor.rowcount == 0:
            cursor.execute("ROLLBACK")
            return await call.answer("❌ Энергетики закончились!", show_alert=True)
        conn.commit()
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("use:energy failed")
        return await call.answer("Ошибка.", show_alert=True)

    await call.message.edit_text(
        "⚡️ Вы выпили энергетик! Теперь введите /bonus, чтобы получить бонус."
    )


@router.message(Command("newid"))
async def change_custom_id(message: types.Message):
    user_data = await check_user(message)
    if not user_data:
        return

    args = message.text.split()
    if len(args) < 2:
        return await message.reply("📝 Напишите имя: `/newid [Слово]`")

    new_name = args[1][:30]
    if new_name.isdigit():
        return await message.reply("❌ Имя не может состоять только из цифр.")

    price = 100_000
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT id FROM users WHERE custom_id = ?", (new_name,))
        if cursor.fetchone():
            cursor.execute("ROLLBACK")
            return await message.reply("❌ Этот ID уже занят!")
        cursor.execute(
            "UPDATE users SET custom_id = ?, balance = balance - ? "
            "WHERE id = ? AND balance >= ?",
            (new_name, price, message.from_user.id, price),
        )
        if cursor.rowcount == 0:
            cursor.execute("ROLLBACK")
            return await message.reply(f"❌ Недостаточно средств ({price:,} 💎).")
        conn.commit()
        await message.reply(f"✅ Твой новый публичный ID: `{new_name}`")
    except Exception:
        cursor.execute("ROLLBACK")
        logger.exception("newid: failed")
        await message.reply("❌ Ошибка при обновлении базы.")


@router.message(Command("games"))
async def games_list(message: types.Message):
    text = (
        "🎮 **ДОСТУПНЫЕ ИГРЫ:**\n\n"
        "🎰 `/slot` — Игровой автомат\n"
        "🎡 `/roulette` — Рулетка\n"
        "💣 `/mines` — Мины\n"
        "🪙 `/flip` — Монетка\n"
        "📦 `/chests` — Сундуки\n"
        "🎯 `/darts` — Дартс\n"
        "🎲 `/dice` — Кости\n"
        "🏀 `/basket` — Баскетбол\n"
        "⚽ `/football` — Пенальти\n"
        "🌐 `/online` — Онлайн-дуэли 1×1 (кости / дартс / рулетка / монетка)\n"
        "🚀 `/crash` — Краш\n"
        "🎫 `/lottery` — Лотерейный центр\n"
        "🎟 `/scratch` — Мгновенная лотерея\n"
        "🎁 `/wheel` — Колесо фортуны\n"
        "🗼 `/tower` — Башня\n"
        "🎯 `/plinko` — Plinko (шарик по сетке)\n"
        "🃏 `/hilo` — Hi-Lo (выше / ниже)\n"
        "⛏️ `/mining` — Майнинг-симулятор\n\n"
        "💰 `/bank` — Депозиты под проценты\n"
        "🎟 `/promo` — Активация промокодов\n"
        "📜 `/history` — Последние операции\n\n"
        "_Ставка выбирается прямо в меню игры._"
    )
    await message.answer(text, parse_mode="Markdown")

