from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable, Dict, Iterable, Optional, Set, Tuple

from aiogram import BaseMiddleware, Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyParameters,
    TelegramObject,
    Update,
)

from bot.config import MAIN_DEVELOPER_ID
from bot.utils.message_utils import sanitize_telegram_html
from database.hr import is_developer_user
from database.managers import get_manager_by_uid
from database.news import (
    DB_PATH,
    EXCLUDED_OBSERVER_IDS,
    format_news_reactions_line,
    get_news_by_id,
    get_news_reactions_summary,
    get_pending_required_news_for_user,
    get_user_news_reaction,
    update_delivery_message_id,
    update_text_with_reactions_line,
)

logger = logging.getLogger(__name__)

# In-memory кеш користувачів без боргів по обов'язкових реакціях
_clean_users: Set[int] = set()

# TTL-кеш ролей з імунітетом до блокування: user_id -> (is_exempt, expires_at)
_exempt_cache: Dict[int, Tuple[bool, float]] = {}
EXEMPT_CACHE_TTL_SEC = 60.0

# Антиспам-кулдауни
_reminder_cooldown: Dict[int, Tuple[int, float]] = {}  # user_id -> (news_id, last_sent_ts)
REMINDER_COOLDOWN_SEC = 15.0

_resend_cooldown: Dict[Tuple[int, int], float] = {}  # (user_id, news_id) -> last_resent_ts
RESEND_COOLDOWN_SEC = 10.0


def invalidate_users_news_gate(user_ids: Iterable[int]) -> None:
    """Видаляє переданих користувачів із кешу чистих (викликається після доставки хвилі новин)."""
    for uid in user_ids:
        try:
            _clean_users.discard(int(uid))
        except (TypeError, ValueError):
            pass


def invalidate_all_news_gate() -> None:
    """Повністю очищує кеші NewsReactionGateMiddleware (викликається при зміні налаштувань адміном чи в тестах)."""
    _clean_users.clear()
    _exempt_cache.clear()
    _reminder_cooldown.clear()
    _resend_cooldown.clear()


def mark_user_clean_news_gate(user_id: int) -> None:
    """Позначає користувача таким, що не має невідреагованих обов'язкових новин."""
    _clean_users.add(int(user_id))
    _reminder_cooldown.pop(int(user_id), None)


async def is_news_gate_exempt_user(user_id: int) -> bool:
    """
    Повертає True для користувачів, яких новини НЕ повинні блокувати:
    - MAIN_DEVELOPER_ID
    - власники у EXCLUDED_OBSERVER_IDS (Сегеда, Радецький)
    - адміністратори/розробники (is_developer_user)
    """
    if user_id == MAIN_DEVELOPER_ID or user_id in EXCLUDED_OBSERVER_IDS:
        return True

    now = time.monotonic()
    cached = _exempt_cache.get(user_id)
    if cached is not None and cached[1] > now:
        return cached[0]

    is_dev = bool(await is_developer_user(user_id))
    _exempt_cache[user_id] = (is_dev, now + EXEMPT_CACHE_TTL_SEC)
    return is_dev


def can_resend_news_now(user_id: int, news_id: int) -> bool:
    """Перевіряє 10-секундний кулдаун на ручне повторне надсилання новини."""
    now = time.monotonic()
    key = (int(user_id), int(news_id))
    last_ts = _resend_cooldown.get(key)
    if last_ts is not None and (now - last_ts) < RESEND_COOLDOWN_SEC:
        return False
    _resend_cooldown[key] = now
    return True


