from __future__ import annotations
import aiosqlite
import logging
import re
from typing import Optional, List, Dict, Any, Tuple
import json
from datetime import datetime, timedelta
import pytz
from bot.config import TIMEZONE
from . import DB_PATH

logger = logging.getLogger(__name__)

NEWS_REACTIONS = ["👍", "🔥", "😁", "❤️", "🤔"]
NEWS_REACTION_MIN_READ_SEC = 10


async def get_user_news_delivered_at(
    news_id: int,
    user_id: int,
    db_path: str = DB_PATH,
) -> Optional[str]:
    """Повертає час доставки (YYYY-MM-DD HH:MM:SS) новини конкретному користувачу або None."""
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            """
            SELECT delivered_at
            FROM news_deliveries
            WHERE news_id = ? AND user_id = ? AND status = 'delivered' AND delivered_at IS NOT NULL
            ORDER BY id DESC
            LIMIT 1
            """,
            (int(news_id), int(user_id)),
        )
        row = await cursor.fetchone()
        return str(row[0]) if row and row[0] else None


async def get_news_reaction_wait_seconds(
    news_id: int,
    user_id: int,
    min_read_sec: int = NEWS_REACTION_MIN_READ_SEC,
    db_path: str = DB_PATH,
) -> int:
    """
    Повертає кількість секунд, що залишилися до дозволу поставити першу реакцію
    на обов'язкову новину (0, якщо вже можна реагувати або час доставки відсутній).
    """
    if min_read_sec <= 0:
        return 0
    delivered_str = await get_user_news_delivered_at(news_id, user_id, db_path=db_path)
    if not delivered_str:
        return 0
    try:
        delivered_dt = datetime.strptime(delivered_str.strip()[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return 0
    tz = pytz.timezone(TIMEZONE)
    now_dt = datetime.now(tz).replace(tzinfo=None)
    elapsed = (now_dt - delivered_dt).total_seconds()
    remaining = min_read_sec - elapsed
    if remaining <= 0:
        return 0
    return max(1, int(remaining + 0.9999))


def get_current_kyiv_time_str() -> str:
    """Повертає поточний час у часовому поясі Europe/Kyiv у форматі YYYY-MM-DD HH:MM:SS."""
    tz = pytz.timezone(TIMEZONE)
    return datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")


def format_news_reactions_line(breakdown: dict[str, int]) -> str:
    """
    Формує рядок сумарних лічильників формату:
    0 👍 | 0 🔥 | 0 😁 | 0 ❤️ | 0 🤔
    """
    thumbs = breakdown.get("👍", 0)
    fire = breakdown.get("🔥", 0)
    laugh = breakdown.get("😁", 0) + breakdown.get("👎", 0)
    heart = breakdown.get("❤️", 0)
    think = breakdown.get("🤔", 0)
    return f"{thumbs} 👍 | {fire} 🔥 | {laugh} 😁 | {heart} ❤️ | {think} 🤔"


def update_text_with_reactions_line(raw_text: str, new_line: str) -> str:
    """
    Замінює існуючий рядок лічильників у тексті на новий, або додає його в кінець.
    Також очищає застарілий рядок 'Ваша анонімна реакція: ...' якщо такий є.
    """
    if not raw_text:
        return new_line

    text = raw_text.rstrip()
    # Очищаємо старий рядок вибору користувача, якщо він був
    text = re.sub(r"\n*Ваша анонімна реакція:\s*.+", "", text).rstrip()

    # Регекс для пошуку рядка лічильника: [X 👍 | ] Y 🔥 | Z 😁 | W ❤️ | V 🤔 (або зі старим 👎)
    pattern = r"(?:\d+\s*👍\s*\|\s*)?\d+\s*🔥\s*\|\s*\d+\s*[😁👎]\s*\|\s*\d+\s*❤️\s*\|\s*\d+\s*🤔"
    if re.search(pattern, text):
        return re.sub(pattern, new_line, text)
    
    # Зворотний порядок емодзі якщо був старий шаблон
    pattern_old = r"\d+\s*[👎😁]\s*\|\s*\d+\s*🤔\s*\|\s*\d+\s*❤️\s*\|\s*\d+\s*🔥"
    if re.search(pattern_old, text):
        return re.sub(pattern_old, new_line, text)

    return f"{text}\n\n{new_line}"


def normalize_hashtag(raw_name: str) -> str:
    """
    Нормалізує текст категорії до валідного хештегу:
    - Прибирає зайві пробіли.
    - Замінює внутрішні пробіли та дефіси на підкреслення.
    - Видаляє неприпустимі спецсимволи.
    - Гарантує знак '#' на початку.
    """
    cleaned = raw_name.strip()
    if cleaned.startswith("#"):
        cleaned = cleaned[1:].strip()

    # Замінюємо пробіли та дефіси на підкреслення
    cleaned = re.sub(r"[\s\-]+", "_", cleaned)
    # Залишаємо лише літери (включаючи українські), цифри та підкреслення
    cleaned = re.sub(r"[^\w_а-яА-ЯіїєґІЇЄҐ]", "", cleaned)

    return f"#{cleaned}" if cleaned else ""


async def init_news_db(db_path: str = DB_PATH) -> None:
    """Ініціалізує таблиці для новин, категорій, доставок та реакцій у базі даних."""
    async with aiosqlite.connect(db_path) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS news_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            created_at TIMESTAMP,
            created_by INTEGER NOT NULL
        )
        """)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS news (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            photo_file_id TEXT,
            video_file_id TEXT,
            media_type TEXT,
            selected_roles TEXT,
            selected_city TEXT,
            total_recipients INTEGER DEFAULT 0,
            sent_count INTEGER DEFAULT 0,
            failed_count INTEGER DEFAULT 0,
            total_waves INTEGER DEFAULT 0,
            status TEXT DEFAULT 'in_progress',
            require_reaction INTEGER DEFAULT 0,
            created_at TIMESTAMP,
            created_by INTEGER
        )
        """)
        # Автоматична міграція колонок video_file_id, media_type та require_reaction для існуючих БД
        cursor = await db.execute("PRAGMA table_info(news)")
        news_cols = {row[1] for row in await cursor.fetchall()}
        if "video_file_id" not in news_cols:
            await db.execute("ALTER TABLE news ADD COLUMN video_file_id TEXT")
        if "media_type" not in news_cols:
            await db.execute("ALTER TABLE news ADD COLUMN media_type TEXT")
        if "require_reaction" not in news_cols:
            await db.execute("ALTER TABLE news ADD COLUMN require_reaction INTEGER DEFAULT 0")

        await db.execute("""
        CREATE TABLE IF NOT EXISTS news_deliveries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            news_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            error_reason TEXT,
            raw_error TEXT,
            delivered_at TIMESTAMP,
            message_id INTEGER,
            FOREIGN KEY(news_id) REFERENCES news(id) ON DELETE CASCADE
        )
        """)
        await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_news_deliveries_news_id ON news_deliveries(news_id)
        """)
        await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_news_deliveries_user_status ON news_deliveries(user_id, status)
        """)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS news_reactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            news_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            reaction TEXT NOT NULL,
            created_at TIMESTAMP,
            updated_at TIMESTAMP,
            UNIQUE(news_id, user_id),
            FOREIGN KEY(news_id) REFERENCES news(id) ON DELETE CASCADE
        )
        """)
        await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_news_reactions_news_id ON news_reactions(news_id)
        """)
        await db.execute("""
        CREATE INDEX IF NOT EXISTS idx_news_reactions_user_news ON news_reactions(user_id, news_id)
        """)
        # Міграція: оновлюємо застарілу реакцію дизлайку на сміх
        await db.execute("UPDATE news_reactions SET reaction = '😁' WHERE reaction = '👎'")
        await db.commit()
    logger.info("News database initialized successfully.")


