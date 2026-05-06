"""Слой доступа к SQLite-базе казино-бота."""
import logging
import sqlite3
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DB_FILE = "casino_main.db"
conn = sqlite3.connect(DB_FILE, check_same_thread=False)
cursor = conn.cursor()


def init_tables() -> None:
    """Создаёт недостающие таблицы с дефолтными значениями."""
    try:
        # Таблица пользователей
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            balance INTEGER DEFAULT 5000,
            rig_prob INTEGER DEFAULT 50,
            banned INTEGER DEFAULT 0,
            total_bets INTEGER DEFAULT 0,
            total_wins INTEGER DEFAULT 0,
            games_played INTEGER DEFAULT 0,
            rigged_mode TEXT DEFAULT 'off',
            boost_end INTEGER DEFAULT 0,
            custom_id TEXT UNIQUE,
            luck_end INTEGER DEFAULT 0,
            last_bonus INTEGER DEFAULT 0
        )
        ''')

        # Таблица дневной статистики
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS daily_stats (
            user_id INTEGER PRIMARY KEY,
            profit INTEGER DEFAULT 0
        )
        ''')

        # История билетов для системных лотерей
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS lottery_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            lottery_type TEXT,
            buy_time INTEGER
        )
        ''')

        # Пользовательские лотереи
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS user_lotteries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            creator_id INTEGER,
            title TEXT,
            prize_pool INTEGER,
            ticket_price INTEGER,
            max_tickets INTEGER,
            sold_tickets INTEGER DEFAULT 0,
            end_time INTEGER,
            status TEXT DEFAULT 'active'
        )
        ''')

        # Билеты для пользовательских лотерей
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS user_lottery_tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lottery_id INTEGER,
            user_id INTEGER,
            FOREIGN KEY(lottery_id) REFERENCES user_lotteries(id)
        )
        ''')

        # Состояние часовой лотереи
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS hourly_state (
            draw_id INTEGER PRIMARY KEY AUTOINCREMENT,
            prize_pool INTEGER DEFAULT 100000
        )
        ''')

        cursor.execute("INSERT OR IGNORE INTO hourly_state (draw_id, prize_pool) VALUES (1, 100000)")

        # Состояние недельной лотереи
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS weekly_state (
            draw_id INTEGER PRIMARY KEY AUTOINCREMENT,
            prize_pool INTEGER DEFAULT 1000000,
            start_time INTEGER DEFAULT 0
        )
        ''')
        
        now = int(time.time())
        cursor.execute("INSERT OR IGNORE INTO weekly_state (draw_id, prize_pool, start_time) VALUES (1, 1000000, ?)", (now,))

        # Состояние МЕГА-лотереи (новая)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS mega_state (
            draw_id INTEGER PRIMARY KEY AUTOINCREMENT,
            prize_pool INTEGER DEFAULT 5000000,
            start_time INTEGER DEFAULT 0
        )
        ''')
        
        cursor.execute("INSERT OR IGNORE INTO mega_state (draw_id, prize_pool, start_time) VALUES (1, 5000000, ?)", (now,))

        # Таблица подкрутки
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS rig_table (
            user_id INTEGER,
            game TEXT,
            rig_type TEXT,
            status TEXT DEFAULT 'active',
            PRIMARY KEY (user_id, game)
        )
        ''')

        # Таблица майнинг ферм
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS mining_farms (
            user_id INTEGER PRIMARY KEY,
            total_hs REAL DEFAULT 0,
            total_watt INTEGER DEFAULT 0,
            last_collect INTEGER DEFAULT 0,
            slots INTEGER DEFAULT 3
        )
        ''')

        # Таблица устройств майнинга
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS mining_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            name TEXT,
            hs REAL,
            watt INTEGER,
            wear REAL DEFAULT 100.0
        )
        ''')

        # Таблица для игры MINES
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS mines_games (
            user_id INTEGER PRIMARY KEY,
            mines_pos TEXT,
            field_size INTEGER DEFAULT 5,
            bet INTEGER,
            status TEXT DEFAULT 'active'
        )
        ''')

        # Таблица для PvP игр
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS pvp_games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            creator_id INTEGER,
            joiner_id INTEGER,
            bet INTEGER,
            status TEXT DEFAULT 'waiting',
            winner_id INTEGER,
            created_at INTEGER,
            join_type TEXT DEFAULT 'paid',
            game_mode TEXT DEFAULT 'dice'
        )
        ''')

        # Рынок предметов майнинга
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS mining_market (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            seller_id INTEGER,
            item_id INTEGER,
            name TEXT,
            hs REAL,
            watt INTEGER,
            wear REAL,
            price INTEGER,
            status TEXT DEFAULT 'open',
            buyer_id INTEGER,
            created_at INTEGER
        )
        ''')

        # Таблица настроек бота (для тех. работ)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS bot_settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
        ''')

        # Поигровая статистика для отдельных топов.
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS game_stats (
            user_id INTEGER NOT NULL,
            game TEXT NOT NULL,
            plays INTEGER DEFAULT 0,
            wins INTEGER DEFAULT 0,
            total_bet INTEGER DEFAULT 0,
            total_win INTEGER DEFAULT 0,
            biggest_win INTEGER DEFAULT 0,
            last_played INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, game)
        )
        ''')
        # История операций (выписка для /history)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS tx_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            ts INTEGER NOT NULL,
            kind TEXT NOT NULL,
            delta INTEGER NOT NULL,
            balance_after INTEGER NOT NULL,
            source TEXT DEFAULT ''
        )
        ''')
        cursor.execute("CREATE INDEX IF NOT EXISTS ix_tx_user_ts ON tx_history(user_id, ts DESC)")

        # Банковские депозиты
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS bank_deposits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            amount INTEGER NOT NULL,
            term_hours INTEGER NOT NULL,
            rate_bp INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            ends_at INTEGER NOT NULL,
            claimed INTEGER DEFAULT 0
        )
        ''')

        # Промокоды
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS promo_codes (
            code TEXT PRIMARY KEY,
            creator_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            payload TEXT NOT NULL,
            scope TEXT NOT NULL,
            uses_left INTEGER NOT NULL,
            max_uses INTEGER NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER DEFAULT 0
        )
        ''')
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS promo_redemptions (
            code TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            ts INTEGER NOT NULL,
            PRIMARY KEY (code, user_id)
        )
        ''')

        # Чат-комнаты
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS chat_rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            creator_id INTEGER NOT NULL,
            min_bet INTEGER DEFAULT 0,
            max_members INTEGER DEFAULT 10,
            created_at INTEGER NOT NULL
        )
        ''')
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS chat_room_members (
            room_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            joined_at INTEGER NOT NULL,
            PRIMARY KEY (room_id, user_id)
        )
        ''')

        # Инициализируем тех. работы выключенными
        cursor.execute("INSERT OR IGNORE INTO bot_settings (key, value) VALUES ('maintenance_mode', '0')")

        conn.commit()
        logger.info("Все таблицы инициализированы")
    except Exception as e:
        logger.error("Ошибка при инициализации таблиц: %s", e)