async def resend_news_to_user(
    bot: Bot,
    user_id: int,
    news_id: int,
    db_path: str = DB_PATH,
) -> Optional[int]:
    """
    Повторно надсилає повну новину (фото/відео + текст з актуальним лічильником реакцій + інлайн-кнопки)
    і оновлює збережений message_id у таблиці news_deliveries.
    """
    from bot.services.news_broadcaster import get_news_reaction_keyboard

    news_row = await get_news_by_id(news_id, db_path=db_path)
    if not news_row:
        return None

    summary = await get_news_reactions_summary(news_id, db_path=db_path)
    reactions_line = format_news_reactions_line(summary.get("breakdown", {}))
    clean_text = sanitize_telegram_html(news_row.get("text") or "")
    full_text = update_text_with_reactions_line(clean_text, reactions_line)

    current_reaction = await get_user_news_reaction(news_id, user_id, db_path=db_path)
    raffle_extra = (
        [[InlineKeyboardButton(text="🎁 Взяти участь у розіграші", callback_data="user_raffle_menu")]]
        if "СТАРТУВАВ НОВИЙ РОЗІГРАШ!" in (news_row.get("text") or "")
        else None
    )
    reply_markup = get_news_reaction_keyboard(news_id, current_reaction=current_reaction, extra_buttons=raffle_extra)

    media_type = news_row.get("media_type")
    video_file_id = news_row.get("video_file_id")
    photo_file_id = news_row.get("photo_file_id")
    if not media_type:
        if video_file_id:
            media_type = "video"
        elif photo_file_id:
            media_type = "photo"

    if media_type == "video" and video_file_id:
        try:
            await bot.send_video(chat_id=user_id, video=video_file_id)
        except Exception as e:
            logger.warning(f"[NewsGate] Video resend warning for user {user_id}: {e}")
    elif media_type == "photo" and photo_file_id:
        try:
            await bot.send_photo(chat_id=user_id, photo=photo_file_id)
        except Exception as e:
            logger.warning(f"[NewsGate] Photo resend warning for user {user_id}: {e}")

    try:
        sent_msg = await bot.send_message(
            chat_id=user_id,
            text=full_text,
            reply_markup=reply_markup,
            parse_mode="HTML",
        )
    except TelegramBadRequest as tbe:
        err_msg = str(tbe).lower()
        if "can't parse entities" in err_msg or "tag" in err_msg or "entity" in err_msg:
            sent_msg = await bot.send_message(
                chat_id=user_id,
                text=full_text,
                reply_markup=reply_markup,
                parse_mode=None,
            )
        else:
            raise

    new_mid = getattr(sent_msg, "message_id", None)
    if new_mid:
        await update_delivery_message_id(news_id, user_id, int(new_mid), db_path=db_path)
    return new_mid


async def send_news_gate_prompt(
    bot: Bot,
    user_id: int,
    pending_item: Dict[str, Any],
    total_pending: int,
    prefix_note: Optional[str] = None,
    db_path: str = DB_PATH,
) -> None:
    """
    Надсилає користувачу повідомлення про необхідність поставити реакцію:
    - Намагається зробити reply на збережений message_id новини + кнопка «📩 Показати новину знову».
    - Якщо оригінальне повідомлення видалене користувачем (або message_id немає),
      автоматично надсилає саму новину заново з кнопками реакцій.
    """
    news_id = int(pending_item["news_id"])
    mid = pending_item.get("message_id")

    lines = []
    if prefix_note:
        lines.append(prefix_note)
    lines.append("🔒 <b>Доступ до бота тимчасово призупинено</b>")
    lines.append(
        "\nОзнайомтесь із новиною та натисніть одну з кнопок-реакцій "
        "(👍 🔥 😁 ❤️ 🤔) під нею, щоб продовжити роботу."
    )
    if total_pending > 1:
        lines.append(f"\n📌 <i>Неопрацьованих обов'язкових новин: <b>{total_pending}</b></i>")

    prompt_text = "\n".join(lines)
    resend_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📩 Показати новину знову", callback_data=f"news_resend:{news_id}")]
        ]
    )

    if mid:
        try:
            await bot.send_message(
                chat_id=user_id,
                text=prompt_text,
                reply_markup=resend_kb,
                reply_parameters=ReplyParameters(
                    message_id=int(mid),
                    allow_sending_without_reply=False,
                ),
                parse_mode="HTML",
            )
            return
        except Exception as e:
            logger.info(
                f"[NewsGate] Reply to message_id={mid} failed for user={user_id}, news={news_id} ({e}); resending full news."
            )

    # Fallback: оригінальне повідомлення новини видалене або недоступне -> надсилаємо новину заново
    try:
        new_mid = await resend_news_to_user(bot, user_id, news_id, db_path=db_path)
        short_hint_lines = []
        if prefix_note:
            short_hint_lines.append(prefix_note)
        short_hint_lines.append(
            "👆 <b>Оберіть одну з реакцій (👍 🔥 😁 ❤️ 🤔) під новиною вище</b>, щоб розблокувати доступ до бота."
        )
        if total_pending > 1:
            short_hint_lines.append(f"📌 <i>Залишилось обов'язкових новин: <b>{total_pending}</b></i>")

        reply_params = ReplyParameters(message_id=int(new_mid), allow_sending_without_reply=True) if new_mid else None
        await bot.send_message(
            chat_id=user_id,
            text="\n".join(short_hint_lines),
            reply_parameters=reply_params,
            parse_mode="HTML",
        )
    except Exception as e:
        logger.warning(f"[NewsGate] Failed to resend news={news_id} to user={user_id}: {e}")