async def get_all_news_categories(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    """Повертає список усіх категорій новин, відсортованих за ID."""
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM news_categories ORDER BY id ASC")
        rows = await cursor.fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["hashtag"] = d["name"].lstrip("#")
            result.append(d)
        return result


async def get_news_category_by_id(category_id: int, db_path: str = DB_PATH) -> Optional[Dict[str, Any]]:
    """Отримує категорію за її ID."""
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM news_categories WHERE id = ?", (category_id,))
        row = await cursor.fetchone()
        if not row:
            return None
        d = dict(row)
        d["hashtag"] = d["name"].lstrip("#")
        return d


async def add_news_category(
    name: str,
    created_by: int,
    db_path: str = DB_PATH
) -> Tuple[bool, str, Optional[int]]:
    """
    Додає нову категорію-хештег.
    Повертає (success, message, new_id).
    """
    tag = normalize_hashtag(name)
    if not tag or len(tag) < 2:
        return False, "Некоректна назва категорії. Використовуйте літери або цифри.", None

    if len(tag) > 50:
        return False, "Назва категорії занадто довга (максимум 50 символів).", None

    now_str = get_current_kyiv_time_str()

    try:
        async with aiosqlite.connect(db_path) as db:
            cursor = await db.execute(
                """
                INSERT INTO news_categories (name, created_at, created_by)
                VALUES (?, ?, ?)
                """,
                (tag, now_str, created_by)
            )
            cat_id = cursor.lastrowid
            await db.commit()
            return True, f"Категорію <b>{tag}</b> успішно додано!", cat_id
    except aiosqlite.IntegrityError:
        return False, f"Категорія <b>{tag}</b> вже існує в системі.", None
    except Exception as e:
        logger.exception(f"Error adding news category: {e}")
        return False, f"Помилка при збереженні категорії: {e}", None


async def delete_news_category(category_id: int, db_path: str = DB_PATH) -> bool:
    """Видаляє категорію новин за ID."""
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute("DELETE FROM news_categories WHERE id = ?", (category_id,))
        await db.commit()
        return cursor.rowcount > 0


SPECIAL_NEWS_RECIPIENTS = {
    "Сегеда Олександр Леонідович": 440984923,
    "Радецький Владислав Леонідович": 201151447,
    "Сегеда": 440984923,
    "Радецький": 201151447,
}
EXCLUDED_OBSERVER_IDS = {440984923, 201151447}


async def get_matching_news_recipients(
    roles: List[str],
    target_city: str = "all",
    db_path: str = DB_PATH
) -> List[int]:
    """
    Повертає список унікальних telegram user_id для розсилки новини.
    Виключає звільнених (status == 'fired' у managers.db) та неактивних користувачів.
    При виборі ролі 'Працівник офісу' Сегеда (440984923) та Радецький (201151447) виключаються,
    і отримують новину ТІЛЬКИ якщо їхні кнопки 'Сегеда' / 'Радецький' обрано окремо.
    """
    from database.surveys import get_matching_survey_recipients
    from database.managers import MANAGERS_DB_PATH

    # Базові ролі без персональних кнопок
    base_roles = [r for r in roles if r not in SPECIAL_NEWS_RECIPIENTS]
    recipients = await get_matching_survey_recipients(base_roles, target_city, db_path=db_path)
    recipients_set = set(recipients)

    # За замовчуванням Сегеда та Радецький НЕ отримують новини працівників офісу
    recipients_set.difference_update(EXCLUDED_OBSERVER_IDS)

    # Додаємо Сегеду та Радецького лише якщо вони обрані явно
    for special_name, special_uid in SPECIAL_NEWS_RECIPIENTS.items():
        if special_name in roles:
            recipients_set.add(special_uid)
    
    # Додаткова перевірка звільнених менеджерів/керівників у managers.db
    try:
        async with aiosqlite.connect(MANAGERS_DB_PATH) as m_db:
            cur = await m_db.execute("SELECT uid FROM managers WHERE status = 'fired'")
            fired_uids = {r[0] for r in await cur.fetchall() if r[0]}
            if fired_uids:
                recipients_set.difference_update(fired_uids)
    except Exception:
        pass

    return list(recipients_set)


async def create_news(
    text: str,
    photo_file_id: Optional[str] = None,
    selected_roles: Optional[List[str]] = None,
    selected_city: str = "all",
    total_recipients: int = 0,
    total_waves: int = 0,
    created_by: int = 0,
    video_file_id: Optional[str] = None,
    media_type: Optional[str] = None,
    require_reaction: bool = False,
    db_path: str = DB_PATH
) -> int:
    """Створює запис про нову публікацію в таблиці news та повертає її ID."""
    roles_json = json.dumps(selected_roles or [], ensure_ascii=False)
    now_str = get_current_kyiv_time_str()
    req_flag = 1 if require_reaction else 0

    if not media_type:
        if video_file_id:
            media_type = "video"
        elif photo_file_id:
            media_type = "photo"

    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            """
            INSERT INTO news (
                text, photo_file_id, video_file_id, media_type, selected_roles, selected_city,
                total_recipients, total_waves, status, require_reaction, created_at, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'in_progress', ?, ?, ?)
            """,
            (text, photo_file_id, video_file_id, media_type, roles_json, selected_city, total_recipients, total_waves, req_flag, now_str, created_by)
        )
        news_id = cursor.lastrowid
        await db.commit()
    return news_id