def apply_migrations() -> None:
    """Добавляет новые колонки к существующим таблицам, без потери данных."""
    migrations = [
        ("mining_items", "lvl", "INTEGER DEFAULT 1"),
        ("mining_items", "upgrades", "TEXT DEFAULT ''"),
        ("mining_farms", "auto_repair", "INTEGER DEFAULT 0"),
        ("mining_farms", "auto_opt", "INTEGER DEFAULT 0"),
        ("mining_farms", "auto_collect", "INTEGER DEFAULT 0"),
        ("mining_farms", "overclock_shield", "INTEGER DEFAULT 0"),
        ("mining_farms", "silent_mode", "INTEGER DEFAULT 0"),
        ("mining_farms", "antihack", "INTEGER DEFAULT 0"),
        ("users", "mine_shield", "INTEGER DEFAULT 0"),
        ("users", "mine_scan", "INTEGER DEFAULT 0"),
        ("users", "rerolls", "INTEGER DEFAULT 0"),
        ("users", "has_cashback", "INTEGER DEFAULT 0"),
        ("users", "aura_active", "INTEGER DEFAULT 0"),
        ("users", "incognito_mode", "INTEGER DEFAULT 0"),
        ("users", "safe_box_level", "INTEGER DEFAULT 0"),
        ("users", "bet_insure", "INTEGER DEFAULT 0"),
        ("users", "energy_drink", "INTEGER DEFAULT 0"),
        ("users", "gold_ticket", "INTEGER DEFAULT 0"),
        ("pvp_games", "join_type", "TEXT DEFAULT 'paid'"),
        ("pvp_games", "game_mode", "TEXT DEFAULT 'dice'"),
        ("users", "pvp_wins", "INTEGER DEFAULT 0"),
        ("users", "free_games_unlocked", "INTEGER DEFAULT 0"),
        ("lottery_tickets", "numbers", "TEXT DEFAULT ''"),
        ("lottery_tickets", "draw_id", "INTEGER DEFAULT 0"),
        ("lottery_tickets", "status", "TEXT DEFAULT 'active'"),
        ("lottery_tickets", "win", "INTEGER DEFAULT 0"),
        ("hourly_state", "winning_numbers", "TEXT DEFAULT ''"),
        ("hourly_state", "drawn_at", "INTEGER DEFAULT 0"),
        ("weekly_state", "winning_numbers", "TEXT DEFAULT ''"),
        ("weekly_state", "drawn_at", "INTEGER DEFAULT 0"),
        ("mega_state", "winning_numbers", "TEXT DEFAULT ''"),
        ("mega_state", "drawn_at", "INTEGER DEFAULT 0"),
        ("users", "privilege", "TEXT DEFAULT 'none'"),
        ("users", "last_wheel", "INTEGER DEFAULT 0"),
        ("users", "scratch_pack", "INTEGER DEFAULT 0"),
        ("users", "rig_force", "TEXT DEFAULT 'off'"),
        ("users", "role", "TEXT DEFAULT 'player'"),
        ("users", "cosmetic_tag", "TEXT DEFAULT ''"),
        ("users", "wheel_token", "INTEGER DEFAULT 0"),
        ("users", "auto_collect_end", "INTEGER DEFAULT 0"),
        ("users", "boost_mult", "INTEGER DEFAULT 2"),
        ("users", "starter_pack_used", "INTEGER DEFAULT 0"),
        ("users", "lotto_pack", "INTEGER DEFAULT 0"),
        ("users", "priv_end", "INTEGER DEFAULT 0"),
    ]

    for table, column, definition in migrations:
        try:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            conn.commit()
            logger.info("Колонка %s добавлена в %s", column, table)
        except sqlite3.OperationalError as e:
            if "duplicate column name" in str(e):
                continue
            logger.error("Ошибка в таблице %s: %s", table, e)