class NewsReactionGateMiddleware(BaseMiddleware):
    """
    Блокує будь-яку взаємодію з ботом (включно з активними FSM-станами тестів/опитувань, без їх очищення),
    доки користувач не поставить інлайн-реакцію під усіма доставленими обов'язковими новинами.
    """

    def __init__(self, db_path: Optional[str] = None):
        super().__init__()
        self.db_path = db_path

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        actual_event = event
        if isinstance(event, Update):
            actual_event = event.message or event.callback_query
            if actual_event is None:
                return await handler(event, data)

        user_id: Optional[int] = None
        bot: Optional[Bot] = data.get("bot")

        if isinstance(actual_event, CallbackQuery):
            if not actual_event.from_user:
                return await handler(event, data)
            user_id = actual_event.from_user.id
            bot = bot or actual_event.bot
            cb_data = actual_event.data or ""
            # Завжди пропускаємо кліки по реакції на новину та кнопку повторного показу новини
            if cb_data.startswith("news_react:") or cb_data.startswith("news_resend:"):
                return await handler(event, data)
        elif isinstance(actual_event, Message):
            if not actual_event.from_user:
                return await handler(event, data)
            user_id = actual_event.from_user.id
            bot = bot or actual_event.bot
        else:
            return await handler(event, data)

        # Пропускаємо первинне введення ПІБ при реєстрації стажера
        state_obj = data.get("state")
        if state_obj is not None:
            try:
                cur_state = await state_obj.get_state()
                if cur_state and cur_state.endswith("waiting_for_full_name"):
                    return await handler(event, data)
            except Exception:
                pass

        # Якщо це звільнений керівник — не показуємо промпт новин, віддаємо на стандартне блокування
        try:
            mgr = await get_manager_by_uid(user_id)
            if mgr and mgr.get("status") == "fired":
                return await handler(event, data)
        except Exception:
            pass

        # Імунітет для Адміністраторів/Розробників та власників (Сегеда, Радецький)
        if await is_news_gate_exempt_user(user_id):
            return await handler(event, data)

        # Швидкий O(1) прохід для користувачів без боргів по реакціях
        if user_id in _clean_users:
            return await handler(event, data)

        import database.news as news_db_module
        effective_db_path = self.db_path or news_db_module.DB_PATH

        pending = await get_pending_required_news_for_user(user_id, db_path=effective_db_path)
        if not pending:
            _clean_users.add(user_id)
            return await handler(event, data)

        oldest = pending[0]
        target_news_id = int(oldest["news_id"])
        total_pending = len(pending)

        if isinstance(actual_event, CallbackQuery):
            try:
                await actual_event.answer(
                    "🔒 Спочатку поставте реакцію (👍 🔥 😁 ❤️ 🤔) під новиною!",
                    show_alert=True,
                )
            except Exception:
                pass

        now = time.monotonic()
        prev_rem = _reminder_cooldown.get(user_id)
        should_send_chat_prompt = True
        if (
            isinstance(actual_event, CallbackQuery)
            and prev_rem is not None
            and prev_rem[0] == target_news_id
            and (now - prev_rem[1]) < REMINDER_COOLDOWN_SEC
        ):
            should_send_chat_prompt = False

        if should_send_chat_prompt and bot is not None:
            _reminder_cooldown[user_id] = (target_news_id, now)
            await send_news_gate_prompt(
                bot=bot,
                user_id=user_id,
                pending_item=oldest,
                total_pending=total_pending,
                db_path=effective_db_path,
            )

        # Зупиняємо виконання хендлера, НЕ очищаючи FSMContext
        return None