async def update_news_stats(
    news_id: int,
    sent_count: int,
    failed_count: int,
    status: str = "completed",
    db_path: str = DB_PATH
) -> None:
    """Оновлює статистику відправки публікації."""
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            UPDATE news
            SET sent_count = ?, failed_count = ?, status = ?
            WHERE id = ?
            """,
            (sent_count, failed_count, status, news_id)
        )
        await db.commit()


async def record_delivery(
    news_id: int,
    user_id: int,
    status: str,
    error_reason: Optional[str] = None,
    raw_error: Optional[str] = None,
    message_id: Optional[int] = None,
    db_path: str = DB_PATH
) -> None:
    """Записує факт доставки чи помилки одному користувачу."""
    now_str = get_current_kyiv_time_str()
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            INSERT INTO news_deliveries (
                news_id, user_id, status, error_reason, raw_error, delivered_at, message_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (news_id, user_id, status, error_reason, raw_error, now_str, message_id)
        )
        await db.commit()
    if status == "delivered":
        try:
            from bot.news_gate_middleware import invalidate_users_news_gate
            invalidate_users_news_gate([user_id])
        except Exception:
            pass


async def record_deliveries_batch(
    deliveries: List[Dict[str, Any]],
    db_path: str = DB_PATH
) -> None:
    """Пакетно записує результати доставки у news_deliveries."""
    if not deliveries:
        return
    now_str = get_current_kyiv_time_str()
    params = [
        (
            d["news_id"],
            d["user_id"],
            d["status"],
            d.get("error_reason"),
            d.get("raw_error"),
            d.get("delivered_at") or now_str,
            d.get("message_id")
        )
        for d in deliveries
    ]
    async with aiosqlite.connect(db_path) as db:
        await db.executemany(
            """
            INSERT INTO news_deliveries (
                news_id, user_id, status, error_reason, raw_error, delivered_at, message_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            params
        )
        await db.commit()
    delivered_uids = [int(d["user_id"]) for d in deliveries if d.get("status") == "delivered" and d.get("user_id")]
    if delivered_uids:
        try:
            from bot.news_gate_middleware import invalidate_users_news_gate
            invalidate_users_news_gate(delivered_uids)
        except Exception:
            pass