def get_real_id(target: str) -> Optional[int]:
    """
    Получает реальный ID пользователя по числовому ID или custom_id.
    
    Args:
        target: Числовой ID или пользовательский ID
    
    Returns:
        ID пользователя или None
    """
    target = str(target).strip()

    if target.isdigit():
        cursor.execute("SELECT id FROM users WHERE id = ?", (int(target),))
        res = cursor.fetchone()
        if res:
            return res[0]

    cursor.execute("SELECT id FROM users WHERE custom_id = ?", (target,))
    res = cursor.fetchone()
    return res[0] if res else None


def db_get_user(user_id: int) -> List[Any]:
    """
    Получает данные пользователя или создаёт нового.

    Returns:
        [0  balance,
         1  rig_prob,
         2  banned,
         3  total_bets,
         4  total_wins,
         5  games_played,
         6  rigged_mode,
         7  boost_end,
         8  custom_id,
         9  luck_end,
         10 last_bonus,
         11 has_cashback,
         12 bet_insure,
         13 pvp_wins,
         14 free_games_unlocked,
         15 safe_box_level]
    """
    cursor.execute(
        """
        SELECT balance, rig_prob, banned, total_bets, total_wins,
               games_played, rigged_mode, boost_end, custom_id, luck_end, last_bonus,
               has_cashback, bet_insure, pvp_wins, free_games_unlocked, safe_box_level
        FROM users WHERE id = ?
        """,
        (user_id,),
    )
    res = cursor.fetchone()

    if not res:
        cursor.execute(
            "INSERT INTO users (id, custom_id, balance) VALUES (?, ?, ?)",
            (user_id, str(user_id), 5000),
        )
        conn.commit()
        logger.info("Новый пользователь создан: %s", user_id)
        return [5000, 50, 0, 0, 0, 0, 'off', 0, str(user_id), 0, 0, 0, 0, 0, 0, 0]

    return list(res)