async def get_news_by_id(news_id: int, db_path: str = DB_PATH) -> Optional[Dict[str, Any]]:
    """Повертає новину за ID з десеріалізованими ролями."""
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute("SELECT * FROM news WHERE id = ?", (news_id,))
        row = await cursor.fetchone()
        if not row:
            return None
        d = dict(row)
        try:
            d["selected_roles"] = json.loads(d.get("selected_roles") or "[]")
        except Exception:
            d["selected_roles"] = []
        return d


async def get_news_history_last_6_months(db_path: str = DB_PATH) -> List[Dict[str, Any]]:
    """
    Повертає список новин, опублікованих за останні 6 місяців (180 днів),
    відсортованих від найновіших до старіших.
    """
    tz = pytz.timezone(TIMEZONE)
    cutoff = (datetime.now(tz) - timedelta(days=180)).strftime("%Y-%m-%d %H:%M:%S")

    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            "SELECT * FROM news WHERE created_at >= ? ORDER BY id DESC",
            (cutoff,)
        )
        rows = await cursor.fetchall()
        result = []
        for r in rows:
            d = dict(r)
            try:
                d["selected_roles"] = json.loads(d.get("selected_roles") or "[]")
            except Exception:
                d["selected_roles"] = []
            result.append(d)
        return result


async def upsert_news_reaction(
    news_id: int,
    user_id: int,
    reaction: str,
    db_path: str = DB_PATH
) -> bool:
    """
    Додає або оновлює реакцію користувача на новину.
    Повертає True у разі успіху.
    """
    now_str = get_current_kyiv_time_str()
    try:
        async with aiosqlite.connect(db_path) as db:
            await db.execute(
                """
                INSERT INTO news_reactions (news_id, user_id, reaction, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(news_id, user_id) DO UPDATE SET
                    reaction = excluded.reaction,
                    updated_at = excluded.updated_at
                """,
                (news_id, user_id, reaction, now_str, now_str)
            )
            await db.commit()
            return True
    except Exception as e:
        logger.exception(f"Error upserting news reaction: {e}")
        return False


async def get_user_news_reaction(
    news_id: int,
    user_id: int,
    db_path: str = DB_PATH
) -> Optional[str]:
    """Повертає поточну реакцію користувача на новину (якщо є)."""
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            "SELECT reaction FROM news_reactions WHERE news_id = ? AND user_id = ?",
            (news_id, user_id)
        )
        row = await cursor.fetchone()
        return row[0] if row else None


async def get_news_reactions_summary(
    news_id: int,
    db_path: str = DB_PATH
) -> Dict[str, Any]:
    """
    Повертає статистику реакцій для новини:
    {
        "total": int,
        "breakdown": {"👎": int, "🤔": int, "❤️": int, "🔥": int}
    }
    """
    breakdown = {r: 0 for r in NEWS_REACTIONS}
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            "SELECT reaction, COUNT(*) FROM news_reactions WHERE news_id = ? GROUP BY reaction",
            (news_id,)
        )
        rows = await cursor.fetchall()
        for r, cnt in rows:
            if r in breakdown:
                breakdown[r] = cnt
            else:
                breakdown[r] = cnt

    total = sum(breakdown.values())
    return {"total": total, "breakdown": breakdown}