def db_update_stats(user_id: int, bet: int = 0, win: int = 0, deducted: bool = False, source: str = "") -> int:
    """
    Обновляет баланс и статистику игрока.
    
    Включает логику:
    - Применение буста (x2 выигрыш)
    - Кэшбэк 5% при наличии
    - Страховка ставки (возврат 50% при проигрыше)
    
    Args:
        user_id: ID пользователя
        bet: Размер ставки
        win: Размер выигрыша
        deducted: Если True, то ставка уже была списана ранее (не вычитать из баланса)
    
    Returns:
        Новый баланс пользователя
    """
    user_data = db_get_user(user_id)
    if not user_data:
        return 0
    
    current_balance = user_data[0]
    boost_end = user_data[7]
    has_cashback = user_data[11] if len(user_data) > 11 else 0
    bet_insure = user_data[12] if len(user_data) > 12 else 0

    try:
        cursor.execute(
            "SELECT COALESCE(privilege, 'none'), COALESCE(boost_mult, 2) FROM users WHERE id = ?",
            (user_id,),
        )
        priv_row = cursor.fetchone()
        privilege = (priv_row[0] if priv_row else "none") or "none"
        boost_mult = int(priv_row[1]) if priv_row and priv_row[1] else 2
    except Exception:
        privilege = "none"
        boost_mult = 2

    final_win = win

    try:
        if isinstance(boost_end, (int, float)) and boost_end > time.time():
            final_win = int(win * max(2, boost_mult))
    except (TypeError, ValueError):
        pass

    # Ивент-множители выигрыша (по всем играм сразу)
    try:
        from Handlers.events import active_win_multiplier  # lazy import
        ev_mult = active_win_multiplier("all")
        if ev_mult and ev_mult != 1.0 and final_win > 0:
            final_win = int(final_win * ev_mult)
    except Exception:
        pass

    # Кэшбэк 5% (от клевера / буста из магазина)
    if has_cashback and bet > 0:
        final_win += int(bet * 0.05)

    # VIP-кэшбэк с проигрышей: bronze 2%, silver 5%, gold 10%
    if win == 0 and bet > 0:
        vip_cashback = {"bronze": 0.02, "silver": 0.05, "gold": 0.10}.get(privilege, 0)
        if vip_cashback:
            final_win += int(bet * vip_cashback)

    # Страховка ставки: при проигрыше возвращает 50%
    if win == 0 and bet > 0 and bet_insure > 0:
        final_win = int(bet * 0.5)
        cursor.execute(
            "UPDATE users SET bet_insure = bet_insure - 1 WHERE id = ?", (user_id,)
        )

    MAX_LIMIT = 900_000_000_000_000_000
    
    if deducted:
        new_balance = current_balance + final_win
    else:
        new_balance = current_balance - bet + final_win
    
    # Сейф защищает часть баланса от обнуления: 20% за уровень
    safe_level = user_data[15] if len(user_data) > 15 else 0
    if new_balance < 0 and safe_level > 0:
        protected_amount = int(current_balance * 0.2 * safe_level)
        new_balance = max(0, protected_amount)
    
    if new_balance > MAX_LIMIT:
        new_balance = MAX_LIMIT
    if new_balance < 0:
        new_balance = 0
    
    # Обновляем баланс и статистику
    cursor.execute("""
        UPDATE users 
        SET balance = ?, total_bets = total_bets + ?, total_wins = total_wins + ?, 
            games_played = games_played + 1 
        WHERE id = ?
    """, (new_balance, bet, final_win, user_id))
    
    # Обновляем дневную статистику
    net_profit = final_win - bet
    cursor.execute("""
        INSERT INTO daily_stats (user_id, profit) 
        VALUES (?, ?) 
        ON CONFLICT(user_id) DO UPDATE SET profit = profit + ?
    """, (user_id, net_profit, net_profit))

    # Автозапись в выписку только для игровых событий, не для пополнений.
    if bet > 0 or win > 0:
        try:
            cursor.execute(
                "INSERT INTO tx_history (user_id, ts, kind, delta, balance_after, source) "
                "VALUES (?, strftime('%s','now'), ?, ?, ?, ?)",
                (user_id, "game", net_profit, new_balance, source or ""),
            )
        except Exception:
            pass

    conn.commit()

    if bet > 0:
        try:
            from Handlers.clans import add_clan_xp as _clan_xp
            from Handlers.events import active_events as _ae
            mult = 1.0
            for ev in _ae():
                if ev["kind"] == "clan_xp_mult":
                    mult = max(mult, float(ev.get("value") or 1.0))
            _clan_xp(user_id, int((5 + bet // 1000) * mult))
        except Exception:
            pass
        try:
            from Handlers.referrals import on_activity as _ref_activity
            _ref_activity(user_id, bet, final_win)
        except Exception:
            pass

    return new_balance


def db_record_game(user_id: int, game: str, bet: int, win: int) -> None:
    """Накопительная статистика по конкретной игре (для топов и витрины).

    Не трогает баланс — баланс ведёт ``db_update_stats``. Здесь просто
    +1 к ``plays``, +1 к ``wins`` если ``win > 0``, накопление сумм и
    обновление рекорда выигрыша.
    """
    if not game:
        return
    try:
        cursor.execute(
            """
            INSERT INTO game_stats (user_id, game, plays, wins, total_bet, total_win, biggest_win, last_played)
            VALUES (?, ?, 1, ?, ?, ?, ?, strftime('%s','now'))
            ON CONFLICT(user_id, game) DO UPDATE SET
                plays = plays + 1,
                wins = wins + excluded.wins,
                total_bet = total_bet + excluded.total_bet,
                total_win = total_win + excluded.total_win,
                biggest_win = MAX(biggest_win, excluded.biggest_win),
                last_played = excluded.last_played
            """,
            (user_id, game, 1 if win > 0 else 0, max(0, int(bet)), max(0, int(win)), max(0, int(win))),
        )
        conn.commit()
    except Exception:
        pass


def db_top_for_game(game: str, by: str = "total_win", limit: int = 10) -> List[Tuple[int, int, int, int, int]]:
    """Топ игроков в конкретной игре. ``by`` ∈ {'total_win', 'biggest_win', 'plays', 'wins'}."""
    by_safe = by if by in {"total_win", "biggest_win", "plays", "wins"} else "total_win"
    cursor.execute(
        f"""
        SELECT user_id, plays, wins, total_bet, total_win, biggest_win
        FROM game_stats
        WHERE game = ?
        ORDER BY {by_safe} DESC, last_played DESC
        LIMIT ?
        """,
        (game, limit),
    )
    return list(cursor.fetchall())


def db_get_rig(user_id: int) -> str:
    """Возвращает текущую подкрутку игрока: 'off' / 'win' / 'lose'."""
    try:
        cursor.execute("SELECT rig_force FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        if not row:
            return "off"
        val = (row[0] or "off").strip().lower()
        return val if val in ("win", "lose") else "off"
    except Exception:
        return "off"


def db_set_rig(user_id: int, mode: str) -> bool:
    """Устанавливает подкрутку для игрока. Принимает 'off'/'win'/'lose'."""
    mode = (mode or "off").strip().lower()
    if mode not in ("off", "win", "lose"):
        return False
    try:
        cursor.execute("UPDATE users SET rig_force = ? WHERE id = ?", (mode, user_id))
        conn.commit()
        return cursor.rowcount > 0
    except Exception:
        logger.exception("db_set_rig")
        return False


ROLE_LABELS = {
    "owner":  "👑 OWNER",
    "admin":  "🛡 ADMIN",
    "helper": "🎧 HELPER",
    "player": "",
}


def db_get_role(user_id: int) -> str:
    """Возвращает роль: owner/admin/helper/player. Owner автоматически из ENV ADMIN_ID."""
    import os as _os
    owner_id = int(_os.getenv("ADMIN_ID", "5030561581"))
    if user_id == owner_id:
        return "owner"
    try:
        cursor.execute("SELECT role FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        if not row:
            return "player"
        val = (row[0] or "player").strip().lower()
        return val if val in ("admin", "helper") else "player"
    except Exception:
        return "player"


def db_set_role(user_id: int, role: str) -> bool:
    role = (role or "player").strip().lower()
    if role not in ("player", "helper", "admin"):
        return False
    try:
        cursor.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
        conn.commit()
        return cursor.rowcount > 0
    except Exception:
        logger.exception("db_set_role")
        return False


def is_admin_or_higher(user_id: int) -> bool:
    return db_get_role(user_id) in ("owner", "admin")


def is_helper_or_higher(user_id: int) -> bool:
    return db_get_role(user_id) in ("owner", "admin", "helper")


def db_get_global_stats() -> Tuple[int, Optional[int]]:
    """Получает общую статистику: количество игроков и сумму всех балансов"""
    cursor.execute("SELECT COUNT(id), SUM(balance) FROM users")
    return cursor.fetchone()


def db_get_user_stats(user_id: int) -> Dict[str, Any]:
    """Получает детальную статистику пользователя"""
    cursor.execute("""
        SELECT balance, total_bets, total_wins, games_played
        FROM users WHERE id = ?
    """, (user_id,))
    res = cursor.fetchone()
    
    if not res:
        return {}
    
    return {
        'balance': res[0],
        'total_bets': res[1],
        'total_wins': res[2],
        'games_played': res[3],
        'winrate': round((res[2] / res[1] * 100) if res[1] > 0 else 0, 2)
    }


def db_ban_user(user_id: int, reason: str = "Нарушение правил") -> bool:
    """Блокирует пользователя"""
    try:
        cursor.execute("UPDATE users SET banned = 1 WHERE id = ?", (user_id,))
        conn.commit()
        logger.warning("Пользователь %s заблокирован. Причина: %s", user_id, reason)
        return True
    except Exception as e:
        logger.error("Ошибка при блокировке: %s", e)
        return False


def db_unban_user(user_id: int) -> bool:
    """Разблокирует пользователя"""
    try:
        cursor.execute("UPDATE users SET banned = 0 WHERE id = ?", (user_id,))
        conn.commit()
        logger.info("Пользователь %s разблокирован", user_id)
        return True
    except Exception as e:
        logger.error("Ошибка при разблокировке: %s", e)
        return False


def get_top_users(limit: int = 10) -> List[Tuple[int, int, int]]:
    """
    Получает топ пользователей по балансу.
    
    Returns:
        [(user_id, balance, games_played), ...]
    """
    cursor.execute("""
        SELECT id, balance, games_played 
        FROM users 
        ORDER BY balance DESC 
        LIMIT ?
    """, (limit,))
    return cursor.fetchall()


def clear_daily_stats():
    """Очищает дневную статистику"""
    try:
        cursor.execute("DELETE FROM daily_stats")
        conn.commit()
        logger.info("Дневная статистика очищена")
    except Exception as e:
        logger.error("Ошибка при очистке статистики: %s", e)


def set_maintenance_mode(enabled: bool):
    """Включает или выключает режим тех. работ"""
    val = '1' if enabled else '0'
    cursor.execute("INSERT INTO bot_settings (key, value) VALUES ('maintenance_mode', ?) ON CONFLICT(key) DO UPDATE SET value = ?", (val, val))
    conn.commit()


def get_maintenance_mode() -> bool:
    """Проверяет, включен ли режим тех. работ"""
    cursor.execute("SELECT value FROM bot_settings WHERE key = 'maintenance_mode'")
    res = cursor.fetchone()
    return res and res[0] == '1'


def db_increment_pvp_wins(user_id: int) -> int:
    """
    Увеличивает счетчик PVP побед пользователя и проверяет достижение 50 побед.
    
    Returns:
        Новое количество PVP побед
    """
    try:
        cursor.execute("UPDATE users SET pvp_wins = pvp_wins + 1 WHERE id = ?", (user_id,))
        cursor.execute("SELECT pvp_wins FROM users WHERE id = ?", (user_id,))
        result = cursor.fetchone()
        if not result:
            logger.warning("Пользователь %s не найден при увеличении PVP-побед", user_id)
            return 0

        new_wins = result[0]
        if new_wins == 50:
            cursor.execute(
                "UPDATE users SET free_games_unlocked = 1 WHERE id = ?", (user_id,)
            )
            logger.info(
                "Пользователь %s достиг 50 PVP побед и получил бесплатные игры",
                user_id,
            )

        conn.commit()
        return new_wins
    except Exception as e:
        logger.error("Ошибка при увеличении PVP-побед для %s: %s", user_id, e)
        conn.rollback()
        return 0


def db_has_free_games(user_id: int) -> bool:
    """Проверяет, имеет ли пользователь бесплатный доступ к играм"""
    try:
        cursor.execute("SELECT free_games_unlocked FROM users WHERE id = ?", (user_id,))
        res = cursor.fetchone()
        return bool(res and res[0] == 1)
    except Exception as e:
        logger.error("Ошибка при проверке бесплатных игр для %s: %s", user_id, e)
        return False


# ---------------------------------------------------------------------------
# Выписка операций (для /history)
# ---------------------------------------------------------------------------
def db_log_tx(user_id: int, kind: str, delta: int, source: str = "") -> None:
    """Пишет одну строку в выписку. Текущий баланс берёт из users."""
    try:
        cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        bal = int(row[0]) if row else 0
        cursor.execute(
            "INSERT INTO tx_history (user_id, ts, kind, delta, balance_after, source) "
            "VALUES (?, strftime('%s','now'), ?, ?, ?, ?)",
            (user_id, kind, int(delta), bal, source or ""),
        )
        conn.commit()
    except Exception:
        logger.exception("db_log_tx")


def db_history(user_id: int, limit: int = 30) -> List[Tuple[int, str, int, int, str]]:
    """Возвращает последние операции: (ts, kind, delta, balance_after, source)."""
    try:
        cursor.execute(
            "SELECT ts, kind, delta, balance_after, source FROM tx_history "
            "WHERE user_id = ? ORDER BY ts DESC, id DESC LIMIT ?",
            (user_id, int(limit)),
        )
        return list(cursor.fetchall())
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Банковские депозиты
# ---------------------------------------------------------------------------
def db_bank_open(user_id: int, amount: int, term_hours: int, rate_bp: int) -> Optional[int]:
    """Открывает депозит. Возвращает id вклада или None.

    rate_bp — ставка в базисных пунктах (10000 = 100%). Списывает с баланса
    в той же транзакции.
    """
    if amount <= 0 or term_hours <= 0:
        return None
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        if not row or int(row[0]) < amount:
            conn.rollback()
            return None
        new_bal = int(row[0]) - amount
        now = int(time.time())
        ends = now + term_hours * 3600
        cursor.execute("UPDATE users SET balance = ? WHERE id = ?", (new_bal, user_id))
        cursor.execute(
            "INSERT INTO bank_deposits (user_id, amount, term_hours, rate_bp, created_at, ends_at, claimed) "
            "VALUES (?, ?, ?, ?, ?, ?, 0)",
            (user_id, int(amount), int(term_hours), int(rate_bp), now, ends),
        )
        dep_id = cursor.lastrowid
        cursor.execute(
            "INSERT INTO tx_history (user_id, ts, kind, delta, balance_after, source) "
            "VALUES (?, ?, 'bank_open', ?, ?, ?)",
            (user_id, now, -int(amount), new_bal, f"deposit#{dep_id} {term_hours}ч"),
        )
        conn.commit()
        return dep_id
    except Exception:
        logger.exception("db_bank_open")
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def db_bank_list(user_id: int) -> List[Tuple[int, int, int, int, int, int, int]]:
    """Возвращает все вклады игрока: (id, amount, term_hours, rate_bp, created_at, ends_at, claimed)."""
    try:
        cursor.execute(
            "SELECT id, amount, term_hours, rate_bp, created_at, ends_at, claimed "
            "FROM bank_deposits WHERE user_id = ? ORDER BY ends_at ASC",
            (user_id,),
        )
        return list(cursor.fetchall())
    except Exception:
        return []


def db_bank_claim(user_id: int, deposit_id: int) -> Tuple[bool, int, str]:
    """Закрывает вклад. Возвращает (успех, выплата, сообщение)."""
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "SELECT amount, rate_bp, ends_at, claimed FROM bank_deposits "
            "WHERE id = ? AND user_id = ?",
            (deposit_id, user_id),
        )
        row = cursor.fetchone()
        if not row:
            conn.rollback()
            return False, 0, "Вклад не найден."
        amount, rate_bp, ends_at, claimed = row
        if claimed:
            conn.rollback()
            return False, 0, "Этот вклад уже закрыт."
        if int(time.time()) < int(ends_at):
            conn.rollback()
            return False, 0, "Срок ещё не вышел."
        payout = int(amount) + int(amount) * int(rate_bp) // 10000
        cursor.execute(
            "UPDATE bank_deposits SET claimed = 1 WHERE id = ?",
            (deposit_id,),
        )
        cursor.execute(
            "UPDATE users SET balance = balance + ? WHERE id = ?",
            (payout, user_id),
        )
        cursor.execute("SELECT balance FROM users WHERE id = ?", (user_id,))
        bal_row = cursor.fetchone()
        new_bal = int(bal_row[0]) if bal_row else 0
        cursor.execute(
            "INSERT INTO tx_history (user_id, ts, kind, delta, balance_after, source) "
            "VALUES (?, strftime('%s','now'), 'bank_claim', ?, ?, ?)",
            (user_id, payout, new_bal, f"deposit#{deposit_id}"),
        )
        conn.commit()
        return True, payout, "ok"
    except Exception:
        logger.exception("db_bank_claim")
        try:
            conn.rollback()
        except Exception:
            pass
        return False, 0, "Ошибка закрытия вклада."


# ---------------------------------------------------------------------------
# Промокоды
# ---------------------------------------------------------------------------
def db_promo_create(
    code: str,
    creator_id: int,
    kind: str,
    payload: str,
    scope: str,
    max_uses: int,
    expires_at: int = 0,
) -> bool:
    code = (code or "").strip().upper()
    if not code or max_uses <= 0:
        return False
    try:
        cursor.execute(
            "INSERT INTO promo_codes (code, creator_id, kind, payload, scope, uses_left, max_uses, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, strftime('%s','now'), ?)",
            (code, creator_id, kind, payload, scope, int(max_uses), int(max_uses), int(expires_at)),
        )
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    except Exception:
        logger.exception("db_promo_create")
        return False


def db_promo_get(code: str) -> Optional[Tuple[str, int, str, str, str, int, int, int, int]]:
    code = (code or "").strip().upper()
    try:
        cursor.execute(
            "SELECT code, creator_id, kind, payload, scope, uses_left, max_uses, created_at, expires_at "
            "FROM promo_codes WHERE code = ?",
            (code,),
        )
        return cursor.fetchone()
    except Exception:
        return None


def db_promo_redeem(code: str, user_id: int) -> Tuple[bool, str, str, str]:
    """Атомарно гасит активацию. Возвращает (успех, kind, payload, сообщение)."""
    code = (code or "").strip().upper()
    if not code:
        return False, "", "", "Промокод пуст."
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "SELECT creator_id, kind, payload, scope, uses_left, expires_at "
            "FROM promo_codes WHERE code = ?",
            (code,),
        )
        row = cursor.fetchone()
        if not row:
            conn.rollback()
            return False, "", "", "Промокод не найден."
        creator_id, kind, payload, scope, uses_left, expires_at = row
        if expires_at and int(expires_at) < int(time.time()):
            conn.rollback()
            return False, "", "", "Срок действия промокода истёк."
        if int(uses_left) <= 0:
            conn.rollback()
            return False, "", "", "У этого промокода кончились активации."
        if int(creator_id) == int(user_id) and scope != "owner":
            conn.rollback()
            return False, "", "", "Нельзя активировать свой собственный промокод."
        cursor.execute(
            "SELECT 1 FROM promo_redemptions WHERE code = ? AND user_id = ?",
            (code, user_id),
        )
        if cursor.fetchone():
            conn.rollback()
            return False, "", "", "Ты уже активировал этот промокод."
        cursor.execute(
            "UPDATE promo_codes SET uses_left = uses_left - 1 WHERE code = ? AND uses_left > 0",
            (code,),
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return False, "", "", "Промокод уже разобрали."
        cursor.execute(
            "INSERT INTO promo_redemptions (code, user_id, ts) VALUES (?, ?, strftime('%s','now'))",
            (code, user_id),
        )
        conn.commit()
        return True, kind, payload, "ok"
    except Exception:
        logger.exception("db_promo_redeem")
        try:
            conn.rollback()
        except Exception:
            pass
        return False, "", "", "Ошибка активации."


def db_promo_list(creator_id: Optional[int] = None, limit: int = 30) -> List[Tuple]:
    try:
        if creator_id is None:
            cursor.execute(
                "SELECT code, creator_id, kind, payload, scope, uses_left, max_uses, expires_at "
                "FROM promo_codes ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            )
        else:
            cursor.execute(
                "SELECT code, creator_id, kind, payload, scope, uses_left, max_uses, expires_at "
                "FROM promo_codes WHERE creator_id = ? ORDER BY created_at DESC LIMIT ?",
                (int(creator_id), int(limit)),
            )
        return list(cursor.fetchall())
    except Exception:
        return []


def db_promo_user_can_create(user_id: int) -> Tuple[bool, str]:
    """Может ли обычный игрок создать реф-промокод."""
    try:
        cursor.execute(
            "SELECT balance, total_wins FROM users WHERE id = ?",
            (user_id,),
        )
        row = cursor.fetchone()
        if not row:
            return False, "Аккаунт не найден."
        bal, wins = int(row[0] or 0), int(row[1] or 0)
        if wins >= 5000 or bal >= 5_000_000:
            return True, "ok"
        try:
            cursor.execute(
                "SELECT role FROM clan_members WHERE user_id = ?",
                (user_id,),
            )
            r = cursor.fetchone()
            if r and (r[0] or "").lower() in ("leader", "officer"):
                return True, "ok"
        except Exception:
            pass
        return (
            False,
            "Нужно 5 000+ выигрышей, или 5 000 000 💎 на счёте, или роль офицер/лидер в клане.",
        )
    except Exception:
        return False, "Ошибка проверки прав."


# ---------------------------------------------------------------------------
# Чат-комнаты
# ---------------------------------------------------------------------------
def db_room_create(name: str, creator_id: int, min_bet: int = 0, max_members: int = 10) -> Optional[int]:
    name = (name or "").strip()
    if not name or len(name) > 32:
        return None
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute(
            "INSERT INTO chat_rooms (name, creator_id, min_bet, max_members, created_at) "
            "VALUES (?, ?, ?, ?, strftime('%s','now'))",
            (name, creator_id, int(min_bet), int(max_members)),
        )
        room_id = cursor.lastrowid
        cursor.execute(
            "INSERT INTO chat_room_members (room_id, user_id, joined_at) "
            "VALUES (?, ?, strftime('%s','now'))",
            (room_id, creator_id),
        )
        conn.commit()
        return room_id
    except sqlite3.IntegrityError:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    except Exception:
        logger.exception("db_room_create")
        try:
            conn.rollback()
        except Exception:
            pass
        return None


def db_room_join(room_id: int, user_id: int) -> Tuple[bool, str]:
    try:
        cursor.execute("BEGIN IMMEDIATE")
        cursor.execute("SELECT max_members FROM chat_rooms WHERE id = ?", (room_id,))
        row = cursor.fetchone()
        if not row:
            conn.rollback()
            return False, "Комната не найдена."
        max_members = int(row[0] or 10)
        cursor.execute(
            "SELECT COUNT(*) FROM chat_room_members WHERE room_id = ?", (room_id,)
        )
        cnt = int(cursor.fetchone()[0])
        if cnt >= max_members:
            conn.rollback()
            return False, "В комнате нет мест."
        cursor.execute(
            "INSERT OR IGNORE INTO chat_room_members (room_id, user_id, joined_at) "
            "VALUES (?, ?, strftime('%s','now'))",
            (room_id, user_id),
        )
        conn.commit()
        return True, "ok"
    except Exception:
        logger.exception("db_room_join")
        try:
            conn.rollback()
        except Exception:
            pass
        return False, "Ошибка."


def db_room_leave(room_id: int, user_id: int) -> bool:
    try:
        cursor.execute(
            "DELETE FROM chat_room_members WHERE room_id = ? AND user_id = ?",
            (room_id, user_id),
        )
        cursor.execute(
            "SELECT COUNT(*) FROM chat_room_members WHERE room_id = ?", (room_id,)
        )
        if int(cursor.fetchone()[0]) == 0:
            cursor.execute("DELETE FROM chat_rooms WHERE id = ?", (room_id,))
        conn.commit()
        return True
    except Exception:
        return False


def db_room_list(limit: int = 20) -> List[Tuple[int, str, int, int, int]]:
    """(id, name, creator_id, min_bet, member_count)"""
    try:
        cursor.execute(
            "SELECT r.id, r.name, r.creator_id, r.min_bet, "
            "(SELECT COUNT(*) FROM chat_room_members m WHERE m.room_id = r.id) "
            "FROM chat_rooms r ORDER BY r.created_at DESC LIMIT ?",
            (int(limit),),
        )
        return list(cursor.fetchall())
    except Exception:
        return []


def db_room_members(room_id: int) -> List[int]:
    try:
        cursor.execute(
            "SELECT user_id FROM chat_room_members WHERE room_id = ?",
            (room_id,),
        )
        return [int(r[0]) for r in cursor.fetchall()]
    except Exception:
        return []


def db_room_of_user(user_id: int) -> Optional[Tuple[int, str]]:
    try:
        cursor.execute(
            "SELECT r.id, r.name FROM chat_rooms r "
            "JOIN chat_room_members m ON m.room_id = r.id "
            "WHERE m.user_id = ? LIMIT 1",
            (user_id,),
        )
        return cursor.fetchone()
    except Exception:
        return None