async def get_delivered_news_messages(
    news_id: int,
    exclude_user_id: Optional[int] = None,
    db_path: str = DB_PATH
) -> List[Dict[str, Any]]:
    """Повертає список успішно доставлених повідомлень новини з message_id."""
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        if exclude_user_id:
            cursor = await db.execute(
                "SELECT user_id, message_id FROM news_deliveries WHERE news_id = ? AND status = 'delivered' AND message_id IS NOT NULL AND user_id != ?",
                (news_id, exclude_user_id)
            )
        else:
            cursor = await db.execute(
                "SELECT user_id, message_id FROM news_deliveries WHERE news_id = ? AND status = 'delivered' AND message_id IS NOT NULL",
                (news_id,)
            )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_news_failed_deliveries_detailed(
    news_id: int,
    db_path: str = DB_PATH
) -> List[Dict[str, Any]]:
    """
    Повертає список недоставлених повідомлень для новини,
    збагачений даними про користувача (ПІБ, посада, місто, магазин) з таблиці users.
    """
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT 
                d.id,
                d.news_id,
                d.user_id,
                d.status,
                d.error_reason,
                d.raw_error,
                d.delivered_at,
                u.full_name,
                u.role,
                u.city,
                u.shop,
                u.username
            FROM news_deliveries d
            LEFT JOIN users u ON d.user_id = u.user_id
            WHERE d.news_id = ? AND d.status = 'failed'
            ORDER BY d.id ASC
            """,
            (news_id,)
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_news_reactions_detailed(
    news_id: int,
    db_path: str = DB_PATH
) -> List[Dict[str, Any]]:
    """
    Повертає список залишених реакцій на новину,
    збагачений даними про користувача з таблиці users.
    """
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT 
                r.id,
                r.news_id,
                r.user_id,
                r.reaction,
                r.created_at,
                r.updated_at,
                u.full_name,
                u.role,
                u.city,
                u.shop,
                u.username
            FROM news_reactions r
            LEFT JOIN users u ON r.user_id = u.user_id
            WHERE r.news_id = ?
            ORDER BY r.id ASC
            """,
            (news_id,)
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_weekly_news_report_data(
    days: int = 7,
    db_path: str = DB_PATH,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Збирає повні дані для тижневого звіту по всіх новинах за останні `days` днів:
    - період (start_str, end_str, period_label)
    - сумарні KPI та розподіл реакцій (👍, 🔥, 😁, ❤️, 🤔)
    - список новин із метриками та емоціями
    - усі персональні реакції за період
    - усі помилки доставки за період
    """
    tz = pytz.timezone(TIMEZONE)
    end_dt = now_dt if now_dt is not None else datetime.now(tz)
    start_dt = end_dt - timedelta(days=days)
    start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")
    end_str = end_dt.strftime("%Y-%m-%d %H:%M:%S")
    period_label = f"{start_dt.strftime('%d.%m.%Y')} — {end_dt.strftime('%d.%m.%Y')}"

    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT *
            FROM news
            WHERE created_at >= ? AND created_at <= ?
            ORDER BY created_at DESC, id DESC
            """,
            (start_str, end_str),
        )
        raw_news = [dict(r) for r in await cursor.fetchall()]

    news_items: List[Dict[str, Any]] = []
    all_reactions: List[Dict[str, Any]] = []
    all_failed: List[Dict[str, Any]] = []

    total_recipients = 0
    total_sent = 0
    total_failed = 0
    total_reactions = 0
    total_breakdown = {r: 0 for r in NEWS_REACTIONS}
    top_news: Optional[Dict[str, Any]] = None

    for item in raw_news:
        nid = item["id"]
        try:
            item["selected_roles"] = json.loads(item.get("selected_roles") or "[]")
        except Exception:
            item["selected_roles"] = []

        summary = await get_news_reactions_summary(nid, db_path=db_path)
        breakdown = summary.get("breakdown", {})
        r_thumbs = breakdown.get("👍", 0)
        r_fire = breakdown.get("🔥", 0)
        r_laugh = breakdown.get("😁", 0) + breakdown.get("👎", 0)
        r_love = breakdown.get("❤️", 0)
        r_think = breakdown.get("🤔", 0)
        n_reactions = r_thumbs + r_fire + r_laugh + r_love + r_think

        n_total = item.get("total_recipients") or 0
        n_sent = item.get("sent_count") or 0
        n_failed = item.get("failed_count") or 0

        item["sent_pct"] = round((n_sent / n_total * 100), 1) if n_total > 0 else 0.0
        item["failed_pct"] = round((n_failed / n_total * 100), 1) if n_total > 0 else 0.0
        item["reactions_total"] = n_reactions
        item["reaction_pct"] = round((n_reactions / n_sent * 100), 1) if n_sent > 0 else 0.0
        item["reactions_breakdown"] = {
            "👍": r_thumbs,
            "🔥": r_fire,
            "😁": r_laugh,
            "❤️": r_love,
            "🤔": r_think,
        }
        news_items.append(item)

        total_recipients += n_total
        total_sent += n_sent
        total_failed += n_failed
        total_reactions += n_reactions
        total_breakdown["👍"] += r_thumbs
        total_breakdown["🔥"] += r_fire
        total_breakdown["😁"] += r_laugh
        total_breakdown["❤️"] += r_love
        total_breakdown["🤔"] += r_think

        if top_news is None or n_reactions > top_news["reactions_total"]:
            top_news = item

        # Детальні реакції та помилки з метаданими новини
        detailed_r = await get_news_reactions_detailed(nid, db_path=db_path)
        for rec in detailed_r:
            rec["news_created_at"] = item.get("created_at") or "—"
            all_reactions.append(rec)

        detailed_f = await get_news_failed_deliveries_detailed(nid, db_path=db_path)
        for rec in detailed_f:
            rec["news_created_at"] = item.get("created_at") or "—"
            all_failed.append(rec)

    return {
        "days": days,
        "start_str": start_str,
        "end_str": end_str,
        "period_label": period_label,
        "news_count": len(news_items),
        "total_recipients": total_recipients,
        "sent_count": total_sent,
        "failed_count": total_failed,
        "sent_pct": round((total_sent / total_recipients * 100), 1) if total_recipients > 0 else 0.0,
        "failed_pct": round((total_failed / total_recipients * 100), 1) if total_recipients > 0 else 0.0,
        "total_reactions": total_reactions,
        "reaction_pct": round((total_reactions / total_sent * 100), 1) if total_sent > 0 else 0.0,
        "reactions_breakdown": total_breakdown,
        "top_news": top_news,
        "news_items": news_items,
        "reactions_detailed": all_reactions,
        "failed_deliveries": all_failed,
    }


async def get_news_report_recipient_ids() -> List[int]:
    """
    Повертає унікальний список Telegram user_id усіх Адміністраторів та активних Працівників офісу,
    які мають право отримувати тижневий звіт по новинах.
    """
    from database.managers import MANAGERS_DB_PATH, get_all_developers

    recipient_ids = set()

    try:
        devs = await get_all_developers()
        for d in devs or []:
            uid = d.get("user_id") if isinstance(d, dict) else d
            if uid:
                recipient_ids.add(int(uid))
    except Exception as e:
        logger.warning(f"Failed to fetch developers for weekly news report: {e}")

    try:
        async with aiosqlite.connect(MANAGERS_DB_PATH) as db:
            async with db.execute(
                """
                SELECT uid FROM managers
                WHERE process IN ('Працівник офісу', 'Наглядач') AND (status IS NULL OR status != 'fired')
                """
            ) as cursor:
                async for row in cursor:
                    if row[0]:
                        recipient_ids.add(int(row[0]))
    except Exception as e:
        logger.warning(f"Failed to fetch observers for weekly news report: {e}")

    return sorted(recipient_ids)


async def get_pending_required_news_for_user(
    user_id: int,
    db_path: str = DB_PATH,
) -> List[Dict[str, Any]]:
    """
    Повертає список обов'язкових новин (require_reaction = 1), які фактично доставлені
    користувачу (status = 'delivered'), але ще не мають реакції від нього, у порядку id ASC.
    """
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            """
            SELECT
                n.id AS news_id,
                n.text AS text,
                n.photo_file_id AS photo_file_id,
                n.video_file_id AS video_file_id,
                n.media_type AS media_type,
                n.created_at AS created_at,
                MAX(d.message_id) AS message_id
            FROM news_deliveries d
            INNER JOIN news n ON n.id = d.news_id
            LEFT JOIN news_reactions r ON r.news_id = n.id AND r.user_id = d.user_id
            WHERE d.user_id = ?
              AND d.status = 'delivered'
              AND COALESCE(n.require_reaction, 0) = 1
              AND r.id IS NULL
            GROUP BY n.id
            ORDER BY n.id ASC
            """,
            (user_id,),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]


async def get_pending_reactions_count(
    news_id: int,
    db_path: str = DB_PATH,
) -> int:
    """Повертає кількість унікальних доставлених отримувачів новини, які ще не поставили реакцію."""
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            """
            SELECT COUNT(DISTINCT d.user_id)
            FROM news_deliveries d
            LEFT JOIN news_reactions r ON r.news_id = d.news_id AND r.user_id = d.user_id
            WHERE d.news_id = ?
              AND d.status = 'delivered'
              AND r.id IS NULL
            """,
            (news_id,),
        )
        row = await cursor.fetchone()
        return int(row[0]) if row and row[0] else 0


async def set_news_require_reaction(
    news_id: int,
    require_reaction: bool,
    db_path: str = DB_PATH,
) -> bool:
    """Вмикає або вимикає обов'язкову реакцію для конкретної новини."""
    val = 1 if require_reaction else 0
    async with aiosqlite.connect(db_path) as db:
        cursor = await db.execute(
            "UPDATE news SET require_reaction = ? WHERE id = ?",
            (val, news_id),
        )
        await db.commit()
        changed = cursor.rowcount > 0
    try:
        from bot.news_gate_middleware import invalidate_all_news_gate
        invalidate_all_news_gate()
    except Exception:
        pass
    return changed


async def update_delivery_message_id(
    news_id: int,
    user_id: int,
    new_message_id: int,
    db_path: str = DB_PATH,
) -> None:
    """Оновлює message_id доставленої новини після повторного надсилання користувачу."""
    async with aiosqlite.connect(db_path) as db:
        await db.execute(
            """
            UPDATE news_deliveries
            SET message_id = ?
            WHERE news_id = ? AND user_id = ? AND status = 'delivered'
            """,
            (new_message_id, news_id, user_id),
        )
        await db.commit()




