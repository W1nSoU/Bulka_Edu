from __future__ import annotations
import asyncio
import sys
import re
import json
import aiosqlite
import html
import pytz
import calendar
import math
from typing import Optional, Union, Dict, Any, List
from pathlib import Path
from datetime import datetime # NEW IMPORT
from database import DB_PATH
from aiogram import Dispatcher, Bot
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, Message, InputMediaPhoto, FSInputFile
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.exceptions import TelegramBadRequest
from bot.config import MAIN_DEVELOPER_ID, DAYS_TOTAL, TIMEZONE
from bot.services.positions import get_all_positions, get_position_by_id, add_position, update_position_name, update_position_days, update_position_type, get_position_stats, delete_position
from bot.services.cities import get_all_cities, get_city_by_id, add_city, update_city_name, delete_city
from database.shops import (
    get_cities_with_shops,
    get_shops_by_city,
    get_all_shops,
    get_shop_by_id,
    get_shop_by_name,
    count_users_in_shop,
    get_shop_manager,
    set_shop_manager,
    get_active_managers_for_city,
    add_shop,
    rename_shop,
    change_shop_city,
    delete_shop_and_transfer_users,
)
from bot.services.logger import get_logger
logger = get_logger()
from bot.services.semantic_search import build_and_reset_embeddings
from bot.utils.message_utils import extract_message_html, sanitize_telegram_html
from database.users import (
    get_all_users,
    get_user_details,
    get_user_by_username,
    get_users_by_full_name, # NEW
    change_user_role,
    get_all_active_users,
    get_all_inactive_users,
    get_all_interns,
    get_all_workers,
    get_users_by_city,
    delete_user,
    register_user,
    get_reminder_history,
    get_reminder_history_count,
    get_user_progress,
    update_user_role,
    get_users_by_managers,
    get_users_by_shop,
    get_users_by_manager,
    count_users_by_shop,
    count_users_by_manager,
)
from database.hr import (
    is_developer_user,
    is_hr_user,
)
from database.managers import (
    get_all_managers,
    add_manager,
    delete_manager_by_uid,
    get_manager_by_uid,
    get_all_developers as get_all_devs_from_managers_db, # Alias to avoid name conflict if needed
    get_all_kerivnyky,
    is_territorial_user,
    is_observer_user,
    get_all_observers,
    get_observer_by_uid,
    delete_observer_by_uid,
    is_manager_trainee,
    promote_manager_trainee,
    get_managers_by_responsible,
    get_territorials_by_city,
    update_manager_name,
    update_manager_shops,
    fire_manager,
    search_managers,
    transfer_users_to_territorial_or_admin,
    count_users_in_shops,
    transfer_users_by_shops,
    update_manager_responsible,
    update_manager_process,
    update_territorial_city,
    update_territorial_type,
    update_observer_name,
    update_observer_responsible,
)

from bot.services.developer_actions import (
    parse_day_input,
    get_user_days_report,
    open_days_for_user,
    close_days_for_user,
    reset_days_for_user,
)
from database.materials import (
    get_unique_roles_from_materials,
    get_material_by_role_day_type,
    update_material_content,
    update_material_resource_url,
    add_or_update_material,
    delete_material_by_id,
    get_test_by_role_and_day,
    get_material_by_id, # NEW IMPORT
    toggle_test_status,
)
from database.tokens import get_token_stats, cleanup_expired_tokens, generate_token, get_active_multi_use_token, revoke_token
from database.analytics import (
    get_daily_stats,
    get_dropout_funnel,
    get_training_added_interns,
    clear_training_added_interns,
    get_training_added_cities,
    get_training_left_inactive,
    get_training_promoted,
    get_training_rejected,
)
from bot.services.health import get_health_status
from bot.services.reports import get_report_data, get_report_details, generate_xlsx_report # NEW IMPORT
from bot.services.test_parser import parse_test_input, format_test_display
from bot.services.learning_progress import get_days_overview, DayStatus
from bot.services.access import get_display_role # Import get_display_role
from bot.constants import AVAILABLE_ROLES, AVAILABLE_SHOPS, AVAILABLE_CITIES, POSITION_TYPES, VALID_POSITION_TYPES
from bot.keyboards import get_pagination_keyboard # Import get_pagination_keyboard
from bot.utils.paginator import split_text # NEW IMPORT
import json


class DeveloperStates(StatesGroup):
    waiting_user_search = State()
    waiting_delete_user = State()
    waiting_add_manager_id = State()
    waiting_add_manager_name = State()
    waiting_add_manager_city = State()
    waiting_add_manager_shops = State()
    waiting_delete_manager = State()
    waiting_days_status = State()
    waiting_days_open = State()
    waiting_days_close = State()
    waiting_days_reset = State()
    waiting_add_developer = State()
    waiting_add_developer_name = State()
    waiting_add_hr = State()
    # Стани для редагування матеріалів
    waiting_material_text = State()
    waiting_material_video = State()
    waiting_material_parts = State() # New state for multi-message input
    waiting_test_input = State() # State for editing tests
    waiting_fix_page = State() # New state for fixing a specific page content
    waiting_page_jump = State() # State for jumping to a specific page number
    waiting_complement_type = State() # Start/End/Between
    waiting_insert_start_idx = State() # First page index
    waiting_insert_end_idx = State() # Second page index
    waiting_complement_content = State() # New content to add
    waiting_insert_mode = State() # вибір: одна сторінка чи масив
    waiting_insert_array_content = State() # FSM цикл для вставки масиву до команди ГОТОВО
    waiting_replace_range = State() # очікування діапазону сторінок для заміни, напр. "3-5"
    waiting_replace_array_content = State() # FSM цикл для заміни до команди ГОТОВО
    waiting_replace_all_parts = State() # FSM цикл для повної заміни навчання в дні
    waiting_preview_page_edit = State() # редагування конкретної сторінки в попередньому перегляді
    waiting_announce_decision = State() # рішення щодо розсилки повідомлень користувачам
    waiting_announce_mode = State() # вибір режиму: вручну чи автоматично (і опціональний коментар)
    waiting_announce_comment = State() # очікування короткого коментаря зверху в авто-режимі
    waiting_announce_confirm = State() # превʼю та підтвердження перед стартом розсилки
    # Стани для оповіщення про зміни
    waiting_notify_decision = State()
    waiting_notify_message = State()
    # Стани для зміни даних користувача
    waiting_change_fullname = State()
    waiting_change_manager_id = State()
    waiting_change_role = State()
    waiting_change_city = State()
    # Стани для редагування відео матеріалів
    waiting_video_role = State()
    waiting_video_day = State()
    waiting_video_uploads = State()
    # Стани для управління посадами
    waiting_add_position_name = State()
    waiting_add_position_days = State()
    waiting_add_position_type = State()  # Вибір типу: ТЗ або ВВ
    waiting_edit_position_name = State()
    waiting_edit_position_days = State()
    # Стани для управління містами
    waiting_add_city_name = State()
    waiting_edit_city_name = State()
    # Стани для управління магазинами
    waiting_add_shop_name = State()
    waiting_edit_shop_name = State()
    waiting_photo_uploads = State() # New state for photo uploads
    waiting_syllabus_text = State() # State for editing syllabus

    # Стани для управління територіалами
    waiting_add_territorial_uid = State()
    waiting_add_territorial_city = State()
    waiting_add_territorial_type = State()   # Вибір типу: ТЗ або ВВ
    waiting_add_territorial_transfer = State() # Запит чи переносити керівників

    # Стани для управління та пошуку керівників
    waiting_search_manager = State()
    waiting_edit_manager_name = State()
    waiting_edit_manager_shops = State()
    waiting_edit_territorial_name = State()
    waiting_edit_observer_name = State()
    waiting_edit_developer_name = State()


class SurveyCreationStates(StatesGroup):
    waiting_title = State()
    waiting_photo_decision = State()
    waiting_photo = State()
    waiting_template = State()
    waiting_roles = State()
    waiting_city = State()
    confirm_launch = State()


class NewsCategoryStates(StatesGroup):
    waiting_name = State()


class NewsCreationStates(StatesGroup):
    waiting_content = State()
    selecting_categories = State()
    selecting_roles = State()
    confirm_dispatch = State()

async def _ensure_developer(callback: CallbackQuery, require_main: bool = False, allow_observer: bool = False, allow_territorial: bool = False) -> bool:
    user_id = callback.from_user.id
    is_dev = await is_developer_user(user_id)
    
    if require_main:
        # is_dev is only true if user is in 'developers' table AND is MAIN_DEVELOPER_ID
        is_dev = is_dev and user_id == MAIN_DEVELOPER_ID
    
    if allow_observer and not is_dev:
        if await is_observer_user(user_id):
            return True

    if allow_territorial and not is_dev:
        if await is_territorial_user(user_id):
            return True
            
    if not is_dev:
        try:
            await callback.answer("⛔️ Доступ заборонено. Ви не маєте відповідних прав.", show_alert=True)
        except Exception:
            pass
        return False
    return True

async def _check_access(callback: CallbackQuery) -> tuple[bool, bool, bool]:
    """
    Перевіряє доступ для панелі розробника/територіала/працівника офісу.
    Повертає кортеж (has_access, is_admin, is_territorial).
    Якщо доступу немає, показує alert.
    """
    user_id = callback.from_user.id
    is_admin = await is_developer_user(user_id)
    is_territorial = await is_territorial_user(user_id)
    is_observer = await is_observer_user(user_id)
    has_access = is_admin or is_territorial or is_observer
    
    if not has_access:
        try:
            await callback.answer("⛔️ Доступ заборонено. Ви не маєте потрібної ролі.", show_alert=True)
        except Exception:
            pass
            
    return has_access, is_admin, is_territorial


async def _send_in_chunks(message: Message, text: str, reply_markup=None, chunk_size: int = 3500):
    """
    Відправка довгих текстів частинами.
    - Якщо текст поміщається в один блок — оновлюємо поточне повідомлення (через _edit_or_answer).
    - Якщо ні — перший блок оновлює поточне повідомлення, решта надсилаються новими повідомленнями.
    """
    if len(text) <= chunk_size:
        await _edit_or_answer(message, text, reply_markup=reply_markup)
        return

    parts = []
    for line in text.split("\n"):
        if parts and len(parts[-1]) + len(line) + 1 <= chunk_size:
            parts[-1] += "\n" + line
        else:
            parts.append(line)

    # Першу частину показуємо реактивно в поточному повідомленні
    await _edit_or_answer(message, parts[0])

    # Проміжні частини без клавіатури
    for part in parts[1:-1]:
        await message.answer(part)

    # Остання частина з клавіатурою (якщо вона є)
    await message.answer(parts[-1], reply_markup=reply_markup)


def _admin_cho_keyboard(is_main_dev: bool, is_admin: bool, is_territorial: bool, is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = []
    if is_admin or is_observer or is_territorial:
        buttons.append([InlineKeyboardButton(text="📚 Навчальні матеріали", callback_data="dev_main_study")])
    buttons.append([InlineKeyboardButton(text="📊 Аналітика", callback_data="dev_main_analyt")])
    if is_admin or is_observer:
        buttons.append([InlineKeyboardButton(text="📨 Розсилки", callback_data="dev_broadcasts_menu")])
    buttons.append([InlineKeyboardButton(text="👥 Команда Bulka", callback_data="dev_main_team")])
    if is_admin or is_observer:
        buttons.append([InlineKeyboardButton(text="🛠 Інше", callback_data="dev_main_other")])
    buttons.append([InlineKeyboardButton(text="🏠 В головне меню", callback_data="main_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _admin_broadcasts_keyboard(is_admin: bool = True, is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = []
    if is_admin:
        buttons.append([InlineKeyboardButton(text="📋 Ознайомлення", callback_data="dev_an_ack_menu")])
        buttons.append([InlineKeyboardButton(text="📝 Опитування", callback_data="dev_surveys_menu")])
        buttons.append([InlineKeyboardButton(text="🎓 Атестація", callback_data="dev_attestation_menu")])
    if is_admin or is_observer:
        buttons.append([InlineKeyboardButton(text="📰 Новини", callback_data="dev_news_menu")])
        buttons.append([InlineKeyboardButton(text="🎁 Розіграші", callback_data="dev_raffles_menu")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="developer_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _admin_study_keyboard(is_observer: bool = False, is_territorial: bool = False) -> InlineKeyboardMarkup:
    row3 = []
    is_readonly = is_observer or is_territorial
    if not is_readonly:
        row3.append(InlineKeyboardButton(text="📚 Змінити змісти", callback_data="dev_syllabus_menu"))
    row3.append(InlineKeyboardButton(text="🧠 Нагадати тему", callback_data="remind_topic_global"))

    buttons = [
        [
            InlineKeyboardButton(text="📝 Матеріали", callback_data="dev_materials_menu"),
            InlineKeyboardButton(text="🎥 Відео", callback_data="dev_videos_menu")
        ],
        [
            InlineKeyboardButton(text="📝 Тести", callback_data="dev_tests_menu"),
            InlineKeyboardButton(text="🖼 Фото", callback_data="dev_photos_menu")
        ],
        row3,
    ]
    if not is_readonly:
        buttons.append([InlineKeyboardButton(text="📋 Інструкції", callback_data="dev_instructions_menu")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="developer_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _admin_analyt_keyboard(is_observer: bool = False) -> InlineKeyboardMarkup:
    row2 = [InlineKeyboardButton(text="📜 Історія нагадувань", callback_data="dev_reminder_history")]
    if not is_observer:
        row2.append(InlineKeyboardButton(text="📊 XLSX звіт", callback_data="dev_xlsx_menu"))
        
    buttons = [
        [
            InlineKeyboardButton(text="📊 Аналітика", callback_data="dev_analytics_menu"),
            InlineKeyboardButton(text="📊 Помилки тестів", callback_data="show_test_errors")
        ],
        row2,
        [InlineKeyboardButton(text="🔙 Назад", callback_data="developer_menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _admin_team_keyboard(is_admin: bool, is_territorial: bool, is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="👥 Користувачі", callback_data="dev_users_menu"),
            InlineKeyboardButton(text="👔 Команда Керівників", callback_data="dev_manage_managers")
        ]
    ]
    if is_admin or is_observer:
        buttons.append([InlineKeyboardButton(text="👨‍💻 Команда Адміністраторів", callback_data="dev_team_menu")])
        buttons.append([
            InlineKeyboardButton(text="🗺 Територіали", callback_data="dev_territorials_menu"),
            InlineKeyboardButton(text="👁 Працівники офісу", callback_data="dev_observers_menu")
        ])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="developer_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _admin_other_keyboard(is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="👔 Посади", callback_data="dev_positions_menu"),
            InlineKeyboardButton(text="🏙 Міста", callback_data="dev_cities_menu")
        ],
        [
            InlineKeyboardButton(text="🏪 Магазини", callback_data="dev_shops_menu")
        ],
    ]
    if is_observer:
        buttons.append([InlineKeyboardButton(text="💚 Health Status", callback_data="dev_health_status")])
    else:
        buttons.append([
            InlineKeyboardButton(text="🎟 Токени", callback_data="dev_tokens_menu"),
            InlineKeyboardButton(text="💚 Health Status", callback_data="dev_health_status")
        ])
        buttons.append([
            InlineKeyboardButton(text="⚙️ Сервісні функції", callback_data="dev_service_functions_menu")
        ])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="developer_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _service_functions_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="✅ Перевести завершених у працівники", callback_data="dev_users_bulk_promote")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_other")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def _show_admin_photo_menu(
    callback: CallbackQuery,
    photo_filename: str,
    caption: str,
    reply_markup: InlineKeyboardMarkup
):
    """
    Універсальний хелпер для головних панелей адмінки:
    - Якщо повідомлення вже має фото -> плавно змінює медіа (edit_media) або підпис (edit_caption).
    - Якщо повідомлення текстове або edit_media падає -> видаляє старе повідомлення і надсилає нове з фото.
    - Якщо фото файл не знайдено -> плавний текстовий фолбек.
    """
    photo_path = Path(photo_filename)
    if not photo_path.exists():
        if (Path("img/admin") / photo_filename).exists():
            photo_path = Path("img/admin") / photo_filename
        elif (Path("img") / photo_filename).exists():
            photo_path = Path("img") / photo_filename

    message = callback.message
    has_photo = bool(getattr(message, "photo", None))
    is_deleted = getattr(callback, "_message_deleted", False)

    if has_photo and not is_deleted and photo_path.exists():
        try:
            media = InputMediaPhoto(media=FSInputFile(str(photo_path)), caption=caption)
            await message.edit_media(media=media, reply_markup=reply_markup)
            try:
                await callback.answer()
            except Exception:
                pass
            return
        except Exception:
            pass
        try:
            await message.edit_caption(caption=caption, reply_markup=reply_markup)
            try:
                await callback.answer()
            except Exception:
                pass
            return
        except Exception:
            pass

    # Якщо повідомлення було текстовим (без фото) або видаленим, або редагування не вдалося:
    if message and not is_deleted:
        try:
            await message.delete()
        except Exception:
            pass

    if photo_path.exists():
        try:
            await message.answer_photo(
                photo=FSInputFile(str(photo_path)),
                caption=caption,
                reply_markup=reply_markup
            )
            try:
                await callback.answer()
            except Exception:
                pass
            return
        except Exception:
            pass

    # Фолбек на текст, якщо фото недоступне
    await message.answer(caption, reply_markup=reply_markup)
    try:
        await callback.answer()
    except Exception:
        pass


# Alias for backward compatibility
_send_or_edit_admin_photo = _show_admin_photo_menu


async def developer_menu_callback(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    is_main = callback.from_user.id == MAIN_DEVELOPER_ID
    is_observer = await is_observer_user(callback.from_user.id)
    
    if is_admin:
        caption_text = "🛠 <b>Панель Адміністратора</b>\nОберіть розділ для керування:"
    elif is_observer:
        caption_text = "👁 <b>Панель Працівника офісу</b>\nОберіть розділ для перегляду:"
    else:
        caption_text = "🛠 <b>Панель Територіала</b>\nОберіть розділ для керування:"
    
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_cho.jpg",
        caption_text,
        _admin_cho_keyboard(is_main, is_admin, is_territorial, is_observer=is_observer)
    )


async def dev_main_study_handler(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    is_observer = await is_observer_user(callback.from_user.id)
    if not has_access:
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_study.jpg",
        "📚 <b>Навчальні матеріали</b>",
        _admin_study_keyboard(is_observer=is_observer, is_territorial=is_territorial)
    )


async def dev_main_analyt_handler(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    is_observer = await is_observer_user(callback.from_user.id)
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_analyt.jpg",
        "📊 <b>Аналітика</b>",
        _admin_analyt_keyboard(is_observer=is_observer)
    )


async def dev_main_broadcasts_handler(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    is_observer = await is_observer_user(callback.from_user.id)
    if not has_access or (not is_admin and not is_observer):
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам та працівникам офісу.", show_alert=True)
        return
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_broadcasts.jpg",
        "📨 <b>Розсилки</b>\n\nОберіть розділ розсилок:",
        _admin_broadcasts_keyboard(is_admin=is_admin, is_observer=is_observer)
    )


async def dev_main_team_handler(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    is_observer = await is_observer_user(callback.from_user.id)
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_spus.jpg",
        "👥 <b>Команда Bulka</b>",
        _admin_team_keyboard(is_admin, is_territorial, is_observer=is_observer)
    )


async def dev_main_other_handler(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    is_observer = await is_observer_user(callback.from_user.id)
    if not has_access or (not is_admin and not is_observer):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_tools.jpg",
        "🛠 <b>Інше</b>",
        _admin_other_keyboard(is_observer=is_observer)
    )


async def dev_service_functions_handler(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_tools.jpg",
        "⚙️ <b>Сервісні функції</b>\n\nОберіть дію:",
        _service_functions_keyboard()
    )


async def _edit_or_answer(message: Message, text: str, reply_markup=None):
    """
    Helper: намагається оновити поточне повідомлення, а якщо не виходить — надсилає нове.
    Якщо текст занадто довгий для медіа-підпису (>1024), автоматично переходить на текст.
    Захищений від збоїв валідації HTML-розмітки Telegram.
    """
    clean_text = sanitize_telegram_html(text)

    # Якщо текст довший за ліміт підпису (з невеликим запасом), 
    # або якщо ми хочемо гарантувати доставку великого списку
    if len(clean_text) > 1000:
        try:
            await message.delete()
        except:
            pass
        try:
            return await message.answer(clean_text, reply_markup=reply_markup, parse_mode="HTML")
        except TelegramBadRequest as e:
            if "can't parse entities" in str(e).lower() or "tag" in str(e).lower():
                return await message.answer(clean_text, reply_markup=reply_markup, parse_mode=None)
            raise

    try:
        if message.photo:
            await message.edit_caption(caption=clean_text, reply_markup=reply_markup, parse_mode="HTML")
            return message
        await message.edit_text(clean_text, reply_markup=reply_markup, parse_mode="HTML")
        return message
    except TelegramBadRequest as e:
        error_message = str(e).lower()
        if "can't parse entities" in error_message or "tag" in error_message:
            try:
                if message.photo:
                    await message.edit_caption(caption=clean_text, reply_markup=reply_markup, parse_mode=None)
                else:
                    await message.edit_text(clean_text, reply_markup=reply_markup, parse_mode=None)
                return message
            except Exception:
                pass
        if "message to edit not found" in error_message or "there is no text in the message to edit" in error_message:
            try:
                await message.delete()
            except:
                pass
            try:
                return await message.answer(clean_text, reply_markup=reply_markup, parse_mode="HTML")
            except TelegramBadRequest:
                return await message.answer(clean_text, reply_markup=reply_markup, parse_mode=None)
        elif "message is not modified" in error_message:
            return message
        else:
            # Для будь-яких інших помилок (наприклад, MEDIA_CAPTION_TOO_LONG), 
            # намагаємося надіслати новим текстовим повідомленням
            try:
                await message.delete()
            except:
                pass
            try:
                return await message.answer(clean_text, reply_markup=reply_markup, parse_mode="HTML")
            except TelegramBadRequest:
                return await message.answer(clean_text, reply_markup=reply_markup, parse_mode=None)
    except Exception:
        try:
            await message.delete()
        except:
            pass
        try:
            return await message.answer(clean_text, reply_markup=reply_markup, parse_mode="HTML")
        except TelegramBadRequest:
            return await message.answer(clean_text, reply_markup=reply_markup, parse_mode=None)


async def _send_text_screen(callback: CallbackQuery, text: str, reply_markup=None):
    """
    Helper for text-only screens (lists, search prompt, shop/manager filter lists):
    - If current message has a photo or was marked as deleted, deletes it and sends clean text.
    - Otherwise edits text in place.
    """
    message = callback.message
    if not message:
        return None
    if getattr(message, "photo", None) or getattr(callback, "_message_deleted", False):
        try:
            await message.delete()
        except Exception:
            pass
        return await message.answer(text, reply_markup=reply_markup)
    return await _edit_or_answer(message, text, reply_markup=reply_markup)


async def _remember_panel(state: FSMContext, key: str, message: Message):
    await state.update_data(
        **{
            key: {
                "chat_id": message.chat.id,
                "message_id": message.message_id,
            }
        }
    )


async def _refresh_panel_view(bot, panel_info: Optional[dict], builder):
    if not panel_info:
        return
    chat_id = panel_info.get("chat_id")
    message_id = panel_info.get("message_id")
    if not chat_id or not message_id:
        return
    text, kb = await builder()
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=kb)
    except Exception:
        await bot.send_message(chat_id, text, reply_markup=kb)


from bot.utils import get_user_avatar_input, _send_or_edit_card_photo


async def _format_identity(user_id: int, fallback_name=None, fallback_username=None, bot: Optional[Bot] = None):
    # Пріоритет віддаємо даним, переданим напряму (з таблиці managers)
    full_name = fallback_name
    username = fallback_username

    # Якщо дані відсутні, пробуємо отримати їх з таблиці users як запасний варіант
    if not full_name or not username:
        profile = await get_user_details(user_id)
        if profile:
            if not full_name:
                full_name = profile.get("full_name")
            if not username:
                username = profile.get("username")

    # Якщо досі немає username або full_name за замовчуванням, і є bot - запитуємо Telegram API get_chat
    if (not username or not full_name or full_name in ("Головний Адміністратор", "Без імені")) and bot:
        try:
            chat = await bot.get_chat(user_id)
            if chat:
                if not username and chat.username:
                    username = chat.username
                t_fullname = f"{chat.first_name or ''} {chat.last_name or ''}".strip()
                if (not full_name or full_name in ("Головний Адміністратор", "Без імені")) and t_fullname:
                    full_name = t_fullname
                # Оновлюємо кеш в managers та users
                try:
                    async with aiosqlite.connect(DB_PATH) as db:
                        if username:
                            await db.execute("UPDATE managers SET username = ? WHERE uid = ?", (username, user_id))
                            await db.execute("UPDATE users SET username = ? WHERE user_id = ?", (username, user_id))
                        if t_fullname and full_name in ("Головний Адміністратор", "Без імені"):
                            await db.execute("UPDATE managers SET name = ? WHERE uid = ?", (t_fullname, user_id))
                        await db.commit()
                except Exception:
                    pass
        except Exception:
            pass

    # Фінальні перевірки, щоб уникнути None
    full_name = full_name or "Без імені"
    username = username or ""
    
    username_display = f"@{username}" if username else "без username"
    return full_name, username_display


async def _build_managers_team_view(is_admin: bool, is_territorial: bool, user_id: int, page: int = 0, bot: Optional[Bot] = None):
    """Список керівників з пагінацією, пошуком та прямим переходом до карток."""
    is_obs = await is_observer_user(user_id)
    if is_admin or is_obs:
        all_hrs = await get_all_kerivnyky()
    elif is_territorial:
        all_hrs = await get_managers_by_responsible(user_id)
    else:
        all_hrs = []
    
    city_abbr = {
        "Хмельницький": "ХМ",
        "Камʼянець-Подільський": "КП"
    }
    
    if not all_hrs:
        buttons = []
        if is_admin or is_territorial:
            buttons.append([InlineKeyboardButton(text="➕ Додати керівника", callback_data="dev_add_manager")])
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")])
        kb = InlineKeyboardMarkup(inline_keyboard=buttons)
        return "👔 <b>Команда керівників</b>\n\nПоки що немає", kb

    items_per_page = 10
    total_count = len(all_hrs)
    pages_total = (total_count + items_per_page - 1) // items_per_page
    
    if page < 0: page = 0
    if page >= pages_total and pages_total > 0: page = pages_total - 1
    
    start = page * items_per_page
    end = start + items_per_page
    paginated_hrs = all_hrs[start:end]
    
    lines = [f"👔 <b>Команда керівників</b> (Всього: {total_count}, Стор. {page + 1}/{pages_total})", "Натисніть на керівника для перегляду картки:", ""]
    
    buttons = [
        [InlineKeyboardButton(text="🔍 Пошук керівника", callback_data="dev_mgr_search_start")]
    ]
    
    for idx, hr in enumerate(paginated_hrs, start=start + 1):
        name, username = await _format_identity(
            hr["uid"],
            hr.get("full_name"),
            hr.get("username"),
            bot=bot,
        )
        
        shop_list = hr.get("shops") or []
        if isinstance(shop_list, str):
            try:
                shop_list = json.loads(shop_list)
            except Exception:
                shop_list = [shop_list] if shop_list else []
        shop_codes = [s.split(" ")[0] for s in shop_list]
        shops_str = ", ".join(shop_codes) if shop_codes else "Не вказано"
        
        city = hr.get("city")
        if not city and shop_list:
            from database.shops import get_shop_by_name
            first_shop = await get_shop_by_name(shop_list[0])
            if first_shop:
                city = first_shop.get("city")
            if not city:
                from bot.constants import AVAILABLE_SHOPS
                for city_name, city_shops in AVAILABLE_SHOPS.items():
                    if any(s in city_shops for s in shop_list):
                        city = city_name
                        break
        
        abbr = city_abbr.get(city, "??")
        
        is_trainee = hr.get("process") == "Керівник Стажер"
        if is_trainee:
            u_entry = await get_user_details(hr["uid"])
            cur_day = u_entry.get("current_block", 1) if u_entry else 1
            from database.positions import get_days_count_for_role
            total_days_mgr = await get_days_count_for_role("Керівник")
            btn_text = f"👔 {name} | 🎓 Стажер ({cur_day}/{total_days_mgr}) | {abbr}"
        else:
            btn_text = f"👔 {name} | {username} | {abbr}"
        buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"dev_mgr_view:{hr['uid']}")])
    
    # Кнопки навігації
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_mgr_page:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{pages_total}", callback_data="ignore"))
    if page < pages_total - 1:
        nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_mgr_page:{page + 1}"))
    
    if len(nav_row) > 1:
        buttons.append(nav_row)
        
    if is_admin or is_territorial:
        buttons.append([InlineKeyboardButton(text="➕ Додати керівника", callback_data="dev_add_manager")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")])
    
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


async def _build_dev_team_view(bot: Optional[Bot] = None, is_observer: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    """Builds the view for the Dev Team management panel with nice formatting and interactive inline cards."""
    developers = await get_all_devs_from_managers_db()
    
    # Сортуємо: головний розробник завжди перший
    developers.sort(key=lambda x: x["uid"] != MAIN_DEVELOPER_ID)
    
    lines = [
        f"👨‍💻 <b>Команда Адміністраторів (всього: {len(developers)})</b>",
        "Натисніть на адміністратора для перегляду картки:",
        ""
    ]
    buttons = []
    if not developers:
        lines.append("  Немає адміністраторів у команді.")
    else:
        for idx, dev in enumerate(developers, start=1):
            name, username = await _format_identity(
                dev["uid"], dev.get("full_name"), dev.get("username"), bot=bot
            )
            btn_text = f"👨‍💻 {name} | {username}"
            buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"dev_admin_view:{dev['uid']}")])
    
    if not is_observer:
        buttons.append([InlineKeyboardButton(text="➕ Додати адміністратора", callback_data="dev_add_dev")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")])
    
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


async def developer_dev_team_menu(callback: CallbackQuery, state: FSMContext):
    """Handler to show the Dev Team management menu."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    is_obs = await is_observer_user(callback.from_user.id)
    text, kb = await _build_dev_team_view(bot=callback.bot, is_observer=is_obs)
    await _send_or_edit_admin_photo(callback, "admin_spus.jpg", text, kb)
    await _remember_panel(state, "dev_panel", callback.message)


async def developer_admin_view(callback: CallbackQuery, state: FSMContext):
    """Відображає картку адміністратора з фото та системною аналітикою."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    try:
        admin_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)

    bot = callback.bot
    devs = await get_all_devs_from_managers_db()
    admin_info = next((d for d in devs if d["uid"] == admin_uid), None)
    
    name, username = await _format_identity(
        admin_uid, 
        admin_info.get("full_name") if admin_info else None,
        admin_info.get("username") if admin_info else None,
        bot=bot
    )
    
    role_label = "👑 Головний адміністратор" if admin_uid == MAIN_DEVELOPER_ID else "👨‍💻 Адміністратор"
    
    # Збираємо глобальну статистику
    async with aiosqlite.connect(DB_PATH) as db:
        c_all = await db.execute("SELECT COUNT(*) FROM users")
        total_users = (await c_all.fetchone())[0]
        
        c_interns = await db.execute(
            "SELECT COUNT(*) FROM users WHERE (status IS NULL OR status != 'Працівник') "
            "AND (role IS NULL OR role NOT IN ('Керівник', 'Керівник Стажер', 'Територіал', 'Працівник офісу', 'Наглядач', 'Developer', 'Адміністратор', 'HR'))"
        )
        total_interns = (await c_interns.fetchone())[0]
        
        c_workers = await db.execute("SELECT COUNT(*) FROM users WHERE status = 'Працівник'")
        total_workers = (await c_workers.fetchone())[0]
        
    managers = await get_all_kerivnyky()
    total_managers = len(managers)
    territorials = await get_all_territorials()
    total_territorials = len(territorials)
    
    caption = (
        f"<b>{role_label}:</b> {html.escape(name)}\n"
        f"👤 <b>Username:</b> {html.escape(username)}\n"
        f"🆔 <b>Telegram ID:</b> <code>{admin_uid}</code>\n"
        f"👑 <b>Роль:</b> {role_label}\n\n"
        f"📊 <b>Загальна статистика системи:</b>\n"
        f"• 👥 Всього користувачів: {total_users}\n"
        f"• 🎓 Активних стажерів: {total_interns}\n"
        f"• 👷 Випущених працівників: {total_workers}\n"
        f"• 👔 Керівників: {total_managers}\n"
        f"• 🗺 Територіалів: {total_territorials}"
    )
    
    is_obs = await is_observer_user(callback.from_user.id)
    buttons = []
    if not is_obs:
        buttons.append([InlineKeyboardButton(text="✍️ Редагувати", callback_data=f"dev_admin_edit_menu:{admin_uid}")])
        if admin_uid != MAIN_DEVELOPER_ID:
            buttons.append([InlineKeyboardButton(text="❌ Видалити адміністратора", callback_data=f"dev_remove_confirm:{admin_uid}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад до списку", callback_data="dev_team_menu")])
    
    photo_input = await get_user_avatar_input(bot, admin_uid)
    await _send_or_edit_card_photo(callback, photo_input, caption, InlineKeyboardMarkup(inline_keyboard=buttons))


# EDITING DEVELOPER / ADMIN (ПІБ)
async def developer_admin_edit_menu(callback: CallbackQuery, state: FSMContext):
    """Підменю редагування адміністратора."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        admin_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    devs = await get_all_devs_from_managers_db()
    admin_info = next((d for d in devs if d["uid"] == admin_uid), None)
    admin_name = admin_info.get("full_name") if admin_info else str(admin_uid)

    await state.clear()
    text = (
        f"✏️ <b>Редагування адміністратора {html.escape(admin_name)}</b>\n\n"
        f"Оберіть дію:"
    )
    buttons = [
        [InlineKeyboardButton(text="👤 Змінити ПІБ", callback_data=f"dev_admin_ch_name:{admin_uid}")],
        [InlineKeyboardButton(text="⬅️ Назад до картки", callback_data=f"dev_admin_view:{admin_uid}")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_admin_change_name_start(callback: CallbackQuery, state: FSMContext):
    """Початок зміни ПІБ адміністратора."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        admin_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    devs = await get_all_devs_from_managers_db()
    admin_info = next((d for d in devs if d["uid"] == admin_uid), None)
    admin_name = admin_info.get("full_name") if admin_info else str(admin_uid)

    await state.update_data(edit_admin_uid=admin_uid)
    await state.set_state(DeveloperStates.waiting_edit_developer_name)
    await _edit_or_answer(
        callback.message,
        f"Введіть нове ПІБ для адміністратора <b>{html.escape(admin_name)}</b> (мінімум 2 слова):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_admin_edit_menu:{admin_uid}")]
        ])
    )
    await callback.answer()


async def dev_admin_change_name_process(message: Message, state: FSMContext):
    """Обробка нового ПІБ адміністратора."""
    data = await state.get_data()
    admin_uid = data.get("edit_admin_uid")
    if not admin_uid:
        await state.clear()
        return

    new_name = (message.text or "").strip()
    if len(new_name.split()) < 2:
        await message.answer(
            "Будь ласка, введіть повне ім'я та прізвище (мінімум 2 слова).\nСпробуйте ще раз:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_admin_edit_menu:{admin_uid}")]
            ])
        )
        return

    await update_manager_name(admin_uid, new_name)
    await state.clear()
    await message.answer(
        f"✅ ПІБ адміністратора успішно змінено на <b>{html.escape(new_name)}</b>!",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ До картки адміністратора", callback_data=f"dev_admin_view:{admin_uid}")]
        ])
    )

async def developer_remove_dev_menu(callback: CallbackQuery, state: FSMContext):
    """Shows a menu to select a developer to remove."""
    if not await _ensure_developer(callback):
        return
    
    developers = await get_all_devs_from_managers_db()
    if not developers:
        await callback.answer("Немає адміністраторів для видалення.", show_alert=True)
        return
    
    buttons = []
    for dev in developers:
        name, _ = await _format_identity(dev["uid"], dev.get("full_name"))
        buttons.append([
            InlineKeyboardButton(
                text=f"❌ {name}", 
                callback_data=f"dev_remove_confirm:{dev['uid']}"
            )
        ])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_team_menu")])
    
    await _edit_or_answer(
        callback.message,
        "🗑 Оберіть адміністратора для видалення:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except TelegramBadRequest as e:
        if "query is too old" not in str(e):
            raise e

async def developer_remove_dev(callback: CallbackQuery, state: FSMContext):
    """Performs the removal of a developer after confirmation."""
    if not await _ensure_developer(callback):
        return
    
    try:
        user_id_to_remove = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Некоректний ID.", show_alert=True)
        return

    # Захист від видалення головного розробника
    if user_id_to_remove == MAIN_DEVELOPER_ID:
        await callback.answer(
            "⛔️ Ви не можете видалити головного адміністратора.",
            show_alert=True
        )
        return
        
    await delete_manager_by_uid(user_id_to_remove)
    await callback.answer(f"Адміністратора {user_id_to_remove} видалено з команди.", show_alert=True)
    
    # Оновлюємо вигляд меню
    await developer_dev_team_menu(callback, state)

# ---------- Users section ----------

def _users_menu_keyboard(is_admin: bool, is_territorial: bool, is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="👥 Персонал", callback_data="dev_users_staff")],
        [InlineKeyboardButton(text="🔍 Фільтри", callback_data="dev_users_filters")],
        [InlineKeyboardButton(text="🔎 Пошук", callback_data="dev_users_search")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _users_staff_keyboard(is_admin: bool, is_territorial: bool, is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="🎓 Стажери", callback_data="dev_users_interns"),
            InlineKeyboardButton(text="👷 Працівники", callback_data="dev_users_workers"),
        ],
        [
            InlineKeyboardButton(text="🎓 Стажери без керівника", callback_data="dev_users_interns_no_mgr"),
            InlineKeyboardButton(text="👷 Працівники без керівника", callback_data="dev_users_workers_no_mgr"),
        ],
        [
            InlineKeyboardButton(text="📋 Всі користувачі", callback_data="dev_users_list"),
        ],
    ]
    if is_admin or is_territorial:
        buttons.append([InlineKeyboardButton(text="➕ Додати", callback_data="dev_users_add")])

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_menu")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _users_filters_keyboard(is_admin: bool, is_territorial: bool, is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="🏙️ За містом", callback_data="dev_users_by_city"),
            InlineKeyboardButton(text="🏪 За магазинами", callback_data="dev_users_by_shop"),
        ],
        [
            InlineKeyboardButton(text="👔 За керівниками", callback_data="dev_users_by_manager"),
            InlineKeyboardButton(text="🏷️ За типом", callback_data="dev_users_by_type"),
        ],
        [
            InlineKeyboardButton(text="🚀 Активні стажери", callback_data="dev_users_active"),
            InlineKeyboardButton(text="😴 Неактивні", callback_data="dev_users_inactive"),
        ],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_menu")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

async def _get_users_menu_kb(user_id: int) -> InlineKeyboardMarkup:
    from database.hr import is_developer_user
    from database.managers import is_territorial_user, is_observer_user
    is_admin = await is_developer_user(user_id)
    is_territorial = await is_territorial_user(user_id)
    is_observer = await is_observer_user(user_id)
    return _users_menu_keyboard(is_admin, is_territorial, is_observer=is_observer)


async def _get_users_staff_kb(user_id: int) -> InlineKeyboardMarkup:
    from database.hr import is_developer_user
    from database.managers import is_territorial_user, is_observer_user
    is_admin = await is_developer_user(user_id)
    is_territorial = await is_territorial_user(user_id)
    is_observer = await is_observer_user(user_id)
    return _users_staff_keyboard(is_admin, is_territorial, is_observer=is_observer)


async def _get_users_filters_kb(user_id: int) -> InlineKeyboardMarkup:
    from database.hr import is_developer_user
    from database.managers import is_territorial_user, is_observer_user
    is_admin = await is_developer_user(user_id)
    is_territorial = await is_territorial_user(user_id)
    is_observer = await is_observer_user(user_id)
    return _users_filters_keyboard(is_admin, is_territorial, is_observer=is_observer)


def _cancel_keyboard(callback_data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Скасувати", callback_data=callback_data)]]
    )


async def _remember_panel(state: FSMContext, key: str, message: Message):
    await state.update_data(
        **{
            key: {
                "chat_id": message.chat.id,
                "message_id": message.message_id,
            }
        }
    )


async def _refresh_panel_view(bot, panel_info: Optional[dict], builder):
    if not panel_info:
        return
    chat_id = panel_info.get("chat_id")
    message_id = panel_info.get("message_id")
    if not chat_id or not message_id:
        return
    text, kb = await builder()
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=kb)
    except Exception:
        await bot.send_message(chat_id, text, reply_markup=kb)


async def _build_developer_team_view():
    developers = await get_all_devs_from_managers_db()
    text = (
        f"👨‍💻 <b>Команда Адміністраторів</b>\n"
        f"Усього учасників: <b>{len(developers)}</b>\n"
        "Оберіть адміністратора, щоб керувати його доступом, або додайте нового."
    )
    rows = []
    if developers:
        for dev in developers:
            name, _ = await _format_identity(
                dev["uid"], dev.get("full_name"), dev.get("username")
            )
            rows.append([
                InlineKeyboardButton(
                    text=f"{name} ({dev['uid']})",
                    callback_data=f"dev_team_member_{dev['uid']}",
                )
            ])
    rows.append([InlineKeyboardButton(text="➕ Додати адміністратора", callback_data="dev_add_developer")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def _build_hr_team_view():
    hrs = await get_all_kerivnyky()
    text = (
        f"👨‍💼 <b>Команда HR</b>\n"
        f"Усього учасників: <b>{len(hrs)}</b>\n"
        "Оберіть HR, щоб керувати доступом, або додайте нового."
    )
    rows = []
    if hrs:
        for hr in hrs:
            name, _ = await _format_identity(
                hr["uid"], hr.get("full_name"), hr.get("username")
            )
            rows.append([
                InlineKeyboardButton(
                    text=f"{name} ({hr['uid']})",
                    callback_data=f"hr_team_member_{hr['uid']}",
                )
            ])
    rows.append([InlineKeyboardButton(text="➕ Додати HR", callback_data="dev_add_hr")])
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="developer_menu")])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_prompt(callback: CallbackQuery, text: str, cancel_callback: str):
    kb = _cancel_keyboard(cancel_callback)
    msg = await _edit_or_answer(callback.message, text, reply_markup=kb)
    return {"chat_id": msg.chat.id, "message_id": msg.message_id}


async def _update_prompt_message(bot, prompt_info: Optional[dict], text: str, cancel_callback: str):
    if not prompt_info:
        return
    kb = _cancel_keyboard(cancel_callback)
    try:
        await bot.edit_message_text(
            chat_id=prompt_info["chat_id"],
            message_id=prompt_info["message_id"],
            text=text,
            reply_markup=kb,
        )
    except Exception:
        pass


async def developer_users_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_spus.jpg",
        "👥 <b>Користувачі</b>\n\nОберіть категорію:",
        await _get_users_menu_kb(callback.from_user.id),
    )


async def developer_users_staff_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_spus.jpg",
        "👥 <b>Персонал</b>\n\nОберіть категорію співробітників або дію:",
        await _get_users_staff_kb(callback.from_user.id),
    )


async def developer_users_filters_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_spus.jpg",
        "🔍 <b>Фільтри користувачів</b>\n\nОберіть параметр фільтрації:",
        await _get_users_filters_kb(callback.from_user.id),
    )

async def _filter_users_for_territorial(user_id: int, users: list) -> list:
    """
    Фільтрує список користувачів для територіала за:
      1) Містом (user.city == territorial.city)
      2) Типом посади (positions.territorial_type == territorial.territorial_type: 'ТЗ' або 'ВВ')
    Для адміністраторів повертає повний список без фільтрації.
    """
    from database.hr import is_developer_user
    if await is_developer_user(user_id):
        return users

    from database.managers import get_manager_by_uid
    from database.positions import get_all_positions
    
    mgr = await get_manager_by_uid(user_id)
    if not mgr or mgr.get("process") != "Територіал":
        return users
        
    t_city = (mgr.get("city") or "").strip().lower()
    t_type = (mgr.get("territorial_type") or "ТЗ").strip()
    
    positions = await get_all_positions()
    pos_type_map = {p["name"]: p.get("territorial_type", "ТЗ") for p in positions}
    
    filtered = []
    for u in users:
        u_city = (u.get("city") or "").strip().lower()
        u_role = u.get("role") or ""
        u_type = pos_type_map.get(u_role, "ТЗ")
        
        # Перевірка збігу міста та напрямку посади (ТЗ або ВВ)
        if u_city == t_city and u_type == t_type:
            filtered.append(u)
            
    return filtered


async def _developer_show_users_list(callback: CallbackQuery, users: list, title: str, mode: str, page: int = 0, show_day: bool = True):
    user_id = callback.from_user.id
    from database.hr import is_developer_user
    from database.managers import is_territorial_user
    is_admin = await is_developer_user(user_id)
    is_territorial = await is_territorial_user(user_id)
    if not users:
        await _edit_or_answer(callback.message, f"{title}\n\nСписок порожній.", reply_markup=await _get_users_menu_kb(callback.from_user.id))
        try:
             await callback.answer()
        except:
             pass
        return

    # Розрахунок пагінації
    items_per_page = 8
    total_count = len(users)
    pages_total = (total_count + items_per_page - 1) // items_per_page
    
    # Корекція поточної сторінки
    curr_page = page
    if curr_page < 0: curr_page = 0
    if curr_page >= pages_total and pages_total > 0: curr_page = pages_total - 1

    start_offset = curr_page * items_per_page
    end_offset = start_offset + items_per_page
    paginated_users = users[start_offset:end_offset]

    lines = [f"{title} (Всього: {total_count}, Стор. {curr_page + 1}/{pages_total})", ""]
    
    for idx, user in enumerate(paginated_users, start=start_offset + 1):
        # Визначаємо роль та посаду
        display_role = await get_display_role(user['user_id'])
        is_worker = user.get("status") == "Працівник"

        if display_role in ["Адміністратор", "Dev"]:
            job_title = "Адміністратор"
        elif display_role == "Керівник":
            job_title = "Керівник"
        elif display_role == "Територіал":
            job_title = "Територіал"
        elif display_role in ("Працівник офісу", "Наглядач"):
            job_title = "Працівник офісу"
        elif is_worker:
            job_title = user.get('role') or "Не вказано"
        else:
            job_title = user.get('role') or "Стажер"
            
        user_full_name = user.get('full_name', 'Без імені')
        user_username = user.get('username', 'немає')
        current_block = user.get('current_block', 1)
        
        # Витягуємо локацію (Місто + короткий номер магазину)
        user_city = user.get('city') or ''
        shop_full = user.get('shop', '') or ''
        shop_short = shop_full.split(' ')[0] if shop_full else ''
        
        loc_parts = []
        if user_city:
            loc_parts.append(user_city)
        if shop_short:
            loc_parts.append(shop_short)
        loc_str = " · ".join(loc_parts) if loc_parts else (shop_short or "Не вказано")

        # Екранування
        e_full_name = html.escape(user_full_name)
        e_username = html.escape(user_username)
        e_job = html.escape(job_title)
        e_loc = html.escape(loc_str)
        
        # Формуємо рядок: день показуємо тільки якщо show_day=True і це не привілейована роль / Працівник
        privileged = display_role in ["Адміністратор", "Dev", "Керівник", "Територіал", "Працівник офісу", "Наглядач"]
        if not show_day or privileged or is_worker:
            status_label = " | Статус: <b>Завершено</b>" if is_worker else ""
            info_line = f"   @{e_username} | Посада: <b>{e_job}</b> | {e_loc}{status_label}"
        else:
            info_line = f"   @{e_username} | Посада: <b>{e_job}</b> | {e_loc} | {current_block} день"
            
        lines.append(f"<b>{idx}. {e_full_name}</b> (ID: <code>{user['user_id']}</code>)")
        lines.append(info_line)
        lines.append("───────────────")

    pagination_buttons = []
    row = []
    if curr_page > 0:
        row.append(InlineKeyboardButton(text="⬅️ Попередня", callback_data=f"dev_users_pag:{mode}:{curr_page - 1}"))
    if curr_page < pages_total - 1:
        row.append(InlineKeyboardButton(text="Наступна ➡️", callback_data=f"dev_users_pag:{mode}:{curr_page + 1}"))
    if row:
        pagination_buttons.append(row)

    if mode == "interns":
        pagination_buttons.append([InlineKeyboardButton(text="📥 Вивантажити список", callback_data="dev_interns_export_xlsx")])
    elif mode == "workers":
        pagination_buttons.append([InlineKeyboardButton(text="📥 Вивантажити список", callback_data="dev_workers_export_xlsx")])

    back_target = "dev_users_staff" if mode in ("interns", "workers", "all", "interns_no_mgr", "workers_no_mgr") else "dev_users_filters"
    pagination_buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_target)])
    
    await _send_text_screen(
        callback,
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=pagination_buttons),
    )
    try:
        await callback.answer()
    except:
        pass

async def developer_list_users(callback: CallbackQuery, page: int = 0):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return
    users = await get_all_users()
    if is_territorial: users = await _filter_users_for_territorial(callback.from_user.id, users)
    await _developer_show_users_list(callback, users, "👥 <b>Всі користувачі</b>", "all", page)

async def developer_active_users(callback: CallbackQuery, page: int = 0):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return
    users = await get_all_active_users(days=3)
    if is_territorial: users = await _filter_users_for_territorial(callback.from_user.id, users)
    await _developer_show_users_list(callback, users, "🚀 <b>Активні стажери</b>", "active", page)

async def developer_inactive_users(callback: CallbackQuery, page: int = 0):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return
    users = await get_all_inactive_users(days=3)
    if is_territorial: users = await _filter_users_for_territorial(callback.from_user.id, users)
    await _developer_show_users_list(callback, users, "😴 <b>Неактивні стажери</b>", "inactive", page)

async def developer_list_interns(callback: CallbackQuery, page: int = 0):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return
    users = await get_all_interns()
    if is_territorial: users = await _filter_users_for_territorial(callback.from_user.id, users)
    await _developer_show_users_list(callback, users, "🎓 <b>Стажери</b>", "interns", page, show_day=True)

async def developer_list_workers(callback: CallbackQuery, page: int = 0):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return
    users = await get_all_workers()
    if is_territorial: users = await _filter_users_for_territorial(callback.from_user.id, users)
    await _developer_show_users_list(callback, users, "👷 <b>Працівники</b>", "workers", page, show_day=False)

async def developer_list_interns_no_manager(callback: CallbackQuery, page: int = 0):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return
    all_interns = await get_all_interns()
    if is_territorial:
        all_interns = await _filter_users_for_territorial(callback.from_user.id, all_interns)
    from database.managers import is_user_without_store_manager
    users = []
    for u in all_interns:
        if await is_user_without_store_manager(u):
            users.append(u)
    await _developer_show_users_list(callback, users, "🎓 <b>Стажери без керівника</b>", "interns_no_mgr", page, show_day=True)

async def developer_list_workers_no_manager(callback: CallbackQuery, page: int = 0):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return
    all_workers = await get_all_workers()
    if is_territorial:
        all_workers = await _filter_users_for_territorial(callback.from_user.id, all_workers)
    from database.managers import is_user_without_store_manager
    users = []
    for u in all_workers:
        if await is_user_without_store_manager(u):
            users.append(u)
    await _developer_show_users_list(callback, users, "👷 <b>Працівники без керівника</b>", "workers_no_mgr", page, show_day=False)

async def developer_bulk_promote_completed_interns(callback: CallbackQuery):
    """Масово переводить завершених стажерів у працівники."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return

    interns = await get_all_interns()
    promoted_count = 0

    from database.positions import get_days_count_for_role
    for intern in interns:
        progress = await get_user_progress(intern["user_id"])
        completed_days = sum(1 for p in progress if p.get("completed"))
        role = intern.get("role")
        role_days = await get_days_count_for_role(role) if role else DAYS_TOTAL
        if completed_days >= role_days:
            await update_user_role(intern["user_id"], "Працівник", actor_id=callback.from_user.id)
            promoted_count += 1

    if promoted_count == 0:
        text = (
            "✅ <b>Масовий перехід завершено.</b>\n\n"
            "Не знайдено стажерів, яких потрібно перевести у працівники."
        )
    else:
        text = (
            "✅ <b>Масовий перехід завершено.</b>\n\n"
            f"У статус <b>Працівник</b> переведено: <b>{promoted_count}</b>"
        )

    await _edit_or_answer(callback.message, text, reply_markup=await _get_users_menu_kb(callback.from_user.id))
    await callback.answer("Готово ✅")

async def developer_interns_export_xlsx(callback: CallbackQuery):
    """Вивантажує список усіх стажерів у xlsx з колонками Ім'я / День / Магазин / Керівник."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access: return

    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from aiogram.types import BufferedInputFile

    users = await get_all_interns()
    if is_territorial: users = await _filter_users_for_territorial(callback.from_user.id, users)

    # Збираємо імена керівників одним проходом (кешуємо щоб не дублювати запити)
    manager_cache: dict = {}
    for user in users:
        mid = user.get("manager_id")
        if mid and mid not in manager_cache:
            mgr = await get_manager_by_uid(mid)
            if mgr:
                manager_cache[mid] = mgr.get("full_name") or mgr.get("username") or str(mid)
            else:
                # Fallback: developer може бути тільки в таблиці users
                fallback = await get_user_details(mid)
                manager_cache[mid] = (fallback.get("full_name") or fallback.get("username") or str(mid)) if fallback else str(mid)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Стажери"

    # Заголовки
    headers = ["Ім'я", "День", "Магазин", "Керівник"]
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", fgColor="4472C4")
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    # Дані
    for row_idx, user in enumerate(users, start=2):
        shop_full = user.get("shop") or ""
        shop_short = shop_full.split(" ")[0] if shop_full else "—"
        manager_name = manager_cache.get(user.get("manager_id"), "—")
        ws.cell(row=row_idx, column=1, value=user.get("full_name") or user.get("username") or "—")
        ws.cell(row=row_idx, column=2, value=user.get("current_block") or 1)
        ws.cell(row=row_idx, column=3, value=shop_short)
        ws.cell(row=row_idx, column=4, value=manager_name)

    # Ширина колонок
    ws.column_dimensions["A"].width = 35
    ws.column_dimensions["B"].width = 8
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 30

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    await callback.message.answer_document(
        document=BufferedInputFile(buf.getvalue(), filename="Стажери.xlsx"),
        caption=f"📋 <b>Список стажерів</b> — {len(users)} осіб",
        parse_mode="HTML",
    )
    await callback.answer()

async def developer_workers_export_xlsx(callback: CallbackQuery):
    """Вивантажує список усіх працівників у xlsx з колонками Ім'я / Магазин / Керівник."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return

    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from aiogram.types import BufferedInputFile

    users = await get_all_workers()
    if is_territorial and not is_admin:
        users = await _filter_users_for_territorial(callback.from_user.id, users)

    manager_cache: dict = {}
    for user in users:
        mid = user.get("manager_id")
        if mid and mid not in manager_cache:
            mgr = await get_manager_by_uid(mid)
            if mgr:
                manager_cache[mid] = mgr.get("full_name") or mgr.get("username") or str(mid)
            else:
                fallback = await get_user_details(mid)
                manager_cache[mid] = (fallback.get("full_name") or fallback.get("username") or str(mid)) if fallback else str(mid)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Працівники"

    headers = ["Ім'я", "Посада", "Магазин", "Керівник"]
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(fill_type="solid", fgColor="217346")
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")

    for row_idx, user in enumerate(users, start=2):
        shop_full = user.get("shop") or ""
        shop_short = shop_full.split(" ")[0] if shop_full else "—"
        manager_name = manager_cache.get(user.get("manager_id"), "—")
        raw_role = user.get("role") or ""
        job_title = raw_role if raw_role and raw_role != "Працівник" else "—"
        ws.cell(row=row_idx, column=1, value=user.get("full_name") or user.get("username") or "—")
        ws.cell(row=row_idx, column=2, value=job_title)
        ws.cell(row=row_idx, column=3, value=shop_short)
        ws.cell(row=row_idx, column=4, value=manager_name)

    ws.column_dimensions["A"].width = 35
    ws.column_dimensions["B"].width = 25
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 30

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    await callback.message.answer_document(
        document=BufferedInputFile(buf.getvalue(), filename="Працівники.xlsx"),
        caption=f"👷 <b>Список працівників</b> — {len(users)} осіб",
        parse_mode="HTML",
    )
    await callback.answer()

async def _get_active_city_names() -> list[str]:
    cities_data = await get_all_cities()
    if cities_data:
        names = [c["name"] for c in cities_data if c.get("name")]
        if names:
            return names
    return list(AVAILABLE_CITIES)


async def _resolve_city_from_callback_val(raw_val: str) -> Optional[str]:
    """Розпізнає місто за індексом, ID або текстовою назвою (захист від BUTTON_DATA_INVALID > 64 байти)."""
    if not raw_val:
        return None
    if raw_val.isdigit():
        idx = int(raw_val)
        active_names = await _get_active_city_names()
        if 0 <= idx < len(active_names):
            return active_names[idx]
        if 0 <= idx < len(AVAILABLE_CITIES):
            return AVAILABLE_CITIES[idx]
        city_by_id = await get_city_by_id(idx)
        if city_by_id and city_by_id.get("name"):
            return city_by_id["name"]
    return raw_val


async def developer_users_by_city_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    
    if is_territorial and not is_admin:
        from database.managers import get_manager_by_uid
        mgr = await get_manager_by_uid(callback.from_user.id)
        city = (mgr.get("city") or "").strip()
        users = await get_users_by_city(city)
        users = await _filter_users_for_territorial(callback.from_user.id, users)
        await _developer_show_users_list(callback, users, f"🏙️ <b>Стажери: {city}</b>", f"city:{city}", 0)
        return

    active_cities = await _get_active_city_names()
    buttons = []
    for idx, city in enumerate(active_cities):
        buttons.append([InlineKeyboardButton(text=city, callback_data=f"dev_users_filter_city:{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_filters")])
    
    await _send_text_screen(
        callback,
        "🏙️ <b>Оберіть місто для фільтрації:</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try: await callback.answer()
    except: pass


async def developer_users_filter_city(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        raw_city = callback.data.split(":", 1)[1]
    except IndexError:
        return
    city = await _resolve_city_from_callback_val(raw_city)
    if not city:
        return
    users = await get_users_by_city(city)
    if is_territorial and not is_admin:
        users = await _filter_users_for_territorial(callback.from_user.id, users)
    await _developer_show_users_list(callback, users, f"🏙️ <b>Стажери: {city}</b>", f"city:{city}", 0)


async def developer_users_by_type_menu(callback: CallbackQuery):
    """Відображає меню вибору типу посади для фільтрації користувачів."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return

    buttons = [
        [
            InlineKeyboardButton(text="🏪 ТЗ", callback_data="dev_users_filter_type:ТЗ"),
            InlineKeyboardButton(text="🍞 ВВ", callback_data="dev_users_filter_type:ВВ"),
        ],
        [
            InlineKeyboardButton(text="📦 РЦ", callback_data="dev_users_filter_type:РЦ"),
            InlineKeyboardButton(text="🏢 ОФІС", callback_data="dev_users_filter_type:ОФІС"),
        ],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_filters")]
    ]

    await _send_text_screen(
        callback,
        "🏷️ <b>Фільтр за типом посади</b>\n\nОберіть тип посади для фільтрації:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except Exception:
        pass


async def developer_users_filter_type(callback: CallbackQuery):
    """Відображає список користувачів за обраним типом посади."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        t_type = callback.data.split(":")[1]
    except IndexError:
        return

    from database.users import get_users_by_position_type
    users = await get_users_by_position_type(t_type)
    if is_territorial and not is_admin:
        users = await _filter_users_for_territorial(callback.from_user.id, users)

    type_label = POSITION_TYPES.get(t_type, t_type)
    await _developer_show_users_list(callback, users, f"🏷️ <b>Користувачі: {type_label}</b>", f"type:{t_type}", 0)



# ---------- Advanced Filters: By Shop & By Manager ----------

async def developer_users_by_shop_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return

    if is_territorial and not is_admin:
        from database.managers import get_manager_by_uid
        mgr = await get_manager_by_uid(callback.from_user.id)
        t_city = (mgr.get("city") or "").strip()
        c_idx = 0
        for idx, c in enumerate(AVAILABLE_CITIES):
            if c.lower() == t_city.lower():
                c_idx = idx
                break
        await _show_shops_for_city_index(callback, c_idx, back_cb="dev_users_filters")
        return

    buttons = []
    for idx, city in enumerate(AVAILABLE_CITIES):
        buttons.append([InlineKeyboardButton(text=f"🏙️ {city}", callback_data=f"dev_u_cshop:{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_filters")])

    await _send_text_screen(
        callback,
        "🏪 <b>Фільтр за магазинами</b>\n\nОберіть місто:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except Exception:
        pass


async def _show_shops_for_city_index(callback: CallbackQuery, c_idx: int, back_cb: str):
    city = AVAILABLE_CITIES[c_idx] if c_idx < len(AVAILABLE_CITIES) else "Хмельницький"
    shops = await _get_shops_for_city(city)
    buttons = []
    for s_idx, shop in enumerate(shops):
        cnt = await count_users_by_shop(city, shop)
        label = f"🏪 {shop} ({cnt})"
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"dev_u_shop:{c_idx}:{s_idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_cb)])

    await _send_text_screen(
        callback,
        f"🏪 <b>Магазини міста {city}</b>\n\nОберіть магазин для перегляду співробітників:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except Exception:
        pass


async def developer_users_shop_city_select(callback: CallbackQuery):
    try:
        c_idx = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        return
    await _show_shops_for_city_index(callback, c_idx, back_cb="dev_users_by_shop")


async def developer_users_shop_selected(callback: CallbackQuery):
    try:
        parts = callback.data.split(":")
        c_idx = int(parts[1])
        s_idx = int(parts[2])
    except (IndexError, ValueError):
        return

    city = AVAILABLE_CITIES[c_idx] if c_idx < len(AVAILABLE_CITIES) else "Хмельницький"
    shops = await _get_shops_for_city(city)
    shop = shops[s_idx] if s_idx < len(shops) else ""

    users = await get_users_by_shop(city, shop)
    has_access, is_admin, is_territorial = await _check_access(callback)
    if is_territorial and not is_admin:
        users = await _filter_users_for_territorial(callback.from_user.id, users)
        back_to_shops = "dev_users_filters"
    else:
        back_to_shops = f"dev_u_cshop:{c_idx}"

    if not users:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=back_to_shops)]
        ])
        await _send_text_screen(
            callback,
            f"🏪 <b>{html.escape(shop)}</b> ({city})\n\nУ цьому магазині немає зареєстрованих співробітників.",
            reply_markup=kb
        )
        try:
            await callback.answer()
        except Exception:
            pass
        return

    buttons = []
    for u in users:
        name = u.get("full_name") or "Без імені"
        role = u.get("role") or "Співробітник"
        uid = u["user_id"]
        ret_code = f"sh_{c_idx}_{s_idx}"
        buttons.append([InlineKeyboardButton(text=f"👤 {name} | {role}", callback_data=f"dev_u_card:{uid}:{ret_code}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_to_shops)])

    await _send_text_screen(
        callback,
        f"🏪 <b>{html.escape(shop)}</b> ({city})\n\nВсього співробітників: <b>{len(users)}</b>\nОберіть співробітника для перегляду картки:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except Exception:
        pass


async def developer_users_by_manager_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    from database.managers import get_all_kerivnyky, get_manager_by_uid

    mgr_list = await get_all_kerivnyky()

    if is_territorial and not is_admin:
        t_mgr = await get_manager_by_uid(callback.from_user.id)
        t_city = (t_mgr.get("city") or "").strip().lower()
        mgr_list = [m for m in mgr_list if (m.get("city") or "").strip().lower() == t_city]

    buttons = []
    for m in mgr_list:
        m_uid = m["uid"]
        m_name = m.get("full_name") or f"ID {m_uid}"
        cnt = await count_users_by_manager(m_uid)
        buttons.append([InlineKeyboardButton(text=f"👔 {m_name} ({cnt})", callback_data=f"dev_u_mgr:{m_uid}")])

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_filters")])
    await _send_text_screen(
        callback,
        "👔 <b>Фільтр за керівниками</b>\n\nОберіть керівника для перегляду підпорядкованих працівників та стажерів:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except Exception:
        pass


async def developer_users_manager_selected(callback: CallbackQuery):
    try:
        mgr_uid = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        return

    from database.managers import get_manager_by_uid
    mgr = await get_manager_by_uid(mgr_uid)
    mgr_name = mgr.get("full_name") if mgr else f"ID {mgr_uid}"

    users = await get_users_by_manager(mgr_uid)
    has_access, is_admin, is_territorial = await _check_access(callback)
    if is_territorial and not is_admin:
        users = await _filter_users_for_territorial(callback.from_user.id, users)

    if not users:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_by_manager")]
        ])
        await _send_text_screen(
            callback,
            f"👔 <b>Керівник:</b> {html.escape(mgr_name)}\n\nУ цього керівника немає закріплених працівників або стажерів.",
            reply_markup=kb
        )
        try:
            await callback.answer()
        except Exception:
            pass
        return

    buttons = []
    for u in users:
        name = u.get("full_name") or "Без імені"
        role = u.get("role") or "Співробітник"
        uid = u["user_id"]
        ret_code = f"mg_{mgr_uid}"
        buttons.append([InlineKeyboardButton(text=f"👤 {name} | {role}", callback_data=f"dev_u_card:{uid}:{ret_code}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_by_manager")])

    await _send_text_screen(
        callback,
        f"👔 <b>Керівник:</b> {html.escape(mgr_name)}\n\nЗакріплено співробітників: <b>{len(users)}</b>\nОберіть співробітника для перегляду картки:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except Exception:
        pass


def _decode_back_callback(ret_code: str) -> str:
    if not ret_code or ret_code == "menu":
        return "dev_users_menu"
    if ret_code == "staff":
        return "dev_users_staff"
    if ret_code == "filters":
        return "dev_users_filters"
    if ret_code == "srch":
        return "dev_users_search"
    if ret_code.startswith("sh_"):
        parts = ret_code.split("_")
        return f"dev_u_shop:{parts[1]}:{parts[2]}"
    if ret_code.startswith("mg_"):
        mgr_id = ret_code.split("_")[1]
        return f"dev_u_mgr:{mgr_id}"
    if ret_code.startswith("ct_"):
        c_idx = ret_code.split("_")[1]
        city = AVAILABLE_CITIES[int(c_idx)] if int(c_idx) < len(AVAILABLE_CITIES) else ""
        return f"dev_users_filter_city:{city}"
    if ret_code.startswith("mgr_team_"):
        mgr_uid = ret_code.split("_")[2]
        return f"dev_mgr_view:{mgr_uid}"
    if ret_code == "mgr_team":
        return "dev_manage_managers"
    return ret_code


async def _show_user_profile_card(
    event: Union[CallbackQuery, Message],
    user_id: int,
    state: Optional[FSMContext] = None,
    back_callback: str = "dev_users_menu",
    ret_code: str = "menu"
):
    if state:
        await state.clear()

    bot = event.bot
    try:
        report = await get_user_days_report(user_id, bot=bot)
    except Exception:
        fallback_msg = "⚠️ Користувача не знайдено або дані видалено."
        if isinstance(event, CallbackQuery):
            await _send_text_screen(
                event,
                fallback_msg,
                reply_markup=await _get_users_menu_kb(event.from_user.id)
            )
        else:
            await event.answer(fallback_msg)
        return

    card_back_cb = f"dev_u_cback:{ret_code}"
    viewer_id = event.from_user.id
    is_obs = await is_observer_user(viewer_id)
    if is_obs:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=card_back_cb)]
        ])
    else:
        user_info = await get_user_details(user_id)
        card_buttons = []
        if user_info and user_info.get("status") != "Працівник":
            card_buttons.append([
                InlineKeyboardButton(text="🎓 Перевести у працівники", callback_data=f"dev_u_promote_prompt:{user_id}:{ret_code}")
            ])
        card_buttons.append([
            InlineKeyboardButton(text="📅 Навчальні дні", callback_data=f"dev_days_manage:{user_id}:{ret_code}"),
            InlineKeyboardButton(text="✍️ Змінити", callback_data=f"dev_user_modify:{user_id}:{ret_code}")
        ])
        card_buttons.append([
            InlineKeyboardButton(text="❌ Видалити", callback_data=f"dev_user_delete_confirm:{user_id}:{ret_code}"),
            InlineKeyboardButton(text="⬅️ Назад", callback_data=card_back_cb)
        ])
        kb = InlineKeyboardMarkup(inline_keyboard=card_buttons)

    photo_input = await get_user_avatar_input(bot, user_id)
    if isinstance(event, CallbackQuery):
        await _send_or_edit_card_photo(event, photo_input, report, reply_markup=kb)
    else:
        await event.answer_photo(photo_input, caption=report, reply_markup=kb, parse_mode="HTML")


async def developer_user_card_handler(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":", 2)
        user_id = int(parts[1])
        ret_code = parts[2] if len(parts) > 2 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка обробки картки.", show_alert=True)
        return

    back_cb = _decode_back_callback(ret_code)
    await _show_user_profile_card(callback, user_id, state=state, back_callback=back_cb, ret_code=ret_code)
    try:
        await callback.answer()
    except Exception:
        pass


async def developer_user_card_back_handler(callback: CallbackQuery, state: FSMContext):
    """
    Обробник повернення з картки користувача.
    Гарантовано та чітко видаляє фото картки працівника!
    """
    try:
        await callback.message.delete()
    except Exception:
        pass

    # Не мутуємо frozen Pydantic об'єкт — просто виставляємо прапор
    callback._message_deleted = True

    try:
        await callback.answer()
    except Exception:
        pass

    parts = callback.data.split(":", 1)
    ret_code = parts[1] if len(parts) > 1 else "menu"

    if ret_code == "srch":
        # Після пошуку повертаємось до меню «Користувачі», а не перезапускаємо пошук
        await developer_users_menu(callback)
    elif ret_code == "staff":
        await developer_users_staff_menu(callback)
    elif ret_code == "filters":
        await developer_users_filters_menu(callback)
    elif ret_code == "menu":
        await developer_users_menu(callback)
    elif ret_code.startswith("sh_"):
        sh_parts = ret_code.split("_")
        c_idx = int(sh_parts[1])
        s_idx = int(sh_parts[2])
        callback = callback.model_copy(update={"data": f"dev_u_shop:{c_idx}:{s_idx}"})
        await developer_users_shop_selected(callback)
    elif ret_code.startswith("mg_"):
        mgr_uid = int(ret_code.split("_")[1])
        callback = callback.model_copy(update={"data": f"dev_u_mgr:{mgr_uid}"})
        await developer_users_manager_selected(callback)
    elif ret_code.startswith("ct_"):
        c_idx = int(ret_code.split("_")[1])
        city = AVAILABLE_CITIES[c_idx] if c_idx < len(AVAILABLE_CITIES) else ""
        from database.users import get_all_users
        users = await get_all_users()
        city_users = [u for u in users if (u.get("city") or "").strip().lower() == city.lower()]
        await _developer_show_users_list(callback, city_users, f"🏙️ <b>Стажери: {city}</b>", f"city:{city}", 0)
    else:
        await developer_users_menu(callback)

async def developer_users_pagination_handler(callback: CallbackQuery):
    try:
        parts = callback.data.split(":")
        # Formats:
        # dev_users_pag:mode:page
        # dev_users_pag:city:CityName:page
        # dev_users_page:page (legacy)
        
        if len(parts) == 4 and parts[1] == "city":
            city = parts[2]
            page = int(parts[3])
            users = await get_users_by_city(city)
            await _developer_show_users_list(callback, users, f"🏙️ <b>Стажери: {city}</b>", f"city:{city}", page)
            return
        elif len(parts) == 4 and parts[1] == "type":
            t_type = parts[2]
            page = int(parts[3])
            from database.users import get_users_by_position_type
            users = await get_users_by_position_type(t_type)
            has_access, is_admin, is_territorial = await _check_access(callback)
            if is_territorial and not is_admin:
                users = await _filter_users_for_territorial(callback.from_user.id, users)
            type_label = POSITION_TYPES.get(t_type, t_type)
            await _developer_show_users_list(callback, users, f"🏷️ <b>Користувачі: {type_label}</b>", f"type:{t_type}", page)
            return
        elif len(parts) == 3:
            mode = parts[1]
            page = int(parts[2])
        else:
            mode = "all"
            page = int(parts[1])
            
    except (ValueError, IndexError):
        return

    if mode == "active":
        await developer_active_users(callback, page)
    elif mode == "inactive":
        await developer_inactive_users(callback, page)
    elif mode == "interns":
        await developer_list_interns(callback, page)
    elif mode == "workers":
        await developer_list_workers(callback, page)
    elif mode == "interns_no_mgr":
        await developer_list_interns_no_manager(callback, page)
    elif mode == "workers_no_mgr":
        await developer_list_workers_no_manager(callback, page)
    else:
        await developer_list_users(callback, page)


async def developer_request_user_search(callback: CallbackQuery, state: FSMContext):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    await state.set_state(DeveloperStates.waiting_user_search)
    await _send_text_screen(
        callback,
        "🔎 <b>Пошук користувача</b>\n\n"
        "Введіть один з варіантів:\n"
        "• ID користувача (наприклад, <code>123456</code>)\n"
        "• Username (наприклад, <code>@username</code>)\n"
        "• ПІБ (наприклад, <code>Іванов Іван</code>)\n\n"
        "<i>💡 Пошук не чутливий до регістру</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_menu")]
        ]),
    )
    try:
        await callback.answer()
    except Exception:
        pass


async def developer_process_user_search(message: Message, state: FSMContext):
    query = (message.text or "").strip()
    users = []
    
    if query.startswith("@"):
        user = await get_user_by_username(query)
        if user:
            users.append(user)
    elif query.isdigit():
        user = await get_user_details(int(query))
        if user:
            users.append(user)
    else:
        # Search by full name if it's not a username or ID
        users = await get_users_by_full_name(query)

    has_access, is_admin, is_territorial = await _check_access(message)
    if is_territorial and not is_admin:
        users = await _filter_users_for_territorial(message.from_user.id, users)

    if not users:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔍 Новий пошук", callback_data="dev_users_search")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_menu")]
        ])
        
        await message.answer(
            "❌ <b>Користувача не знайдено</b>\n\n"
            f"Ваш запит: <code>{query}</code>\n\n"
            "💡 <b>Поради:</b>\n"
            "• Перевірте правильність написання\n"
            "• Спробуйте ввести частину імені\n"
            "• Використайте ID якщо він відомий\n"
            "• Або натисніть /cancel для скасування",
            reply_markup=kb
        )
        return

    if len(users) == 1:
        # If only one user is found, show their profile card directly
        user = users[0]
        intern_id = int(user["user_id"])
        await _show_user_profile_card(message, intern_id, state=state, back_callback="dev_users_search", ret_code="srch")
    else:
        # If multiple users are found, show inline buttons
        display_users = users[:20]
        buttons = []
        for u in display_users:
            full_name = u.get('full_name', 'Без імені')
            user_id = u['user_id']
            real_role = await get_display_role(user_id)
            # Якщо це стажер — показуємо посаду, інакше — роль
            role_label = u.get('role', 'Стажер') if real_role == "Стажер" else real_role
            btn_text = f"👤 {full_name} | {role_label}"
            buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"dev_u_card:{user_id}:srch")])

        buttons.append([InlineKeyboardButton(text="🔍 Новий пошук", callback_data="dev_users_search")])
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_menu")])

        caption = f"👥 <b>Знайдено {len(users)} користувачів:</b>\nОберіть користувача для перегляду картки:"
        if len(users) > 20:
            caption += f"\n<i>(показано перші 20 з {len(users)})</i>"

        await message.answer(caption, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        await state.clear()

    await state.clear()


async def developer_request_delete_user(callback: CallbackQuery, state: FSMContext):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        if has_access: await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return
    await state.set_state(DeveloperStates.waiting_delete_user)
    await _edit_or_answer(
        callback.message,
        "❌ Введіть ID користувача, якого потрібно видалити:",
        reply_markup=await _get_users_menu_kb(callback.from_user.id),
    )
    await callback.answer()


async def developer_process_delete_user(message: Message, state: FSMContext):
    try:
        user_id = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("❌ ID повинен бути числом. Спробуйте ще раз.")
        return

    user = await get_user_details(user_id)
    if not user:
        await message.answer(f"❌ Користувача з ID {user_id} не знайдено.")
        await state.clear()
        return

    await delete_user(user_id)
    await message.answer(f"✅ Користувача <b>{user.get('full_name', 'Без імені')}</b> (ID: {user_id}) видалено.", reply_markup=await _get_users_menu_kb(message.from_user.id))
    await state.clear()


async def developer_users_add_start(callback: CallbackQuery, state: FSMContext):
    """Початок процесу створення посилання-запрошення для нового користувача/стажера."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (not is_admin and not is_territorial):
        await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return

    await state.clear()
    
    cities = await _get_active_city_names()

    buttons = []
    for idx, city in enumerate(cities):
        buttons.append([InlineKeyboardButton(text=city, callback_data=f"dev_users_add_city:{idx}")])
    buttons.append([InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_users_menu")])

    await _edit_or_answer(
        callback.message,
        "🏙️ <b>Звідки стажер / користувач?</b>\n\nОберіть місто:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


async def _get_shops_for_city(city: Optional[str]) -> list:
    if not city:
        return []
    from database.shops import get_shops_by_city
    db_shops = await get_shops_by_city(city)
    if not db_shops:
        norm = city.replace("'", "ʼ") if "'" in city else city.replace("ʼ", "'")
        db_shops = await get_shops_by_city(norm)
    if db_shops:
        return [s["name"] for s in db_shops]
    if city in AVAILABLE_SHOPS:
        return AVAILABLE_SHOPS[city]
    norm = city.replace("'", "ʼ")
    if norm in AVAILABLE_SHOPS:
        return AVAILABLE_SHOPS[norm]
    norm2 = city.replace("ʼ", "'")
    if norm2 in AVAILABLE_SHOPS:
        return AVAILABLE_SHOPS[norm2]
    return []


async def developer_users_add_city(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір міста та відображає магазини або переходить до посади."""
    try:
        raw_city = callback.data.split(":", 1)[1]
    except IndexError:
        return await callback.answer("Помилка даних міста.", show_alert=True)

    city = await _resolve_city_from_callback_val(raw_city)
    if not city:
        return await callback.answer("Помилка даних міста.", show_alert=True)

    await state.update_data(dev_add_city=city)
    shops = await _get_shops_for_city(city)

    if shops:
        buttons = []
        for i in range(0, len(shops), 2):
            row = []
            shop1 = shops[i]
            label1 = shop1[:30] + "..." if len(shop1) > 30 else shop1
            row.append(InlineKeyboardButton(text=label1, callback_data=f"dev_users_add_shop:{i}"))
            if i + 1 < len(shops):
                shop2 = shops[i + 1]
                label2 = shop2[:30] + "..." if len(shop2) > 30 else shop2
                row.append(InlineKeyboardButton(text=label2, callback_data=f"dev_users_add_shop:{i + 1}"))
            buttons.append(row)
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_add")])

        await _edit_or_answer(
            callback.message,
            f"🏙️ Місто: <b>{city}</b>\n\n🏪 <b>Оберіть магазин:</b>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
        await callback.answer()
    else:
        await state.update_data(dev_add_shop=None)
        await _show_dev_users_add_supervisor(callback, state, city, shop=None)


async def developer_users_add_shop(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір магазину та переходить до вибору відповідального."""
    data = await state.get_data()
    city = data.get("dev_add_city")
    if not city:
        await callback.answer("Помилка: місто не обрано.", show_alert=True)
        return await developer_users_add_start(callback, state)

    try:
        shop_idx = int(callback.data.split(":", 1)[1])
        shops = await _get_shops_for_city(city)
        shop = shops[shop_idx]
    except (IndexError, ValueError):
        shop = None

    await state.update_data(dev_add_shop=shop)
    await _show_dev_users_add_supervisor(callback, state, city, shop=shop)


def _format_short_name(full_name: str) -> str:
    parts = (full_name or "").strip().split()
    if len(parts) >= 3:
        return f"{parts[0]} {parts[1][0]}. {parts[2][0]}."
    elif len(parts) == 2:
        return f"{parts[0]} {parts[1][0]}."
    return full_name or "Без імені"


def _format_short_shops(shops_list: list) -> str:
    if not shops_list:
        return ""
    short_names = [s.split()[0] for s in shops_list if s]
    return ", ".join(short_names[:3])


async def _show_dev_users_add_supervisor(callback: CallbackQuery, state: FSMContext, city: str, shop: Optional[str], show_all_managers: bool = False):
    """Відображає вибір відповідального (керівник магазину, територіал, інші керівники міста або авто)."""
    from database.managers import get_city_supervisors
    sups = await get_city_supervisors(city, shop)
    shop_managers = sups.get("shop_managers", [])
    other_managers = sups.get("other_managers", [])
    territorials = sups.get("territorials", [])

    buttons = []

    # 1. Керівники обраного магазину
    for m in shop_managers:
        name_str = _format_short_name(m.get("full_name", "Керівник"))
        shops_str = f" ({_format_short_shops(m.get('shops_list', []))})" if m.get("shops_list") else ""
        btn_text = f"👔 {name_str}{shops_str}"
        buttons.append([InlineKeyboardButton(text=btn_text[:40], callback_data=f"dev_users_add_sup:{m['uid']}")])

    # 2. Територіали міста
    for t in territorials:
        name_str = _format_short_name(t.get("full_name", "Територіал"))
        t_type = (t.get("territorial_type") or "ТЗ").strip()
        btn_text = f"🗺 {name_str} (Територіал {t_type})"
        buttons.append([InlineKeyboardButton(text=btn_text[:40], callback_data=f"dev_users_add_sup:{t['uid']}")])

    # 3. Інші керівники міста
    if show_all_managers and other_managers:
        for m in other_managers:
            name_str = _format_short_name(m.get("full_name", "Керівник"))
            shops_str = f" ({_format_short_shops(m.get('shops_list', []))})" if m.get("shops_list") else ""
            btn_text = f"👔 {name_str}{shops_str}"
            buttons.append([InlineKeyboardButton(text=btn_text[:40], callback_data=f"dev_users_add_sup:{m['uid']}")])
    elif other_managers:
        buttons.append([InlineKeyboardButton(text=f"👔 Інші керівники міста ({len(other_managers)})", callback_data="dev_users_add_sup_more")])

    # 4. Автоматично за магазином
    buttons.append([InlineKeyboardButton(text="⚡️ Автоматично за магазином", callback_data="dev_users_add_sup:auto")])

    # 5. Назад
    active_cities_for_back = await _get_active_city_names()
    city_back_param = str(active_cities_for_back.index(city)) if city in active_cities_for_back else "0"
    back_cb = f"dev_users_add_city:{city_back_param}" if shop else "dev_users_add"
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_cb)])

    shop_text = f"\n🏪 Магазин: <b>{shop}</b>" if shop else ""
    text = (
        f"🏙️ Місто: <b>{city}</b>{shop_text}\n\n"
        f"👤 <b>До кого закріпити стажера?</b>\n"
        f"Оберіть керівника магазину або територіала міста:"
    )

    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    try:
        await callback.answer()
    except Exception:
        pass


async def developer_users_add_sup_more(callback: CallbackQuery, state: FSMContext):
    """Розгортає повний список керівників обраного міста."""
    data = await state.get_data()
    city = data.get("dev_add_city")
    shop = data.get("dev_add_shop")
    await _show_dev_users_add_supervisor(callback, state, city, shop=shop, show_all_managers=True)


async def developer_users_add_sup_choose(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір відповідального та переходить до вибору посади."""
    try:
        val = callback.data.split(":", 1)[1]
    except IndexError:
        return await callback.answer("Помилка вибору відповідального.", show_alert=True)

    target_uid = None if val == "auto" else int(val)
    await state.update_data(dev_add_target_supervisor=target_uid)

    data = await state.get_data()
    city = data.get("dev_add_city")
    shop = data.get("dev_add_shop")
    await _show_dev_users_add_roles(callback, state, city, shop=shop)


async def developer_users_add_back_sup(callback: CallbackQuery, state: FSMContext):
    """Повертає назад до вибору відповідального."""
    data = await state.get_data()
    city = data.get("dev_add_city")
    shop = data.get("dev_add_shop")
    await _show_dev_users_add_supervisor(callback, state, city, shop=shop)


async def _show_dev_users_add_roles(callback: CallbackQuery, state: FSMContext, city: str, shop: Optional[str]):
    """Відображає клавіатуру вибору посади для стажера."""
    positions = await get_all_positions()
    pos_names = [p["name"] for p in positions] if positions else AVAILABLE_ROLES

    # Якщо викликає територіал, фільтруємо посади за його напрямком (ТЗ або ВВ)
    from database.managers import get_manager_by_uid
    mgr = await get_manager_by_uid(callback.from_user.id)
    if mgr and mgr.get("process") == "Територіал":
        t_type = (mgr.get("territorial_type") or "ТЗ").strip()
        if positions:
            filtered = [p["name"] for p in positions if p.get("territorial_type", "ТЗ") == t_type]
            if filtered:
                pos_names = filtered

    await state.update_data(dev_add_roles=pos_names)

    buttons = []
    for i, role in enumerate(pos_names):
        label = role[:30] + "..." if len(role) > 30 else role
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"dev_users_add_role:{i}")])

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_add_back_sup")])

    shop_text = f"\n🏪 Магазин: <b>{shop}</b>" if shop else ""
    await _edit_or_answer(
        callback.message,
        f"🏙️ Місто: <b>{city}</b>{shop_text}\n\n💼 <b>Яка посада у стажера / користувача?</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


async def developer_users_add_role(callback: CallbackQuery, state: FSMContext):
    """Генерує 24-годинне унікальне посилання-запрошення для стажера."""
    data = await state.get_data()
    city = data.get("dev_add_city")
    shop = data.get("dev_add_shop")
    roles = data.get("dev_add_roles", AVAILABLE_ROLES)
    target_supervisor_uid = data.get("dev_add_target_supervisor")

    try:
        role_idx = int(callback.data.split(":", 1)[1])
        role = roles[role_idx]
    except (IndexError, ValueError):
        await callback.answer("Помилка даних посади.", show_alert=True)
        return

    creator_id = callback.from_user.id
    from database.positions import get_position_direction
    role_direction = await get_position_direction(role)
    is_rc_or_office = role_direction in ("РЦ", "ОФІС")

    if is_rc_or_office:
        token_manager_id = creator_id
        target_supervisor_uid = creator_id
        extra_data = {
            "creator_id": creator_id,
            "target_manager_id": creator_id,
            "role_direction": role_direction,
        }
    else:
        token_manager_id = target_supervisor_uid if target_supervisor_uid else creator_id
        extra_data = {
            "creator_id": creator_id,
            "target_manager_id": target_supervisor_uid
        }
    token = await generate_token(
        token_manager_id,
        role,
        city=city,
        shop=shop,
        expires_in_hours=24,
        extra_data=extra_data
    )

    try:
        bot_user = await callback.bot.get_me()
        bot_username = bot_user.username
    except Exception:
        bot_username = "BulkaBot"

    link = f"https://t.me/{bot_username}?start={token_manager_id}-{token}"
    shop_text = f"\n🏪 Магазин: <b>{shop}</b>" if shop else ""

    sup_text = ""
    if is_rc_or_office:
        sup_text = "\n👤 Закріплено за: <b>Адміністратор (ви)</b>"
    elif target_supervisor_uid:
        from database.managers import get_manager_by_uid
        sup_mgr = await get_manager_by_uid(target_supervisor_uid)
        if sup_mgr:
            p_label = "Територіал" if sup_mgr.get("process") == "Територіал" else "Керівник"
            sup_text = f"\n👤 Закріплено за: <b>{html.escape(sup_mgr.get('full_name', ''))} ({p_label})</b>"
    else:
        sup_text = "\n👤 Закріплення: <b>⚡️ Автоматично за магазином</b>"

    text = (
        f"✅ <b>Посилання створено!</b>\n\n"
        f"🏙️ Місто: <b>{city}</b>{shop_text}\n"
        f"💼 Посада: <b>{role}</b>"
        f"{sup_text}\n\n"
        f"🔗 <b>Посилання для стажера:</b>\n"
        f"{link}\n\n"
        f"⚠️ Посилання діє 24 години і лише для одного користувача."
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ До меню користувачів", callback_data="dev_users_menu")]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await state.clear()
    await callback.answer()


# ---------- Mentors section ----------

def _managers_menu_keyboard(is_admin: bool = True, is_territorial: bool = False) -> InlineKeyboardMarkup:
    keyboard = []
    keyboard.append([InlineKeyboardButton(text="📋 Список керівників", callback_data="dev_managers_list")])
    if is_admin or not is_territorial:
        keyboard.append([InlineKeyboardButton(text="➕ Додати керівника", callback_data="dev_manager_add")])
        keyboard.append([InlineKeyboardButton(text="🗑 Видалити керівника", callback_data="dev_manager_delete")])
    keyboard.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="developer_menu")])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


async def developer_managers_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    await _edit_or_answer(
        callback.message,
        "🧑‍🏫 <b>Керівники</b>\nОберіть дію:",
        reply_markup=_managers_menu_keyboard(is_admin, is_territorial),
    )
    await callback.answer()


async def developer_list_managers(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    managers = await get_all_kerivnyky()
    
    if is_territorial and not is_admin:
        my_managers = await get_managers_by_responsible(callback.from_user.id)
        my_mgr_ids = {m['uid'] for m in my_managers}
        managers = [m for m in managers if m['uid'] in my_mgr_ids]

    if not managers:
        await _edit_or_answer(
            callback.message,
            "ℹ️ У системі поки немає керівників.",
            reply_markup=_managers_menu_keyboard(is_admin, is_territorial),
        )
        await callback.answer()
        return

    lines = ["🧑‍🏫 <b>Список керівників</b>", ""]
    for idx, manager in enumerate(managers, 1):
        lines.append(
            f"{idx}. <b>{manager.get('full_name', 'Без імені')}</b> (uid: {manager.get('uid')})\n"
            f"   @{manager.get('username', 'немає')} · Посада: {manager.get('process', 'Не вказано')}"
        )
        if idx >= 50:
            lines.append("… Показано перших 50 керівників.")
            break
    await _edit_or_answer(
        callback.message,
        "\n".join(lines),
        reply_markup=_managers_menu_keyboard(is_admin, is_territorial),
    )
    await callback.answer()


async def developer_request_add_manager(callback: CallbackQuery, state: FSMContext):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        if has_access: await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return
    await state.set_state(DeveloperStates.waiting_add_manager)
    await _edit_or_answer(
        callback.message,
        "➕ Введіть дані керівника у форматі <code>ID;посада</code> (наприклад: <code>123456;Керівник магазину</code>).",
        reply_markup=_managers_menu_keyboard(is_admin, is_territorial),
    )
    await callback.answer()


async def developer_process_add_manager(message: Message, state: FSMContext):
    payload = (message.text or "")
    if ";" not in payload:
        await message.answer("❌ Невірний формат. Використайте <code>ID;посада</code>.")
        return
    user_id_part, process_part = payload.split(";", 1)
    try:
        uid = int(user_id_part.strip())
    except ValueError:
        await message.answer("❌ ID повинен бути числом.")
        return
    process = process_part.strip()
    if not process:
        await message.answer("❌ Посада не може бути порожньою.")
        return

    user = await get_user_details(uid)
    if not user:
        await message.answer("❌ Користувача з таким ID не знайдено.")
        await state.clear()
        return
    existing = await get_manager_by_uid(uid)
    if existing:
        await message.answer("⚠️ Користувач вже є керівником.")
        await state.clear()
        return
    await add_manager(uid, process)
    await message.answer(f"✅ Користувача {user.get('full_name', 'Без імені')} призначено керівником ({process}).", reply_markup=_managers_menu_keyboard())
    await state.clear()


async def developer_request_delete_manager(callback: CallbackQuery, state: FSMContext):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        if has_access: await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return
    await state.set_state(DeveloperStates.waiting_delete_manager)
    await _edit_or_answer(
        callback.message,
        "🗑 Введіть ID керівника для видалення:",
        reply_markup=_managers_menu_keyboard(is_admin, is_territorial),
    )
    await callback.answer()


async def developer_process_delete_manager(message: Message, state: FSMContext):
    try:
        uid = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("❌ ID повинен бути числом.")
        return

    manager = await get_manager_by_uid(uid)
    if not manager:
        await message.answer("❌ Керівника з таким ID не знайдено.")
        await state.clear()
        return

    await delete_manager_by_uid(uid)
    await message.answer(
        f"✅ Керівник {manager.get('full_name', 'Без імені')} (ID: {uid}) видалений.",
        reply_markup=_managers_menu_keyboard()
    )
    await state.clear()


# ---------- Days section ----------

def _days_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👀 Статус", callback_data="dev_days_status")],
        [InlineKeyboardButton(text="🔓 Відкрити дні", callback_data="dev_days_open")],
        [InlineKeyboardButton(text="🔒 Закрити дні", callback_data="dev_days_close")],
        [InlineKeyboardButton(text="🔄 Скинути прогрес", callback_data="dev_days_reset")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="developer_menu")]
    ])


async def developer_days_menu(callback: CallbackQuery):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        if has_access: await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return
    await _edit_or_answer(
        callback.message,
        "📅 <b>Навчальні дні</b>\nОберіть дію:",
        reply_markup=_days_menu_keyboard(),
    )
    await callback.answer()


async def developer_request_days_status(callback: CallbackQuery, state: FSMContext):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        if has_access: await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return
    await state.set_state(DeveloperStates.waiting_days_status)
    await _edit_or_answer(
        callback.message,
        "👀 Введіть ID стажера для перегляду статусу:",
        reply_markup=_days_menu_keyboard(),
    )
    await callback.answer()


async def developer_process_days_status(message: Message, state: FSMContext):
    try:
        user_id = int(message.text.strip())
    except (ValueError, AttributeError):
        await message.answer("❌ ID повинен бути числом.")
        return
    try:
        report = await get_user_days_report(user_id)
    except ValueError as exc:
        await message.answer(f"❌ {exc}")
        await state.clear()
        return
    await _send_in_chunks(message, report, reply_markup=_days_menu_keyboard())
    await state.clear()


async def developer_request_days_action(callback: CallbackQuery, state: FSMContext, action: str):
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        if has_access: await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return
    action_map = {
        "open": "🔓 Введіть дані у форматі <code>ID;дні</code> (приклад: <code>123456;3-5</code>) для відкриття.",
        "close": "🔒 Введіть <code>ID;дні</code>, які потрібно закрити (день 1 закрито бути не може).",
        "reset": "🔄 Введіть <code>ID;дні</code>, які потрібно скинути."
    }
    await state.set_state(getattr(DeveloperStates, f"waiting_days_{action}"))
    await _edit_or_answer(callback.message, action_map[action], reply_markup=_days_menu_keyboard())
    await callback.answer()


async def developer_request_days_open(callback: CallbackQuery, state: FSMContext):
    await developer_request_days_action(callback, state, "open")


async def developer_request_days_close(callback: CallbackQuery, state: FSMContext):
    await developer_request_days_action(callback, state, "close")


async def developer_request_days_reset(callback: CallbackQuery, state: FSMContext):
    await developer_request_days_action(callback, state, "reset")


async def _parse_user_days_payload(text: str):
    if ";" not in text:
        raise ValueError("Невірний формат. Використайте <code>ID;дні</code>.")
    user_part, days_part = text.split(";", 1)
    user_id = int(user_part.strip())
    days = parse_day_input(days_part.strip())
    if not days:
        raise ValueError("Невірний формат днів. Приклад: 3 або 3-5.")
    return user_id, days


async def developer_process_days_open(message: Message, state: FSMContext):
    try:
        user_id, days = await _parse_user_days_payload(message.text.strip())
        response = await open_days_for_user(user_id, days)
    except ValueError as exc:
        await message.answer(f"❌ {exc}")
        return
    await message.answer(response, reply_markup=_days_menu_keyboard())
    await state.clear()


async def developer_process_days_close(message: Message, state: FSMContext):
    try:
        user_id, days = await _parse_user_days_payload(message.text.strip())
        response = await close_days_for_user(user_id, days)
    except ValueError as exc:
        await message.answer(f"❌ {exc}")
        return
    await message.answer(response, reply_markup=_days_menu_keyboard())
    await state.clear()


async def developer_process_days_reset(message: Message, state: FSMContext):
    try:
        user_id, days = await _parse_user_days_payload(message.text.strip())
        response = await reset_days_for_user(user_id, days)
    except ValueError as exc:
        await message.answer(f"❌ {exc}")
        return
    await message.answer(response, reply_markup=_days_menu_keyboard())
    await state.clear()


# ---------- Developer management ----------

# ---------- Managers team (unified Dev + HR) ----------

async def developer_manage_managers_menu(callback: CallbackQuery, state: FSMContext, page: int = 0):
    """Об'єднане меню керівників з пагінацією."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    user_id = callback.from_user.id
    text, kb = await _build_managers_team_view(is_admin, is_territorial, user_id, page=page, bot=callback.bot)
    await _send_or_edit_admin_photo(callback, "admin_spus.jpg", text, kb)
    await _remember_panel(state, "managers_panel", callback.message)

async def developer_managers_pagination_handler(callback: CallbackQuery, state: FSMContext):
    """Обробник пагінації для списку керівників."""
    try:
        page = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        page = 0
    await developer_manage_managers_menu(callback, state, page=page)


async def developer_request_add_manager(callback: CallbackQuery, state: FSMContext):
    """Початок створення інвайт-посилання для керівника (доступно Адміністраторам та Територіалам)."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (not is_admin and not is_territorial):
        await callback.answer("Вам недоступна ця функція.", show_alert=True)
        return

    # Якщо викликає територіал, автоматично беремо його місто
    if is_territorial and not is_admin:
        mgr = await get_manager_by_uid(callback.from_user.id)
        city = mgr.get("city") if mgr else None
        if city:
            await state.update_data(manager_city=city, selected_shops=[])
            await state.set_state(DeveloperStates.waiting_add_manager_shops)
            kb = await _build_manager_shops_keyboard(city, [], is_territorial=True)
            await _edit_or_answer(
                callback.message,
                f"🏪 <b>Створення посилання для Керівника</b>\n"
                f"🏙️ Місто: <b>{city}</b>\n\n"
                f"Оберіть магазини (до 5), які закріплюються за цим керівником:",
                reply_markup=kb
            )
            await callback.answer()
            return
        else:
            await callback.answer("⚠️ Не вдалося визначити ваше місто. Зверніться до адміністратора.", show_alert=True)
            return

    # Для Адміністратора показуємо вибір міста
    await state.clear()
    active_cities = await _get_active_city_names()

    buttons = []
    for idx, c in enumerate(active_cities):
        buttons.append([InlineKeyboardButton(text=c, callback_data=f"dev_mgr_city_select:{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_manage_managers")])

    await _edit_or_answer(
        callback.message,
        "🏪 <b>Створення посилання для Керівника</b>\n\nОберіть місто для нового керівника:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await state.set_state(DeveloperStates.waiting_add_manager_city)
    await callback.answer()

async def developer_process_add_manager_city(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір міста адміністратором та відкриває меню вибору магазинів."""
    try:
        raw_city = callback.data.split(":", 1)[1]
    except IndexError:
        return await callback.answer("Помилка даних міста.", show_alert=True)

    city = await _resolve_city_from_callback_val(raw_city)
    if not city:
        return await callback.answer("Помилка даних міста.", show_alert=True)
        
    await state.update_data(manager_city=city, selected_shops=[])
    await state.set_state(DeveloperStates.waiting_add_manager_shops)
    
    kb = await _build_manager_shops_keyboard(city, [], is_territorial=False)
    await _edit_or_answer(
        callback.message,
        f"🏪 <b>Створення посилання для Керівника</b>\n"
        f"🏙️ Місто: <b>{city}</b>\n\n"
        f"Оберіть магазини (до 5), які закріплюються за цим керівником:",
        reply_markup=kb
    )
    await callback.answer()

async def _build_manager_shops_keyboard(city: str, selected_shops: list, is_territorial: bool = False) -> InlineKeyboardMarkup:
    """Будує інлайн-клавіатуру для мульти-вибору магазинів (максимум 5)."""
    shops_in_city = await _get_shops_for_city(city)
    
    buttons = []
    for i in range(0, len(shops_in_city), 2):
        row = []
        shop1 = shops_in_city[i]
        text1 = f"✅ {shop1}" if shop1 in selected_shops else shop1
        row.append(InlineKeyboardButton(text=text1, callback_data=f"dev_mgr_shop_toggle:{i}"))
        
        if i + 1 < len(shops_in_city):
            shop2 = shops_in_city[i+1]
            text2 = f"✅ {shop2}" if shop2 in selected_shops else shop2
            row.append(InlineKeyboardButton(text=text2, callback_data=f"dev_mgr_shop_toggle:{i+1}"))
        buttons.append(row)
    
    buttons.append([InlineKeyboardButton(text=f"✅ Готово ({len(selected_shops)}/5)", callback_data="dev_mgr_shop_done")])
    if is_territorial:
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_manage_managers")])
    else:
        buttons.append([InlineKeyboardButton(text="⬅️ Назад до міст", callback_data="dev_add_manager")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

async def developer_process_shop_selection(callback: CallbackQuery, state: FSMContext):
    """Обробляє перемикання вибору магазину з обмеженням максимум 5."""
    data = await state.get_data()
    city = data.get("manager_city")
    if not city:
        await callback.answer("Помилка: місто не обрано. Поверніться до меню додавання керівника.", show_alert=True)
        await state.clear()
        await developer_manage_managers_menu(callback, state)
        return
        
    try:
        shop_index = int(callback.data.split(":", 1)[1])
        shops_in_city = await _get_shops_for_city(city)
        shop_name = shops_in_city[shop_index]
    except (IndexError, ValueError):
        return await callback.answer("Помилка даних магазину.", show_alert=True)

    selected_shops = data.get("selected_shops", [])
    
    if shop_name in selected_shops:
        selected_shops.remove(shop_name)
    else:
        if len(selected_shops) >= 5:
            await callback.answer("⚠️ Можна обрати максимум 5 магазинів.", show_alert=True)
            return
        selected_shops.append(shop_name)
        
    await state.update_data(selected_shops=selected_shops)
    
    has_access, is_admin, is_territorial = await _check_access(callback)
    kb = await _build_manager_shops_keyboard(city, selected_shops, is_territorial=(is_territorial and not is_admin))
    await callback.message.edit_reply_markup(reply_markup=kb)
    await callback.answer()

async def developer_finish_shop_selection(callback: CallbackQuery, state: FSMContext):
    """Завершення вибору магазинів: якщо є працівники/стажери, запитує переведення, інакше генерує посилання."""
    data = await state.get_data()
    city = data.get("manager_city")
    selected_shops = data.get("selected_shops", [])
    
    if not city:
        await callback.answer("Помилка: місто не обрано.", show_alert=True)
        return await developer_manage_managers_menu(callback, state)

    shops_in_city = await _get_shops_for_city(city)
    if shops_in_city and not selected_shops:
        await callback.answer("⚠️ Будь ласка, оберіть хоча б один магазин.", show_alert=True)
        return

    interns_c, workers_c = await count_users_in_shops(city, selected_shops)
    total_users = interns_c + workers_c
    
    if total_users > 0:
        shops_joined = ", ".join(selected_shops)
        text = (
            f"🏪 <b>Створення посилання для Керівника</b>\n"
            f"🏙️ Місто: <b>{city}</b>\n"
            f"🏪 Обрані магазини: <b>{html.escape(shops_joined)}</b>\n\n"
            f"👥 У цих магазинах знайдено <b>{interns_c}</b> стажерів та <b>{workers_c}</b> працівників (закріплені за Територіалом/Адміністратором).\n\n"
            f"<b>Перевести їх під керівництво цього керівника після його реєстрації?</b>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Так, перевести", callback_data="dev_mgr_link_tr:yes")],
            [InlineKeyboardButton(text="❌ Ні, залишити як є", callback_data="dev_mgr_link_tr:no")],
            [InlineKeyboardButton(text="⬅️ Назад до магазинів", callback_data="dev_mgr_back_to_shops")]
        ])
        await _edit_or_answer(callback.message, text, reply_markup=kb)
        await callback.answer()
    else:
        await _create_manager_invite_link(callback, state, transfer_on_reg=0)

async def developer_mgr_link_transfer_choice(callback: CallbackQuery, state: FSMContext):
    """Обробляє рішення щодо переведення працівників і генерує посилання."""
    choice = callback.data.split(":")[1]
    transfer_on_reg = 1 if choice == "yes" else 0
    await _create_manager_invite_link(callback, state, transfer_on_reg=transfer_on_reg)

async def developer_mgr_back_to_shops(callback: CallbackQuery, state: FSMContext):
    """Повернення до вибору магазинів."""
    data = await state.get_data()
    city = data.get("manager_city")
    selected_shops = data.get("selected_shops", [])
    has_access, is_admin, is_territorial = await _check_access(callback)
    kb = await _build_manager_shops_keyboard(city, selected_shops, is_territorial=(is_territorial and not is_admin))
    await _edit_or_answer(
        callback.message,
        f"🏪 <b>Створення посилання для Керівника</b>\n"
        f"🏙️ Місто: <b>{city}</b>\n\n"
        f"Оберіть магазини (до 5), які закріплюються за цим керівником:",
        reply_markup=kb
    )
    await callback.answer()

async def _create_manager_invite_link(callback: CallbackQuery, state: FSMContext, transfer_on_reg: int):
    """Генерує 24-годинний інвайт-токен та виводить повідомлення з посиланням."""
    data = await state.get_data()
    city = data.get("manager_city")
    selected_shops = data.get("selected_shops", [])
    creator_id = callback.from_user.id
    
    has_access, is_admin, is_territorial = await _check_access(callback)
    if is_territorial and not is_admin:
        responsible_uid = creator_id
    else:
        city_territorials = await get_territorials_by_city(city)
        if city_territorials:
            responsible_uid = city_territorials[0]["uid"]
        else:
            responsible_uid = creator_id

    extra_data = {
        "shops": selected_shops,
        "responsible_uid": responsible_uid,
        "transfer_on_reg": transfer_on_reg
    }

    token = await generate_token(
        manager_id=creator_id,
        role="Керівник Стажер",
        city=city,
        shop=selected_shops,
        expires_in_hours=24,
        extra_data=extra_data,
        transfer_on_reg=transfer_on_reg
    )

    bot_user = await callback.bot.get_me()
    bot_username = bot_user.username
    invite_link = f"https://t.me/{bot_username}?start={creator_id}-{token}"

    shops_str = ", ".join(selected_shops) if selected_shops else "Усі магазини міста"
    transfer_label = "✅ Так (автоматично при реєстрації)" if transfer_on_reg else "❌ Ні (залишити як є)"

    text = (
        f"🔗 <b>Посилання для запрошення Керівника створено!</b>\n\n"
        f"🏙️ <b>Місто:</b> {city}\n"
        f"🏪 <b>Магазини:</b> {html.escape(shops_str)}\n"
        f"👥 <b>Переведення людей:</b> {transfer_label}\n"
        f"⏱️ <b>Термін дії:</b> 24 години\n\n"
        f"Надішліть це посилання майбутньому керівнику для проходження реєстрації:\n"
        f"{invite_link}"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ До списку керівників", callback_data="dev_manage_managers")]
    ])

    await state.clear()
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer("✅ Посилання успішно згенеровано!", show_alert=True)


async def developer_remove_manager_menu(callback: CallbackQuery, state: FSMContext):
    """Меню видалення керівника."""
    if not await _ensure_developer(callback):
        return
    
    hrs = await get_all_kerivnyky()
    if not hrs:
        await callback.answer("Немає керівників для видалення.", show_alert=True)
        return
    
    buttons = []
    for hr in hrs:
        name, _ = await _format_identity(hr["uid"], hr.get("full_name"), hr.get("username"))
        buttons.append([InlineKeyboardButton(
            text=f"❌ {name}",
            callback_data=f"mgr_remove:{hr['uid']}"
        )])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_manage_managers")])
    
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await _edit_or_answer(callback.message, "🗑 Оберіть керівника для видалення:", reply_markup=kb)
    await callback.answer()


async def developer_remove_manager(callback: CallbackQuery, state: FSMContext):
    """Видалення керівника."""
    if not await _ensure_developer(callback):
        return
    
    try:
        user_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Некоректний ID.", show_alert=True)
        return
    
    await delete_manager_by_uid(user_id)
    await callback.answer(f"Керівника {user_id} видалено.", show_alert=True)
    await developer_manage_managers_menu(callback, state)


async def manager_cancel_add(callback: CallbackQuery, state: FSMContext):
    """Скасування додавання керівника."""
    if not await _ensure_developer(callback):
        return
    await state.set_state(None)
    await state.update_data(mgr_prompt=None)
    await developer_manage_managers_menu(callback, state)
    await callback.answer("Додавання скасовано.", show_alert=True)


async def manager_team_back(callback: CallbackQuery, state: FSMContext):
    """Повернення до списку керівників."""
    await developer_manage_managers_menu(callback, state)


# ==============================================================================
# УПРАВЛІННЯ ТА ПОШУК КЕРІВНИКІВ (ПУНКТ 5)
# ==============================================================================

async def _build_manager_card(manager_uid: int, is_admin: bool, is_territorial: bool, is_observer: bool = False, bot: Optional[Bot] = None):
    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        return None
    
    async with aiosqlite.connect(DB_PATH) as db:
        c_interns = await db.execute(
            "SELECT COUNT(*) FROM users WHERE manager_id = ? AND (status IS NULL OR status != 'Працівник')",
            (manager_uid,)
        )
        interns_count = (await c_interns.fetchone())[0]
        c_workers = await db.execute(
            "SELECT COUNT(*) FROM users WHERE manager_id = ? AND status = 'Працівник'",
            (manager_uid,)
        )
        workers_count = (await c_workers.fetchone())[0]

    name, username = await _format_identity(mgr["uid"], mgr.get("full_name"), mgr.get("username"), bot=bot)
    city = mgr.get("city") or "Не вказано"
    shops_list = mgr.get("shops") or []
    if isinstance(shops_list, str):
        try:
            shops_list = json.loads(shops_list)
        except Exception:
            shops_list = [shops_list] if shops_list else []
    shops_str = ", ".join(shops_list) if shops_list else "Не призначено"
    
    resp_uid = mgr.get("responsible_uid")
    if resp_uid:
        resp_mgr = await get_manager_by_uid(resp_uid)
        if resp_mgr:
            t_type = resp_mgr.get("territorial_type") or "ТЗ"
            resp_label = f"🗺 Територіал: {resp_mgr.get('full_name', '')} ({t_type})"
        else:
            resp_label = f"🗺 Територіал (UID: {resp_uid})"
    else:
        resp_label = "👑 Адміністратор (пряме підпорядкування)"

    status_tag = ""
    if mgr.get("status") == "fired":
        status_tag = "\n⚠️ <b>Статус:</b> 🚫 Звільнений"

    trainee_info = ""
    if mgr.get("process") == "Керівник Стажер":
        u_entry = await get_user_details(manager_uid)
        cur_day = u_entry.get("current_block", 1) if u_entry else 1
        from database.positions import get_days_count_for_role
        total_days_mgr = await get_days_count_for_role("Керівник")
        trainee_info = f"\n\n🎓 <b>Навчання:</b> Керівник Стажер\n📅 <b>Прогрес:</b> День {cur_day} з {total_days_mgr}"

    text = (
        f"👔 <b>Керівник:</b> {html.escape(name)}\n"
        f"👤 <b>Username:</b> {html.escape(username)}\n"
        f"🆔 <b>Telegram ID:</b> <code>{mgr['uid']}</code>\n"
        f"🏙 <b>Місто:</b> {html.escape(city)}\n"
        f"🏪 <b>Магазини ({len(shops_list)}/5):</b> {html.escape(shops_str)}\n"
        f"🗺 <b>Відповідальний:</b> {html.escape(resp_label)}"
        f"{status_tag}"
        f"{trainee_info}\n\n"
        f"📊 <b>Підлеглі:</b>\n"
        f"• 🎓 Стажерів: {interns_count}\n"
        f"• 👷 Працівників: {workers_count}\n"
        f"• 👥 Всього: {interns_count + workers_count}"
    )

    buttons = []
    if mgr.get("process") == "Керівник Стажер" and mgr.get("status") != "fired" and not is_observer:
        buttons.append([InlineKeyboardButton(text="🎓 Перевести на Керівника", callback_data=f"dev_mgr_promote_ask:{manager_uid}")])
        buttons.append([InlineKeyboardButton(text="📅 Навчальні дні", callback_data=f"dev_days_manage:{manager_uid}:mgr_team")])
    if mgr.get("status") != "fired" and not is_observer:
        buttons.append([InlineKeyboardButton(text="✏️ Змінити", callback_data=f"dev_mgr_edit_menu:{manager_uid}")])
        if is_admin:
            buttons.append([InlineKeyboardButton(text="🔄 Перепривʼязати", callback_data=f"dev_mgr_reassign_menu:{manager_uid}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад до списку", callback_data="dev_manage_managers")])
    
    return text, InlineKeyboardMarkup(inline_keyboard=buttons)


async def _build_edit_shops_keyboard(city: str, selected_shops: list, manager_uid: int) -> InlineKeyboardMarkup:
    """Builds keyboard for editing manager shops with multi-select."""
    shops_in_city = await _get_shops_for_city(city)
    
    buttons = []
    for i in range(0, len(shops_in_city), 2):
        row = []
        shop1 = shops_in_city[i]
        text1 = f"✅ {shop1}" if shop1 in selected_shops else shop1
        row.append(InlineKeyboardButton(text=text1, callback_data=f"dev_mgr_eshop_toggle:{i}"))
        
        if i + 1 < len(shops_in_city):
            shop2 = shops_in_city[i+1]
            text2 = f"✅ {shop2}" if shop2 in selected_shops else shop2
            row.append(InlineKeyboardButton(text=text2, callback_data=f"dev_mgr_eshop_toggle:{i+1}"))
        buttons.append(row)
    
    buttons.append([InlineKeyboardButton(text="✅ Готово", callback_data=f"dev_mgr_eshop_done:{manager_uid}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Скасувати", callback_data=f"dev_mgr_view:{manager_uid}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def dev_mgr_view(callback: CallbackQuery, state: FSMContext):
    """Відображає картку керівника з його фото."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        manager_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)
        
    is_obs = await is_observer_user(callback.from_user.id)
    card_data = await _build_manager_card(manager_uid, is_admin, is_territorial, is_observer=is_obs, bot=callback.bot)
    if not card_data:
        await callback.answer("Керівника не знайдено!", show_alert=True)
        return
    text, kb = card_data
    photo_input = await get_user_avatar_input(callback.bot, manager_uid)
    await _send_or_edit_card_photo(callback, photo_input, text, reply_markup=kb)


async def dev_mgr_promote_ask(callback: CallbackQuery, state: FSMContext):
    """Підтвердження переведення керівника-стажера в статус повноцінного керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        manager_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)

    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        return await callback.answer("Керівника не знайдено!", show_alert=True)

    if mgr.get("process") != "Керівник Стажер":
        return await callback.answer("Керівник уже переведений або не є стажером.", show_alert=True)

    full_name = mgr.get("full_name") or str(manager_uid)
    text = (
        f"🎓 <b>Підтвердження переведення на Керівника</b>\n\n"
        f"Ви дійсно бажаєте перевести співробітника <b>{html.escape(full_name)}</b> у статус повноцінного Керівника?\n\n"
        f"• Навчальні дні стажера будуть офіційно завершені.\n"
        f"• Статус у системі зміниться на «Керівник».\n"
        f"• Співробітник отримає сповіщення про успішне завершення стажування."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Так, перевести", callback_data=f"dev_mgr_promote_confirm:{manager_uid}")],
        [InlineKeyboardButton(text="⬅️ Скасувати", callback_data=f"dev_mgr_view:{manager_uid}")]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def dev_mgr_promote_confirm(callback: CallbackQuery, state: FSMContext):
    """Обробник остаточного переведення керівника-стажера."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        manager_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)

    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        return await callback.answer("Керівника не знайдено!", show_alert=True)

    if mgr.get("process") != "Керівник Стажер":
        await callback.answer("Керівник вже має статус повноцінного Керівника.", show_alert=True)
    else:
        from database.managers import promote_manager_trainee
        promoted = await promote_manager_trainee(manager_uid)
        if promoted:
            try:
                congrat_text = (
                    "🎉 <b>Вітаємо!</b>\n\n"
                    "Ваше навчання та стажування на посаду Керівника успішно завершено!\n"
                    "Вам надано повний доступ до функціоналу Керівника в системі Bulka Education."
                )
                await callback.bot.send_message(chat_id=manager_uid, text=congrat_text, parse_mode="HTML")
            except Exception:
                pass
            await callback.answer("🎓 Керівника успішно переведено!", show_alert=True)
        else:
            await callback.answer("Не вдалося оновити статус.", show_alert=True)

    is_obs = await is_observer_user(callback.from_user.id)
    card_data = await _build_manager_card(manager_uid, is_admin, is_territorial, is_observer=is_obs, bot=callback.bot)
    if card_data:
        text, kb = card_data
        photo_input = await get_user_avatar_input(callback.bot, manager_uid)
        await _send_or_edit_card_photo(callback, photo_input, text, reply_markup=kb)


async def dev_mgr_search_start(callback: CallbackQuery, state: FSMContext):
    """Початок FSM-пошуку керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    await state.set_state(DeveloperStates.waiting_search_manager)
    await _edit_or_answer(
        callback.message,
        "🔍 <b>Пошук керівника</b>\nВведіть ПІБ, прізвище, @username або Telegram ID:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_manage_managers")]
        ])
    )
    await callback.answer()


async def dev_mgr_search_process(message: Message, state: FSMContext):
    """Обробляє введення пошукового запиту для керівників."""
    user_id = message.from_user.id
    is_admin = await is_developer_user(user_id)
    is_territorial = await is_territorial_user(user_id)
    
    if not is_admin and not is_territorial:
        await state.clear()
        return

    query = message.text.strip()
    results = await search_managers(query, is_admin=is_admin, territorial_uid=user_id if is_territorial else None)
    
    if not results:
        await message.answer(
            f"❌ За запитом «<b>{html.escape(query)}</b>» керівників не знайдено.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔍 Шукати знову", callback_data="dev_mgr_search_start")],
                [InlineKeyboardButton(text="⬅️ До списку керівників", callback_data="dev_manage_managers")]
            ])
        )
        return
        
    if len(results) == 1:
        await state.clear()
        card_data = await _build_manager_card(results[0]["uid"], is_admin, is_territorial)
        if card_data:
            text, kb = card_data
            await message.answer(text, reply_markup=kb)
        return
        
    await state.clear()
    buttons = []
    for m in results:
        name, _ = await _format_identity(m["uid"], m.get("full_name"), m.get("username"))
        shops = ", ".join(m.get("shops") or []) or "—"
        city = m.get("city") or ""
        tag = f" ({city})" if city else ""
        buttons.append([
            InlineKeyboardButton(text=f"👔 {name}{tag} | {shops}", callback_data=f"dev_mgr_view:{m['uid']}")
        ])
    buttons.append([InlineKeyboardButton(text="🔍 Новий пошук", callback_data="dev_mgr_search_start")])
    buttons.append([InlineKeyboardButton(text="⬅️ До списку керівників", callback_data="dev_manage_managers")])
    
    await message.answer(
        f"🔍 Знайдено <b>{len(results)}</b> керівників за запитом «<b>{html.escape(query)}</b>»:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )


async def dev_mgr_edit_menu(callback: CallbackQuery, state: FSMContext):
    """Підменю редагування керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    manager_uid = int(callback.data.split(":")[1])
    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        await callback.answer("Керівника не знайдено!", show_alert=True)
        return
    
    curr_proc = (mgr.get("process") or "Керівник").strip()
    target_proc = "Керівник Стажер" if curr_proc == "Керівник" else "Керівник"
    status_btn_text = f"🎓 Роль: {curr_proc} ➔ {target_proc}"

    text = f"✏️ <b>Редагування керівника {html.escape(mgr.get('full_name') or str(manager_uid))}</b>\nОберіть дію:"
    buttons = [
        [
            InlineKeyboardButton(text="🏪 Змінити магазин", callback_data=f"dev_mgr_ch_shops:{manager_uid}"),
            InlineKeyboardButton(text="🏙️ Змінити місто", callback_data=f"dev_mgr_ch_city:{manager_uid}")
        ],
        [
            InlineKeyboardButton(text="👤 Змінити ПІБ", callback_data=f"dev_mgr_ch_name:{manager_uid}"),
            InlineKeyboardButton(text=status_btn_text, callback_data=f"dev_mgr_ch_status:{manager_uid}")
        ],
        [InlineKeyboardButton(text="🚫 Звільнити", callback_data=f"dev_mgr_fire_ask:{manager_uid}")],
        [InlineKeyboardButton(text="⬅️ Назад до картки", callback_data=f"dev_mgr_view:{manager_uid}")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_mgr_toggle_status_handler(callback: CallbackQuery, state: FSMContext):
    """Перемикач ролі керівника ('Керівник' <-> 'Керівник Стажер')."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        manager_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        await callback.answer("Керівника не знайдено!", show_alert=True)
        return

    curr_proc = (mgr.get("process") or "Керівник").strip()
    target_proc = "Керівник Стажер" if curr_proc == "Керівник" else "Керівник"

    success = await update_manager_process(manager_uid, target_proc)
    if success:
        await callback.answer(f"✅ Роль оновлено: {target_proc}", show_alert=True)
    else:
        await callback.answer("⚠️ Не вдалося оновити роль у базі.", show_alert=True)

    updated_cb = callback.model_copy(update={"data": f"dev_mgr_edit_menu:{manager_uid}"})
    await dev_mgr_edit_menu(updated_cb, state)


async def dev_mgr_change_name_start(callback: CallbackQuery, state: FSMContext):
    """Початок зміни ПІБ керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    manager_uid = int(callback.data.split(":")[1])
    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        await callback.answer("Керівника не знайдено!", show_alert=True)
        return
    
    await state.update_data(edit_mgr_uid=manager_uid)
    await state.set_state(DeveloperStates.waiting_edit_manager_name)
    await _edit_or_answer(
        callback.message,
        f"Введіть нове ПІБ для керівника <b>{html.escape(mgr.get('full_name') or '')}</b> (мінімум 2 слова):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_mgr_view:{manager_uid}")]
        ])
    )
    await callback.answer()


async def dev_mgr_change_name_process(message: Message, state: FSMContext):
    """Обробка нового ПІБ керівника."""
    data = await state.get_data()
    manager_uid = data.get("edit_mgr_uid")
    if not manager_uid:
        await state.clear()
        return
    
    new_name = message.text.strip()
    if len(new_name.split()) < 2:
        await message.answer("Будь ласка, введіть повне ім'я та прізвище (мінімум 2 слова).")
        return
    
    await update_manager_name(manager_uid, new_name)
    await state.clear()
    
    card_data = await _build_manager_card(manager_uid, True, False)
    if card_data:
        text, kb = card_data
        await message.answer(f"✅ ПІБ оновлено на <b>{html.escape(new_name)}</b>!\n\n{text}", reply_markup=kb)


async def dev_mgr_change_shops_start(callback: CallbackQuery, state: FSMContext):
    """Початок зміни магазинів керівника з підтягуванням поточних магазинів."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    manager_uid = int(callback.data.split(":")[1])
    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        await callback.answer("Керівника не знайдено!", show_alert=True)
        return
    
    city = mgr.get("city") or "Хмельницький"
    current_shops = mgr.get("shops") or []
    if isinstance(current_shops, str):
        try:
            current_shops = json.loads(current_shops)
        except Exception:
            current_shops = [current_shops]
    current_shops = list(current_shops)
    
    # Зберігаємо стан: початкові магазини та поточний вибір
    await state.update_data(
        edit_mgr_uid=manager_uid,
        manager_city=city,
        original_shops=list(current_shops),
        selected_shops=list(current_shops)
    )
    await state.set_state(DeveloperStates.waiting_edit_manager_shops)
    
    kb = await _build_edit_shops_keyboard(city, current_shops, manager_uid)
    shops_in_city = await _get_shops_for_city(city)
    empty_hint = ""
    if not shops_in_city:
        empty_hint = "\n\n⚠️ <i>У цьому місті ще немає доданих магазинів. Ви можете додати їх у меню «Керування магазинами» або зберегти без привʼязки точок.</i>"
    await _edit_or_answer(
        callback.message,
        f"🏪 Зміна магазинів для керівника <b>{html.escape(mgr.get('full_name') or '')}</b> (місто {city}):\n\n"
        f"Оберіть магазини (до 5):\n"
        f"<i>💡 Працівники відкріплених магазинів будуть автоматично передані Територіалу після збереження.</i>"
        f"{empty_hint}",
        reply_markup=kb
    )
    await callback.answer()


async def dev_mgr_change_city_start(callback: CallbackQuery, state: FSMContext):
    """Початок зміни міста для керівника: вибір зі списку активних міст."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        manager_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)

    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        return await callback.answer("Керівника не знайдено!", show_alert=True)

    current_city = (mgr.get("city") or "").strip()
    active_cities = await _get_active_city_names()

    buttons = []
    for idx, c in enumerate(active_cities):
        label = f"🏙️ {c} (поточне)" if c.lower() == current_city.lower() else c
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"dev_mgr_city_set:{manager_uid}:{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Скасувати", callback_data=f"dev_mgr_edit_menu:{manager_uid}")])

    await _edit_or_answer(
        callback.message,
        f"🏙️ <b>Зміна міста для керівника {html.escape(mgr.get('full_name') or str(manager_uid))}</b>\n\n"
        f"Поточне місто: <b>{html.escape(current_city or 'Не вказано')}</b>\n\n"
        f"Оберіть нове місто зі списку нижче:\n"
        f"<i>💡 Зверніть увагу: при зміні міста поточні магазини будуть відкріплені, "
        f"а їхні працівники автоматично передані Територіалу. "
        f"Після зміни міста ви одразу зможете закріпити магазини у новому місті.</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def dev_mgr_process_city_set(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір нового міста для керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    try:
        parts = callback.data.split(":")
        manager_uid = int(parts[1])
        raw_city = parts[2]
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)

    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        return await callback.answer("Керівника не знайдено!", show_alert=True)

    new_city = await _resolve_city_from_callback_val(raw_city)
    if not new_city:
        return await callback.answer("Помилка розпізнавання міста.", show_alert=True)

    current_city = (mgr.get("city") or "").strip()
    if new_city.lower() == current_city.lower():
        return await callback.answer("Керівник уже закріплений за цим містом.", show_alert=True)

    from database.managers import update_manager_city
    await update_manager_city(manager_uid, new_city)

    # Встановлюємо FSM стан для вибору магазинів у новому місті
    await state.update_data(
        edit_mgr_uid=manager_uid,
        manager_city=new_city,
        original_shops=[],
        selected_shops=[]
    )
    await state.set_state(DeveloperStates.waiting_edit_manager_shops)

    kb = await _build_edit_shops_keyboard(new_city, [], manager_uid)
    shops_in_city = await _get_shops_for_city(new_city)
    empty_hint = ""
    if not shops_in_city:
        empty_hint = "\n\n⚠️ <i>У цьому місті ще немає доданих магазинів. Ви можете додати їх у меню «Керування магазинами» або зберегти без привʼязки точок.</i>"

    await _edit_or_answer(
        callback.message,
        f"✅ Місто змінено на <b>{html.escape(new_city)}</b>!\n\n"
        f"🏪 Тепер оберіть магазини для керівника <b>{html.escape(mgr.get('full_name') or '')}</b> (до 5):\n"
        f"<i>💡 Працівники відкріплених магазинів минулого міста автоматично передані Територіалу.</i>"
        f"{empty_hint}",
        reply_markup=kb
    )
    await callback.answer("Місто успішно змінено!", show_alert=False)


async def dev_mgr_edit_shop_toggle(callback: CallbackQuery, state: FSMContext):
    """Перемикання магазину під час редагування."""
    data = await state.get_data()
    city = data.get("manager_city")
    manager_uid = data.get("edit_mgr_uid")
    if not city or not manager_uid:
        await state.clear()
        await callback.answer("Помилка стану.", show_alert=True)
        return
        
    try:
        shop_index = int(callback.data.split(":", 1)[1])
        shops_in_city = await _get_shops_for_city(city)
        shop_name = shops_in_city[shop_index]
    except (IndexError, ValueError):
        return await callback.answer("Помилка даних магазину.", show_alert=True)

    selected_shops = data.get("selected_shops", [])
    if shop_name in selected_shops:
        selected_shops.remove(shop_name)
    else:
        if len(selected_shops) >= 5:
            await callback.answer("⚠️ Можна обрати максимум 5 магазинів.", show_alert=True)
            return
        selected_shops.append(shop_name)
        
    await state.update_data(selected_shops=selected_shops)
    kb = await _build_edit_shops_keyboard(city, selected_shops, manager_uid)
    await callback.message.edit_reply_markup(reply_markup=kb)
    await callback.answer()


async def dev_mgr_edit_shop_done(callback: CallbackQuery, state: FSMContext):
    """Завершення зміни магазинів керівника з розрахунком дельти та переведенням."""
    manager_uid = int(callback.data.split(":")[1])
    data = await state.get_data()
    city = data.get("manager_city") or "Хмельницький"
    original_shops = data.get("original_shops", [])
    selected_shops = data.get("selected_shops", [])
    
    # 1. Оновлюємо список магазинів керівника
    await update_manager_shops(manager_uid, city, selected_shops)
    
    # 2. Розраховуємо різницю
    removed_shops = [s for s in original_shops if s not in selected_shops]
    added_shops = [s for s in selected_shops if s not in original_shops]
    
    # 3. Відкріплені магазини: працівників і стажерів автоматично передаємо до Територіала міста
    from database.managers import (
        reassign_removed_shops_users_to_territorial,
        count_unassigned_or_territorial_users_in_shops,
        transfer_shop_users_to_manager
    )
    if removed_shops:
        await reassign_removed_shops_users_to_territorial(city, removed_shops, manager_uid)
        
    # 4. Додані магазини: перевіряємо, чи є співробітники під Територіалом/Адміном
    interns_c, workers_c = await count_unassigned_or_territorial_users_in_shops(city, added_shops, exclude_manager_uid=manager_uid)
    total_new = interns_c + workers_c
    
    if total_new > 0:
        # Зберігаємо дані для переведення при підтвердженні
        await state.update_data(transfer_added_shops=added_shops, transfer_mgr_uid=manager_uid, transfer_city=city)
        shops_joined = ", ".join(selected_shops)
        text = (
            f"✅ Магазини оновлено: <b>{html.escape(shops_joined)}</b>.\n\n"
            f"👥 У доданих магазинах знайдено <b>{interns_c}</b> стажерів та <b>{workers_c}</b> працівників (закріплених за Територіалом).\n"
            f"Перевести їх під керівництво цього керівника?"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Так, перевести", callback_data=f"dev_mgr_tr_yes:{manager_uid}")],
            [InlineKeyboardButton(text="❌ Ні, залишити як є", callback_data=f"dev_mgr_view:{manager_uid}")]
        ])
        await _edit_or_answer(callback.message, text, reply_markup=kb)
        await callback.answer()
    else:
        await state.clear()
        await callback.answer("✅ Магазини успішно оновлено!", show_alert=True)
        has_access, is_admin, is_territorial = await _check_access(callback)
        is_obs = await is_observer_user(callback.from_user.id)
        card_data = await _build_manager_card(manager_uid, is_admin, is_territorial, is_observer=is_obs, bot=callback.bot)
        if card_data:
            text, kb = card_data
            photo_input = await get_user_avatar_input(callback.bot, manager_uid)
            await _send_or_edit_card_photo(callback, photo_input, text, reply_markup=kb)


async def dev_mgr_transfer_shops_yes(callback: CallbackQuery, state: FSMContext):
    """Підтвердження переведення стажерів/працівників нових магазинів до керівника."""
    manager_uid = int(callback.data.split(":")[1])
    data = await state.get_data()
    added_shops = data.get("transfer_added_shops")
    city = data.get("transfer_city")
    
    if not added_shops or not city:
        mgr = await get_manager_by_uid(manager_uid)
        if mgr:
            city = mgr.get("city") or "Хмельницький"
            added_shops = mgr.get("shops") or []
            if isinstance(added_shops, str):
                try:
                    added_shops = json.loads(added_shops)
                except Exception:
                    added_shops = [added_shops]
                    
    from database.managers import transfer_shop_users_to_manager
    transferred = await transfer_shop_users_to_manager(city, added_shops, manager_uid)
    await state.clear()
    await callback.answer(f"✅ Переведено {transferred} співробітників під керівництво!", show_alert=True)
    
    has_access, is_admin, is_territorial = await _check_access(callback)
    is_obs = await is_observer_user(callback.from_user.id)
    card_data = await _build_manager_card(manager_uid, is_admin, is_territorial, is_observer=is_obs, bot=callback.bot)
    if card_data:
        text, kb = card_data
        photo_input = await get_user_avatar_input(callback.bot, manager_uid)
        await _send_or_edit_card_photo(callback, photo_input, text, reply_markup=kb)


async def dev_mgr_fire_ask(callback: CallbackQuery, state: FSMContext):
    """Діалог підтвердження звільнення керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    manager_uid = int(callback.data.split(":")[1])
    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        await callback.answer("Керівника не знайдено!", show_alert=True)
        return
        
    name = mgr.get("full_name") or str(manager_uid)
    async with aiosqlite.connect(DB_PATH) as db:
        c_interns = await db.execute("SELECT COUNT(*) FROM users WHERE manager_id = ? AND (status IS NULL OR status != 'Працівник')", (manager_uid,))
        interns_count = (await c_interns.fetchone())[0]
        c_workers = await db.execute("SELECT COUNT(*) FROM users WHERE manager_id = ? AND status = 'Працівник'", (manager_uid,))
        workers_count = (await c_workers.fetchone())[0]

    target_name = "Адміністратора"
    if mgr.get("responsible_uid"):
        r_mgr = await get_manager_by_uid(mgr["responsible_uid"])
        if r_mgr:
            target_name = f"Територіала {r_mgr.get('full_name', '')}"
    else:
        city_t = await get_territorials_by_city(mgr.get("city", ""))
        if city_t:
            target_name = f"Територіала {city_t[0].get('full_name', '')}"

    text = (
        f"⚠️ <b>Ви дійсно хочете звільнити та видалити керівника {html.escape(name)}?</b>\n\n"
        f"• Керівника буде повністю видалено з системи\n"
        f"• Доступ до бота буде повністю заблоковано\n"
        f"• {interns_count} стажерів та {workers_count} працівників тихо перейдуть до {target_name}"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚫 Так, звільнити та видалити", callback_data=f"dev_mgr_fire_confirm:{manager_uid}")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_mgr_view:{manager_uid}")]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def dev_mgr_fire_confirm(callback: CallbackQuery, state: FSMContext):
    """Виконання звільнення та видалення керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access:
        return
    manager_uid = int(callback.data.split(":")[1])
    res = await fire_manager(manager_uid)
    await callback.answer(f"✅ Керівника звільнено та видалено. Підлеглих переведено до {res.get('target_name')}.", show_alert=True)
    await developer_manage_managers_menu(callback, state)


async def dev_mgr_reassign_menu(callback: CallbackQuery, state: FSMContext):
    """Меню переприв'язки відповідального для керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        if has_access: await callback.answer("Ця дія доступна лише Адміністратору.", show_alert=True)
        return
    manager_uid = int(callback.data.split(":")[1])
    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        await callback.answer("Керівника не знайдено!", show_alert=True)
        return

    city = mgr.get("city") or ""
    territorials = await get_territorials_by_city(city)
    
    buttons = [
        [InlineKeyboardButton(text="👑 Адміністратор (пряме підпорядкування)", callback_data=f"dev_mgr_reassign_set:{manager_uid}:0")]
    ]
    for t in territorials:
        t_type = t.get("territorial_type") or "ТЗ"
        t_name = t.get("full_name") or str(t["uid"])
        buttons.append([
            InlineKeyboardButton(text=f"🗺 {t_name} ({t_type})", callback_data=f"dev_mgr_reassign_set:{manager_uid}:{t['uid']}")
        ])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад до картки", callback_data=f"dev_mgr_view:{manager_uid}")])

    text = f"🔄 <b>Перепривʼязка керівника {html.escape(mgr.get('full_name') or '')}</b>\nОберіть нового відповідального:"
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_mgr_reassign_set(callback: CallbackQuery, state: FSMContext):
    """Збереження нового відповідального для керівника."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (is_territorial and not is_admin):
        return
    parts = callback.data.split(":")
    manager_uid = int(parts[1])
    target_uid = int(parts[2])
    
    responsible_uid = None if target_uid == 0 else target_uid
    await update_manager_responsible(manager_uid, responsible_uid)
    await callback.answer("✅ Відповідального змінено!", show_alert=True)
    
    card_data = await _build_manager_card(manager_uid, is_admin, is_territorial)
    if card_data:
        text, kb = card_data
        await _edit_or_answer(callback.message, text, reply_markup=kb)


async def developer_cancel_add_role(callback: CallbackQuery, state: FSMContext):
    """Cancels the process of adding a new developer."""
    if not await _ensure_developer(callback):
        return
    await state.clear()
    # Повертаємо користувача до меню команди розробників
    await developer_dev_team_menu(callback, state)
    await callback.answer("Додавання скасовано.")


async def developer_manage_hrs_menu(callback: CallbackQuery, state: FSMContext):
    await developer_manage_managers_menu(callback, state)


async def developer_request_add_dev(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    await state.set_state(DeveloperStates.waiting_add_developer)
    prompt_info = await _show_prompt(
        callback,
        "👨‍💻 Введіть ID користувача, якому потрібно надати роль Адміністратора:",
        "dev_cancel_add_role",
    )
    await state.update_data(dev_prompt=prompt_info)
    try:
        await callback.answer()
    except TelegramBadRequest as e:
        if "query is too old" not in str(e):
            raise e


async def developer_process_add_dev(message: Message, state: FSMContext):
    data = await state.get_data()
    prompt_info = data.get("dev_prompt")
    text_value = (message.text or "").strip()
    if not text_value.isdigit():
        await _update_prompt_message(
            message.bot,
            prompt_info,
            "⚠️ ID повинен бути числом.\n\n👨‍💻 Введіть ID користувача, якому потрібно надати роль Адміністратора:",
            "dev_cancel_add_role",
        )
        return

    user_id = int(text_value)
    await state.update_data(new_dev_id=user_id)
    await state.set_state(DeveloperStates.waiting_add_developer_name)
    
    await _update_prompt_message(
        message.bot,
        prompt_info,
        f"ID: {user_id}. Тепер введіть ПІБ адміністратора:",
        "dev_cancel_add_role"
    )

async def developer_process_add_dev_name(message: Message, state: FSMContext):
    full_name = message.text.strip()
    if len(full_name.split()) < 2:
        await message.answer("Будь ласка, введіть повне ім'я та прізвище (мінімум 2 слова).")
        return

    data = await state.get_data()
    user_id = data.get("new_dev_id")
    prompt_info = data.get("dev_prompt")
    panel_info = data.get("dev_panel")

    # Отримуємо username якщо можливо
    try:
        chat_info = await message.bot.get_chat(user_id)
        username = chat_info.username
    except Exception:
        username = ""

    # Реєструємо або оновлюємо користувача в таблиці users
    await register_user(user_id, username=username, full_name=full_name)

    await add_manager(
        uid=user_id,
        process="Developer",
        full_name=full_name,
        username=username,
    )
    await state.set_state(None)
    await state.update_data(dev_prompt=None)
    await _update_prompt_message(
        message.bot,
        prompt_info,
        f"✅ Користувача {full_name} додано до Команди Адміністраторів.\n\nВикористайте кнопку нижче, щоб повернутися.",
        "dev_team_back",
    )
    await _refresh_panel_view(message.bot, panel_info, _build_developer_team_view)


async def developer_manage_hrs_menu(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    text, kb = await _build_hr_team_view()
    msg = await _edit_or_answer(callback.message, text, reply_markup=kb)
    await _remember_panel(state, "hr_panel", msg or callback.message)
    await callback.answer()


async def developer_request_add_hr(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    await state.set_state(DeveloperStates.waiting_add_hr)
    prompt_info = await _show_prompt(
        callback,
        "👨‍💼 Введіть ID користувача, якому потрібно надати роль HR:",
        "hr_cancel_add_role",
    )
    await state.update_data(hr_prompt=prompt_info)
    await callback.answer()


async def developer_process_add_hr(message: Message, state: FSMContext):
    data = await state.get_data()
    prompt_info = data.get("hr_prompt")
    panel_info = data.get("hr_panel")
    text_value = (message.text or "").strip()
    if not text_value.isdigit():
        await _update_prompt_message(
            message.bot,
            prompt_info,
            "⚠️ Введіть, будь ласка, числовий Telegram ID.\n\n"
            "👨‍💼 Введіть ID користувача, якому потрібно надати роль HR:",
            "hr_cancel_add_role",
        )
        return

    user_id = int(text_value)
    user = await get_user_details(user_id)
    if not user:
        await register_user(user_id)
        user = await get_user_details(user_id) or {"username": None, "full_name": None}

    # Use the name from Telegram API or the one already in the DB
    try:
        chat_info = await message.bot.get_chat(user_id)
        full_name = chat_info.full_name
        username = chat_info.username
    except Exception:
        full_name = user.get("full_name", "")
        username = user.get("username", "")

    await add_manager(
        user_id,
        process="Керівник",
        full_name=full_name,
        username=username
    )
    await state.set_state(None)
    await state.update_data(hr_prompt=None)
    await _update_prompt_message(
        message.bot,
        prompt_info,
        f"✅ Користувача {full_name or user_id} додано до HR-команди.\n\nВикористайте кнопку нижче, щоб повернутися.",
        "hr_team_back",
    )
    await _refresh_panel_view(message.bot, panel_info, _build_hr_team_view)


async def developer_cancel_add_role(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback, require_main=True):
        return
    await state.set_state(None)
    await state.update_data(dev_prompt=None)
    await developer_dev_team_menu(callback, state)
    await callback.answer("Додавання скасовано.", show_alert=True)


async def hr_cancel_add_role(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    await state.set_state(None)
    await state.update_data(hr_prompt=None)
    await developer_manage_hrs_menu(callback, state)
    await callback.answer("Додавання скасовано.", show_alert=True)


async def developer_team_member_handler(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except (ValueError, IndexError):
        await callback.answer("Некоректний ID.", show_alert=True)
        return
    name, username = await _format_identity(user_id)
    text = (
        f"👨‍💻 <b>{name}</b> (ID: <code>{user_id}</code>)\n"
        f"Username: {username}\n\n"
        "Цей користувач має роль Адміністратор. Що зробити?"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚫 Прибрати з Команди Адміністраторів", callback_data=f"dev_remove_{user_id}")],
            [InlineKeyboardButton(text="⬅️ Назад до списку", callback_data="dev_team_back")],
        ]
    )
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def developer_remove_member(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except (ValueError, IndexError):
        await callback.answer("Некоректний ID.", show_alert=True)
        return
    await delete_manager_by_uid(user_id)
    text, kb = await _build_developer_team_view()
    msg = await _edit_or_answer(callback.message, f"✅ Користувача {user_id} вилучено з Команди Адміністраторів.\n\n{text}", reply_markup=kb)
    await _remember_panel(state, "dev_panel", msg or callback.message)
    await callback.answer("Користувача вилучено.", show_alert=True)


async def developer_team_back(callback: CallbackQuery, state: FSMContext):
    await developer_dev_team_menu(callback, state)


async def hr_team_member_handler(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except (ValueError, IndexError):
        await callback.answer("Некоректний ID.", show_alert=True)
        return
    name, username = await _format_identity(user_id)
    text = (
        f"👨‍💼 <b>{name}</b> (ID: <code>{user_id}</code>)\n"
        f"Username: {username}\n\n"
        "Цей користувач має доступ HR. Що зробити?"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🚫 Прибрати з HR-команди", callback_data=f"hr_remove_{user_id}")],
            [InlineKeyboardButton(text="⬅️ Назад до списку", callback_data="hr_team_back")],
        ]
    )
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def hr_remove_member(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback):
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except (ValueError, IndexError):
        await callback.answer("Некоректний ID.", show_alert=True)
        return
    await delete_manager_by_uid(user_id)
    text, kb = await _build_hr_team_view()
    msg = await _edit_or_answer(callback.message, f"✅ Користувача {user_id} вилучено з HR-команди.\n\n{text}", reply_markup=kb)
    await _remember_panel(state, "hr_panel", msg or callback.message)
    await callback.answer("Користувача вилучено.", show_alert=True)


async def hr_team_back(callback: CallbackQuery, state: FSMContext):
    await developer_manage_hrs_menu(callback, state)


# ==================== Materials Editor ====================

def _materials_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_study")]
    ])


async def _get_dev_material_roles() -> list[str]:
    """Повертає актуальний список посад із таблиці positions для редактора матеріалів."""
    system_roles = {"Developer", "Адміністратор", "Територіал", "Працівник офісу", "Наглядач"}
    try:
        from database.positions import get_all_positions
        positions = await get_all_positions()
        roles = [
            p["name"].strip()
            for p in positions
            if p.get("name") and p["name"].strip() not in system_roles
        ]
        if roles:
            return list(dict.fromkeys(roles))
    except Exception:
        pass
    return list(AVAILABLE_ROLES)


async def developer_materials_menu(callback: CallbackQuery):
    """Головне меню редагування матеріалів — вибір посади з інлайн-пагінацією."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return

    page = 0
    if callback.data and callback.data.startswith("dev_mat_roles_pg|"):
        try:
            page = int(callback.data.split("|", 1)[1])
        except (ValueError, IndexError):
            page = 0

    roles = await _get_dev_material_roles()
    per_page = 10
    total_pages = max(1, (len(roles) + per_page - 1) // per_page)
    page = max(0, min(page, total_pages - 1))
    start_idx = page * per_page
    end_idx = min(start_idx + per_page, len(roles))

    buttons = []
    for i in range(start_idx, end_idx):
        role = roles[i]
        short_name = role[:32] + "..." if len(role) > 35 else role
        buttons.append([InlineKeyboardButton(
            text=short_name,
            callback_data=f"dev_mat_role|{i}"
        )])

    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_mat_roles_pg|{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_mat_roles_pg|{page + 1}"))
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_main_study")])

    await _edit_or_answer(
        callback.message,
        f"📝 <b>Редагування навчального матеріалу</b>\n\n"
        f"Оберіть посаду (всього: <b>{len(roles)}</b>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def _build_dev_days_picker_keyboard(role: str, callback_prefix: str, back_callback: str, page: int = 0) -> InlineKeyboardMarkup:
    from database.positions import get_days_count_for_role
    total_days = await get_days_count_for_role(role)
    
    PER_PAGE = 6
    pages_total = max(1, (total_days + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages_total - 1))
    
    start_day = page * PER_PAGE + 1
    end_day = min(start_day + PER_PAGE, total_days + 1)
    
    buttons = []
    for day in range(start_day, end_day):
        buttons.append([InlineKeyboardButton(
            text=f"📅 День {day}",
            callback_data=f"{callback_prefix}|{day}"
        )])
        
    if pages_total > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"{callback_prefix}_pg|{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{pages_total}", callback_data="ignore"))
        if page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"{callback_prefix}_pg|{page + 1}"))
        buttons.append(nav_row)
        
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def developer_materials_select_day(callback: CallbackQuery, state: FSMContext):
    """Вибір дня для редагування."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    roles = await _get_dev_material_roles()
    try:
        _, role_part = callback.data.split("|", 1)
        role_index = int(role_part)
        if not (0 <= role_index < len(roles)):
            await callback.answer("Неправильний індекс ролі.", show_alert=True)
            return
        role = roles[role_index]
    except (ValueError, IndexError):
        await callback.answer("Помилка формату ролі.", show_alert=True)
        return
    
    await state.update_data(edit_role=role, edit_role_index=role_index)
    
    kb = await _build_dev_days_picker_keyboard(role, "dev_mat_day", "dev_materials_menu", page=0)
    is_obs = await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id)
    draft_hint = ""
    if not is_obs:
        from database.material_notifications import get_draft_items
        draft_items = await get_draft_items(callback.from_user.id, role)
        if draft_items:
            draft_count = len(draft_items)
            draft_hint = f"\n\n📥 <i>У чернетці накопичено змін: <b>{draft_count}</b> стор.</i>"
            draft_rows = [
                [InlineKeyboardButton(text=f"📢 Оголосити накопичені зміни ({draft_count} стор.)", callback_data="dev_draft_announce")],
                [InlineKeyboardButton(text=f"🗑 Очистити чернетку ({draft_count} стор.)", callback_data="dev_draft_clear")],
            ]
            # Вставляємо перед останньою кнопкою «Назад»
            if kb.inline_keyboard:
                kb = InlineKeyboardMarkup(inline_keyboard=kb.inline_keyboard[:-1] + draft_rows + [kb.inline_keyboard[-1]])
            else:
                kb = InlineKeyboardMarkup(inline_keyboard=draft_rows)
    
    await _edit_or_answer(
        callback.message,
        f"📝 <b>Редагування матеріалів</b>\n\n"
        f"Посада: <b>{role}</b>"
        f"{draft_hint}\n\n"
        f"Оберіть день:",
        reply_markup=kb
    )
    await callback.answer()


async def developer_materials_select_type(callback: CallbackQuery, state: FSMContext):
    """Вибір типу контенту (текст/відео)."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    try:
        _, day_str = callback.data.split("|", 1)
        day = int(day_str)
    except (ValueError, IndexError):
        await callback.answer("Помилка формату.", show_alert=True)
        return
    
    data = await state.get_data()
    role = data.get("edit_role", "")
    role_index = data.get("edit_role_index", 0)
    await state.update_data(edit_day=day)
    
    buttons = [
        [InlineKeyboardButton(text="📄 Текст", callback_data="dev_mat_type|text")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_mat_role|{role_index}")],
    ]
    
    await _edit_or_answer(
        callback.message,
        f"📝 <b>Редагування матеріалів</b>\n\n"
        f"Посада: <b>{role}</b>\n"
        f"День: <b>{day}</b>\n\n"
        f"Оберіть тип контенту:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


def _extract_page_from_message(message: Message) -> dict | None:
    """Витягує сторінку (текст та/або фото) з повідомлення, ігноруючи повністю порожні."""
    raw_text = (message.caption if message.caption is not None else (message.text or "")).strip()
    photo_id = message.photo[-1].file_id if message.photo else None
    if not raw_text and not photo_id:
        return None
    page = {"text": raw_text}
    if photo_id:
        page["photo"] = photo_id
    return page


async def _capture_material_snapshot(
    state: FSMContext,
    material_id: int | None,
    role: str,
    day: int,
    content_type: str,
) -> dict | None:
    """Зберігає знімок матеріалу до редагування, щоб мати змогу повністю скасувати зміни."""
    mat = await get_material_by_id(material_id) if material_id else None
    if not mat and role:
        mat = await get_material_by_role_day_type(role, day, content_type)
    snapshot = {
        "existed": bool(mat),
        "material_id": mat["id"] if mat else None,
        "role": role,
        "day": day,
        "content_type": content_type,
        "content": mat.get("content") if mat else None,
        "resource_url": mat.get("resource_url") if mat else None,
    }
    await state.update_data(
        ann_prev_snapshot=snapshot,
        ann_target_material_id=snapshot["material_id"],
    )
    return mat


def parse_material_content(content: str) -> list[dict]:
    """
    Parses material content which can be:
    1. A JSON string representing a list of pages (each page is a dict with 'text' and optional 'photo').
    2. A plain text string (old format).
    
    Returns a list of dicts: [{'text': '...', 'photo': '...'}, ...]
    """
    if not content:
        return []
    
    content = content.strip()
    
    # Try parsing as JSON list of dicts (new format)
    if content.startswith('[') and content.endswith(']'):
        try:
            parsed = json.loads(content)
            if isinstance(parsed, list):
                # Validate items are dicts or non-empty strings, skipping completely empty pages
                normalized = []
                for item in parsed:
                    if isinstance(item, dict):
                        text_val = (item.get("text") or "").strip()
                        if text_val or item.get("photo") or item.get("video"):
                            normalized.append(item)
                    elif isinstance(item, str) and item.strip():
                        normalized.append({"text": item})
                return normalized
        except json.JSONDecodeError:
            pass # Fallback to plain text handling
            
    # Fallback: Treat as plain text (old format)
    # Use split_text to paginate plain text
    from bot.utils.paginator import split_text
    text_pages = [p for p in split_text(content) if (p or "").strip()]
    return [{"text": p} for p in text_pages]


async def developer_materials_view(callback: CallbackQuery, state: FSMContext):
    """Показ поточного матеріалу з можливістю редагування."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    try:
        _, content_type = callback.data.split("|", 1)
    except (ValueError, IndexError):
        await callback.answer("Помилка формату.", show_alert=True)
        return
    
    data = await state.get_data()
    role = data.get("edit_role", "")
    day = data.get("edit_day", 1)
    await state.update_data(edit_type=content_type)
    
    # Отримуємо матеріал з БД
    material = await get_material_by_role_day_type(role, day, content_type)
    is_obs = await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id)
    
    if material:
        current_content = material.get("content", "")
        current_url = material.get("resource_url", "")
        material_id = material.get("id")
        await state.update_data(edit_material_id=material_id)
        
        if content_type == "text":
            parsed = parse_material_content(current_content)
            if parsed:
                preview_text = parsed[0].get("text", "")[:500]
                if len(parsed) > 1:
                    preview_text += f"\n\n... (ще сторінок: {len(parsed)-1})"
                elif parsed[0].get("photo"):
                    preview_text += "\n\n[Містить фото]"
            else:
                preview_text = "(порожньо)"

            hint = "" if is_obs else "\n\nНатисніть «Редагувати», щоб змінити текст."
            text = (
                f"📝 <b>Текстовий матеріал</b>\n\n"
                f"Посада: <b>{role}</b>\n"
                f"День: <b>{day}</b>\n\n"
                f"<b>Поточний контент:</b>\n"
                f"<code>{preview_text}</code>"
                f"{hint}"
            )
        else:
            preview = current_url if current_url else "(не встановлено)"
            hint = "" if is_obs else "\n\nНатисніть «Редагувати», щоб змінити посилання."
            text = (
                f"🎥 <b>Відео матеріал</b>\n\n"
                f"Посада: <b>{role}</b>\n"
                f"День: <b>{day}</b>\n\n"
                f"<b>Поточне посилання:</b>\n"
                f"<code>{preview}</code>"
                f"{hint}"
            )
    else:
        await state.update_data(edit_material_id=None)
        hint = "" if is_obs else "\n\nНатисніть «Редагувати», щоб створити новий матеріал."
        text = (
            f"📝 <b>Матеріал не знайдено</b>\n\n"
            f"Посада: <b>{role}</b>\n"
            f"День: <b>{day}</b>\n"
            f"Тип: <b>{content_type}</b>"
            f"{hint}"
        )
    
    buttons = []
    if not is_obs:
        buttons.append([InlineKeyboardButton(text="➕ Додати навчання", callback_data=f"dev_mat_edit|{content_type}")])
        if material:
            buttons.append([InlineKeyboardButton(text="➕ Доповнити", callback_data=f"dev_mat_complement|{content_type}")])
            buttons.append([InlineKeyboardButton(text="🔄 Змінити діапазон сторінок", callback_data=f"dev_mat_replace|{content_type}")])
            if content_type == "text":
                buttons.append([InlineKeyboardButton(text="🗑 Замінити все навчання", callback_data=f"dev_mat_replace_all|{content_type}")])
    buttons.append([InlineKeyboardButton(text="🔍 Повний перегляд", callback_data=f"dev_mat_full_view|{content_type}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_mat_day|{day}")])
    
    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_material_complement_menu(callback: CallbackQuery, state: FSMContext):
    """Shows the menu to choose how to complement the material."""
    if not await _ensure_developer(callback): return
    if await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    
    try:
        _, content_type = callback.data.split("|", 1)
    except:
        return await callback.answer("Помилка формату.")

    if content_type != "text":
        return await callback.answer("Доповнення поки доступне лише для текстових матеріалів.", show_alert=True)

    data = await state.get_data()
    material_id = data.get("edit_material_id")
    if not material_id:
        return await callback.answer("Матеріал не знайдено.")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔝 На початок", callback_data="dev_comp_type:start")],
        [InlineKeyboardButton(text="↔️ Вставити між сторінками", callback_data="dev_comp_type:between")],
        [InlineKeyboardButton(text="🔚 В кінець", callback_data="dev_comp_type:end")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_mat_type|{content_type}")]
    ])

    await _edit_or_answer(
        callback.message,
        "➕ <b>Доповнення матеріалу</b>\n\nОберіть, куди саме ви хочете додати нову сторінку:",
        reply_markup=kb
    )
    await callback.answer()

async def developer_material_complement_start(callback: CallbackQuery, state: FSMContext):
    """Processes the chosen complement type."""
    comp_type = callback.data.split(":")[1]
    await state.update_data(complement_type=comp_type)
    
    if comp_type == "between":
        await _edit_or_answer(
            callback.message,
            "🔢 <b>Вставка між сторінками</b>\n\nВведіть номер <b>першої</b> сторінки (наприклад, 19):",
            reply_markup=_cancel_keyboard("dev_mat_menu_back") # Simplified back
        )
        await state.set_state(DeveloperStates.waiting_insert_start_idx)
    else:
        # For start/end, go directly to mode choice
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📄 Одна сторінка", callback_data="dev_ins_mode:single")],
            [InlineKeyboardButton(text="📚 Масив сторінок", callback_data="dev_ins_mode:array")],
            [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")]
        ])
        await _edit_or_answer(callback.message, "Оберіть режим додавання:", reply_markup=kb)
        await state.set_state(DeveloperStates.waiting_insert_mode)
    
    await callback.answer()

async def developer_process_insert_start_idx(message: Message, state: FSMContext):
    if not message.text or not message.text.isdigit():
        return await message.answer("❌ Будь ласка, введіть число (номер сторінки).")
    
    await state.update_data(insert_start_val=int(message.text))
    await message.answer("🔢 Тепер введіть номер <b>другої</b> сторінки (наприклад, 20):")
    await state.set_state(DeveloperStates.waiting_insert_end_idx)

async def developer_process_insert_end_idx(message: Message, state: FSMContext):
    if not message.text or not message.text.isdigit():
        return await message.answer("❌ Будь ласка, введіть число.")
    
    data = await state.get_data()
    start_idx = data.get("insert_start_val")
    end_idx = int(message.text)
    
    if end_idx != start_idx + 1:
        await message.answer(f"⚠️ Ви вказали {start_idx} та {end_idx}. Зазвичай вставляють між сусідніми сторінками (наприклад, {start_idx} та {start_idx+1}).\n\nАле я продовжу. Нова сторінка стане номером {end_idx}, а стара {end_idx} та наступні посунуться.")
    
    await state.update_data(target_insert_pos=end_idx - 1) # 0-based index
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📄 Одна сторінка", callback_data="dev_ins_mode:single")],
        [InlineKeyboardButton(text="📚 Масив сторінок", callback_data="dev_ins_mode:array")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")]
    ])
    await message.answer("Оберіть режим додавання:", reply_markup=kb)
    await state.set_state(DeveloperStates.waiting_insert_mode)

async def developer_process_complement_content(message: Message, state: FSMContext):
    data = await state.get_data()
    comp_type = data.get("complement_type")
    material_id = data.get("edit_material_id")
    day = data.get("edit_day")
    role = data.get("edit_role")
    
    material = await get_material_by_id(material_id)
    if not material:
        await message.answer("❌ Помилка: матеріал не знайдено.")
        return await state.clear()

    pages = parse_material_content(material.get("content", "[]"))
    
    # Prepare new page
    new_page = _extract_page_from_message(message)
    if not new_page:
        return await message.answer("⚠️ Повідомлення порожнє (немає тексту чи фото) — сторінку не додано. Надішліть текст або фото з підписом.")

    await _capture_material_snapshot(state, material_id, role or material.get("role") or "", day or material.get("day") or 1, "text")

    # Logic for insertion
    if comp_type == "start":
        pages.insert(0, new_page)
        target_page = 0
    elif comp_type == "end":
        pages.append(new_page)
        target_page = len(pages) - 1
    elif comp_type == "between":
        pos = data.get("target_insert_pos", 0)
        if pos < 0: pos = 0
        if pos > len(pages): pos = len(pages)
        pages.insert(pos, new_page)
        target_page = pos
    else:
        pages.append(new_page)
        target_page = len(pages) - 1
    
    # Save to DB
    new_content_json = json.dumps(pages, ensure_ascii=False)
    await update_material_content(material_id, new_content_json)
    
    await message.answer(f"✅ Матеріал успішно доповнено! Нова сторінка додана на позицію {target_page + 1}.")
    
    role = data.get("edit_role") or material.get("role") or ""
    day = data.get("edit_day") or material.get("day") or 1
    change_item = dict(new_page)
    change_item["change_type"] = "added"
    change_item["material_page_idx"] = target_page
    await _prompt_material_change_announcement(
        message,
        message.from_user.id,
        state,
        role=role,
        day=day,
        content_type="text",
        change_items=[change_item],
        back_callback="dev_mat_type|text",
        use_edit=False,
    )

async def developer_process_insert_mode(callback: CallbackQuery, state: FSMContext):
    mode = callback.data.split(":")[1]
    data = await state.get_data()
    comp_type = data.get("complement_type")
    
    if mode == "single":
        if comp_type == "between":
            start_idx = data.get("insert_start_val")
            end_idx = data.get("target_insert_pos") + 1
            prompt = f"📝 Надішліть контент (текст/фото), який потрібно вставити між {start_idx} та {end_idx} сторінками:"
        else:
            prompt = "🔝 Надішліть контент, який стане <b>першою</b> сторінкою:" if comp_type == "start" else "🔚 Надішліть контент, який буде додано в <b>кінець</b>:"
        await _edit_or_answer(callback.message, prompt, reply_markup=_cancel_keyboard("dev_mat_menu_back"))
        await state.set_state(DeveloperStates.waiting_complement_content)
    else:
        await state.update_data(insert_array=[])
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ ГОТОВО (Зберегти)", callback_data="dev_ins_array_done")],
            [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")]
        ])
        await _edit_or_answer(callback.message, "📚 <b>Режим: Масив сторінок</b>\n\nНадсилайте сторінки по черзі (текст або фото). Коли закінчите, натисніть <b>ГОТОВО</b>.", reply_markup=kb)
        await state.set_state(DeveloperStates.waiting_insert_array_content)
    await callback.answer()

async def developer_process_insert_array_content(message: Message, state: FSMContext):
    new_page = _extract_page_from_message(message)
    if not new_page:
        return await message.answer("⚠️ Повідомлення порожнє (немає тексту чи фото) — сторінку не додано.")

    data = await state.get_data()
    insert_array = data.get("insert_array", [])
    insert_array.append(new_page)
    await state.update_data(insert_array=insert_array)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ ГОТОВО (Зберегти)", callback_data="dev_ins_array_done")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")]
    ])
    await message.answer(f"✅ Додано {len(insert_array)}-ю сторінку до масиву.\nНадсилайте наступну або натисніть ГОТОВО.", reply_markup=kb)

async def developer_process_insert_array_done(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    insert_array = data.get("insert_array", [])
    if not insert_array:
        return await callback.answer("Ви не додали жодної сторінки!", show_alert=True)
        
    comp_type = data.get("complement_type")
    material_id = data.get("edit_material_id")
    
    material = await get_material_by_id(material_id)
    if not material:
        await callback.message.answer("❌ Помилка: матеріал не знайдено.")
        return await state.clear()

    role = data.get("edit_role") or material.get("role") or ""
    day = data.get("edit_day") or material.get("day") or 1
    await _capture_material_snapshot(state, material_id, role, day, "text")

    pages = parse_material_content(material.get("content", "[]"))
    
    # Logic for insertion
    if comp_type == "start":
        insert_base_idx = 0
        pages = insert_array + pages
    elif comp_type == "end":
        insert_base_idx = len(pages)
        pages.extend(insert_array)
    elif comp_type == "between":
        pos = data.get("target_insert_pos", 0)
        if pos < 0: pos = 0
        if pos > len(pages): pos = len(pages)
        insert_base_idx = pos
        pages = pages[:pos] + insert_array + pages[pos:]
    else:
        insert_base_idx = len(pages)
        pages.extend(insert_array)
    
    # Save to DB
    new_content_json = json.dumps(pages, ensure_ascii=False)
    await update_material_content(material_id, new_content_json)
    
    await callback.message.answer(f"✅ Успішно додано {len(insert_array)} сторінок!")
    
    change_items = [
        {**p, "change_type": "added", "material_page_idx": insert_base_idx + i}
        for i, p in enumerate(insert_array)
    ]
    await _prompt_material_change_announcement(
        callback.message,
        callback.from_user.id,
        state,
        role=role,
        day=day,
        content_type="text",
        change_items=change_items,
        back_callback="dev_mat_type|text",
        use_edit=True,
    )
    await callback.answer()

async def developer_material_replace_range_start(callback: CallbackQuery, state: FSMContext):
    """Start replacing a range of pages."""
    if not await _ensure_developer(callback): return

    data = await state.get_data()
    material_id = data.get("edit_material_id")
    material = await get_material_by_id(material_id) if material_id else None
    pages = parse_material_content(material.get("content", "[]")) if material else []
    total_pages = len(pages)
    if total_pages == 0:
        return await callback.answer("⚠️ У матеріалі ще немає сторінок для заміни.", show_alert=True)

    await state.update_data(replace_total_pages=total_pages)
    await _edit_or_answer(
        callback.message, 
        f"🔄 <b>Заміна діапазону сторінок</b>\n\nУ матеріалі зараз <b>{total_pages}</b> стор.\nВведіть діапазон сторінок для заміни від 1 до {total_pages} (наприклад, '5-25' або '5 25'):", 
        reply_markup=_cancel_keyboard("dev_mat_menu_back")
    )
    await state.set_state(DeveloperStates.waiting_replace_range)
    await callback.answer()

async def developer_process_replace_range(message: Message, state: FSMContext):
    text = (message.text or "").replace("-", " ").strip()
    parts = text.split()
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return await message.answer("❌ Невірний формат. Введіть два числа, наприклад '5-25' або '5 25'.")
        
    start_idx, end_idx = int(parts[0]), int(parts[1])
    data = await state.get_data()
    total_pages = data.get("replace_total_pages")
    if total_pages is None:
        material = await get_material_by_id(data.get("edit_material_id"))
        total_pages = len(parse_material_content(material.get("content", "[]"))) if material else 0

    if start_idx > end_idx or start_idx < 1 or (total_pages > 0 and end_idx > total_pages):
        return await message.answer(
            f"❌ Некоректний діапазон. Сторінки мають бути в межах від <b>1</b> до <b>{total_pages}</b>, і перше число не більше другого."
        )
        
    await state.update_data(replace_start=start_idx - 1, replace_end=end_idx, replace_array=[]) # 0-based for start, end is exclusive for slicing
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ ГОТОВО (Зберегти)", callback_data="dev_rep_array_done")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")]
    ])
    await message.answer(
        f"📚 <b>Режим заміни: Масив сторінок</b>\n\n"
        f"Надсилайте нові сторінки по черзі, щоб замінити сторінки з <b>{start_idx}</b> по <b>{end_idx}</b>.\n"
        f"Якщо нових сторінок буде більше або менше, наступні сторінки автоматично посунуться.\n"
        f"Коли закінчите, натисніть <b>ГОТОВО</b>.",
        reply_markup=kb
    )
    await state.set_state(DeveloperStates.waiting_replace_array_content)

async def developer_process_replace_array_content(message: Message, state: FSMContext):
    new_page = _extract_page_from_message(message)
    if not new_page:
        return await message.answer("⚠️ Повідомлення порожнє (немає тексту чи фото) — сторінку не додано.")

    data = await state.get_data()
    replace_array = data.get("replace_array", [])
    replace_array.append(new_page)
    await state.update_data(replace_array=replace_array)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ ГОТОВО (Зберегти)", callback_data="dev_rep_array_done")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")]
    ])
    await message.answer(f"✅ Додано {len(replace_array)}-ю сторінку для заміни.\nНадсилайте наступну або натисніть ГОТОВО.", reply_markup=kb)

async def developer_process_replace_array_done(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    replace_array = data.get("replace_array", [])
    if not replace_array:
        return await callback.answer("Ви не додали жодної сторінки для заміни!", show_alert=True)
    
    material_id = data.get("edit_material_id")
    material = await get_material_by_id(material_id)
    if not material:
        await callback.message.answer("❌ Помилка: матеріал не знайдено.")
        return await state.clear()

    role = data.get("edit_role") or material.get("role") or ""
    day = data.get("edit_day") or material.get("day") or 1
    await _capture_material_snapshot(state, material_id, role, day, "text")

    pages = parse_material_content(material.get("content", "[]"))
    start_idx = data.get("replace_start", 0)
    end_idx = data.get("replace_end", 0)
    
    if start_idx > len(pages): start_idx = len(pages)
    if end_idx > len(pages): end_idx = len(pages)
    
    # Replace slice (shifts remaining pages automatically when len(replace_array) differs)
    pages[start_idx:end_idx] = replace_array
    
    # Save to DB
    new_content_json = json.dumps(pages, ensure_ascii=False)
    await update_material_content(material_id, new_content_json)
    
    await callback.message.answer(f"✅ Успішно замінено діапазон на {len(replace_array)} нових сторінок (усього в дні: {len(pages)} стор.)!")
    
    change_items = [
        {**p, "change_type": "modified", "material_page_idx": start_idx + i}
        for i, p in enumerate(replace_array)
    ]
    await _prompt_material_change_announcement(
        callback.message,
        callback.from_user.id,
        state,
        role=role,
        day=day,
        content_type="text",
        change_items=change_items,
        back_callback="dev_mat_type|text",
        use_edit=True,
    )
    await callback.answer()


async def developer_material_replace_all_start(callback: CallbackQuery, state: FSMContext):
    """Запускає повну заміну всього навчання в обраному дні."""
    if not await _ensure_developer(callback):
        return
    if await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return

    data = await state.get_data()
    role = data.get("edit_role", "")
    day = data.get("edit_day", 1)
    material_id = data.get("edit_material_id")
    material = await get_material_by_id(material_id) if material_id else None
    old_count = len(parse_material_content(material.get("content", "[]"))) if material else 0

    await state.update_data(replace_all_parts=[], replace_all_msg_id=None)
    await state.set_state(DeveloperStates.waiting_replace_all_parts)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ ГОТОВО (Зберегти)", callback_data="dev_rep_all_done")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")],
    ])
    await _edit_or_answer(
        callback.message,
        f"🗑 <b>Заміна всього навчання</b>\n\n"
        f"Посада: <b>{role}</b>\n"
        f"День: <b>{day}</b>\n"
        f"Поточних сторінок (буде видалено): <b>{old_count}</b>\n\n"
        f"Надсилайте нові сторінки (текст або фото з підписом) по черзі.\n"
        f"Коли закінчите — натисніть <b>✅ ГОТОВО (Зберегти)</b> або напишіть <b>Готово</b>.",
        reply_markup=kb,
    )
    await callback.answer()


async def _finalize_replace_all(message_or_cb_msg: Message, admin_id: int, state: FSMContext, *, use_edit: bool) -> bool:
    """Зберігає повну заміну матеріалів дня та викликає запит оголошення."""
    data = await state.get_data()
    replace_all_parts = data.get("replace_all_parts", [])
    if not replace_all_parts:
        return False

    role = data.get("edit_role", "")
    day = data.get("edit_day", 1)
    material_id = data.get("edit_material_id")

    await _capture_material_snapshot(state, material_id, role, day, "text")

    new_content_json = json.dumps(replace_all_parts, ensure_ascii=False)
    if material_id:
        await update_material_content(material_id, new_content_json)
        saved_id = material_id
    else:
        saved_id = await add_or_update_material(
            role=role,
            day=day,
            content_type="text",
            title=f"День {day} — Текст",
            content=new_content_json,
            resource_url=None,
            order_index=0,
        )
        await state.update_data(edit_material_id=saved_id)
    await state.update_data(ann_target_material_id=saved_id)

    confirm_msg_id = data.get("replace_all_msg_id")
    if confirm_msg_id:
        try:
            await message_or_cb_msg.bot.delete_message(chat_id=message_or_cb_msg.chat.id, message_id=confirm_msg_id)
        except Exception:
            pass

    await message_or_cb_msg.answer(
        f"✅ <b>Все навчання в дні {day} замінено!</b>\nНових сторінок: <b>{len(replace_all_parts)}</b>."
    )
    change_items = [
        {**p, "change_type": "modified", "material_page_idx": i}
        for i, p in enumerate(replace_all_parts)
    ]
    await _prompt_material_change_announcement(
        message_or_cb_msg,
        admin_id,
        state,
        role=role,
        day=day,
        content_type="text",
        change_items=change_items,
        back_callback="dev_mat_type|text",
        use_edit=False,
    )
    return True


async def developer_process_replace_all_parts(message: Message, state: FSMContext):
    """Збирає нові сторінки для повної заміни навчання в дні."""
    raw_text = (message.text or message.caption or "").strip()
    if raw_text.lower().rstrip(".! ") == "готово" and not message.photo:
        ok = await _finalize_replace_all(message, message.from_user.id, state, use_edit=False)
        if not ok:
            await message.answer("❌ Ви не надіслали жодної сторінки. Надішліть хоча б одну або скасуйте заміну.")
        return

    page = _extract_page_from_message(message)
    if not page:
        await message.answer("⚠️ Повідомлення порожнє (немає тексту чи фото) — сторінку не додано.")
        return

    data = await state.get_data()
    parts = data.get("replace_all_parts", [])
    parts.append(page)
    await state.update_data(replace_all_parts=parts)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ ГОТОВО (Зберегти)", callback_data="dev_rep_all_done")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_mat_menu_back")],
    ])
    status_text = f"✅ Отримано сторінок для повної заміни: <b>{len(parts)}</b>.\nНадсилайте наступну або натисніть <b>ГОТОВО</b>."
    msg_id = data.get("replace_all_msg_id")
    if msg_id:
        try:
            await message.bot.edit_message_text(chat_id=message.chat.id, message_id=msg_id, text=status_text, reply_markup=kb)
            return
        except TelegramBadRequest:
            pass
    sent = await message.answer(status_text, reply_markup=kb)
    await state.update_data(replace_all_msg_id=sent.message_id)


async def developer_process_replace_all_done(callback: CallbackQuery, state: FSMContext):
    ok = await _finalize_replace_all(callback.message, callback.from_user.id, state, use_edit=True)
    if not ok:
        return await callback.answer("Ви не додали жодної сторінки!", show_alert=True)
    await callback.answer()


async def _replace_with_text(message: Message, text: str, reply_markup=None) -> Message:
    """Коректно переходить з медіа-повідомлення (фото/відео) назад на текстове меню."""
    if message.photo or message.video or message.document:
        new_msg = await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
        try:
            await message.delete()
        except Exception:
            pass
        return new_msg
    return await _edit_or_answer(message, text, reply_markup=reply_markup)


async def _prompt_material_change_announcement(
    target_message: Message,
    admin_id: int,
    state: FSMContext,
    *,
    role: str,
    day: int,
    content_type: str,
    change_items: list[dict],
    back_callback: str = "dev_materials_menu",
    use_edit: bool = False,
) -> None:
    """Єдина точка запиту Адміністратору про оголошення оновлення матеріалів."""
    from database.material_notifications import get_draft_items
    from bot.services.wave_broadcaster import normalize_change_page

    norm_items = []
    for raw in (change_items or []):
        item = normalize_change_page(raw, default_day=day, default_change_type="modified")
        if not (item.get("text") or "").strip() and not item.get("photo") and not item.get("video"):
            continue
        item["day"] = int(raw.get("day", day)) if isinstance(raw, dict) else day
        item["source_type"] = str(raw.get("source_type") or content_type) if isinstance(raw, dict) else content_type
        if isinstance(raw, dict) and raw.get("material_page_idx") is not None:
            item["material_page_idx"] = int(raw["material_page_idx"])
        norm_items.append(item)

    if not norm_items:
        norm_items = [{
            "text": f"Оновлено навчальні матеріали ({content_type}, День {day})",
            "change_type": "modified",
            "day": day,
            "source_type": content_type,
        }]

    existing_draft = await get_draft_items(admin_id, role)

    await state.update_data(
        ann_role=role,
        ann_day=day,
        ann_content_type=content_type,
        ann_current_items=norm_items,
        ann_back_callback=back_callback,
    )
    await state.set_state(DeveloperStates.waiting_announce_decision)

    draft_note = ""
    if existing_draft:
        draft_note = (
            f"\n📥 У чернетці по цій посаді вже є <b>{len(existing_draft)}</b> стор. "
            f"(при «Оголосити зараз» вони обʼєднаються автоматично)."
        )

    prompt_text = (
        f"📢 <b>Оголошуємо зміну навчальних матеріалів?</b>\n\n"
        f"📚 Посада: <b>{role}</b>\n"
        f"📅 День: <b>{day}</b>\n"
        f"📄 Змінено/додано сторінок зараз: <b>{len(norm_items)}</b>"
        f"{draft_note}"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👀 Попередній перегляд", callback_data="dev_notify_preview:0")],
        [InlineKeyboardButton(text="📢 Оголосити зараз", callback_data="dev_notify:now")],
        [InlineKeyboardButton(text="📥 Обʼєднати з наступним", callback_data="dev_notify:merge")],
        [InlineKeyboardButton(text="🔇 Не оголошувати", callback_data="dev_notify:none")],
    ])

    if use_edit:
        await _replace_with_text(target_message, prompt_text, reply_markup=kb)
    else:
        await target_message.answer(prompt_text, reply_markup=kb, parse_mode="HTML")


async def _render_notify_preview_page(
    target_message: Message,
    state: FSMContext,
    page_idx: int,
    *,
    use_edit: bool = True,
) -> None:
    """Рендерить інтерактивний попередній перегляд сторінок змін із кнопками Оголосити / Змінити / Скасувати."""
    from bot.services.wave_broadcaster import edit_or_replace_change_page, normalize_change_pages, send_change_page

    data = await state.get_data()
    role = data.get("ann_role") or ""
    day = data.get("ann_day") or 1
    content_type = data.get("ann_content_type") or "text"
    items = normalize_change_pages(data.get("ann_current_items") or [], default_day=day)
    total_pages = len(items)
    idx = max(0, min(page_idx, total_pages - 1))

    kb_rows = []
    if total_pages > 1:
        nav_row = []
        if idx > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_notify_preview:{idx - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {idx + 1}/{total_pages}", callback_data="ignore"))
        if idx < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_notify_preview:{idx + 1}"))
        kb_rows.append(nav_row)

    kb_rows.append([InlineKeyboardButton(text="📢 Оголосити", callback_data="dev_notify:now")])
    if content_type == "text":
        kb_rows.append([InlineKeyboardButton(text="✏️ Змінити сторінку", callback_data=f"dev_notify_edit_page:{idx}")])
    kb_rows.append([InlineKeyboardButton(text="↩️ Скасувати зміни", callback_data="dev_notify_revert")])
    kb_rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_notify_preview_back")])

    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await state.set_state(DeveloperStates.waiting_announce_decision)
    if use_edit:
        await edit_or_replace_change_page(
            target_message,
            role=role,
            default_day=day,
            pages=items,
            page_idx=idx,
            reply_markup=kb,
            header_title="👀 <b>ПОПЕРЕДНІЙ ПЕРЕГЛЯД ЗМІН</b>",
        )
    else:
        await send_change_page(
            target_message.bot,
            target_message.chat.id,
            role=role,
            default_day=day,
            pages=items,
            page_idx=idx,
            reply_markup=kb,
            header_title="👀 <b>ПОПЕРЕДНІЙ ПЕРЕГЛЯД ЗМІН</b>",
        )


async def developer_notify_preview_page(callback: CallbackQuery, state: FSMContext):
    """Перемикає або відкриває попередній перегляд змін на екрані рішення про оголошення."""
    if not await _ensure_developer(callback):
        return
    try:
        page_idx = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        page_idx = 0
    await _render_notify_preview_page(callback.message, state, page_idx)
    await callback.answer()


async def developer_notify_preview_back(callback: CallbackQuery, state: FSMContext):
    """Повертає з попереднього перегляду на екран вибору «Оголошуємо зміну навчальних матеріалів?»."""
    if not await _ensure_developer(callback):
        return
    data = await state.get_data()
    await _prompt_material_change_announcement(
        callback.message,
        callback.from_user.id,
        state,
        role=data.get("ann_role") or "",
        day=data.get("ann_day") or 1,
        content_type=data.get("ann_content_type") or "text",
        change_items=data.get("ann_current_items") or [],
        back_callback=data.get("ann_back_callback") or "dev_materials_menu",
        use_edit=True,
    )
    await callback.answer()


async def developer_notify_edit_page_start(callback: CallbackQuery, state: FSMContext):
    """Запитує новий текст або фото для поточної сторінки у попередньому перегляді."""
    if not await _ensure_developer(callback):
        return
    try:
        page_idx = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        page_idx = 0

    data = await state.get_data()
    items = data.get("ann_current_items") or []
    total_pages = len(items)
    if not (0 <= page_idx < total_pages):
        return await callback.answer("Сторінку не знайдено.", show_alert=True)

    await state.update_data(notify_edit_page_idx=page_idx)
    await state.set_state(DeveloperStates.waiting_preview_page_edit)

    cur_text = (items[page_idx].get("text") or "").strip()
    preview_snip = html.escape(cur_text[:300]) + ("..." if len(cur_text) > 300 else "")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_notify_preview:{page_idx}")]
    ])
    await _replace_with_text(
        callback.message,
        f"✏️ <b>Редагування сторінки {page_idx + 1}/{total_pages}</b>\n\n"
        + (f"<b>Поточний текст:</b>\n<i>{preview_snip}</i>\n\n" if preview_snip else "")
        + "Надішліть новий текст або фото з підписом для заміни цієї сторінки:",
        reply_markup=kb,
    )
    await callback.answer()


async def developer_notify_edit_page_process(message: Message, state: FSMContext):
    """Оновлює сторінку як у попередньому перегляді змін, так і в матеріалі в БД."""
    new_page = _extract_page_from_message(message)
    if not new_page:
        await message.answer("⚠️ Повідомлення порожнє (немає тексту чи фото). Надішліть текст або фото з підписом.")
        return

    data = await state.get_data()
    page_idx = int(data.get("notify_edit_page_idx", 0))
    items = [dict(x) for x in (data.get("ann_current_items") or [])]
    if not (0 <= page_idx < len(items)):
        await message.answer("❌ Сторінку для редагування не знайдено.")
        await state.set_state(DeveloperStates.waiting_announce_decision)
        return

    edited_item = items[page_idx]
    edited_item["text"] = new_page["text"]
    if "photo" in new_page:
        edited_item["photo"] = new_page["photo"]
    else:
        edited_item.pop("photo", None)
    items[page_idx] = edited_item

    # Синхронізуємо зміну з таблицею materials у БД, якщо сторінка належить текстовому матеріалу
    content_type = data.get("ann_content_type") or "text"
    mat_id = (
        data.get("ann_target_material_id")
        or data.get("edit_material_id")
        or (data.get("ann_prev_snapshot") or {}).get("material_id")
    )
    if content_type == "text" and mat_id:
        mat = await get_material_by_id(mat_id)
        if mat:
            db_pages = parse_material_content(mat.get("content", "[]"))
            target_db_idx = edited_item.get("material_page_idx")
            if target_db_idx is None and len(items) == len(db_pages):
                target_db_idx = page_idx
            if target_db_idx is not None and 0 <= int(target_db_idx) < len(db_pages):
                db_page = dict(db_pages[int(target_db_idx)])
                db_page["text"] = new_page["text"]
                if "photo" in new_page:
                    db_page["photo"] = new_page["photo"]
                else:
                    db_page.pop("photo", None)
                db_pages[int(target_db_idx)] = db_page
                await update_material_content(mat_id, json.dumps(db_pages, ensure_ascii=False))

    await state.update_data(ann_current_items=items)
    await state.set_state(DeveloperStates.waiting_announce_decision)
    await message.answer(f"✅ Сторінку {page_idx + 1} оновлено!")
    await _render_notify_preview_page(message, state, page_idx, use_edit=False)


async def developer_notify_revert(callback: CallbackQuery, state: FSMContext):
    """Повністю скасовує щойно внесені зміни в БД та повертає попередній стан матеріалу."""
    if not await _ensure_developer(callback):
        return
    data = await state.get_data()
    snap = data.get("ann_prev_snapshot")
    back_cb = data.get("ann_back_callback") or "dev_materials_menu"
    role = data.get("ann_role") or (snap.get("role") if snap else "") or ""
    day = data.get("ann_day") or (snap.get("day") if snap else 1) or 1

    reverted = False
    if snap:
        if snap.get("existed") and snap.get("material_id"):
            if snap.get("content_type") == "video":
                await update_material_resource_url(snap["material_id"], snap.get("resource_url") or "")
            else:
                await update_material_content(snap["material_id"], snap.get("content") or "")
            reverted = True
        else:
            del_id = data.get("ann_target_material_id") or snap.get("material_id")
            if not del_id and role:
                mat = await get_material_by_role_day_type(role, day, snap.get("content_type") or "text")
                del_id = mat["id"] if mat else None
            if del_id:
                await delete_material_by_id(del_id)
                reverted = True

    await state.update_data(
        ann_current_items=[],
        ann_prev_snapshot=None,
        ann_target_material_id=None,
    )
    await state.set_state(None)

    status_msg = (
        "↩️ <b>Зміни повністю скасовано!</b>\n\nПопередній стан навчального матеріалу відновлено."
        if reverted
        else "⚠️ <b>Не вдалося знайти знімок попереднього стану.</b>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Повернутись до матеріалу", callback_data=back_cb)],
        [InlineKeyboardButton(text="🏠 До Панелі Адміністратора", callback_data="developer_menu")],
    ])
    await _replace_with_text(callback.message, status_msg, reply_markup=kb)
    await callback.answer("Зміни скасовано" if reverted else "Знімок відсутній")


async def _show_announce_mode_screen(message: Message, state: FSMContext, *, use_edit: bool = True) -> None:
    """Показує Адміністратору вибір: написати оголошення вручну або показати зміни автоматично."""
    data = await state.get_data()
    role = data.get("ann_role") or data.get("edit_role") or ""
    merged_items = data.get("ann_merged_items") or data.get("ann_current_items") or []
    pages_count = len(merged_items)

    text = (
        f"📢 <b>Як саме оголосити оновлення?</b>\n\n"
        f"📚 Посада: <b>{role}</b>\n"
        f"📄 Накопичено сторінок для показу: <b>{pages_count}</b>\n\n"
        f"• <b>✍️ Написати самостійно</b> — ви вводите власний текст (або фото з підписом).\n"
        f"• <b>🤖 Автоматично</b> — бот покаже всі додані/змінені/видалені сторінки з пагінацією."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✍️ Написати самостійно", callback_data="dev_ann_mode:manual")],
        [InlineKeyboardButton(text=f"🤖 Автоматично ({pages_count} стор.)", callback_data="dev_ann_mode:auto")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_ann_cancel")],
    ])
    await state.set_state(DeveloperStates.waiting_announce_mode)
    if use_edit:
        await _replace_with_text(message, text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb, parse_mode="HTML")


async def _show_announce_confirm_screen(message: Message, state: FSMContext, *, use_edit: bool = True) -> None:
    """Показує екран превʼю та підтвердження перед стартом хвильової розсилки."""
    from database.material_notifications import get_recipients_preview_stats

    data = await state.get_data()
    role = data.get("ann_role") or ""
    mode = data.get("ann_mode") or "auto"
    final_pages = data.get("ann_final_pages") or []
    description = data.get("ann_description") or ""

    stats = await get_recipients_preview_stats(role)
    total = stats["total"]
    waves = stats["waves"]
    est_minutes = max(0, (waves - 1) * 4) if waves > 0 else 0

    mode_label = "✍️ Вручну" if mode == "manual" else "🤖 Автоматично (пагінація змін)"
    short_desc = description if len(description) <= 220 else description[:217] + "..."

    text = (
        f"🚀 <b>Підтвердження розсилки оновлення</b>\n"
        f"───────────────────\n"
        f"📚 Посада: <b>{role}</b>\n"
        f"⚙️ Режим: <b>{mode_label}</b>\n"
        f"📄 Сторінок у розсилці: <b>{len(final_pages)}</b>\n"
        f"📝 Опис: <i>{short_desc}</i>\n\n"
        f"👥 <b>Отримувачі: {total}</b>\n"
        f"   • Працівники: {stats['workers']}\n"
        f"   • Стажери: {stats['interns']}\n"
        f"   • Керівники: {stats['managers']}\n"
        f"   • Територіали напрямку: {stats['territorials']}\n"
        f"   • Адміністратори: {stats.get('admins', 0)}\n\n"
        f"🌊 <b>Хвиль: {waves}</b> (по 40 осіб кожні 4 хв"
        + (f", ~{est_minutes} хв до завершення" if est_minutes > 0 else ", 1 хвиля одразу")
        + ")\n"
        f"🔘 Кожен користувач отримає кнопку «Зі змінами ознайомлений/а»"
        + (" на останній сторінці." if len(final_pages) > 1 else ".")
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👀 Переглянути як користувач", callback_data="dev_ann_preview:0")],
        [InlineKeyboardButton(text="🚀 Запустити розсилку", callback_data="dev_ann_confirm_send")],
        [InlineKeyboardButton(text="⬅️ Змінити режим", callback_data="dev_ann_back_mode")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_ann_cancel")],
    ])
    await state.set_state(DeveloperStates.waiting_announce_confirm)
    if use_edit:
        await _replace_with_text(message, text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb, parse_mode="HTML")


async def developer_process_notify_decision(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір після збереження змін: Оголосити зараз / Обʼєднати / Не оголошувати."""
    if not await _ensure_developer(callback):
        return
    decision = callback.data.split(":")[1]
    data = await state.get_data()
    role = data.get("ann_role") or data.get("edit_role") or data.get("edit_video_role") or data.get("edit_photo_role") or ""
    day = data.get("ann_day") or data.get("edit_day") or data.get("edit_video_day") or data.get("edit_photo_day") or 1
    content_type = data.get("ann_content_type") or data.get("content_type") or "text"
    current_items = data.get("ann_current_items") or []
    back_cb = data.get("ann_back_callback") or "dev_materials_menu"

    if decision == "now":
        from database.material_notifications import get_draft_items
        existing_draft = await get_draft_items(callback.from_user.id, role) if role else []
        merged_items = list(existing_draft) + list(current_items)
        if not merged_items:
            merged_items = [{
                "text": f"Оновлено навчальні матеріали ({content_type}, День {day})",
                "change_type": "modified",
                "day": day,
                "source_type": content_type,
            }]
        await state.update_data(
            ann_role=role,
            ann_day=day,
            ann_content_type=content_type,
            ann_merged_items=merged_items,
        )
        await _show_announce_mode_screen(callback.message, state, use_edit=True)
        await callback.answer()
        return

    if decision == "merge":
        from database.material_notifications import append_draft_items
        total_saved = await append_draft_items(callback.from_user.id, role, current_items)
        await state.set_state(None)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"📢 Оголосити зараз ({total_saved} стор.)", callback_data="dev_draft_announce")],
            [InlineKeyboardButton(text="⬅️ Продовжити редагування", callback_data=back_cb)],
            [InlineKeyboardButton(text="🏠 До Панелі Адміністратора", callback_data="developer_menu")],
        ])
        await _replace_with_text(
            callback.message,
            f"📥 <b>Зміни додано до чернетки!</b>\n\n"
            f"📚 Посада: <b>{role}</b>\n"
            f"📄 Всього накопичено в чернетці: <b>{total_saved}</b> стор.\n\n"
            f"Коли завершите всі правки, натисніть «Оголосити зараз» — бот обʼєднає їх в одне оголошення.",
            reply_markup=kb,
        )
        await callback.answer()
        return

    # decision == "none"
    await state.set_state(None)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Повернутись", callback_data=back_cb)],
        [InlineKeyboardButton(text="🏠 До Панелі Адміністратора", callback_data="developer_menu")],
    ])
    await _replace_with_text(
        callback.message,
        "🔇 <b>Зміни збережено без оголошення.</b>",
        reply_markup=kb,
    )
    await callback.answer()


async def developer_draft_announce(callback: CallbackQuery, state: FSMContext):
    """Відкриває вибір режиму оголошення для накопиченої чернетки по поточній посаді."""
    if not await _ensure_developer(callback):
        return
    from database.material_notifications import get_draft_items

    data = await state.get_data()
    role = data.get("ann_role") or data.get("edit_role") or ""
    role_index = data.get("edit_role_index")
    if not role:
        await callback.answer("Посаду не визначено. Оберіть її в меню матеріалів.", show_alert=True)
        return

    draft_items = await get_draft_items(callback.from_user.id, role)
    if not draft_items:
        await callback.answer("Чернетка змін порожня.", show_alert=True)
        return

    last_day = draft_items[-1].get("day", 1) if isinstance(draft_items[-1], dict) else 1
    back_cb = f"dev_mat_role|{role_index}" if role_index is not None else "dev_materials_menu"
    await state.update_data(
        ann_role=role,
        ann_day=last_day,
        ann_content_type="mixed",
        ann_current_items=[],
        ann_merged_items=draft_items,
        ann_back_callback=back_cb,
    )
    await _show_announce_mode_screen(callback.message, state, use_edit=True)
    await callback.answer()


async def developer_draft_clear(callback: CallbackQuery, state: FSMContext):
    """Очищає накопичену чернетку змін по поточній посаді."""
    if not await _ensure_developer(callback):
        return
    from database.material_notifications import clear_draft

    data = await state.get_data()
    role = data.get("edit_role") or data.get("ann_role") or ""
    role_index = data.get("edit_role_index")
    if role:
        await clear_draft(callback.from_user.id, role)
    await callback.answer("🗑 Чернетку змін очищено.", show_alert=True)

    if role_index is not None:
        mock_cb = callback.model_copy(update={"data": f"dev_mat_role|{role_index}"})
        await developer_materials_select_day(mock_cb, state)
    else:
        await developer_materials_menu(callback)


async def developer_announce_mode_select(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір режиму оголошення: manual або auto."""
    if not await _ensure_developer(callback):
        return
    mode = callback.data.split(":")[1]
    data = await state.get_data()
    role = data.get("ann_role") or ""
    merged_items = data.get("ann_merged_items") or []

    if mode == "manual":
        await state.update_data(ann_mode="manual")
        await state.set_state(DeveloperStates.waiting_notify_message)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад до вибору режиму", callback_data="dev_ann_back_mode")],
            [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_ann_cancel")],
        ])
        await _replace_with_text(
            callback.message,
            f"✍️ <b>Ручне оголошення про зміни</b>\n\n"
            f"📚 Посада: <b>{role}</b>\n\n"
            f"Надішліть текст оголошення або фото з підписом — саме це побачать користувачі.\n\n"
            f"<b>Приклад:</b>\n"
            f"<i>🔄 Оновлено навчальний матеріал:\n"
            f"• Додано інструкцію прийому яєць\n"
            f"• Оновлено стандарти викладки</i>",
            reply_markup=kb,
        )
        await callback.answer()
        return

    # mode == "auto"
    await state.update_data(ann_mode="auto")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Додати короткий коментар зверху", callback_data="dev_ann_comment:add")],
        [InlineKeyboardButton(text="⏭ Без коментаря (до превʼю)", callback_data="dev_ann_comment:skip")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_ann_back_mode")],
    ])
    await _replace_with_text(
        callback.message,
        f"🤖 <b>Автоматичне оголошення ({len(merged_items)} стор.)</b>\n\n"
        f"📚 Посада: <b>{role}</b>\n\n"
        f"Бот покаже всі додані, змінені або видалені сторінки з пагінацією.\n"
        f"Хочете додати короткий коментар на першій сторінці зверху (що саме змінилось)?",
        reply_markup=kb,
    )
    await callback.answer()


async def developer_announce_comment_choice(callback: CallbackQuery, state: FSMContext):
    """Вибір: додати короткий коментар зверху в авто-режимі чи одразу перейти до превʼю."""
    if not await _ensure_developer(callback):
        return
    choice = callback.data.split(":")[1]
    data = await state.get_data()

    if choice == "add":
        await state.set_state(DeveloperStates.waiting_announce_comment)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⏭ Пропустити коментар", callback_data="dev_ann_comment:skip")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_ann_back_mode")],
        ])
        await _replace_with_text(
            callback.message,
            "💬 <b>Короткий коментар зверху</b>\n\n"
            "Напишіть 1–2 речення, які користувачі побачать на першій сторінці перед доданими/зміненими матеріалами:",
            reply_markup=kb,
        )
        await callback.answer()
        return

    # choice == "skip"
    from bot.services.wave_broadcaster import summarize_change_pages
    merged_items = [dict(p) for p in (data.get("ann_merged_items") or [])]
    if merged_items and "comment" in merged_items[0]:
        merged_items[0].pop("comment", None)
    description = summarize_change_pages(merged_items)
    await state.update_data(
        ann_mode="auto",
        ann_final_pages=merged_items,
        ann_description=description,
    )
    await _show_announce_confirm_screen(callback.message, state, use_edit=True)
    await callback.answer()


async def developer_process_announce_comment(message: Message, state: FSMContext):
    """Зберігає введений коментар зверху для авто-режиму та відкриває превʼю."""
    comment = (message.text or message.caption or "").strip()
    if not comment:
        await message.answer("❌ Коментар не може бути порожнім. Напишіть текст або натисніть «Пропустити коментар».")
        return

    data = await state.get_data()
    merged_items = [dict(p) for p in (data.get("ann_merged_items") or [])]
    if merged_items:
        merged_items[0]["comment"] = comment

    await state.update_data(
        ann_mode="auto",
        ann_final_pages=merged_items,
        ann_description=comment[:220],
    )
    await _show_announce_confirm_screen(message, state, use_edit=False)


async def developer_announce_back_mode(callback: CallbackQuery, state: FSMContext):
    """Повернення на екран вибору режиму (Вручну / Автоматично)."""
    if not await _ensure_developer(callback):
        return
    await _show_announce_mode_screen(callback.message, state, use_edit=True)
    await callback.answer()


async def developer_announce_preview_page(callback: CallbackQuery, state: FSMContext):
    """Інтерактивне превʼю сторінок очима користувача перед розсилкою."""
    if not await _ensure_developer(callback):
        return
    from bot.services.wave_broadcaster import edit_or_replace_change_page, normalize_change_pages

    try:
        page_idx = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        page_idx = 0

    data = await state.get_data()
    role = data.get("ann_role") or ""
    day = data.get("ann_day") or 1
    final_pages = normalize_change_pages(data.get("ann_final_pages") or [], default_day=day)
    total_pages = len(final_pages)
    page_idx = max(0, min(page_idx, total_pages - 1))

    kb_rows = []
    if total_pages > 1:
        nav_row = []
        if page_idx > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_ann_preview:{page_idx - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page_idx + 1}/{total_pages}", callback_data="ignore"))
        if page_idx < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_ann_preview:{page_idx + 1}"))
        kb_rows.append(nav_row)

    if page_idx == total_pages - 1 or total_pages <= 1:
        kb_rows.append([InlineKeyboardButton(text="🔘 Зі змінами ознайомлений/а (превʼю)", callback_data="ignore")])

    kb_rows.append([InlineKeyboardButton(text="⬅️ До підтвердження", callback_data="dev_ann_preview_back")])

    await edit_or_replace_change_page(
        callback.message,
        role=role,
        default_day=day,
        pages=final_pages,
        page_idx=page_idx,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows),
        header_title="👀 <b>ПРЕВʼЮ ДЛЯ КОРИСТУВАЧА</b>\n📢 <b>Оновлення навчальних матеріалів</b>",
    )
    await callback.answer()


async def developer_announce_preview_back(callback: CallbackQuery, state: FSMContext):
    """Повернення з превʼю сторінок до екрану підтвердження."""
    if not await _ensure_developer(callback):
        return
    await _show_announce_confirm_screen(callback.message, state, use_edit=True)
    await callback.answer()


async def developer_announce_confirm_send(callback: CallbackQuery, state: FSMContext):
    """Створює подію, формує отримувачів, очищає чернетку та запускає хвильову розсилку (40 осіб / 4 хв)."""
    if not await _ensure_developer(callback):
        return
    from database.material_notifications import (
        WAVE_BATCH_SIZE,
        create_material_change_event,
        create_recipients_for_event,
        clear_draft,
    )
    from bot.services.wave_broadcaster import start_event_wave_broadcast

    data = await state.get_data()
    role = data.get("ann_role") or ""
    day = data.get("ann_day") or 1
    content_type = data.get("ann_content_type") or "text"
    final_pages = data.get("ann_final_pages") or []
    description = data.get("ann_description") or f"Оновлення матеріалів (День {day})"
    back_cb = data.get("ann_back_callback") or "dev_materials_menu"

    if not role or not final_pages:
        await callback.answer("❌ Дані для розсилки втрачено. Почніть знову.", show_alert=True)
        await state.clear()
        return

    event_id = await create_material_change_event(role, day, content_type, description, final_pages)
    recipients_count = await create_recipients_for_event(event_id, role)
    await clear_draft(callback.from_user.id, role)

    if recipients_count > 0:
        start_event_wave_broadcast(callback.bot, event_id)
        waves_total = max(1, (recipients_count + WAVE_BATCH_SIZE - 1) // WAVE_BATCH_SIZE)
        status_block = (
            f"📢 <b>Хвильову розсилку запущено!</b>\n\n"
            f"📚 Посада: <b>{role}</b> | 📅 День: <b>{day}</b>\n"
            f"📄 Сторінок: <b>{len(final_pages)}</b>\n"
            f"👥 Всього отримувачів: <b>{recipients_count}</b>\n"
            f"🌊 Хвиль: <b>{waves_total}</b> (по {WAVE_BATCH_SIZE} осіб кожні 4 хвилини)\n"
            f"⏳ Першу хвилю надіслано негайно."
        )
    else:
        status_block = (
            f"⚠️ <b>Подію створено, але активних отримувачів не знайдено.</b>\n\n"
            f"📚 Посада: <b>{role}</b> | 📅 День: <b>{day}</b>"
        )

    await state.set_state(None)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Аналітика ознайомлення", callback_data=f"dev_ack_ev:{event_id}:0")],
        [InlineKeyboardButton(text="⬅️ Повернутись", callback_data=back_cb)],
        [InlineKeyboardButton(text="🏠 До Панелі Адміністратора", callback_data="developer_menu")],
    ])
    await _replace_with_text(callback.message, status_block, reply_markup=kb)
    await callback.answer()


async def developer_announce_cancel(callback: CallbackQuery, state: FSMContext):
    """Скасовує запуск оголошення без втрати збереженої чернетки."""
    if not await _ensure_developer(callback):
        return
    data = await state.get_data()
    back_cb = data.get("ann_back_callback") or "dev_materials_menu"
    await state.set_state(None)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Повернутись", callback_data=back_cb)],
        [InlineKeyboardButton(text="🏠 До Панелі Адміністратора", callback_data="developer_menu")],
    ])
    await _replace_with_text(
        callback.message,
        "❌ <b>Оголошення скасовано.</b>\n<i>Зміни в матеріалах залишились збереженими (якщо була чернетка — вона також збережена).</i>",
        reply_markup=kb,
    )
    await callback.answer()

async def developer_material_delete_request(callback: CallbackQuery):
    """Asks for confirmation before deleting a page."""
    if not await _ensure_developer(callback): return
    
    try:
        parts = callback.data.split(":")
        mid_str, day_str, page_str, ctype = parts[1], parts[2], parts[3], parts[4]
        page = int(page_str)
    except:
        return await callback.answer("Помилка даних.")

    suffix = f"{mid_str}:{day_str}:{page_str}:{ctype}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Так, видалити", callback_data=f"dev_mat_del_conf:{suffix}")],
        [InlineKeyboardButton(text="❌ Ні, назад", callback_data=f"dev_pag:{suffix}")]
    ])

    await _edit_or_answer(
        callback.message,
        f"❓ <b>Ви дійсно бажаєте видалити сторінку №{page + 1}?</b>\n\nЦю дію неможливо буде скасувати.",
        reply_markup=kb
    )
    await callback.answer()

async def developer_material_delete_confirm(callback: CallbackQuery, state: FSMContext):
    """Performs the actual deletion of a page."""
    if not await _ensure_developer(callback): return
    
    try:
        # callback.data format: dev_mat_del_conf:mid:day:page:ctype
        _, mid_str, day_str, page_str, ctype = callback.data.split(":")
        material_id = int(mid_str)
        day = int(day_str)
        page = int(page_str)
    except:
        return await callback.answer("Помилка видалення.")

    material = await get_material_by_id(material_id)
    if not material:
        return await callback.answer("Матеріал не знайдено.")

    pages = parse_material_content(material.get("content", "[]"))
    
    if 0 <= page < len(pages):
        role = material.get("role") or (await state.get_data()).get("edit_role") or ""
        await _capture_material_snapshot(state, material_id, role, day, ctype)
        removed_page = pages.pop(page)
        
        # Save updated content
        new_content_json = json.dumps(pages, ensure_ascii=False)
        await update_material_content(material_id, new_content_json)
        
        await callback.answer("✅ Сторінку видалено!", show_alert=True)

        role = material.get("role") or (await state.get_data()).get("edit_role") or ""
        back_cb = f"dev_pag:{material_id}:{day}:{page if page < len(pages) else max(0, len(pages) - 1)}:{ctype}" if pages else f"dev_mat_type|{ctype}"
        deleted_item = dict(removed_page) if isinstance(removed_page, dict) else {"text": str(removed_page)}
        deleted_item["change_type"] = "deleted"

        await _prompt_material_change_announcement(
            callback.message,
            callback.from_user.id,
            state,
            role=role,
            day=day,
            content_type=ctype,
            change_items=[deleted_item],
            back_callback=back_cb,
            use_edit=True,
        )
    else:
        await callback.answer("Помилка: сторінка вже не існує.")

async def developer_material_fix_start(callback: CallbackQuery, state: FSMContext):
    """Starts the process of fixing a specific page of material."""
    if not await _ensure_developer(callback): return
    
    try:
        _, mid_str, day_str, page_str = callback.data.split(":")
        material_id = int(mid_str)
        day = int(day_str)
        page = int(page_str)
    except (ValueError, IndexError):
        await callback.answer("Помилка даних.")
        return

    material = await get_material_by_id(material_id)
    if not material:
        await callback.answer("Матеріал не знайдено.")
        return
        
    content_type = material.get("content_type", "text")
    if content_type != "text" and content_type != "photo_files":
        await callback.answer("Виправлення поки доступне тільки для тексту та фото.", show_alert=True)
        return

    if content_type == "photo_files":
        try:
            file_ids = json.loads(material.get("content", "[]"))
            pages = [{"photo": fid} for fid in file_ids]
        except:
            pages = []
        current_text = ""
        prompt_text = "Надішліть нове фото для заміни поточного."
    else:
        pages = parse_material_content(material.get("content", ""))
        current_page_data = pages[page]
        current_text = current_page_data.get("text", "")
        prompt_text = "Надішліть виправлений текст для цієї сторінки.\nЯкщо сторінка містить фото, ви можете надіслати нове фото з підписом для заміни, або просто текст, щоб залишити старе фото."
    
    if not (0 <= page < len(pages)):
        await callback.answer("Сторінка не знайдена.")
        return
        
    await state.update_data(
        fix_material_id=material_id,
        fix_day=day,
        fix_page=page,
        fix_full_content=pages,
        fix_content_type=content_type
    )
    await state.set_state(DeveloperStates.waiting_fix_page)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_pag:{material_id}:{day}:{page}:{content_type}")
    ]])
    
    # 1. Прибираємо кнопки з поточного повідомлення (перегляду), щоб не клікали під час редагування
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except:
        pass

    # 2. Надсилаємо інструкцію окремим повідомленням
    instruction_text = (
        f"🛠 <b>Виправлення лише цієї сторінки</b>\n"
        f"📅 День: <b>{day}</b> · Сторінка: <b>{page + 1} з {len(pages)}</b>\n\n"
        f"Поточний текст:\n<pre>{current_text}</pre>\n\n"
        f"{prompt_text}"
    )
    
    await callback.message.answer(instruction_text, reply_markup=kb)
    await callback.answer()

async def developer_process_fix_page(message: Message, state: FSMContext):
    """Processes the fixed content for a page."""
    data = await state.get_data()
    material_id = data.get("fix_material_id")
    page = data.get("fix_page")
    pages = data.get("fix_full_content")
    day = data.get("fix_day")
    ctype = data.get("fix_content_type")
    
    if not pages or page is None:
        await message.answer("Помилка стану.")
        await state.clear()
        return
    
    if ctype == "photo_files":
        if not message.photo:
            await message.answer("Будь ласка, надішліть фото для заміни.")
            return

        role_snap = data.get("edit_role") or data.get("edit_photo_role") or ""
        await _capture_material_snapshot(state, material_id, role_snap, day, ctype)
        if 0 <= page < len(pages):
            pages[page]["photo"] = message.photo[-1].file_id
            
        # For photo_files, content is just list of IDs
        import json
        file_ids = [p["photo"] for p in pages if p.get("photo")]
        new_content_json = json.dumps(file_ids)
        
        await update_material_content(material_id, new_content_json)
        await message.answer(f"✅ Фото {page + 1} оновлено!")
        
    else:
        # Text content logic
        input_text = message.caption if message.caption is not None else message.text
        if input_text and input_text.strip().startswith("/"):
            await message.answer("⚠️ Команди (починаються з `/`) не зберігаються як текст матеріалу. Натисніть «❌ Скасувати» або введіть звичайний текст.")
            return
        if (input_text is None or not input_text.strip()) and not message.photo:
            await message.answer("⚠️ Повідомлення порожнє (немає тексту чи фото).")
            return

        role_snap = data.get("edit_role") or ""
        await _capture_material_snapshot(state, material_id, role_snap, day, ctype)

        if 0 <= page < len(pages):
            if input_text is not None:
                 pages[page]["text"] = input_text
            if message.photo:
                 pages[page]["photo"] = message.photo[-1].file_id
        
        import json
        new_content_json = json.dumps(pages, ensure_ascii=False)
        await update_material_content(material_id, new_content_json)
        await message.answer(f"✅ Сторінку {page + 1} оновлено!")
    
    # Render view
    kb = _get_dev_pagination_keyboard(page, len(pages), material_id, day, ctype)
    
    page_data = pages[page]
    text_display = page_data.get("text", "")
    photo_display = page_data.get("photo")
    
    if photo_display:
        if len(text_display or "") <= 1024:
            await message.answer_photo(photo_display, caption=text_display, reply_markup=kb)
        else:
            # Long text: send photo then text
            await message.answer_photo(photo_display)
            await message.answer(text_display, reply_markup=kb)
    else:
        await message.answer(text_display, reply_markup=kb)

    mat_obj = await get_material_by_id(material_id)
    role = (mat_obj.get("role") if mat_obj else None) or data.get("edit_role") or data.get("edit_photo_role") or ""
    fixed_item = dict(page_data)
    fixed_item["change_type"] = "modified"
    fixed_item["material_page_idx"] = page
    await _prompt_material_change_announcement(
        message,
        message.from_user.id,
        state,
        role=role,
        day=day,
        content_type=ctype,
        change_items=[fixed_item],
        back_callback=f"dev_pag:{material_id}:{day}:{page}:{ctype}",
        use_edit=False,
    )


async def developer_material_menu_back(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    ctype = data.get("edit_type", "text")
    role = data.get("edit_role")
    await state.set_state(None)
    if role:
        mock_cb = callback.model_copy(update={"data": f"dev_mat_type|{ctype}"})
        await developer_materials_view(mock_cb, state)
    else:
        await developer_materials_menu(callback)

def _get_dev_pagination_keyboard(current_page, total_pages, material_id, day, content_type, is_observer: bool = False):
    buttons = []
    
    # Navigation row (arrows)
    nav_row = []
    if current_page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_pag:{material_id}:{day}:{current_page-1}:{content_type}"))
    
    if total_pages > 1:
        nav_row.append(InlineKeyboardButton(
            text=f"{current_page+1}/{total_pages}",
            callback_data=f"dev_pag_jump:{material_id}:{day}:{current_page}:{content_type}"
        ))
    
    if current_page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_pag:{material_id}:{day}:{current_page+1}:{content_type}"))
    
    if nav_row:
        buttons.append(nav_row)
    
    if not is_observer:
        # "Fix" button on every page
        buttons.append([InlineKeyboardButton(text="🛠 Виправити", callback_data=f"dev_mat_fix:{material_id}:{day}:{current_page}")])
        # "Delete" button on every page
        buttons.append([InlineKeyboardButton(text="🗑 Видалити сторінку", callback_data=f"dev_mat_del_req:{material_id}:{day}:{current_page}:{content_type}")])

    # Action buttons: on the last page OR if there is only 1 page
    back_cb = "dev_photos_menu" if content_type == "photo_files" else f"dev_mat_type|{content_type}"
    if current_page == total_pages - 1 and not is_observer:
        buttons.append([InlineKeyboardButton(text="➕ Додати навчання", callback_data=f"dev_mat_edit|{content_type}")])
        if content_type == "text":
            buttons.append([InlineKeyboardButton(text="🗑 Замінити все навчання", callback_data=f"dev_mat_replace_all|{content_type}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_cb)])

    return InlineKeyboardMarkup(inline_keyboard=buttons)

def _build_dev_material_pages(material: dict, ctype: str) -> list:
    """Розбиває матеріал розробника на сторінки для пагінації."""
    if ctype == "text":
        return parse_material_content(material.get("content", ""))
    if ctype == "video":
        return [{"text": material.get("resource_url", "")}]
    if ctype == "photo_files":
        try:
            file_ids = json.loads(material.get("content", "[]"))
            return [{"photo": fid, "text": f"Фото {i+1}"} for i, fid in enumerate(file_ids)]
        except json.JSONDecodeError:
            return []
    from bot.utils.paginator import split_text
    return [{"text": p} for p in split_text(material.get("content", ""))]


async def developer_pagination_handler(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    try:
        _, mid_str, day_str, page_str, ctype = callback.data.split(":")
        material_id = int(mid_str)
        day = int(day_str)
        page = int(page_str)
    except (ValueError, IndexError):
        await callback.answer("Помилка навігації.")
        return

    material = await get_material_by_id(material_id)
    if not material:
        await callback.answer("Матеріал не знайдено.")
        return

    pages = _build_dev_material_pages(material, ctype)

    is_obs = await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id)
    if 0 <= page < len(pages):
        kb = _get_dev_pagination_keyboard(page, len(pages), material_id, day, ctype, is_observer=is_obs)
        
        page_data = pages[page]
        text = page_data.get("text", "")
        photo = page_data.get("photo")
        
        is_photo_message = bool(callback.message.photo)
        is_text_message = bool(callback.message.text)
        
        try:
            if photo:
                if is_photo_message:
                    media = InputMediaPhoto(media=photo, caption=text)
                    await callback.message.edit_media(media=media, reply_markup=kb)
                else:
                    await callback.message.delete()
                    await callback.message.answer_photo(photo, caption=text, reply_markup=kb)
            else:
                if is_text_message:
                    if callback.message.text != text:
                        await callback.message.edit_text(text, reply_markup=kb)
                    else:
                        await callback.message.edit_reply_markup(reply_markup=kb)
                else:
                    await callback.message.delete()
                    await callback.message.answer(text, reply_markup=kb)
        except TelegramBadRequest as e:
            err_msg = str(e).lower()
            if "canceled by new edit" not in err_msg and "message is not modified" not in err_msg:
                raise
    
    await callback.answer()


async def developer_pagination_jump_start(callback: CallbackQuery, state: FSMContext):
    """Запитує номер сторінки для швидкого переходу при натисканні на лічильник 2/54."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    try:
        _, mid_str, day_str, page_str, ctype = callback.data.split(":")
        material_id = int(mid_str)
        day = int(day_str)
        current_page = int(page_str)
    except (ValueError, IndexError):
        await callback.answer("Помилка навігації.")
        return

    material = await get_material_by_id(material_id)
    if not material:
        await callback.answer("Матеріал не знайдено.")
        return

    pages = _build_dev_material_pages(material, ctype)
    total_pages = len(pages)
    if total_pages <= 1:
        await callback.answer()
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_pag_jump_cancel")]
    ])
    prompt_msg = await callback.message.answer(
        f"🔢 Введіть номер сторінки (від <b>1</b> до <b>{total_pages}</b>):",
        reply_markup=kb
    )
    await state.update_data(
        jump_material_id=material_id,
        jump_day=day,
        jump_ctype=ctype,
        jump_source_msg_id=callback.message.message_id,
        jump_source_has_photo=bool(callback.message.photo),
        jump_prompt_msg_id=prompt_msg.message_id,
        jump_total_pages=total_pages,
        jump_current_page=current_page
    )
    await state.set_state(DeveloperStates.waiting_page_jump)
    await callback.answer()


async def developer_pagination_jump_cancel(callback: CallbackQuery, state: FSMContext):
    """Скасовує перехід на вказану сторінку."""
    await state.set_state(None)
    if callback.message:
        try:
            await callback.message.delete()
        except Exception:
            pass
    await callback.answer("Скасовано")


async def developer_pagination_jump_process(message: Message, state: FSMContext):
    """Обробляє введений номер сторінки та перемикає матеріал на потрібну сторінку."""
    data = await state.get_data()
    total_pages = data.get("jump_total_pages", 1)
    raw = (message.text or "").strip()

    if not raw.isdigit():
        await message.answer(f"⚠️ Введіть ціле число від <b>1</b> до <b>{total_pages}</b>.")
        return

    page_num = int(raw)
    if not (1 <= page_num <= total_pages):
        await message.answer(f"⚠️ Сторінка має бути від <b>1</b> до <b>{total_pages}</b>.")
        return

    material_id = data.get("jump_material_id")
    day = data.get("jump_day")
    ctype = data.get("jump_ctype", "text")
    source_msg_id = data.get("jump_source_msg_id")
    source_has_photo = data.get("jump_source_has_photo", False)
    prompt_msg_id = data.get("jump_prompt_msg_id")

    await state.set_state(None)

    # Прибираємо повідомлення користувача і підказку
    for mid in (message.message_id, prompt_msg_id):
        if mid:
            try:
                await message.bot.delete_message(chat_id=message.chat.id, message_id=mid)
            except Exception:
                pass

    material = await get_material_by_id(material_id)
    if not material:
        await message.answer("Матеріал не знайдено.")
        return

    pages = _build_dev_material_pages(material, ctype)
    target_idx = page_num - 1
    if not (0 <= target_idx < len(pages)):
        await message.answer("⚠️ Сторінку не знайдено.")
        return

    is_obs = await is_observer_user(message.from_user.id) or await is_territorial_user(message.from_user.id)
    kb = _get_dev_pagination_keyboard(target_idx, len(pages), material_id, day, ctype, is_observer=is_obs)
    page_data = pages[target_idx]
    text = page_data.get("text", "")
    photo = page_data.get("photo")

    if source_msg_id:
        try:
            if photo:
                if source_has_photo:
                    media = InputMediaPhoto(media=photo, caption=text)
                    await message.bot.edit_message_media(chat_id=message.chat.id, message_id=source_msg_id, media=media, reply_markup=kb)
                    return
                await message.bot.delete_message(chat_id=message.chat.id, message_id=source_msg_id)
            else:
                if not source_has_photo:
                    await message.bot.edit_message_text(chat_id=message.chat.id, message_id=source_msg_id, text=text, reply_markup=kb)
                    return
                await message.bot.delete_message(chat_id=message.chat.id, message_id=source_msg_id)
        except TelegramBadRequest as e:
            if "message is not modified" in str(e).lower():
                return
        except Exception:
            pass

    if photo:
        await message.answer_photo(photo, caption=text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb)

async def developer_materials_full_view(callback: CallbackQuery, state: FSMContext):
    """Надсилає повний текст матеріалу розробнику з пагінацією."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return

    try:
        _, content_type = callback.data.split("|", 1)
    except (ValueError, IndexError):
        await callback.answer("Помилка формату.", show_alert=True)
        return

    data = await state.get_data()
    role = data.get("edit_role", "")
    day = data.get("edit_day", 1)

    material = await get_material_by_role_day_type(role, day, content_type)

    if material:
        if content_type == "text":
            pages = parse_material_content(material.get("content", ""))
        elif content_type == "video": 
            pages = [{"text": material.get("resource_url", "(Не встановлено)")}]
        elif content_type == "photo_files":
            try:
                file_ids = json.loads(material.get("content", "[]"))
                pages = [{"photo": fid, "text": f"Фото {i+1}"} for i, fid in enumerate(file_ids)]
            except json.JSONDecodeError:
                pages = []
        else:
            from bot.utils.paginator import split_text
            pages = [{"text": p} for p in split_text(material.get("content", ""))]
        material_id = material.get("id")
    else:
        pages = [{"text": "(Матеріал ще не створено)"}]
        material_id = 0
    
    if not pages:
        pages = [{"text": "(Матеріал порожній)"}]
    
    # Show page 0
    is_obs = await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id)
    kb = _get_dev_pagination_keyboard(0, len(pages), material_id, day, content_type, is_observer=is_obs)
    
    # Always delete the old message (which might be a menu) and send a new message
    try:
        await callback.message.delete()
    except Exception:
        pass 

    page_0 = pages[0]
    text = page_0.get("text", "")
    photo = page_0.get("photo")
    
    if photo:
        await callback.message.answer_photo(photo, caption=text, reply_markup=kb)
    else:
        await callback.message.answer(text, reply_markup=kb)

    await callback.answer()




async def developer_materials_edit_start(callback: CallbackQuery, state: FSMContext):
    """Початок редагування — запит нового контенту."""
    if not await _ensure_developer(callback):
        return
    
    try:
        _, content_type = callback.data.split("|", 1)
    except (ValueError, IndexError):
        await callback.answer("Помилка формату.", show_alert=True)
        return
    
    data = await state.get_data()
    role = data.get("edit_role", "")
    day = data.get("edit_day", 1)
    
    if content_type == "text":
        material_id = data.get("edit_material_id")
        existing_pages = []
        if material_id:
            existing_mat = await get_material_by_id(material_id)
            if existing_mat and existing_mat.get("content"):
                existing_pages = parse_material_content(existing_mat.get("content", ""))
        prompt = (
            f"➕ <b>Додавання навчання (День {day})</b>\n\n"
            f"Посада: <b>{role}</b>\n"
            f"Вже є сторінок: <b>{len(existing_pages)}</b>\n\n"
            f"Надішліть нові сторінки (текст або фото з підписом) — вони <b>додадуться в кінець</b> цього дня. Коли закінчите, напишіть <b>Готово</b>."
        )
        await state.set_state(DeveloperStates.waiting_material_parts)
        await state.update_data(material_parts=existing_pages)
    else:
        prompt = (
            f"🎥 <b>Редагування відео</b>\n\n"
            f"Посада: <b>{role}</b>\n"
            f"День: <b>{day}</b>\n\n"
            f"Надішліть нове посилання на відео (YouTube, Vimeo тощо):"
        )
        await state.set_state(DeveloperStates.waiting_material_video)
    
    buttons = [
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_mat_type|{content_type}")],
    ]
    
    await _edit_or_answer(
        callback.message,
        prompt,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def developer_process_material_parts(message: Message, state: FSMContext):
    """Collects multiple messages for material content until 'Готово' is received."""
    raw_text = (message.text or message.caption or "").strip()
    if raw_text.startswith("/") and not message.photo:
        await message.answer("⚠️ Команди (починаються з `/`) не додаються як сторінка навчання. Надішліть текст/фото або натисніть «❌ Скасувати».")
        return
    # Cleaner check for 'готово' (handles dots, spaces, case)
    is_done = (raw_text.lower().rstrip('.! ') == 'готово') and not message.photo
    
    data = await state.get_data()
    material_parts = data.get("material_parts", [])
    confirmation_msg_id = data.get("text_confirmation_msg_id")

    if is_done:
        if not material_parts:
            await message.answer("❌ Ви нічого не надіслали. Ввеведіть контент або скасуйте редагування.")
            return

        if confirmation_msg_id:
            try:
                await message.bot.delete_message(chat_id=message.chat.id, message_id=confirmation_msg_id)
            except Exception:
                pass
            
        # Serialize to JSON for new format
        import json
        full_content = json.dumps(material_parts, ensure_ascii=False)
        await _finalize_material_update(message, state, full_content)
    else:
        page = _extract_page_from_message(message)
        if not page:
            await message.answer("⚠️ Повідомлення порожнє (немає тексту чи фото) — сторінку не додано.")
            return

        material_parts.append(page)
        await state.update_data(material_parts=material_parts)

        new_text = f"✅ Отримано частин: {len(material_parts)}. Надішліть наступну частину (текст/фото) або напишіть 'Готово', щоб завершити."

        if confirmation_msg_id:
            try:
                await message.bot.edit_message_text(
                    chat_id=message.chat.id,
                    message_id=confirmation_msg_id,
                    text=new_text,
                )
            except TelegramBadRequest as e:
                if "message is not modified" not in str(e):
                    sent_msg = await message.answer(new_text)
                    await state.update_data(text_confirmation_msg_id=sent_msg.message_id)
        else:
            sent_msg = await message.answer(new_text)
            await state.update_data(text_confirmation_msg_id=sent_msg.message_id)


async def _finalize_material_update(message: Message, state: FSMContext, new_content: str):
    """Обробка нового текстового контенту і збереження."""
    if not new_content:
        await message.answer("❌ Текст не може бути порожнім.")
        return
    
    data = await state.get_data()
    material_id = data.get("edit_material_id") # Get the original material ID
    was_existing = bool(material_id)

    # Зберігаємо новий контент у стейті для подальшого збереження
    await state.update_data(
        pending_content=new_content,
        pending_content_type="text",
        pending_material_id=material_id # Pass it to the save function
    )
    
    # Одразу зберігаємо матеріал
    success, role, content_type, day = await _save_pending_material(state)
    
    if success:
        await message.answer(
            f"✅ <b>Матеріал оновлено!</b>\n\n"
            f"Посада: {role}\n"
            f"День: {day}\n"
            f"Тип: {content_type}"
        )
        parts = parse_material_content(new_content)
        ch_type = "modified" if was_existing else "added"
        change_items = [{**p, "change_type": ch_type, "material_page_idx": i} for i, p in enumerate(parts)]
        await _prompt_material_change_announcement(
            message,
            message.from_user.id,
            state,
            role=role,
            day=day,
            content_type="text",
            change_items=change_items,
            back_callback="dev_mat_type|text",
            use_edit=False,
        )
    else:
        await message.answer(
            "❌ Помилка збереження матеріалу.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]
            ])
        )
        await state.clear()


async def developer_process_material_video(message: Message, state: FSMContext):
    """Обробка нового посилання на відео і збереження."""
    new_url = message.text.strip()
    if not new_url:
        await message.answer("❌ Посилання не може бути порожнім.")
        return

    data = await state.get_data()
    material_id = data.get("edit_material_id")
    was_existing = bool(material_id)
    await state.update_data(
        pending_content=new_url,
        pending_content_type="video",
        pending_material_id=material_id
    )
    
    success, role, content_type, day = await _save_pending_material(state)
    
    if success:
        await message.answer(
            f"✅ <b>Матеріал оновлено!</b>\n\nПосада: {role}\nДень: {day}\nТип: {content_type}"
        )
        ch_type = "modified" if was_existing else "added"
        await _prompt_material_change_announcement(
            message,
            message.from_user.id,
            state,
            role=role,
            day=day,
            content_type="video",
            change_items=[{"text": f"🎥 Відео-матеріал:\n{new_url}", "change_type": ch_type}],
            back_callback="dev_mat_type|video",
            use_edit=False,
        )
    else:
        await message.answer("❌ Помилка збереження матеріалу.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]]))
        await state.clear()


async def _finalize_video_update(message: Message, state: FSMContext, video_file_ids: list[str]):
    """Обробка завантажених відеофайлів і збереження."""
    if not video_file_ids:
        await message.answer("❌ Немає відеофайлів для збереження.")
        return

    data = await state.get_data()
    material_id = data.get("edit_video_material_id")
    was_existing = bool(material_id)
    await state.update_data(
        pending_content=json.dumps(video_file_ids),
        pending_content_type="video_files",
        pending_material_id=material_id
    )

    success, role, content_type, day = await _save_pending_material(state)
    
    if success:
        await message.answer(
            f"✅ <b>Матеріал оновлено!</b>\n\nПосада: {role}\nДень: {day}\nТип: {content_type}\nЗавантажено файлів: {len(video_file_ids)}"
        )
        ch_type = "modified" if was_existing else "added"
        change_items = [
            {"text": f"🎥 Відео {i + 1}", "video": fid, "change_type": ch_type}
            for i, fid in enumerate(video_file_ids)
        ]
        await _prompt_material_change_announcement(
            message,
            message.from_user.id,
            state,
            role=role,
            day=day,
            content_type="video_files",
            change_items=change_items,
            back_callback=f"dev_video_day|{day}",
            use_edit=False,
        )
    else:
        await message.answer("❌ Помилка збереження матеріалу.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]]))
        await state.clear()


# ==================== Tests Editor ====================

async def developer_tests_menu(callback: CallbackQuery):
    """Головне меню редагування тестів — вибір посади."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    buttons = []
    for i, role in enumerate(AVAILABLE_ROLES):
        short_name = role[:25] + "..." if len(role) > 28 else role
        buttons.append([InlineKeyboardButton(
            text=short_name,
            callback_data=f"dev_test_role|{i}"
        )])
    
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_study")])
    
    await _edit_or_answer(
        callback.message,
        "📝 <b>Редагування тестів</b>\n\n"
        "Оберіть посаду для редагування тестів:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def developer_tests_select_day(callback: CallbackQuery, state: FSMContext):
    """Вибір дня для тесту."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    try:
        _, role_part = callback.data.split("|", 1)
        role_index = int(role_part)
        role = AVAILABLE_ROLES[role_index]
    except (ValueError, IndexError):
        await callback.answer("Помилка ролі.", show_alert=True)
        return
    
    await state.update_data(test_role=role, test_role_index=role_index)
    
    kb = await _build_dev_days_picker_keyboard(role, "dev_test_day", "dev_tests_menu", page=0)
    
    await _edit_or_answer(
        callback.message,
        f"📝 <b>Редагування тестів</b>\n\n"
        f"Посада: <b>{role}</b>\n\n"
        f"Оберіть день:",
        reply_markup=kb
    )
    await callback.answer()


async def developer_videos_select_day(callback: CallbackQuery, state: FSMContext):
    """Вибір дня для редагування відео."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    roles = await _get_dev_material_roles()
    try:
        _, role_part = callback.data.split("|", 1)
        role_index = int(role_part)
        if not (0 <= role_index < len(roles)):
            await callback.answer("Неправильний індекс ролі.", show_alert=True)
            return
        role = roles[role_index]
    except (ValueError, IndexError):
        await callback.answer("Помилка формату ролі.", show_alert=True)
        return
    
    await state.update_data(edit_video_role=role, edit_video_role_index=role_index)
    
    kb = await _build_dev_days_picker_keyboard(role, "dev_video_day", "dev_videos_menu", page=0)
    
    await _edit_or_answer(
        callback.message,
        f"🎥 <b>Редагування відео матеріалів</b>\n\n"
        f"Посада: <b>{role}</b>\n\n"
        f"Оберіть день:",
        reply_markup=kb
    )
    await callback.answer()


async def developer_tests_view(callback: CallbackQuery, state: FSMContext, day: Optional[int] = None, role_index: Optional[int] = None):
    """Перегляд поточного тесту."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    data = await state.get_data()
    
    try:
        if day is None or role_index is None:
            parts = callback.data.split("|")
            if len(parts) == 3: # dev_test_day|{day}|{role_index}
                day = int(parts[1])
                role_index = int(parts[2])
            else: # old format: dev_test_day|{day}
                day = int(parts[1])
                role_index = data.get("test_role_index", 0) # Fallback to stored role index
        
        role = AVAILABLE_ROLES[role_index]
    except (ValueError, IndexError, TypeError):
        await callback.answer("Помилка дня або ролі.", show_alert=True)
        return
    
    # role is already determined above from AVAILABLE_ROLES[role_index]
    # update state with current day/role if needed, though role is derived
    await state.update_data(test_day=day, test_role=role, test_role_index=role_index)
    
    test_material = await get_test_by_role_and_day(role, day)
    is_obs = await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id)
    
    display_text = "Тест ще не створено."
    is_enabled = True # Default enabled
    
    if test_material:
        is_enabled = bool(test_material.get("is_enabled", 1))
        if test_material.get("content"):
            try:
                current_questions = json.loads(test_material["content"])
                formatted = format_test_display(current_questions)
                display_text = formatted if formatted else "Тест порожній."
            except json.JSONDecodeError:
                display_text = "⚠️ Помилка формату даних тесту."
    
    status_icon = "✅" if is_enabled else "zzz"
    status_text_display = "АКТИВНИЙ" if is_enabled else "ВИМКНЕНИЙ (не враховується)"
    
    hint = "" if is_obs else "\n\nНатисніть «Редагувати», щоб змінити або створити тест."
    text = (
        f"📝 <b>Тест: {role} — День {day}</b>\n"
        f"Статус: {status_icon} <b>{status_text_display}</b>\n\n"
        f"{display_text}"
        f"{hint}"
    )
    
    if is_obs:
        buttons = [
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_test_role|{role_index}")]
        ]
    else:
        toggle_btn_text = "🔴 Вимкнути тест" if is_enabled else "🟢 Увімкнути тест"
        toggle_action = "disable" if is_enabled else "enable"
        buttons = [
            [InlineKeyboardButton(text="✏️ Редагувати", callback_data="dev_test_edit")],
            [InlineKeyboardButton(text=toggle_btn_text, callback_data=f"dev_test_toggle:{toggle_action}")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_test_role|{role_index}")]
        ]
    
    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_test_toggle(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_developer(callback): return
    if await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    
    try:
        action = callback.data.split(":")[1]
        is_enabled = (action == "enable")
    except IndexError:
        return
    
    data = await state.get_data()
    role = data.get("test_role")
    day = data.get("test_day")
    role_index = data.get("test_role_index")
    
    if not role or day is None:
        await callback.answer("Помилка стану. Будь ласка, почніть спочатку.", show_alert=True)
        return

    # Якщо тесту ще немає, створимо порожній, щоб можна було змінити статус
    test_material = await get_test_by_role_and_day(role, day)
    if not test_material:
        await add_or_update_material(
            role=role, day=day, content_type="test", 
            title="Тест", content="[]", resource_url=None
        )

    await toggle_test_status(role, day, is_enabled)
    
    status_msg = "Тест увімкнено! Тепер він обов'язковий." if is_enabled else "Тест вимкнено! Студенти зможуть завершити день без нього."
    await callback.answer(status_msg, show_alert=True)
    
    # Refresh view without modifying callback.data
    await developer_tests_view(callback, state, day=day, role_index=role_index)

async def developer_videos_view(callback: CallbackQuery, state: FSMContext):
    """Показ поточного відео матеріалу з можливістю редагування."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    try:
        _, day_str = callback.data.split("|", 1)
        day = int(day_str)
    except (ValueError, IndexError):
        await callback.answer("Помилка формату.", show_alert=True)
        return
    
    data = await state.get_data()
    role = data.get("edit_video_role", "")
    await state.update_data(edit_video_day=day)
    
    # Отримуємо матеріал з БД, використовуючи новий тип для завантажених відео
    video_material = await get_material_by_role_day_type(role, day, "video_files")
    is_obs = await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id)
    
    current_file_ids = []
    video_material_id = None
    if video_material and video_material.get("content"):
        try:
            current_file_ids = json.loads(video_material["content"])
            video_material_id = video_material.get("id")
        except json.JSONDecodeError:
            pass # Will be treated as no content
    
    await state.update_data(edit_video_material_id=video_material_id)
    
    if current_file_ids:
        preview = f"Завантажено відеофайлів: {len(current_file_ids)}"
        hint = "" if is_obs else "\n\nНатисніть «Редагувати», щоб змінити відеофайли."
        text = (
            f"🎥 <b>Відео матеріал</b>\n\n"
            f"Посада: <b>{role}</b>\n"
            f"День: <b>{day}</b>\n\n"
            f"<b>Поточний контент:</b>\n"
            f"{preview}"
            f"{hint}"
        )
    else:
        hint = "" if is_obs else "\n\nНатисніть «Редагувати», щоб завантажити новий відео матеріал."
        text = (
            f"🎥 <b>Відео матеріал не знайдено</b>\n\n"
            f"Посада: <b>{role}</b>\n"
            f"День: <b>{day}</b>"
            f"{hint}"
        )
    
    if is_obs:
        buttons = [
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_video_role|{data.get('edit_video_role_index')}")]
        ]
    else:
        buttons = [
            [InlineKeyboardButton(text="✏️ Редагувати", callback_data="dev_video_edit")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_video_role|{data.get('edit_video_role_index')}")],
        ]
    
    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def developer_tests_edit_start(callback: CallbackQuery, state: FSMContext):
    """Початок редагування тесту."""
    if not await _ensure_developer(callback):
        return
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
        
    data = await state.get_data()
    role = data.get("test_role", "")
    day = data.get("test_day", 1)
    
    template = (
        "1. Питання\n"
        "а. Варіант 1\n"
        "б. Варіант 2 (х)\n"
        "в. Варіант 3\n\n"
        "2. Наступне питання\n"
        "а. Варіант А (х)\n"
        "б. Варіант Б"
    )
    
    text = (
        f"✏️ <b>Редагування тесту: {role} — День {day}</b>\n\n"
        f"Надішліть новий тест у наступному форматі (можна копіювати):\n\n"
        f"<code>{template}</code>\n\n"
        f"⚠️ <b>Важливо:</b>\n"
        f"— Правильну відповідь позначайте як <b>(х)</b> або <b>(x)</b>\n"
        f"— Кожне питання має мати мінімум 2 варіанти."
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_test_day|{day}")]
    ])
    
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await state.set_state(DeveloperStates.waiting_test_input)
    await callback.answer()


async def developer_video_edit_start(callback: CallbackQuery, state: FSMContext):
    """Початок редагування відео — запит нових відеофайлів."""
    if not await _ensure_developer(callback):
        return
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    
    data = await state.get_data()
    role = data.get("edit_video_role", "")
    day = data.get("edit_video_day", 1)
    
    prompt = (
        f"🎥 <b>Завантаження відео матеріалів</b>\n\n"
        f"Посада: <b>{role}</b>\n"
        f"День: <b>{day}</b>\n\n"
        f"Надішліть один або кілька відеофайлів. Коли закінчите, будь ласка, напишіть <b>Готово</b>.\n"
        f"(Максимальний розмір відео файлу - 50МБ, тривалість до 1 хвилини)"
    )
    
    buttons = [
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_video_day|{day}")],
    ]
    
    await _edit_or_answer(
        callback.message,
        prompt,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await state.set_state(DeveloperStates.waiting_video_uploads)
    await state.update_data(video_file_ids=[])
    await callback.answer()


async def developer_tests_process_input(message: Message, state: FSMContext):
    """Обробка введеного тексту тесту."""
    text_input = message.text
    
    questions, errors = parse_test_input(text_input)
    
    if errors:
        error_msg = "\n".join([f"• {e}" for e in errors])
        await message.answer(
            f"❌ <b>Знайдено помилки у форматі:</b>\n\n{error_msg}\n\n"
            "Виправте помилки та надішліть текст знову, або натисніть /cancel для скасування."
        )
        return
        
    if not questions:
        await message.answer("❌ Не вдалося розпізнати жодного питання. Перевірте формат.")
        return
    
    data = await state.get_data()
    role = data.get("test_role", "")
    day = data.get("test_day", 1)
    
    # Save to DB
    json_content = json.dumps(questions, ensure_ascii=False)
    
    await add_or_update_material(
        role=role,
        day=day,
        content_type="test",
        title=f"Тест: {role} — День {day}",
        content=json_content,
        resource_url=None,
        order_index=999 # Tests usually go last
    )
    
    await message.answer(
        f"✅ <b>Тест успішно збережено!</b>\n"
        f"Розпізнано питань: {len(questions)}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ До перегляду тесту", callback_data=f"dev_test_day|{day}")]
        ])
    )
    await state.clear()


async def developer_process_video_uploads(message: Message, state: FSMContext):
    """Collects multiple video messages for video content until 'Готово' is received."""
    data = await state.get_data()
    video_file_ids = data.get("video_file_ids", [])
    confirmation_msg_id = data.get("video_confirmation_msg_id")

    if message.video:
        file_id = message.video.file_id
        video_file_ids.append(file_id)
        await state.update_data(video_file_ids=video_file_ids)

        new_text = f"✅ Отримано {len(video_file_ids)} відео. Надішліть наступне відео або напишіть 'Готово', щоб завершити."

        if confirmation_msg_id:
            try:
                await message.bot.edit_message_text(
                    chat_id=message.chat.id,
                    message_id=confirmation_msg_id,
                    text=new_text,
                )
            except TelegramBadRequest as e:
                if "message is not modified" not in str(e):
                    sent_msg = await message.answer(new_text)
                    await state.update_data(video_confirmation_msg_id=sent_msg.message_id)
        else:
            sent_msg = await message.answer(new_text)
            await state.update_data(video_confirmation_msg_id=sent_msg.message_id)

    elif message.text and message.text.lower().rstrip('.! ') == 'готово':
        if not video_file_ids:
            await message.answer("❌ Ви не надіслали жодного відео. Надішліть відео або скасуйте редагування.")
            return
            
        if confirmation_msg_id:
            try:
                await message.bot.delete_message(chat_id=message.chat.id, message_id=confirmation_msg_id)
            except Exception:
                pass

        await _finalize_video_update(message, state, video_file_ids)
    else:
        await message.answer("Будь ласка, надішліть відеофайл або напишіть 'Готово' для завершення.")


async def developer_videos_menu(callback: CallbackQuery):
    """Головне меню редагування відео матеріалів — вибір посади."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    buttons = []
    for i, role in enumerate(AVAILABLE_ROLES):
        short_name = role[:25] + "..." if len(role) > 28 else role
        buttons.append([InlineKeyboardButton(
            text=short_name,
            callback_data=f"dev_video_role|{i}"
        )])
    
    buttons.append([InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_main_study")])
    
    await _edit_or_answer(
        callback.message,
        "🎥 <b>Редагування відео матеріалів</b>\n\n"
        "Оберіть посаду для редагування відео:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def developer_photos_menu(callback: CallbackQuery):
    """Головне меню редагування фото матеріалів — вибір посади."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    buttons = []
    for i, role in enumerate(AVAILABLE_ROLES):
        short_name = role[:25] + "..." if len(role) > 28 else role
        buttons.append([InlineKeyboardButton(
            text=short_name,
            callback_data=f"dev_photo_role|{i}"
        )])
    
    buttons.append([InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_main_study")])
    
    await _edit_or_answer(
        callback.message,
        "🖼 <b>Редагування фото матеріалів</b>\n\n"
        "Оберіть посаду для редагування фото:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_photos_select_day(callback: CallbackQuery, state: FSMContext):
    """Вибір дня для редагування фото."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    roles = await _get_dev_material_roles()
    try:
        _, role_part = callback.data.split("|", 1)
        role_index = int(role_part)
        if not (0 <= role_index < len(roles)):
            await callback.answer("Неправильний індекс ролі.", show_alert=True)
            return
        role = roles[role_index]
    except (ValueError, IndexError):
        await callback.answer("Помилка формату ролі.", show_alert=True)
        return
    
    await state.update_data(edit_photo_role=role, edit_photo_role_index=role_index)
    
    kb = await _build_dev_days_picker_keyboard(role, "dev_photo_day", "dev_photos_menu", page=0)
    
    await _edit_or_answer(
        callback.message,
        f"🖼 <b>Редагування фото матеріалів</b>\n\n"
        f"Посада: <b>{role}</b>\n\n"
        f"Оберіть день:",
        reply_markup=kb
    )
    await callback.answer()


async def developer_days_page_callback(callback: CallbackQuery, state: FSMContext):
    """Обробляє пагінацію вибору днів у панелі розробника."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    try:
        prefix, page_str = callback.data.split("|", 1)
        page = int(page_str)
    except (ValueError, IndexError):
        await callback.answer()
        return

    data = await state.get_data()
    
    if prefix == "dev_mat_day_pg":
        role = data.get("edit_role", AVAILABLE_ROLES[0])
        kb = await _build_dev_days_picker_keyboard(role, "dev_mat_day", "dev_materials_menu", page=page)
        title = f"📝 <b>Редагування матеріалів</b>\n\nПосада: <b>{role}</b>\n\nОберіть день:"
    elif prefix == "dev_test_day_pg":
        role = data.get("test_role", AVAILABLE_ROLES[0])
        kb = await _build_dev_days_picker_keyboard(role, "dev_test_day", "dev_tests_menu", page=page)
        title = f"📝 <b>Редагування тестів</b>\n\nПосада: <b>{role}</b>\n\nОберіть день:"
    elif prefix == "dev_video_day_pg":
        role = data.get("edit_video_role", AVAILABLE_ROLES[0])
        kb = await _build_dev_days_picker_keyboard(role, "dev_video_day", "dev_videos_menu", page=page)
        title = f"🎥 <b>Редагування відео матеріалів</b>\n\nПосада: <b>{role}</b>\n\nОберіть день:"
    elif prefix == "dev_photo_day_pg":
        role = data.get("edit_photo_role", AVAILABLE_ROLES[0])
        kb = await _build_dev_days_picker_keyboard(role, "dev_photo_day", "dev_photos_menu", page=page)
        title = f"🖼 <b>Редагування фото матеріалів</b>\n\nПосада: <b>{role}</b>\n\nОберіть день:"
    else:
        await callback.answer()
        return

    await _edit_or_answer(callback.message, title, reply_markup=kb)
    await callback.answer()

async def developer_photos_view(callback: CallbackQuery, state: FSMContext):
    """Показ поточного фото матеріалу з можливістю редагування."""
    if not await _ensure_developer(callback, allow_observer=True, allow_territorial=True):
        return
    
    try:
        _, day_str = callback.data.split("|", 1)
        day = int(day_str)
    except (ValueError, IndexError):
        await callback.answer("Помилка формату.", show_alert=True)
        return
    
    data = await state.get_data()
    role = data.get("edit_photo_role", "")
    await state.update_data(edit_photo_day=day)
    
    # Отримуємо матеріал з БД, використовуючи новий тип для завантажених фото
    photo_material = await get_material_by_role_day_type(role, day, "photo_files")
    is_obs = await is_observer_user(callback.from_user.id) or await is_territorial_user(callback.from_user.id)
    
    current_file_ids = []
    photo_material_id = None
    if photo_material and photo_material.get("content"):
        try:
            current_file_ids = json.loads(photo_material["content"])
            photo_material_id = photo_material.get("id")
        except json.JSONDecodeError:
            pass # Will be treated as no content
    
    await state.update_data(edit_photo_material_id=photo_material_id)
    # Also set generic edit state for full view handler
    await state.update_data(edit_role=role, edit_day=day)
    
    if current_file_ids:
        preview = f"Завантажено фотофайлів: {len(current_file_ids)}"
        hint = "" if is_obs else "\n\nНатисніть «Повний перегляд», щоб побачити або виправити фото."
        text = (
            f"🖼 <b>Фото матеріал</b>\n\n"
            f"Посада: <b>{role}</b>\n"
            f"День: <b>{day}</b>\n\n"
            f"<b>Поточний контент:</b>\n"
            f"{preview}"
            f"{hint}"
        )
        if is_obs:
            buttons = [
                [InlineKeyboardButton(text="🔍 Повний перегляд", callback_data="dev_mat_full_view|photo_files")],
                [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_photo_role|{data.get('edit_photo_role_index')}")],
            ]
        else:
            buttons = [
                [InlineKeyboardButton(text="➕ Додати навчання", callback_data="dev_photo_edit")],
                [InlineKeyboardButton(text="🔍 Повний перегляд", callback_data="dev_mat_full_view|photo_files")],
                [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_photo_role|{data.get('edit_photo_role_index')}")],
            ]
    else:
        hint = "" if is_obs else "\n\nНатисніть «Додати навчання», щоб завантажити новий фото матеріал."
        text = (
            f"🖼 <b>Фото матеріал не знайдено</b>\n\n"
            f"Посада: <b>{role}</b>\n"
            f"День: <b>{day}</b>"
            f"{hint}"
        )
        if is_obs:
            buttons = [
                [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_photo_role|{data.get('edit_photo_role_index')}")],
            ]
        else:
            buttons = [
                [InlineKeyboardButton(text="➕ Додати навчання", callback_data="dev_photo_edit")],
                [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_photo_role|{data.get('edit_photo_role_index')}")],
            ]
    
    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_photo_edit_start(callback: CallbackQuery, state: FSMContext):
    """Початок редагування фото — запит нових фотофайлів."""
    if not await _ensure_developer(callback):
        return
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    
    data = await state.get_data()
    role = data.get("edit_photo_role", "")
    day = data.get("edit_photo_day", 1)
    
    prompt = (
        f"🖼 <b>Завантаження фото матеріалів</b>\n\n"
        f"Посада: <b>{role}</b>\n"
        f"День: <b>{day}</b>\n\n"
        f"Надішліть один або кілька фотофайлів (jpg, jpeg, png). Коли закінчите, будь ласка, напишіть <b>Готово</b>."
    )
    
    buttons = [
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_photo_day|{day}")],
    ]
    
    await _edit_or_answer(
        callback.message,
        prompt,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await state.set_state(DeveloperStates.waiting_photo_uploads)
    await state.update_data(photo_file_ids=[])
    await callback.answer()

async def _finalize_photo_update(message: Message, state: FSMContext, photo_file_ids: list[str]):
    """Обробка завантажених фотофайлів і збереження."""
    if not photo_file_ids:
        await message.answer("❌ Немає фотофайлів для збереження.")
        return

    # edit_role and edit_day are needed by _save_pending_material
    data = await state.get_data()
    role = data.get("edit_photo_role", "")
    day = data.get("edit_photo_day", 1)
    material_id = data.get("edit_photo_material_id")
    was_existing = bool(material_id)

    await state.update_data(
        pending_content=json.dumps(photo_file_ids),
        pending_content_type="photo_files",
        edit_role=role,
        edit_day=day,
        pending_material_id=material_id
    )

    success, role, content_type, day = await _save_pending_material(state)
    
    if success:
        await message.answer(
            f"✅ <b>Матеріал оновлено!</b>\n\nПосада: {role}\nДень: {day}\nТип: {content_type}\nЗавантажено файлів: {len(photo_file_ids)}"
        )
        ch_type = "modified" if was_existing else "added"
        change_items = [
            {"text": f"🖼 Фото {i + 1}", "photo": fid, "change_type": ch_type}
            for i, fid in enumerate(photo_file_ids)
        ]
        await _prompt_material_change_announcement(
            message,
            message.from_user.id,
            state,
            role=role,
            day=day,
            content_type="photo_files",
            change_items=change_items,
            back_callback=f"dev_photo_day|{day}",
            use_edit=False,
        )
    else:
        await message.answer("❌ Помилка збереження матеріалу.", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]]))
        await state.clear()


async def developer_process_photo_uploads(message: Message, state: FSMContext):
    """Collects multiple photo messages for photo content until 'Готово' is received."""
    data = await state.get_data()
    photo_file_ids = data.get("photo_file_ids", [])
    confirmation_msg_id = data.get("photo_confirmation_msg_id")

    if message.photo:
        file_id = message.photo[-1].file_id
        photo_file_ids.append(file_id)
        await state.update_data(photo_file_ids=photo_file_ids)

        new_text = f"✅ Отримано {len(photo_file_ids)} фото. Надішліть наступне фото або напишіть 'Готово', щоб завершити."

        if confirmation_msg_id:
            try:
                await message.bot.edit_message_text(
                    chat_id=message.chat.id,
                    message_id=confirmation_msg_id,
                    text=new_text,
                )
            except TelegramBadRequest as e:
                if "message is not modified" not in str(e):
                    sent_msg = await message.answer(new_text)
                    await state.update_data(photo_confirmation_msg_id=sent_msg.message_id)
        else:
            sent_msg = await message.answer(new_text)
            await state.update_data(photo_confirmation_msg_id=sent_msg.message_id)

    elif message.text and message.text.lower().rstrip('.! ') == 'готово':
        if not photo_file_ids:
            await message.answer("❌ Ви не надіслали жодного фото. Надішліть фото або скасуйте редагування.")
            return
            
        if confirmation_msg_id:
            try:
                await message.bot.delete_message(chat_id=message.chat.id, message_id=confirmation_msg_id)
            except Exception:
                pass

        await _finalize_photo_update(message, state, photo_file_ids)
    else:
        if message.text:
             await message.answer("Будь ласка, надішліть фотофайл або напишіть 'Готово' для завершення.")

# ==================== Syllabus Editor ====================

async def developer_syllabus_menu(callback: CallbackQuery):
    """Головне меню редагування змістів — вибір посади."""
    if not await _ensure_developer(callback):
        return
    
    buttons = []
    for i, role in enumerate(AVAILABLE_ROLES):
        short_name = role[:25] + "..." if len(role) > 28 else role
        buttons.append([InlineKeyboardButton(
            text=short_name,
            callback_data=f"dev_syl_role|{i}"
        )])
    
    buttons.append([InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_main_study")])
    
    await _edit_or_answer(
        callback.message,
        "📚 <b>Редагування змістів (Syllabus)</b>\n\n"
        "Оберіть посаду для редагування змісту:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_syllabus_view(callback: CallbackQuery, state: FSMContext, role_index: Optional[int] = None):
    """Перегляд поточного змісту для обраної посади з можливістю ввімкнення."""
    if not await _ensure_developer(callback):
        return
    
    try:
        if role_index is None:
            _, role_part = callback.data.split("|", 1)
            role_index = int(role_part)
        
        role = AVAILABLE_ROLES[role_index]
    except (ValueError, IndexError, TypeError):
        await callback.answer("Помилка ролі.", show_alert=True)
        return
    
    await state.update_data(syllabus_role=role, syllabus_role_index=role_index)
    
    # Syllabus is stored with day=0 and content_type='syllabus'
    syllabus_material = await get_material_by_role_day_type(role, 0, "syllabus")
    
    is_enabled = True
    if syllabus_material:
        is_enabled = bool(syllabus_material.get("is_enabled", 1))
        content = syllabus_material.get("content", "")
    else:
        content = ""

    display_content = content[:500] + "..." if len(content) > 500 else (content or "(порожньо)")
    
    status_icon = "✅" if is_enabled else "zzz"
    status_text = "АКТИВНИЙ" if is_enabled else "ВИМКНЕНИЙ (прихований від стажерів)"

    text = (
        f"📚 <b>Зміст: {role}</b>\n"
        f"Статус: {status_icon} <b>{status_text}</b>\n\n"
        f"{display_content}\n\n"
        f"Натисніть «Редагувати», щоб змінити текст змісту."
    )
    
    toggle_btn_text = "🔴 Вимкнути зміст" if is_enabled else "🟢 Увімкнути зміст"
    toggle_action = "disable" if is_enabled else "enable"

    buttons = [
        [InlineKeyboardButton(text="✏️ Редагувати", callback_data="dev_syl_edit")],
        [InlineKeyboardButton(text=toggle_btn_text, callback_data=f"dev_syl_toggle:{toggle_action}")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_syllabus_menu")]
    ]
    
    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_syllabus_toggle(callback: CallbackQuery, state: FSMContext):
    """Вмикає або вимикає зміст."""
    if not await _ensure_developer(callback): return
    
    try:
        action = callback.data.split(":")[1]
        is_enabled = (action == "enable")
    except IndexError:
        return
    
    data = await state.get_data()
    role = data.get("syllabus_role")
    role_index = data.get("syllabus_role_index")
    
    if not role or role_index is None:
        await callback.answer("Помилка стану.", show_alert=True)
        return

    syllabus_material = await get_material_by_role_day_type(role, 0, "syllabus")
    if not syllabus_material:
        await add_or_update_material(
            role=role,
            day=0,
            content_type="syllabus",
            title=f"Зміст: {role}",
            content="",
            resource_url=None,
            order_index=0
        )

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE materials SET is_enabled = ? WHERE role = ? AND day = 0 AND content_type = 'syllabus'",
            (is_enabled, role)
        )
        await db.commit()
    
    status_msg = "Зміст увімкнено!" if is_enabled else "Зміст вимкнено!"
    await callback.answer(status_msg, show_alert=True)
    
    # Refresh view
    await developer_syllabus_view(callback, state, role_index=role_index)

async def developer_syllabus_edit(callback: CallbackQuery, state: FSMContext):
    """Початок редагування змісту."""
    if not await _ensure_developer(callback):
        return
        
    data = await state.get_data()
    role = data.get("syllabus_role", "")
    role_index = data.get("syllabus_role_index")
    
    if not role or role_index is None:
        await callback.answer("Помилка стану (роль не обрана).", show_alert=True)
        return
    
    text = (
        f"✏️ <b>Редагування змісту: {role}</b>\n\n"
        f"Надішліть новий текст змісту. Ви можете використовувати HTML-розмітку.\n\n"
        f"<b>Приклад оформлення:</b>\n"
        f"<code>&lt;b&gt;День 1&lt;/b&gt;: Знайомство з пекарнею\n"
        f"— Стандарти обслуговування\n"
        f"— &lt;i&gt;Техніка безпеки&lt;/i&gt;\n\n"
        f"&lt;b&gt;День 2&lt;/b&gt;: Робота з касою\n"
        f"— Розрахунок клієнтів</code>"
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_syl_role|{role_index}")]
    ])
    
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await state.set_state(DeveloperStates.waiting_syllabus_text)
    await callback.answer()

async def developer_process_syllabus(message: Message, state: FSMContext):
    """Збереження змісту."""
    text_input = message.text
    if not text_input:
        await message.answer("❌ Текст не може бути порожнім.")
        return
        
    data = await state.get_data()
    role = data.get("syllabus_role", "")
    role_index = data.get("syllabus_role_index")
    
    if not role:
        await message.answer("❌ Помилка стану (роль не визначена). Спробуйте знову з меню.")
        await state.clear()
        return

    # Save to DB with day=0 and type='syllabus'
    await add_or_update_material(
        role=role,
        day=0,
        content_type="syllabus",
        title=f"Зміст: {role}",
        content=text_input,
        resource_url=None,
        order_index=0
    )
    
    back_cb = f"dev_syl_role|{role_index}" if role_index is not None else "dev_syllabus_menu"
    await message.answer(
        "✅ <b>Зміст успішно збережено!</b>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ До перегляду", callback_data=back_cb)]
        ])
    )
    await state.clear()


# ==================== Notification handlers ====================

async def _save_pending_material(state: FSMContext) -> tuple[bool, str, str, int]:
    """Зберігає pending матеріал. Повертає (success, role, content_type, day)."""
    logger = get_logger()
    data = await state.get_data()
    role = data.get("edit_role") or data.get("edit_video_role") or data.get("edit_photo_role", "")
    day = data.get("edit_day") or data.get("edit_video_day") or data.get("edit_photo_day", 1)
    content_type = data.get("pending_content_type", "text")
    content = data.get("pending_content", "")
    material_id = data.get("pending_material_id") or data.get("edit_photo_material_id") or data.get("edit_video_material_id")
    
    try:
        await _capture_material_snapshot(state, material_id, role, day, content_type)
        saved_id = material_id
        if content_type == "text":
            if material_id:
                await update_material_content(material_id, content)
            else:
                saved_id = await add_or_update_material(
                    role=role,
                    day=day,
                    content_type="text",
                    title=f"День {day} — Текст",
                    content=content,
                    resource_url=None,
                    order_index=0,
                )
        elif content_type == "video": # External video URL
            if material_id:
                await update_material_resource_url(material_id, content)
            else:
                saved_id = await add_or_update_material(
                    role=role,
                    day=day,
                    content_type="video",
                    title=f"День {day} — Відео (посилання)",
                    content=None,
                    resource_url=content,
                    order_index=0,
                )
        elif content_type == "video_files": # Uploaded video files
            if material_id:
                # For video files, we store JSON list of file_ids in content
                await update_material_content(material_id, content)
                await update_material_resource_url(material_id, None) # Clear URL for uploaded files
            else:
                saved_id = await add_or_update_material(
                    role=role,
                    day=day,
                    content_type="video_files",
                    title=f"День {day} — Відео",
                    content=content, # JSON string of file_ids
                    resource_url=None,
                    order_index=0,
                )
        elif content_type == "photo_files": # Uploaded photo files
            if material_id:
                await update_material_content(material_id, content)
                await update_material_resource_url(material_id, None)
            else:
                saved_id = await add_or_update_material(
                    role=role,
                    day=day,
                    content_type="photo_files",
                    title=f"День {day} — Фото",
                    content=content, # JSON string of file_ids
                    resource_url=None,
                    order_index=0,
                )
        if saved_id:
            update_fields = {"ann_target_material_id": saved_id}
            if content_type == "text":
                update_fields["edit_material_id"] = saved_id
            await state.update_data(**update_fields)
        
        # Schedule the embeddings build to run in the background.
        logger.info("Material saved, scheduling embeddings build.")
        try:
            asyncio.create_task(build_and_reset_embeddings())
        except Exception as emb_err:
            logger.warning(f"Failed to schedule embeddings build: {emb_err}")
        
        return True, role, content_type, day
    except Exception as e:
        logger.error(f"Failed to save material: {e}", exc_info=True)
        return False, role, content_type, day


async def notify_decision_no(callback: CallbackQuery, state: FSMContext):
    """Користувач обрав НІ — зберігаємо без оповіщення."""
    success, role, content_type, day = await _save_pending_material(state)
    
    if success:
        await callback.message.edit_text(
            f"✅ <b>Матеріал оновлено!</b>\n\n"
            f"Посада: {role}\n"
            f"День: {day}\n"
            f"Тип: {content_type}\n\n"
            f"<i>Оповіщення не надсилалось.</i>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]
            ])
        )
    else:
        await callback.message.edit_text(
            "❌ Помилка збереження матеріалу.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]
            ])
        )
    
    await state.clear()
    await callback.answer()


async def notify_decision_yes(callback: CallbackQuery, state: FSMContext):
    """Користувач обрав ТАК — просимо текст оповіщення."""
    data = await state.get_data()
    role = data.get("edit_role") or data.get("edit_video_role") or data.get("edit_photo_role", "")
    day = data.get("edit_day") or data.get("edit_video_day") or data.get("edit_photo_day", 1)
    
    await state.set_state(DeveloperStates.waiting_notify_message)
    
    await callback.message.edit_text(
        f"📢 <b>Оповіщення про зміни</b>\n\n"
        f"Посада: {role}\n"
        f"День: {day}\n\n"
        f"Напишіть опис змін, який отримають користувачі.\n\n"
        f"<b>Приклад:</b>\n"
        f"<i>🔄 Оновлено навчальний матеріал:\n"
        f"• Додано нову інформацію про стандарти обслуговування\n"
        f"• Виправлено помилки в попередній версії</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Скасувати оповіщення", callback_data="notify_cancel")]
        ])
    )
    await callback.answer()


async def notify_cancel(callback: CallbackQuery, state: FSMContext):
    """Скасування оповіщення — зберігаємо без нього."""
    await notify_decision_no(callback, state)


async def process_notify_message(message: Message, state: FSMContext):
    """Обробка ручного оголошення (текст або фото з підписом) та перехід до превʼю/підтвердження."""
    notify_text = (message.caption if message.caption is not None else (message.text or "")).strip()
    photo_id = message.photo[-1].file_id if message.photo else None

    if not notify_text and not photo_id:
        await message.answer("❌ Надішліть текст оголошення або фото з підписом.")
        return

    data = await state.get_data()

    # Новий уніфікований флоу (матеріал вже збережено, показуємо екран превʼю та підтвердження)
    if data.get("ann_role"):
        day = data.get("ann_day") or 1
        manual_page = {
            "text": notify_text,
            "change_type": "manual",
            "day": day,
            "source_type": "manual",
        }
        if photo_id:
            manual_page["photo"] = photo_id

        description = notify_text[:220] if notify_text else "Фото-оголошення"
        await state.update_data(
            ann_mode="manual",
            ann_final_pages=[manual_page],
            ann_description=description,
        )
        await _show_announce_confirm_screen(message, state, use_edit=False)
        return

    # Зворотна сумісність із застарілим потоком notify_yes (якщо викликано напряму)
    success, role, content_type, day = await _save_pending_material(state)
    if not success:
        await message.answer(
            "❌ Помилка збереження матеріалу.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]
            ])
        )
        await state.clear()
        return

    from database.material_notifications import WAVE_BATCH_SIZE, create_material_change_event, create_recipients_for_event
    from bot.services.wave_broadcaster import start_event_wave_broadcast

    manual_page = {
        "text": notify_text,
        "change_type": "manual",
        "day": day,
        "source_type": "manual",
    }
    if photo_id:
        manual_page["photo"] = photo_id
    description = notify_text[:220] if notify_text else "Фото-оголошення"

    event_id = await create_material_change_event(role, day, content_type, description, [manual_page])
    recipients_count = await create_recipients_for_event(event_id, role)
    start_event_wave_broadcast(message.bot, event_id)
    waves_total = max(1, (recipients_count + WAVE_BATCH_SIZE - 1) // WAVE_BATCH_SIZE) if recipients_count else 0

    await message.answer(
        f"✅ <b>Матеріал оновлено та хвильову розсилку запущено!</b>\n\n"
        f"📚 Посада: <b>{role}</b>\n"
        f"📅 День: <b>{day}</b>\n"
        f"📝 Тип: <b>{content_type}</b>\n\n"
        f"👥 Всього отримувачів: <b>{recipients_count}</b>\n"
        f"🌊 Кількість хвиль: <b>{waves_total}</b> (по {WAVE_BATCH_SIZE} осіб кожні 4 хвилини)\n"
        f"⏳ Першу хвилю надіслано негайно.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ До Панелі Адміністратора", callback_data="developer_menu")]
        ])
    )
    await state.clear()


# ==================== Material Acknowledgment Analytics ====================

async def developer_ack_analytics_menu(callback: CallbackQuery):
    """Головне меню аналітики ознайомлення — одразу відкриває список дат оновлень матеріалів."""
    await developer_ack_events_list_view(callback, page=0)


async def developer_ack_events_list_view(callback: CallbackQuery, page: int = 0):
    """Список дат змін навчальних матеріалів з пагінацією."""
    if not await _ensure_developer(callback, allow_observer=True):
        return

    # Якщо викликано з callback_data виду dev_ack_events_list:{page}
    if callback.data and callback.data.startswith("dev_ack_events_list:"):
        try:
            page = int(callback.data.split(":")[1])
        except (IndexError, ValueError):
            page = 0

    from database.material_notifications import get_all_material_events, prune_old_material_events
    await prune_old_material_events(days=90)
    events = await get_all_material_events(days_limit=90)

    if not events:
        text = (
            "📋 <b>Аналітика ознайомлення з матеріалами</b>\n"
            "───────────────────\n\n"
            "<i>За останні 90 днів оновлень матеріалів не знайдено.</i>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_broadcasts_menu")]
        ])
        await _edit_or_answer(callback.message, text, reply_markup=kb)
        await callback.answer()
        return

    PER_PAGE = 6
    pages_total = max(1, (len(events) + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages_total - 1))
    
    start_idx = page * PER_PAGE
    paginated_events = events[start_idx:start_idx + PER_PAGE]

    buttons = []
    for ev in paginated_events:
        created_str = ev.get('created_at', '')
        try:
            dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            dt_formatted = dt.strftime("%d.%m %H:%M")
        except Exception:
            dt_formatted = created_str[:16]

        btn_text = f"📅 {dt_formatted} — {ev['role']} (День {ev['day']})"
        buttons.append([InlineKeyboardButton(
            text=btn_text,
            callback_data=f"dev_ack_ev:{ev['id']}:0"
        )])

    # Рядок пагінації якщо подій більше ніж 6
    if pages_total > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_ack_events_list:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{pages_total}", callback_data="ignore"))
        if page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_ack_events_list:{page + 1}"))
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_broadcasts_menu")])

    text = (
        "📋 <b>Аналітика ознайомлення з матеріалами</b>\n"
        "───────────────────\n"
        "Оберіть дату та подію зміни матеріалу для перегляду звіту:"
    )
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def developer_ack_event_card_view(callback: CallbackQuery):
    """Картка події: загальний прогрес, інлайни магазинів, кнопки дій."""
    if not await _ensure_developer(callback, allow_observer=True):
        return

    # Format: dev_ack_ev:{event_id}:{page}
    parts = callback.data.split(":")
    event_id = int(parts[1])
    page = int(parts[2]) if len(parts) > 2 else 0

    from database.material_notifications import (
        get_event_by_id,
        get_event_overall_stats,
        get_event_shops_summary
    )
    event = await get_event_by_id(event_id)
    if not event:
        await callback.answer("Подію не знайдено.", show_alert=True)
        return

    overall_stats = await get_event_overall_stats(event_id)
    shops_summary = await get_event_shops_summary(event_id)

    created_str = event.get('created_at', '')
    try:
        dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
        dt_formatted = dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        dt_formatted = created_str[:16]

    desc = event.get('description', '') or 'не вказано'
    if len(desc) > 120:
        desc_preview = desc[:117] + "..."
    else:
        desc_preview = desc

    text = (
        f"📋 <b>Аналітика ознайомлення</b>\n"
        f"───────────────────\n"
        f"📚 Посада: <b>{event['role']}</b> | 📅 День: <b>{event['day']}</b>\n"
        f"📝 Зміна: {desc_preview}\n"
        f"🕒 Дата розсилки: {dt_formatted}\n\n"
        f"📊 <b>Загальний прогрес:</b>\n"
        f"• Ознайомились: {overall_stats['acknowledged_count']} з {overall_stats['total']} ({overall_stats['ack_percent']}%)\n"
        f"• Не ознайомились: {overall_stats['unacknowledged_count']} ({overall_stats['unack_percent']}%)\n"
        f"• Із запізненням (>72 год): {overall_stats['acknowledged_late_count']}\n"
        f"───────────────────\n"
        f"Оберіть магазин для перегляду списку співробітників:"
    )

    buttons = [
        [InlineKeyboardButton(text="📝 Зміст змін", callback_data=f"dev_ack_changes:{event_id}:0")],
        [InlineKeyboardButton(text="📥 Вивантажити результати (XLSX)", callback_data=f"dev_ack_export_xlsx:{event_id}")]
    ]

    # Інлайн-кнопки магазинів з пагінацією
    SHOPS_PER_PAGE = 6
    pages_total = max(1, (len(shops_summary) + SHOPS_PER_PAGE - 1) // SHOPS_PER_PAGE)
    page = max(0, min(page, pages_total - 1))

    start_idx = page * SHOPS_PER_PAGE
    paginated_shops = shops_summary[start_idx:start_idx + SHOPS_PER_PAGE]

    for idx_offset, s in enumerate(paginated_shops):
        actual_shop_idx = start_idx + idx_offset
        shop_name = s['shop']
        btn_text = f"🏪 {shop_name} (✅ {s['ack_count']}/{s['total_count']})"
        buttons.append([InlineKeyboardButton(
            text=btn_text,
            callback_data=f"dev_ack_shop:{event_id}:{actual_shop_idx}:{page}"
        )])

    if pages_total > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_ack_ev:{event_id}:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{pages_total}", callback_data="ignore"))
        if page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_ack_ev:{event_id}:{page + 1}"))
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_an_ack_menu")])

    await _replace_with_text(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def developer_ack_shop_users_view(callback: CallbackQuery):
    """Детальний список співробітників конкретного магазину (керівник, працівники, стажери)."""
    if not await _ensure_developer(callback, allow_observer=True):
        return

    # Format: dev_ack_shop:{event_id}:{shop_idx}:{page}
    parts = callback.data.split(":")
    event_id = int(parts[1])
    shop_idx = int(parts[2])
    page = int(parts[3]) if len(parts) > 3 else 0

    from database.material_notifications import (
        get_event_by_id,
        get_event_shops_summary,
        get_event_all_shop_users
    )
    event = await get_event_by_id(event_id)
    shops_summary = await get_event_shops_summary(event_id)
    if not event or shop_idx >= len(shops_summary):
        await callback.answer("Дані не знайдено.", show_alert=True)
        return

    shop_name = shops_summary[shop_idx]['shop']
    users = await get_event_all_shop_users(event_id, shop_name)

    # Групуємо користувачів
    kerivnyky = []
    pracivnyky = []
    stazhery = []
    others = []

    for u in users:
        rt = (u.get('role_type') or '').lower()
        if rt == 'керівник':
            kerivnyky.append(u)
        elif rt == 'працівник':
            pracivnyky.append(u)
        elif rt == 'стажер':
            stazhery.append(u)
        else:
            others.append(u)

    def _format_user_line(u: Dict[str, Any]) -> str:
        name = u.get('full_name') or (f"@{u['username']}" if u.get('username') else f"ID {u['user_id']}")
        uname_part = f" (@{u['username']})" if u.get('username') and u.get('username') not in name else ""
        if u.get('acknowledged_at'):
            ack_raw = u['acknowledged_at']
            try:
                dt_ack = datetime.fromisoformat(ack_raw.replace("Z", "+00:00"))
                ack_str = dt_ack.strftime("%d.%m %H:%M")
            except Exception:
                ack_str = ack_raw[:16]
            late_str = " <i>(після 72 год)</i>" if u.get('is_late') else ""
            return f"• {name}{uname_part} — ✅ {ack_str}{late_str}"
        else:
            return f"• {name}{uname_part} — ❌"

    lines = [
        f"🏪 <b>{shop_name}</b>",
        f"Посада: <b>{event['role']}</b> (День {event['day']})",
        "───────────────────",
        "👔 <b>Керівник:</b>"
    ]
    if kerivnyky:
        for u in kerivnyky:
            lines.append(_format_user_line(u))
    else:
        lines.append("• <i>Не призначено</i>")

    lines.append("\n👷 <b>Працівники:</b>")
    if pracivnyky:
        for u in pracivnyky:
            lines.append(_format_user_line(u))
    else:
        lines.append("• <i>Відсутні</i>")

    lines.append("\n🎓 <b>Стажери:</b>")
    if stazhery:
        for u in stazhery:
            lines.append(_format_user_line(u))
    else:
        lines.append("• <i>Відсутні</i>")

    if others:
        lines.append("\n🗺 <b>Інші (територіали):</b>")
        for u in others:
            lines.append(_format_user_line(u))

    ack_total = sum(1 for u in users if u.get('acknowledged_at'))
    unack_total = len(users) - ack_total
    lines.append("───────────────────")
    lines.append(f"Всього: <b>{len(users)}</b> | ✅ <b>{ack_total}</b> | ❌ <b>{unack_total}</b>")

    text = "\n".join(lines)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_ack_ev:{event_id}:{page}")]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def developer_ack_changes_view(callback: CallbackQuery):
    """Відображення змісту змінених матеріалів з посторінковою пагінацією."""
    if not await _ensure_developer(callback, allow_observer=True):
        return

    # Format: dev_ack_changes:{event_id}:{page_idx}
    parts = callback.data.split(":")
    event_id = int(parts[1])
    page_idx = int(parts[2]) if len(parts) > 2 else 0

    from database.material_notifications import get_event_by_id
    from bot.services.wave_broadcaster import normalize_change_pages, edit_or_replace_change_page

    event = await get_event_by_id(event_id)
    if not event:
        await callback.answer("Подію не знайдено.", show_alert=True)
        return

    created_str = event.get('created_at', '')
    try:
        dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
        dt_formatted = dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        dt_formatted = created_str[:16]

    pages = normalize_change_pages(
        event.get('pages_json', '[]'),
        fallback_text=event.get('description') or "Матеріали відсутні або зміст не збережено.",
        default_day=event.get('day', 1),
    )

    total_pages = len(pages)
    page_idx = max(0, min(page_idx, total_pages - 1))

    buttons = []
    if total_pages > 1:
        nav_row = []
        if page_idx > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_ack_changes:{event_id}:{page_idx - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page_idx + 1}/{total_pages}", callback_data="ignore"))
        if page_idx < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_ack_changes:{event_id}:{page_idx + 1}"))
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_ack_ev:{event_id}:0")])

    await edit_or_replace_change_page(
        callback.message,
        role=event['role'],
        default_day=event['day'],
        pages=pages,
        page_idx=page_idx,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        header_title="📝 <b>Зміст оновлення матеріалу</b>",
        extra_header_line=f"🕒 Дата оновлення: <b>{dt_formatted}</b>",
    )
    await callback.answer()


async def developer_ack_export_xlsx_callback(callback: CallbackQuery):
    """Генерує та відправляє XLSX звіт по події ознайомлення."""
    if not await _ensure_developer(callback, allow_observer=True):
        return

    # Format: dev_ack_export_xlsx:{event_id}
    parts = callback.data.split(":")
    event_id = int(parts[1])

    await callback.answer("⏳ Формування XLSX-звіту...", show_alert=False)

    logger = get_logger()
    from database.material_notifications import get_event_by_id
    from bot.services.material_ack_excel import generate_material_ack_xlsx
    from aiogram.types import BufferedInputFile

    event = await get_event_by_id(event_id)
    if not event:
        await callback.answer("Подію не знайдено.", show_alert=True)
        return

    try:
        excel_buf = await generate_material_ack_xlsx(event_id)
        role_clean = re.sub(r'[^\w\-]', '_', event['role'])
        date_str = datetime.now().strftime("%Y%m%d")
        filename = f"oznayomlennya_{role_clean}_day_{event['day']}_{date_str}.xlsx"

        doc = BufferedInputFile(excel_buf.getvalue(), filename=filename)
        await callback.message.answer_document(
            document=doc,
            caption=(
                f"📊 <b>Звіт про ознайомлення з матеріалами</b>\n"
                f"📚 Посада: <b>{event['role']}</b> | 📅 День: <b>{event['day']}</b>\n"
                f"🏪 Окремі аркуші по кожному магазину + Зведений звіт."
            )
        )
    except Exception as e:
        logger.exception(f"Помилка експорту XLSX для події {event_id}: {e}")
        await callback.message.answer(f"❌ Не вдалося згенерувати XLSX: {e}")


# ==================== Surveys Management (Point 3) ====================

async def dev_surveys_menu_handler(callback: CallbackQuery, state: FSMContext = None):
    """Головне меню управління опитуваннями."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам.", show_alert=True)
        return

    if state:
        await state.clear()

    text = (
        "📝 <b>Управління опитуваннями</b>\n"
        "───────────────────\n\n"
        "Створюйте структуровані опитування за шаблоном, відправляйте їх співробітникам "
        "хвилями по 50 осіб з нагадуваннями та завантажуйте вичерпні звіти в Excel.\n\n"
        "Оберіть дію:"
    )
    buttons = [
        [InlineKeyboardButton(text="➕ Створити опитування", callback_data="dev_survey_create_start")],
        [InlineKeyboardButton(text="📋 Список опитувань", callback_data="dev_surveys_list:0")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_broadcasts_menu")]
    ]
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_broadcasts.jpg",
        text,
        InlineKeyboardMarkup(inline_keyboard=buttons)
    )


async def dev_survey_create_start(callback: CallbackQuery, state: FSMContext):
    """Початок майстра створення опитування — запит назви."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам.", show_alert=True)
        return

    await state.clear()
    await state.set_state(SurveyCreationStates.waiting_title)

    text = (
        "📝 <b>Створення опитування — Крок 1/4</b>\n"
        "───────────────────\n\n"
        "Введіть <b>назву (тему)</b> опитування.\n"
        "<i>Наприклад:</i> «Опитування щодо якості стажування та умов праці»\n\n"
        "✍️ Надішліть назву повідомленням:"
    )
    buttons = [
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_process_title(message: Message, state: FSMContext):
    """Обробка введеної назви опитування та запит щодо додавання фото."""
    title = (message.text or "").strip()
    if len(title) < 3 or len(title) > 150:
        await message.answer(
            "⚠️ Назва опитування має бути від 3 до 150 символів. Спробуйте ще раз або натисніть «Скасувати»:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
            ])
        )
        return

    await state.update_data(title=title, photo_file_id=None)
    await state.set_state(SurveyCreationStates.waiting_photo_decision)

    text = (
        f"🖼 <b>Створення опитування - Додавання фото</b>\n"
        f"📌 Тема: <b>{html.escape(title)}</b>\n"
        "───────────────────\n\n"
        "Чи бажаєте додати фото до цього опитування?\n"
        "<i>Фото буде показано в запрошенні та залишатиметься над питаннями під час усього проходження.</i>"
    )
    buttons = [
        [InlineKeyboardButton(text="🖼 Додати фото", callback_data="dev_survey_ask_photo_yes")],
        [InlineKeyboardButton(text="➡️ Пропустити (без фото)", callback_data="dev_survey_ask_photo_skip")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
    ]
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")


async def dev_survey_ask_photo_skip(callback: CallbackQuery, state: FSMContext):
    """Пропуск додавання фото та перехід до шаблону запитань."""
    has_access, is_admin, _ = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам.", show_alert=True)
        return

    data = await state.get_data()
    title = data.get("title", "Опитування")
    await state.update_data(photo_file_id=None)
    await state.set_state(SurveyCreationStates.waiting_template)

    text = _render_survey_step2_template_text(title)
    buttons = [
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_ask_photo_yes(callback: CallbackQuery, state: FSMContext):
    """Запит на відправку фото для опитування."""
    has_access, is_admin, _ = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам.", show_alert=True)
        return

    data = await state.get_data()
    title = data.get("title", "Опитування")
    has_questions = bool(data.get("questions"))
    await state.set_state(SurveyCreationStates.waiting_photo)

    text = (
        f"📸 <b>Надішліть фото для опитування</b>\n"
        f"📌 Тема: <b>{html.escape(title)}</b>\n"
        "───────────────────\n\n"
        "Прикріпіть і надішліть одне зображення у цей чат:"
    )
    if has_questions:
        buttons = [
            [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_survey_back_to_summary")]
        ]
    else:
        buttons = [
            [InlineKeyboardButton(text="➡️ Пропустити (без фото)", callback_data="dev_survey_ask_photo_skip")],
            [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
        ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_process_photo(message: Message, state: FSMContext):
    """Прийом фото для опитування та повернення до шаблону або підсумку."""
    if not message.photo:
        data = await state.get_data()
        has_questions = bool(data.get("questions"))
        fallback_btn = (
            InlineKeyboardButton(text="🔙 Назад", callback_data="dev_survey_back_to_summary")
            if has_questions
            else InlineKeyboardButton(text="➡️ Пропустити (без фото)", callback_data="dev_survey_ask_photo_skip")
        )
        await message.answer(
            "⚠️ Будь ласка, надішліть саме <b>фотографію</b> або натисніть кнопку нижче:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[fallback_btn]]),
            parse_mode="HTML",
        )
        return

    photo_file_id = message.photo[-1].file_id
    await state.update_data(photo_file_id=photo_file_id)

    data = await state.get_data()
    title = data.get("title", "Опитування")
    questions = data.get("questions")

    if questions:
        roles = data.get("selected_roles", ["Працівник"])
        await state.set_state(SurveyCreationStates.waiting_roles)
        await _show_survey_summary_view(message, title, questions, roles, photo_file_id=photo_file_id)
        return

    await state.set_state(SurveyCreationStates.waiting_template)
    text = "✅ <b>Фото додано!</b>\n\n" + _render_survey_step2_template_text(title)
    buttons = [
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
    ]
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")


async def dev_survey_remove_photo(callback: CallbackQuery, state: FSMContext):
    """Видаляє прикріплене фото з чернетки опитування."""
    data = await state.get_data()
    await state.update_data(photo_file_id=None)
    title = data.get("title", "Опитування")
    questions = data.get("questions", [])
    roles = data.get("selected_roles", ["Працівник"])
    await callback.answer("Фото видалено з опитування.")
    await _show_survey_summary_view(callback, title, questions, roles, photo_file_id=None)


def _render_survey_step2_template_text(title: str) -> str:
    """Генерує точний стандартизований текст для кроку 2/4 введення шаблону опитування."""
    example_template = (
        "1. Як ви оцінюєте перший тиждень роботи?\n"
        "а. Чудово, все зрозуміло\n"
        "б. Задовільно, є питання\n"
        "в. Складно, потрібна допомога\n\n"
        "2. Які формати навчання вам найкорисніші? (кілька варіантів)\n"
        "а. Короткі відео\n"
        "б. Покрокові чеклісти\n"
        "в. Допомога наставника\n\n"
        "3. Що б ви хотіли покращити або змінити? (вільна відповідь)"
    )

    return (
        f"📝 <b>Створення опитування — Крок 2/4</b>\n"
        f"📌 Тема: <b>{html.escape(title)}</b>\n"
        "───────────────────\n\n"
        "Тепер надішліть <b>текст запитань за шаблоном</b>.\n\n"
        "📋 <b>Правила форматування:</b>\n"
        "• Номер питання: <code>1. </code>, <code>2. </code>\n"
        "• Варіанти відповіді: <code>а. </code>, <code>б. </code>, <code>в. </code> (або a., b., c.)\n"
        "• Вибір кількох варіантів: позначка <code>(кілька варіантів)</code> біля питання\n"
        "• Відкрите питання: позначка <code>(вільна відповідь)</code>\n\n"
        f"💡 <b>Зразок для копіювання:</b>\n<pre>{example_template}</pre>\n\n"
        "✍️ Надішліть повідомлення з вашим опитуванням:"
    )


async def dev_survey_process_template(message: Message, state: FSMContext):
    """Обробка та парсинг тексту шаблону опитування."""
    from bot.services.survey_parser import SurveyParser
    template_text = (message.text or "").strip()

    questions, error = SurveyParser.parse_template(template_text)
    if error:
        text = (
            f"❌ <b>Помилка розпізнавання шаблону!</b>\n\n"
            f"{html.escape(error)}\n\n"
            f"💡 Перевірте нумерацію запитань (наприклад, <code>1. Запитання</code>), "
            f"варіанти (наприклад, <code>а. Варіант 1</code>) або позначки <code>(кілька варіантів)</code> чи <code>(вільна відповідь)</code>.\n\n"
            f"✍️ Надішліть виправлений текст або скасуйте:"
        )
        buttons = [
            [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
        ]
        await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")
        return

    data = await state.get_data()
    title = data.get("title", "Опитування")
    questions_dicts = [q.to_dict() if hasattr(q, "to_dict") else dict(q) for q in questions]

    await state.update_data(
        raw_template=template_text,
        questions=questions_dicts,
        selected_roles=["Працівник"]
    )
    await state.set_state(SurveyCreationStates.waiting_roles)

    await _show_survey_summary_view(
        message,
        title,
        questions_dicts,
        ["Працівник"],
        photo_file_id=data.get("photo_file_id"),
    )


async def _show_survey_summary_view(
    target_obj: Union[Message, CallbackQuery],
    title: str,
    questions: list,
    roles: list,
    photo_file_id: Optional[str] = None,
):
    """Відображає результат розпізнавання шаблону та кнопки переходу."""
    type_labels = {
        "choice": "один варіант",
        "multi_choice": "кілька варіантів",
        "text": "вільна відповідь",
    }
    q_preview_lines = []
    for q in questions[:10]:
        q_type_str = type_labels.get(q["question_type"], "один варіант")
        q_preview_lines.append(f"• <b>{q['question_idx']}.</b> {html.escape(q['text'][:60])} <i>({q_type_str})</i>")
    if len(questions) > 10:
        q_preview_lines.append(f"<i>... ще {len(questions) - 10} питань</i>")

    choice_questions = [q for q in questions if q.get("question_type") in ("choice", "multi_choice")]
    toggle_hint = ""
    if choice_questions:
        toggle_hint = "\n\n<i>Для перемикання «один / кілька варіантів» натисніть на питання нижче:</i>"

    photo_status = "Прикріплено ✅" if photo_file_id else "Без фото"

    text = (
        f"✅ <b>Шаблон успішно розпізнано!</b>\n"
        f"───────────────────\n"
        f"📌 <b>Назва:</b> {html.escape(title)}\n"
        f"🖼 <b>Фото:</b> {photo_status}\n"
        f"❓ <b>Кількість питань:</b> {len(questions)}\n\n"
        f"📋 <b>Питання:</b>\n" + "\n".join(q_preview_lines) + "\n\n"
        "Чи правильно сформовано опитування?" + toggle_hint
    )

    buttons = []
    if choice_questions:
        compact_mode = len(choice_questions) > 4
        row = []
        for q in choice_questions:
            is_multi = q.get("question_type") == "multi_choice"
            icon = "☑️" if is_multi else "🔘"
            if compact_mode:
                mode_label = "Кілька" if is_multi else "Один"
            else:
                mode_label = "Кілька варіантів" if is_multi else "Один варіант"
            btn = InlineKeyboardButton(
                text=f"{icon} П{q['question_idx']}: {mode_label}",
                callback_data=f"dev_survey_toggle_qtype:{q['question_idx']}"
            )
            if compact_mode:
                row.append(btn)
                if len(row) == 2:
                    buttons.append(row)
                    row = []
            else:
                buttons.append([btn])
        if row:
            buttons.append(row)

    if photo_file_id:
        buttons.append([
            InlineKeyboardButton(text="🖼 Змінити фото", callback_data="dev_survey_ask_photo_yes"),
            InlineKeyboardButton(text="🗑 Прибрати фото", callback_data="dev_survey_remove_photo"),
        ])
    else:
        buttons.append([InlineKeyboardButton(text="🖼 Додати фото", callback_data="dev_survey_ask_photo_yes")])

    buttons.extend([
        [InlineKeyboardButton(text="👁 Переглянути вигляд", callback_data="dev_survey_preview_look")],
        [InlineKeyboardButton(text="🚀 Надіслати", callback_data="dev_survey_to_roles")],
        [InlineKeyboardButton(text="🔙 Назад до шаблону", callback_data="dev_survey_reenter_template")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
    ])
    if isinstance(target_obj, CallbackQuery):
        await _edit_or_answer(target_obj.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        await target_obj.answer()
    else:
        await target_obj.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")


async def dev_survey_toggle_qtype(callback: CallbackQuery, state: FSMContext):
    """Перемикає режим вибору (один варіант <-> кілька варіантів) для питання перед запуском."""
    from bot.services.survey_parser import SurveyParser

    try:
        q_idx = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Некоректні дані кнопки.", show_alert=True)
        return

    data = await state.get_data()
    raw_questions = data.get("questions", [])
    if not raw_questions:
        await callback.answer("Дані опитування застаріли. Почніть створення заново.", show_alert=True)
        return

    updated_questions = [q.to_dict() if hasattr(q, "to_dict") else dict(q) for q in raw_questions]
    target_q = next((q for q in updated_questions if q.get("question_idx") == q_idx), None)
    if not target_q or target_q.get("question_type") not in ("choice", "multi_choice"):
        await callback.answer("Для цього питання режим вибору змінити не можна.", show_alert=True)
        return

    if target_q["question_type"] == "choice":
        options_count = len(target_q.get("options") or [])
        if options_count > SurveyParser.MAX_MULTI_CHOICE_OPTIONS:
            await callback.answer(
                f"Мультивибір підтримує не більше {SurveyParser.MAX_MULTI_CHOICE_OPTIONS} варіантів.",
                show_alert=True
            )
            return
        target_q["question_type"] = "multi_choice"
    else:
        target_q["question_type"] = "choice"

    await state.update_data(questions=updated_questions)
    title = data.get("title", "Опитування")
    roles = data.get("selected_roles", ["Працівник"])
    await _show_survey_summary_view(
        callback, title, updated_questions, roles, photo_file_id=data.get("photo_file_id")
    )


async def dev_survey_back_to_summary(callback: CallbackQuery, state: FSMContext):
    """Повернення до огляду розпізнаних питань."""
    data = await state.get_data()
    title = data.get("title", "Опитування")
    questions = data.get("questions", [])
    roles = data.get("selected_roles", ["Працівник"])
    await _show_survey_summary_view(
        callback, title, questions, roles, photo_file_id=data.get("photo_file_id")
    )


async def dev_survey_reenter_template(callback: CallbackQuery, state: FSMContext):
    """Повернення до кроку введення тексту шаблону."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам.", show_alert=True)
        return

    data = await state.get_data()
    title = data.get("title", "Опитування")
    await state.set_state(SurveyCreationStates.waiting_template)

    text = _render_survey_step2_template_text(title)
    buttons = [
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_preview_look(callback: CallbackQuery, state: FSMContext):
    """Повний попередній перегляд усього опитування для адміна."""
    data = await state.get_data()
    title = data.get("title", "Опитування")
    questions = data.get("questions", [])
    if not questions:
        await callback.answer("Питань не знайдено.", show_alert=True)
        return

    photo_file_id = data.get("photo_file_id")
    photo_note = "🖼 <i>До опитування прикріплено фото (буде над питаннями).</i>\n" if photo_file_id else ""

    lines = [
        f"👁 <b>Попередній перегляд опитування:</b>",
        f"───────────────────",
        f"📋 <b>{html.escape(title)}</b>\n",
        f"{photo_note}"
        f"<i>Ваші щирі відповіді допоможуть команді BULKA ставати ще кращою! 💛</i>",
        f"───────────────────\n"
    ]

    letter_symbols = ["а", "б", "в", "г", "ґ", "д", "е", "є", "ж", "з"]
    for q in questions:
        q_idx = q["question_idx"]
        q_text = html.escape(q["text"])
        q_type = q["question_type"]
        lines.append(f"<b>{q_idx}. {q_text}</b>")
        if q_type in ("choice", "multi_choice"):
            if q_type == "multi_choice":
                lines.append("   <i>☑️ (Можна обрати кілька варіантів)</i>")
            opt_bullet = "⬜️" if q_type == "multi_choice" else "▫️"
            options = q.get("options", []) if hasattr(q, "get") else getattr(q, "options", [])
            for i, opt in enumerate(options or []):
                if re.match(r"^[а-яА-Яa-zA-ZіїєґІЇЄҐ]\.\s*", opt):
                    lines.append(f"   {opt_bullet} {html.escape(opt)}")
                else:
                    prefix = letter_symbols[i] if i < len(letter_symbols) else str(i + 1)
                    lines.append(f"   {opt_bullet} <i>{prefix}.</i> {html.escape(opt)}")
        else:
            lines.append("   ✍️ <i>(Вільна відповідь текстом)</i>")
        lines.append("")

    lines.append("───────────────────")
    lines.append(f"Всього питань: <b>{len(questions)}</b>\n")
    lines.append("Щоб перейти до вибору отримувачів, натисніть <b>«Надіслати»</b>, або <b>«Назад»</b> для повернення до шаблону.")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3900] + "\n\n<i>... [частина питань скорочена через ліміт повідомлення Telegram]</i>"

    buttons = [
        [InlineKeyboardButton(text="🚀 Надіслати", callback_data="dev_survey_to_roles")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_survey_reenter_template")]
    ]

    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


ALL_SURVEY_ROLES = ["Працівник", "Стажер", "Керівник", "Працівник офісу", "Територіал", "Адміністратор"]

def _build_survey_roles_keyboard(selected_roles: list[str]) -> InlineKeyboardMarkup:
    buttons = []
    row = []
    for r in ALL_SURVEY_ROLES:
        mark = "✅" if r in selected_roles else "⬜️"
        row.append(InlineKeyboardButton(text=f"{mark} {r}", callback_data=f"dev_survey_toggle_role:{r}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append([InlineKeyboardButton(text="➡️ Далі: Вибір міст", callback_data="dev_survey_to_city")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_survey_back_to_summary")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def dev_survey_to_roles(callback: CallbackQuery, state: FSMContext):
    """Вибір цільових ролей отримувачів."""
    data = await state.get_data()
    selected_roles = data.get("selected_roles", ["Працівник"])

    text = (
        "👥 <b>Створення опитування — Крок 3/4</b>\n"
        "───────────────────\n"
        "Оберіть категорії користувачів, які мають отримати це опитування:\n"
        "<i>(натискайте на кнопку для включення/виключення)</i>"
    )
    await _edit_or_answer(callback.message, text, reply_markup=_build_survey_roles_keyboard(selected_roles))
    await callback.answer()


async def dev_survey_toggle_role(callback: CallbackQuery, state: FSMContext):
    """Перемикання ролі в аудиторії."""
    role = callback.data.split(":")[1]
    data = await state.get_data()
    selected_roles = list(data.get("selected_roles", []))

    if role in selected_roles:
        selected_roles.remove(role)
    else:
        selected_roles.append(role)

    await state.update_data(selected_roles=selected_roles)
    await callback.message.edit_reply_markup(reply_markup=_build_survey_roles_keyboard(selected_roles))
    await callback.answer()


async def dev_survey_to_city(callback: CallbackQuery, state: FSMContext):
    """Вибір міста або розсилка по всіх містах."""
    data = await state.get_data()
    selected_roles = data.get("selected_roles", [])
    if not selected_roles:
        await callback.answer("⚠️ Оберіть хоча б одну категорію користувачів!", show_alert=True)
        return

    cities = await get_all_cities()

    buttons = [
        [InlineKeyboardButton(text="🌐 Всі міста", callback_data="dev_survey_select_city:all")]
    ]

    city_row = []
    for idx, c in enumerate(cities):
        city_name = c["name"]
        city_row.append(InlineKeyboardButton(text=f"🏙 {city_name}", callback_data=f"dev_survey_select_city:{idx}"))
        if len(city_row) == 2:
            buttons.append(city_row)
            city_row = []
    if city_row:
        buttons.append(city_row)

    buttons.append([InlineKeyboardButton(text="🔙 Назад до вибору ролей", callback_data="dev_survey_to_roles")])

    text = (
        "🏙 <b>Створення опитування — Крок 4/4</b>\n"
        "───────────────────\n"
        "Оберіть конкретне місто або надішліть опитування у всі міста мережі:"
    )
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_select_city(callback: CallbackQuery, state: FSMContext):
    """Обробка вибору міста, підрахунок аудиторії та перехід до підтвердження запуску."""
    from database.surveys import get_matching_survey_recipients

    raw_city = callback.data.split(":", 1)[1]
    if raw_city == "all":
        target_city = None
    else:
        target_city = await _resolve_city_from_callback_val(raw_city)

    data = await state.get_data()
    title = data.get("title", "Опитування")
    questions = data.get("questions", [])
    roles = data.get("selected_roles", ["Працівник"])

    matching_recipients = await get_matching_survey_recipients(roles, target_city)
    recipient_uids = [r if isinstance(r, int) else r["user_id"] for r in matching_recipients]

    await state.update_data(
        target_city=target_city,
        recipient_uids=recipient_uids
    )
    await state.set_state(SurveyCreationStates.confirm_launch)

    city_label = "🌐 Всі міста" if not target_city else f"🏙 {target_city}"
    photo_status = "Прикріплено ✅" if data.get("photo_file_id") else "Без фото"

    text = (
        "🚀 <b>Підтвердження запуску опитування</b>\n"
        "───────────────────\n\n"
        f"📌 <b>Назва:</b> {html.escape(title)}\n"
        f"🖼 <b>Фото:</b> {photo_status}\n"
        f"❓ <b>Питань:</b> {len(questions)}\n"
        f"👥 <b>Цільова аудиторія:</b> {', '.join(roles)}\n"
        f"🏙 <b>Місто:</b> {city_label}\n"
        f"🎯 <b>Знайдено отримувачів:</b> <b>{len(recipient_uids)}</b> осіб\n\n"
        "🌊 <b>Параметри розсилки:</b>\n"
        "• Хвилі по 50 осіб з паузою 5-10 хв.\n"
        "• До 3-х нагадувань у робочий час (09:00 - 19:00)\n"
        "• Максимальний термін: 72 години\n\n"
        "Запустити розсилку опитування?"
    )
    buttons = [
        [InlineKeyboardButton(text="🚀 Запустити розсилку", callback_data="dev_survey_launch")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_surveys_menu")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_launch(callback: CallbackQuery, state: FSMContext):
    """Створення опитування в БД та запуск хвильової розсилки."""
    from database.surveys import create_survey
    from bot.services.survey_broadcaster import start_survey_wave_broadcast

    data = await state.get_data()
    title = data.get("title")
    raw_template = data.get("raw_template")
    questions = data.get("questions")
    roles = data.get("selected_roles", ["Працівник"])
    target_city = data.get("target_city")
    recipient_uids = data.get("recipient_uids", [])

    if not title or not questions:
        await callback.answer("Дані опитування застаріли. Почніть знову.", show_alert=True)
        await dev_surveys_menu_handler(callback, state)
        return

    survey_id = await create_survey(
        title=title,
        template_text=raw_template,
        created_by=callback.from_user.id,
        target_roles=roles,
        target_city=target_city,
        questions=questions,
        recipient_uids=recipient_uids,
        photo_file_id=data.get("photo_file_id"),
    )

    await state.clear()

    # Запускаємо хвильову розсилку у фоні
    await start_survey_wave_broadcast(survey_id, callback.bot)

    await callback.answer("✅ Опитування створено та запущено!", show_alert=True)
    await _show_survey_card_view(callback, survey_id)


async def _show_survey_card_view(callback: CallbackQuery, survey_id: int):
    """Картка опитування: статус, прогрес та кнопка вивантаження Excel."""
    from database.surveys import get_survey_by_id, get_survey_summary_stats

    survey = await get_survey_by_id(survey_id)
    if not survey:
        await callback.answer("Опитування не знайдено.", show_alert=True)
        return

    stats = await get_survey_summary_stats(survey_id)

    title = survey.get("title", "Опитування")
    status = survey.get("status", "active")
    status_str = "🟢 Активне" if status == "active" else ("🟡 Розсилається" if status == "broadcasting" else "🏁 Завершене")

    created_at_raw = survey.get("created_at", "")
    try:
        dt = datetime.fromisoformat(created_at_raw.replace("Z", "+00:00"))
        dt_str = dt.strftime("%d.%m.%Y %H:%M")
    except Exception:
        dt_str = created_at_raw[:16]

    raw_roles = survey.get("target_roles", [])
    if isinstance(raw_roles, str):
        try:
            roles = json.loads(raw_roles)
        except Exception:
            roles = [raw_roles]
    elif isinstance(raw_roles, (list, tuple)):
        roles = list(raw_roles)
    else:
        roles = []
    roles_display = ", ".join(str(r) for r in roles) if roles else "Усі користувачі"
    city = survey.get("target_city") or "Всі міста"

    total = stats.get("total_recipients", 0)
    completed = stats.get("completed_count", 0)
    in_progress = stats.get("in_progress_count", 0)
    pending = stats.get("pending_count", 0)
    pct = round((completed / total * 100), 1) if total > 0 else 0.0

    text = (
        f"📊 <b>Картка опитування #{survey_id}</b>\n"
        f"───────────────────\n\n"
        f"📌 <b>Тема:</b> {html.escape(title)}\n"
        f"⚙️ <b>Статус:</b> {status_str}\n"
        f"📅 <b>Створено:</b> {dt_str}\n"
        f"👥 <b>Аудиторія:</b> {roles_display} ({city})\n\n"
        f"📈 <b>Прогрес проходження:</b>\n"
        f"• Всього отримувачів: <b>{total}</b>\n"
        f"• Повністю завершили: <b>{completed}</b> ({pct}%)\n"
        f"• В процесі (відповіли частково): <b>{in_progress}</b>\n"
        f"• Ще не розпочали: <b>{pending}</b>\n"
    )

    is_obs = await is_observer_user(callback.from_user.id)
    buttons = [
        [InlineKeyboardButton(text="📥 Завантажити звіт Excel", callback_data=f"dev_survey_export_xlsx:{survey_id}")]
    ]
    if not is_obs:
        buttons.append([InlineKeyboardButton(text="🗑 Видалити опитування", callback_data=f"dev_survey_del_confirm:{survey_id}")])
    buttons.append([InlineKeyboardButton(text="🔙 До списку опитувань", callback_data="dev_surveys_list:0")])

    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_del_confirm_handler(callback: CallbackQuery):
    """Екран підтвердження видалення конкретного опитування."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    survey_id = int(callback.data.split(":")[1])
    from database.surveys import get_survey_by_id
    survey = await get_survey_by_id(survey_id)
    if not survey:
        await callback.answer("Опитування не знайдено або вже видалено.", show_alert=True)
        await dev_surveys_list_handler(callback)
        return

    title = survey.get("title", "Опитування")
    text = (
        f"🗑 <b>Видалення опитування #{survey_id}</b>\n"
        f"───────────────────\n\n"
        f"Ви дійсно бажаєте безповоротно видалити опитування <b>«{html.escape(title)}»</b>?\n\n"
        f"⚠️ <i>Це призведе до видалення всіх запитань, списку реципієнтів та надісланих відповідей співробітників. Цю дію неможливо скасувати.</i>"
    )
    buttons = [
        [InlineKeyboardButton(text="🔴 Так, видалити", callback_data=f"dev_survey_del_do:{survey_id}")],
        [InlineKeyboardButton(text="🔙 Скасувати", callback_data=f"dev_survey_card:{survey_id}")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_survey_del_do_handler(callback: CallbackQuery):
    """Виконання видалення опитування."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    survey_id = int(callback.data.split(":")[1])
    from database.surveys import delete_survey
    success = await delete_survey(survey_id)
    if success:
        await callback.answer("✅ Опитування успішно видалено!", show_alert=True)
    else:
        await callback.answer("❌ Помилка при видаленні опитування.", show_alert=True)
    await dev_surveys_list_handler(callback)


async def dev_survey_card_handler(callback: CallbackQuery):
    """Обробник відкриття картки опитування."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    survey_id = int(callback.data.split(":")[1])
    await _show_survey_card_view(callback, survey_id)


async def dev_surveys_list_handler(callback: CallbackQuery):
    """Список усіх опитувань з пагінацією."""
    if not await _ensure_developer(callback, allow_observer=True):
        return

    from database.surveys import get_all_surveys, get_closed_surveys_count
    surveys = await get_all_surveys()
    is_obs = await is_observer_user(callback.from_user.id)
    closed_count = await get_closed_surveys_count()

    page = 0
    if callback.data and callback.data.startswith("dev_surveys_list:"):
        try:
            page = int(callback.data.split(":")[1])
        except Exception:
            page = 0

    if not surveys:
        text = (
            "📋 <b>Список опитувань</b>\n"
            "───────────────────\n\n"
            "<i>Опитувань ще не було створено.</i>"
        )
        buttons = [
            [InlineKeyboardButton(text="➕ Створити опитування", callback_data="dev_survey_create_start")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_surveys_menu")]
        ]
        await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        await callback.answer()
        return

    PER_PAGE = 6
    pages_total = max(1, (len(surveys) + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages_total - 1))
    paginated = surveys[page * PER_PAGE : (page + 1) * PER_PAGE]

    buttons = []
    for s in paginated:
        st = s.get("status")
        status_ico = "🟢" if st == "active" else ("🟡" if st == "broadcasting" else "🏁")
        title_short = s.get("title", "Опитування")[:32]
        recipients_count = s.get("total_recipients", 0)
        btn_text = f"{status_ico} {title_short} ({recipients_count} ос.)"
        buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"dev_survey_card:{s['id']}")])

    if pages_total > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_surveys_list:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{pages_total}", callback_data="ignore"))
        if page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_surveys_list:{page + 1}"))
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="➕ Створити нове", callback_data="dev_survey_create_start")])
    if closed_count > 0 and not is_obs:
        buttons.append([InlineKeyboardButton(text=f"🧹 Очистити завершені ({closed_count})", callback_data="dev_surveys_clear_closed_confirm")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_surveys_menu")])

    text = (
        "📋 <b>Список опитувань</b>\n"
        "───────────────────\n"
        "Оберіть опитування для перегляду аналітики та завантаження Excel:"
    )
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_surveys_clear_closed_confirm_handler(callback: CallbackQuery):
    """Екран підтвердження очищення всіх завершених опитувань."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    from database.surveys import get_closed_surveys_count
    closed_count = await get_closed_surveys_count()
    if closed_count == 0:
        await callback.answer("Немає завершених опитувань для очищення.", show_alert=True)
        await dev_surveys_list_handler(callback)
        return

    text = (
        f"🧹 <b>Очищення завершених опитувань</b>\n"
        f"───────────────────\n\n"
        f"Знайдено завершених опитувань: <b>{closed_count}</b> шт.\n\n"
        f"⚠️ <i>Ви впевнені, що хочете безповоротно видалити всі завершені опитування та їхні результати з бази даних?</i>"
    )
    buttons = [
        [InlineKeyboardButton(text="🔴 Так, очистити все", callback_data="dev_surveys_clear_closed_do")],
        [InlineKeyboardButton(text="🔙 Скасувати", callback_data="dev_surveys_list:0")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_surveys_clear_closed_do_handler(callback: CallbackQuery):
    """Виконання масового очищення завершених опитувань."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    from database.surveys import delete_closed_surveys
    deleted_count = await delete_closed_surveys()
    await callback.answer(f"✅ Очищено опитувань: {deleted_count} шт.", show_alert=True)
    await dev_surveys_list_handler(callback)



async def dev_survey_export_xlsx_handler(callback: CallbackQuery):
    """Генерація та вивантаження файлу Excel з результатами опитування."""
    from aiogram.types import BufferedInputFile
    from bot.services.survey_excel import generate_survey_results_xlsx
    from database.surveys import get_survey_by_id

    if not await _ensure_developer(callback, allow_observer=True):
        return

    survey_id = int(callback.data.split(":")[1])
    survey = await get_survey_by_id(survey_id)
    if not survey:
        await callback.answer("Опитування не знайдено.", show_alert=True)
        return

    await callback.answer("⏳ Формуємо звіт Excel...", show_alert=False)

    try:
        excel_buf = await generate_survey_results_xlsx(survey_id)
        title_slug = re.sub(r'[^\w\-]', '_', survey.get("title", "survey")[:25])
        filename = f"Opituvannya_{survey_id}_{title_slug}.xlsx"

        doc = BufferedInputFile(excel_buf.getvalue(), filename=filename)
        await callback.message.answer_document(
            document=doc,
            caption=(
                f"📊 <b>Звіт за опитуванням #{survey_id}</b>\n"
                f"📌 <b>{html.escape(survey.get('title', ''))}</b>\n\n"
                f"Аркуш 1: Загальна статистика та розподіл відповідей (%).\n"
                f"Аркуші 2..N: Детальні анкети співробітників за магазинами."
            ),
            parse_mode="HTML"
        )
    except Exception as e:
        logger.exception(f"Помилка створення Excel для опитування {survey_id}: {e}")
        await callback.message.answer(f"❌ Не вдалося згенерувати Excel: {e}")



# ==================== News & Categories Management ====================


async def _check_news_access(event: CallbackQuery | Message) -> bool:
    """Перевіряє, чи має користувач права на управління новинами (адміністратор або працівник офісу)."""
    user_id = event.from_user.id
    if await is_developer_user(user_id):
        return True
    if await is_observer_user(user_id):
        return True
    return False


async def dev_news_menu_handler(callback: CallbackQuery, state: FSMContext = None):
    """Головне меню управління новинами."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам та працівникам офісу.", show_alert=True)
        return

    if state:
        await state.clear()

    text = (
        "📰 <b>Управління новинами</b>\n"
        "───────────────────\n\n"
        "Публікуйте новини для команди з підтримкою фото, хештегів категорій "
        "та вибірковою розсилкою за ролями та містами (хвилями по 50 осіб).\n\n"
        "Оберіть дію:"
    )
    buttons = [
        [InlineKeyboardButton(text="📢 Опублікувати новину", callback_data="dev_news_create_start")],
        [InlineKeyboardButton(text="📚 Історія новин", callback_data="dev_news_history:1")],
        [InlineKeyboardButton(text="📊 Тижневий звіт (Excel)", callback_data="dev_news_weekly_report")],
        [InlineKeyboardButton(text="🏷 Керування категоріями", callback_data="dev_news_categories_menu")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_broadcasts_menu")]
    ]
    await _show_admin_photo_menu(
        callback,
        "img/admin/admin_broadcasts.jpg",
        text,
        InlineKeyboardMarkup(inline_keyboard=buttons)
    )


async def dev_news_categories_menu_handler(callback: CallbackQuery, state: FSMContext = None):
    """Меню управління категоріями новин."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ дозволено лише адміністраторам та працівникам офісу.", show_alert=True)
        return

    if state:
        await state.clear()

    from database.news import get_all_news_categories
    cats = await get_all_news_categories()

    buttons = [
        [InlineKeyboardButton(text="➕ Додати категорію", callback_data="dev_news_cat_add")]
    ]
    for c in cats:
        buttons.append([
            InlineKeyboardButton(text=f"🗑 #{c['hashtag']}", callback_data=f"dev_news_cat_del:{c['id']}")
        ])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_menu")])

    text = (
        "🏷 <b>Керування категоріями новин</b>\n"
        "───────────────────\n\n"
        "Кожна категорія є хештегом (#), який можна обрати під час публікації новини.\n\n"
    )
    if cats:
        text += "<i>Натисніть на кнопку категорії з 🗑, щоб видалити її:</i>"
    else:
        text += "<i>Наразі категорій ще немає. Створіть першу!</i>"

    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_news_cat_add_start(callback: CallbackQuery, state: FSMContext):
    """Початок додавання нової категорії."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    await state.clear()
    await state.set_state(NewsCategoryStates.waiting_name)

    text = (
        "➕ <b>Створення категорії новин</b>\n"
        "───────────────────\n\n"
        "Введіть назву або хештег нової категорії (наприклад: <code>Новинки</code>, <code>Вакансії</code>, <code>Важливо</code>):\n\n"
        "<i>Символ # буде додано автоматично, якщо він відсутній.</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_categories_menu")]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def dev_news_cat_process_name(message: Message, state: FSMContext):
    """Обробка вводу назви нової категорії."""
    if not await _check_news_access(message):
        await message.answer("⛔️ Доступ заборонено.")
        return

    from database.news import add_news_category

    name = (message.text or "").strip()
    if not name:
        await message.answer("⚠️ Будь ласка, введіть текстову назву категорії.")
        return

    success, msg_text, cat_id = await add_news_category(name, created_by=message.from_user.id)
    if not success:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_categories_menu")]
        ])
        await message.answer(f"❌ {msg_text}\n\nСпробуйте ще раз або поверніться назад:", reply_markup=kb)
        return

    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏷 До категорій", callback_data="dev_news_categories_menu")]
    ])
    await message.answer(f"✅ {msg_text}", reply_markup=kb)


async def dev_news_cat_delete_handler(callback: CallbackQuery):
    """Видалення категорії новин."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    from database.news import get_news_category_by_id, delete_news_category

    try:
        cat_id = int(callback.data.split(":")[1])
    except (IndexError, ValueError):
        await callback.answer("Некоректний ID категорії.", show_alert=True)
        return

    cat = await get_news_category_by_id(cat_id)
    await delete_news_category(cat_id)
    tag_name = cat['name'] if cat else f"ID {cat_id}"
    await callback.answer(f"Категорію {tag_name} видалено!", show_alert=True)
    await dev_news_categories_menu_handler(callback)


async def dev_news_create_start(callback: CallbackQuery, state: FSMContext):
    """Початок майстра створення новини - Крок 1: Контент."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    await state.clear()
    await state.set_state(NewsCreationStates.waiting_content)
    await state.update_data(
        selected_cat_ids=[],
        selected_roles=["Працівник", "Стажер"],
        selected_city="all",
        photo_file_id=None,
        video_file_id=None,
        media_type=None,
        text_content="",
        original_text_content="",
        is_ai_improved=False,
        require_reaction=True,
    )

    text = (
        "📢 <b>Створення новини - Крок 1/4: Контент</b>\n"
        "───────────────────\n\n"
        "Надішліть повідомлення з текстом або медіа (фото чи відео).\n\n"
        "📸 <b>Можливі варіанти відправки:</b>\n"
        "1. Лише текст.\n"
        "2. Фото або відео разом з текстом (в описі / caption).\n"
        "3. Спочатку фото або відео окремо, а потім текст наступним повідомленням.\n\n"
        "💡 <i>Підтримується стандартне HTML-форматування Telegram (жирний, курсив, посилання тощо).</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_menu")]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def _show_news_categories_selection(event: Message | CallbackQuery, state: FSMContext):
    """Відображає екран вибору категорій (хештегів) для новини."""
    from database.news import get_all_news_categories
    data = await state.get_data()
    selected_cat_ids = set(data.get("selected_cat_ids", []))
    cats = await get_all_news_categories()

    buttons = []
    for c in cats:
        is_checked = c['id'] in selected_cat_ids
        mark = "✅ " if is_checked else ""
        btn_text = f"{mark}#{c['hashtag']}"
        buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"dev_news_toggle_cat:{c['id']}")])

    buttons.append([InlineKeyboardButton(text="➡️ Продовжити (вибір ролей)", callback_data="dev_news_to_roles")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_menu")])

    text = (
        "🏷 <b>Створення новини - Крок 2/4: Категорії</b>\n"
        "───────────────────\n\n"
        "Оберіть категорії (хештеги), які будуть автоматично додані в кінці публікації.\n\n"
        "<i>Натискайте на кнопки категорій, щоб обрати або скасувати. Якщо категорії не потрібні, просто натисніть «Продовжити».</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    if isinstance(event, CallbackQuery):
        await _edit_or_answer(event.message, text, reply_markup=kb)
        await event.answer()
    else:
        await event.answer(text, reply_markup=kb, parse_mode="HTML")


async def dev_news_process_content(message: Message, state: FSMContext):
    """Обробка надісланого контенту новини (текст, фото або відео)."""
    if not await _check_news_access(message):
        await message.answer("⛔️ Доступ заборонено.")
        return

    data = await state.get_data()
    stored_photo_id = data.get("photo_file_id")
    stored_video_id = data.get("video_file_id")
    stored_media_type = data.get("media_type")

    if message.video:
        video_file_id = message.video.file_id
        caption = extract_message_html(message)
        if caption:
            await state.update_data(
                photo_file_id=None,
                video_file_id=video_file_id,
                media_type="video",
                text_content=caption,
                original_text_content=caption,
                is_ai_improved=False
            )
            await state.set_state(NewsCreationStates.selecting_categories)
            await _show_news_categories_selection(message, state)
        else:
            await state.update_data(
                photo_file_id=None,
                video_file_id=video_file_id,
                media_type="video"
            )
            await message.answer(
                "✅ Медіа збережено! Тепер надішліть текст новини:"
            )
        return

    if message.photo:
        photo_file_id = message.photo[-1].file_id
        caption = extract_message_html(message)
        if caption:
            await state.update_data(
                photo_file_id=photo_file_id,
                video_file_id=None,
                media_type="photo",
                text_content=caption,
                original_text_content=caption,
                is_ai_improved=False
            )
            await state.set_state(NewsCreationStates.selecting_categories)
            await _show_news_categories_selection(message, state)
        else:
            await state.update_data(
                photo_file_id=photo_file_id,
                video_file_id=None,
                media_type="photo"
            )
            await message.answer(
                "✅ Медіа збережено! Тепер надішліть текст новини:"
            )
        return

    if message.text:
        text_content = extract_message_html(message)
        if not text_content:
            await message.answer("⚠️ Текст новини не може бути порожнім. Надішліть повідомлення ще раз.")
            return

        if stored_video_id and stored_media_type == "video":
            await state.update_data(
                text_content=text_content,
                original_text_content=text_content,
                is_ai_improved=False
            )
        elif stored_photo_id and stored_media_type == "photo":
            await state.update_data(
                text_content=text_content,
                original_text_content=text_content,
                is_ai_improved=False
            )
        else:
            await state.update_data(
                photo_file_id=None,
                video_file_id=None,
                media_type=None,
                text_content=text_content,
                original_text_content=text_content,
                is_ai_improved=False
            )

        await state.set_state(NewsCreationStates.selecting_categories)
        await _show_news_categories_selection(message, state)
        return

    await message.answer("⚠️ Будь ласка, надішліть текст, фото або відео.")


async def dev_news_toggle_cat_handler(callback: CallbackQuery, state: FSMContext):
    """Перемикання вибору категорії в новині."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    cat_id = int(callback.data.split(":")[1])
    data = await state.get_data()
    selected_cat_ids = list(data.get("selected_cat_ids", []))

    if cat_id in selected_cat_ids:
        selected_cat_ids.remove(cat_id)
    else:
        selected_cat_ids.append(cat_id)

    await state.update_data(selected_cat_ids=selected_cat_ids)
    await _show_news_categories_selection(callback, state)


NEWS_ROLE_CALLBACK_ALIASES = {
    "Сегеда Олександр Леонідович": "seheda",
    "Радецький Владислав Леонідович": "radetskiy",
}
NEWS_CALLBACK_TO_ROLE = {v: k for k, v in NEWS_ROLE_CALLBACK_ALIASES.items()}


async def _show_news_roles_selection(callback: CallbackQuery, state: FSMContext):
    """Відображає екран вибору ролей для новини."""
    data = await state.get_data()
    selected_roles = set(data.get("selected_roles", ["Працівник", "Стажер"]))

    all_roles = [
        "Працівник",
        "Стажер",
        "Керівник",
        "Територіал",
        "Працівник офісу",
        "Сегеда Олександр Леонідович",
        "Радецький Владислав Леонідович",
        "Адміністратор",
    ]
    buttons = []
    for r in all_roles:
        mark = "✅ " if r in selected_roles else "⬜️ "
        cb_key = NEWS_ROLE_CALLBACK_ALIASES.get(r, r)
        buttons.append([InlineKeyboardButton(text=f"{mark}{r}", callback_data=f"dev_news_toggle_role:{cb_key}")])

    buttons.append([InlineKeyboardButton(text="➡️ Далі (вибір міста)", callback_data="dev_news_to_city")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_back_to_cats")])

    text = (
        "👥 <b>Створення новини - Крок 3/4: Аудиторія (Ролі)</b>\n"
        "───────────────────\n\n"
        "Оберіть ролі співробітників, які мають отримати новину:\n\n"
        "<i>Оберіть хоча б одну роль за допомогою позначок.</i>"
    )
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_news_to_roles_handler(callback: CallbackQuery, state: FSMContext):
    """Перехід до вибору ролей."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
    await state.set_state(NewsCreationStates.selecting_roles)
    await _show_news_roles_selection(callback, state)


async def dev_news_back_to_cats_handler(callback: CallbackQuery, state: FSMContext):
    """Повернення до вибору категорій."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
    await state.set_state(NewsCreationStates.selecting_categories)
    await _show_news_categories_selection(callback, state)


async def dev_news_toggle_role_handler(callback: CallbackQuery, state: FSMContext):
    """Перемикання ролі для розсилки."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    raw_role = callback.data.split(":", 1)[1]
    role = NEWS_CALLBACK_TO_ROLE.get(raw_role, raw_role)
    data = await state.get_data()
    selected_roles = list(data.get("selected_roles", ["Працівник", "Стажер"]))

    if role in selected_roles:
        if len(selected_roles) <= 1:
            await callback.answer("⚠️ Необхідно обрати хоча б одну роль.", show_alert=True)
            return
        selected_roles.remove(role)
    else:
        selected_roles.append(role)

    await state.update_data(selected_roles=selected_roles)
    await _show_news_roles_selection(callback, state)


async def _show_news_city_selection(callback: CallbackQuery, state: FSMContext):
    """Відображає екран вибору міста для новини."""
    data = await state.get_data()
    selected_city = data.get("selected_city", "all")

    buttons = []
    mark_all = "✅ " if selected_city in ("all", "ALL", "Усі міста") else ""
    buttons.append([InlineKeyboardButton(text=f"{mark_all}🌐 Усі міста", callback_data="dev_news_select_city:all")])

    city_row = []
    active_news_cities = await _get_active_city_names()
    for idx, c in enumerate(active_news_cities):
        mark = "✅ " if selected_city == c else ""
        city_row.append(InlineKeyboardButton(text=f"{mark}{c}", callback_data=f"dev_news_select_city:{idx}"))
        if len(city_row) == 2:
            buttons.append(city_row)
            city_row = []
    if city_row:
        buttons.append(city_row)

    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_to_roles")])

    text = (
        "🏙 <b>Створення новини — Крок 3/4: Аудиторія (Місто)</b>\n"
        "───────────────────\n\n"
        "Оберіть місто для розсилки або залиште «Усі міста»:"
    )

    if callback.message.photo:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons), parse_mode="HTML")
    else:
        await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_news_to_city_handler(callback: CallbackQuery, state: FSMContext):
    """Перехід до вибору міста."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
    await _show_news_city_selection(callback, state)


async def _show_news_preview(callback: CallbackQuery, state: FSMContext):
    """Відображає фінальний екран попереднього перегляду перед відправкою."""
    from database.news import get_news_category_by_id, get_matching_news_recipients

    data = await state.get_data()
    photo_file_id = data.get("photo_file_id")
    video_file_id = data.get("video_file_id")
    media_type = data.get("media_type")
    text_content = data.get("text_content", "")
    selected_cat_ids = data.get("selected_cat_ids", [])
    selected_roles = data.get("selected_roles", ["Працівник", "Стажер"])
    selected_city = data.get("selected_city", "all")
    is_ai_improved = data.get("is_ai_improved", False)

    # Формуємо хештеги
    hashtags = []
    for cid in selected_cat_ids:
        c = await get_news_category_by_id(cid)
        if c:
            hashtags.append(f"#{c['hashtag']}")
    hashtags_str = " ".join(hashtags)
    news_header = "✨ <b>Вам надійшла новина від BULKA</b> ✨"
    body_parts = [news_header]
    if text_content:
        body_parts.append(text_content)
    if hashtags_str:
        body_parts.append(hashtags_str)

    full_text = "\n\n".join(body_parts)
    full_text = sanitize_telegram_html(full_text)

    recipients = await get_matching_news_recipients(selected_roles, selected_city)
    recipients_count = len(recipients)
    await state.update_data(full_text=full_text, recipient_count=recipients_count)

    roles_str = ", ".join(selected_roles)
    city_str = "Усі міста" if selected_city in ("all", "ALL", "Усі міста") else selected_city
    require_reaction = bool(data.get("require_reaction", True))
    req_label = "Так 🔒" if require_reaction else "Ні 🔓"
    req_btn_text = (
        "🔒 Обов'язкова реакція: Так ✅"
        if require_reaction
        else "🔓 Обов'язкова реакція: Ні"
    )

    buttons = [
        [InlineKeyboardButton(text=f"🚀 Опублікувати ({recipients_count} ос.)", callback_data="dev_news_launch")],
        [InlineKeyboardButton(text=req_btn_text, callback_data="dev_news_toggle_req")],
    ]

    if is_ai_improved:
        buttons.append([InlineKeyboardButton(text="🔄 Спробувати ще раз", callback_data="dev_news_ai_improve")])
        buttons.append([InlineKeyboardButton(text="↩️ Повернути свій варіант", callback_data="dev_news_revert_orig")])
    else:
        buttons.append([InlineKeyboardButton(text="✨ Покращити з ШІ", callback_data="dev_news_ai_improve")])

    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_to_city")])
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)

    effective_media_type = media_type
    if not effective_media_type:
        if video_file_id:
            effective_media_type = "video"
        elif photo_file_id:
            effective_media_type = "photo"

    if effective_media_type == "video" and video_file_id:
        preview_meta = (
            f"👁 <b>Попередній перегляд новини</b>\n"
            f"👥 <b>Аудиторія:</b> {roles_str} ({city_str}) | 📬 <b>{recipients_count} ос.</b>\n"
            f"🔔 <b>Обов'язкова реакція:</b> {req_label}\n"
            f"───────────────────\n\n"
        )
        caption = preview_meta + full_text
        if len(caption) > 1024:
            try:
                await callback.message.delete()
            except Exception:
                pass
            await callback.message.answer(preview_meta, parse_mode="HTML")
            await callback.message.answer_video(
                video=video_file_id,
                caption=full_text[:1024],
                reply_markup=kb,
                parse_mode="HTML"
            )
        else:
            try:
                await callback.message.delete()
            except Exception:
                pass
            await callback.message.answer_video(
                video=video_file_id,
                caption=caption,
                reply_markup=kb,
                parse_mode="HTML"
            )
    elif effective_media_type == "photo" and photo_file_id:
        preview_meta = (
            f"👁 <b>Попередній перегляд новини</b>\n"
            f"👥 <b>Аудиторія:</b> {roles_str} ({city_str}) | 📬 <b>{recipients_count} ос.</b>\n"
            f"🔔 <b>Обов'язкова реакція:</b> {req_label}\n"
            f"───────────────────\n\n"
        )
        caption = preview_meta + full_text
        if len(caption) > 1024:
            try:
                await callback.message.delete()
            except Exception:
                pass
            await callback.message.answer(preview_meta, parse_mode="HTML")
            await callback.message.answer_photo(
                photo=photo_file_id,
                caption=full_text[:1024],
                reply_markup=kb,
                parse_mode="HTML"
            )
        else:
            try:
                await callback.message.delete()
            except Exception:
                pass
            await callback.message.answer_photo(
                photo=photo_file_id,
                caption=caption,
                reply_markup=kb,
                parse_mode="HTML"
            )
    else:
        text = (
            f"👁 <b>Попередній перегляд новини</b>\n"
            f"───────────────────\n"
            f"👥 <b>Аудиторія:</b> {roles_str} ({city_str})\n"
            f"📬 <b>Отримувачів:</b> {recipients_count} осіб\n"
            f"🔔 <b>Обов'язкова реакція:</b> {req_label}\n"
            f"───────────────────\n\n"
            f"{full_text}"
        )
        await _edit_or_answer(callback.message, text, reply_markup=kb)

    try:
        await callback.answer()
    except Exception:
        pass


async def dev_news_toggle_req_handler(callback: CallbackQuery, state: FSMContext):
    """Перемикає прапорець обов'язкової реакції на екрані прев'ю новини."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    data = await state.get_data()
    new_val = not bool(data.get("require_reaction", True))
    await state.update_data(require_reaction=new_val)
    toast = "🔒 Обов'язкову реакцію увімкнено" if new_val else "🔓 Обов'язкову реакцію вимкнено"
    try:
        await callback.answer(toast, show_alert=False)
    except Exception:
        pass
    await _show_news_preview(callback, state)


async def dev_news_ai_improve_handler(callback: CallbackQuery, state: FSMContext):
    """Покращення тексту новини за допомогою gpt-4o-mini."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    data = await state.get_data()
    orig_text = data.get("original_text_content") or data.get("text_content", "")
    if not orig_text.strip():
        await callback.answer("⚠️ Немає тексту для покращення.", show_alert=True)
        return

    await callback.answer("✨ Покращуємо текст через ШІ...", show_alert=False)

    from bot.services.openai_ai import improve_news_text_with_gpt

    improved = await improve_news_text_with_gpt(orig_text)
    if not improved:
        await callback.answer("⚠️ Не вдалося зв'язатися з ШІ (перевірте ключ OpenAI у .env).", show_alert=True)
        return

    await state.update_data(
        text_content=improved,
        is_ai_improved=True
    )
    await _show_news_preview(callback, state)


async def dev_news_revert_orig_handler(callback: CallbackQuery, state: FSMContext):
    """Повернення до початкового варіанту тексту користувача."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    data = await state.get_data()
    orig_text = data.get("original_text_content", "")
    await state.update_data(
        text_content=orig_text,
        is_ai_improved=False
    )
    await callback.answer("↩️ Повернуто ваш початковий варіант.", show_alert=False)
    await _show_news_preview(callback, state)


async def dev_news_select_city_handler(callback: CallbackQuery, state: FSMContext):
    """Обробка вибору міста та перехід до прев'ю."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    raw_city = callback.data.split(":", 1)[1]
    city = "all" if raw_city == "all" else (await _resolve_city_from_callback_val(raw_city) or raw_city)
    await state.update_data(selected_city=city)
    await state.set_state(NewsCreationStates.confirm_dispatch)
    await _show_news_preview(callback, state)



async def dev_news_launch_handler(callback: CallbackQuery, state: FSMContext):
    """Запуск хвильової розсилки новини."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    from database.news import get_matching_news_recipients, create_news
    from bot.services.news_broadcaster import start_news_wave_broadcast

    data = await state.get_data()
    photo_file_id = data.get("photo_file_id")
    video_file_id = data.get("video_file_id")
    media_type = data.get("media_type")
    full_text = data.get("full_text", "")
    selected_roles = data.get("selected_roles", ["Працівник", "Стажер"])
    selected_city = data.get("selected_city", "all")
    require_reaction = bool(data.get("require_reaction", True))

    recipients = await get_matching_news_recipients(selected_roles, selected_city)
    if not recipients:
        await callback.answer("⚠️ Не знайдено жодного отримувача за обраними критеріями.", show_alert=True)
        return

    await state.clear()
    await callback.answer("🚀 Розсилку новини запущено!", show_alert=True)

    roles_str = ", ".join(selected_roles)
    city_str = "Усі міста" if selected_city == "all" else selected_city
    req_mode_str = "Увімкнено 🔒" if require_reaction else "Вимкнено 🔓"

    total_waves = len(range(0, len(recipients), 50))
    news_id = await create_news(
        text=full_text,
        photo_file_id=photo_file_id,
        selected_roles=selected_roles,
        selected_city=selected_city,
        total_recipients=len(recipients),
        total_waves=total_waves,
        created_by=callback.from_user.id,
        video_file_id=video_file_id,
        media_type=media_type,
        require_reaction=require_reaction,
    )

    try:
        if callback.message.photo or callback.message.video:
            await callback.message.edit_caption(
                caption=f"🚀 <b>Розсилку запущено для {len(recipients)} осіб!</b>\n\nПублікація розсилається хвилями.",
                reply_markup=None,
                parse_mode="HTML"
            )
        else:
            await callback.message.edit_text(
                text=f"🚀 <b>Розсилку запущено для {len(recipients)} осіб!</b>\n\nПублікація розсилається хвилями.",
                reply_markup=None,
                parse_mode="HTML"
            )
    except Exception:
        pass

    await callback.message.answer(
        f"📢 <b>Розсилку новини розпочато!</b>\n"
        f"───────────────────\n"
        f"👥 <b>Аудиторія:</b> {roles_str} ({city_str})\n"
        f"📬 <b>Всього отримувачів:</b> {len(recipients)} осіб\n"
        f"🔔 <b>Обов'язкова реакція:</b> {req_mode_str}\n"
        f"🌊 <b>Формат:</b> хвилями по 50 осіб з інтервалами 5-10 хв.\n\n"
        f"<i>Після повної доставки всіх хвиль ви отримаєте підсумковий звіт сюди.</i>",
        parse_mode="HTML"
    )

    start_news_wave_broadcast(
        bot=callback.bot,
        recipient_uids=recipients,
        text=full_text,
        photo_file_id=photo_file_id,
        admin_chat_id=callback.message.chat.id,
        news_id=news_id,
        video_file_id=video_file_id,
        media_type=media_type
    )


async def dev_news_history_handler(callback: CallbackQuery):
    """Відображає список новин за останні 6 місяців з пагінацією."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    from database.news import get_news_history_last_6_months
    import math
    import re

    parts = callback.data.split(":")
    page = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1

    news_list = await get_news_history_last_6_months()
    if not news_list:
        text = (
            "📚 <b>Історія новин</b>\n"
            "───────────────────\n\n"
            "За останні 6 місяців немає збережених новин."
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_menu")]
        ])
        await _show_admin_photo_menu(callback, "img/admin/admin_broadcasts.jpg", text, kb)
        await callback.answer()
        return

    per_page = 6
    total_pages = max(1, math.ceil(len(news_list) / per_page))
    page = max(1, min(page, total_pages))

    start_idx = (page - 1) * per_page
    page_items = news_list[start_idx : start_idx + per_page]

    buttons = []
    for item in page_items:
        created_at = item.get("created_at") or ""
        date_display = created_at[:10]
        if "-" in date_display:
            parts_d = date_display.split("-")
            if len(parts_d) == 3:
                date_display = f"{parts_d[2]}.{parts_d[1]}.{parts_d[0]}"

        clean_text = re.sub(r"<[^>]+>", "", item.get("text", "")).strip()
        clean_text = clean_text.replace("\n", " ")
        if len(clean_text) > 28:
            clean_text = clean_text[:25] + "..."
        if not clean_text:
            clean_text = f"Новина #{item['id']}"

        btn_text = f"📅 {date_display} · {clean_text}"
        buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"dev_news_view:{item['id']}:{page}")])

    # Пагінація
    if total_pages > 1:
        pag_row = []
        if page > 1:
            pag_row.append(InlineKeyboardButton(text="⬅️ Попередня", callback_data=f"dev_news_history:{page - 1}"))
        pag_row.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data="ignore"))
        if page < total_pages:
            pag_row.append(InlineKeyboardButton(text="Наступна ➡️", callback_data=f"dev_news_history:{page + 1}"))
        buttons.append(pag_row)

    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_news_menu")])

    text = (
        "📚 <b>Історія новин (останні 6 місяців)</b>\n"
        "───────────────────\n\n"
        f"Знайдено новин: <b>{len(news_list)}</b>\n"
        "Оберіть публікацію для перегляду аналітики та вивантаження звіту:"
    )
    await _show_admin_photo_menu(callback, "img/admin/admin_broadcasts.jpg", text, InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_news_view_handler(callback: CallbackQuery):
    """Детальний перегляд новини зі статистикою та кнопкою звіту."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    import database.news as news_db_mod
    from database.news import (
        get_news_by_id,
        get_news_reactions_summary,
        get_pending_reactions_count,
    )

    parts = callback.data.split(":")
    news_id = int(parts[1])
    back_page = parts[2] if len(parts) > 2 else "1"

    eff_db = news_db_mod.DB_PATH
    news = await get_news_by_id(news_id, db_path=eff_db)
    if not news:
        await callback.answer("Новину не знайдено!", show_alert=True)
        return

    summary = await get_news_reactions_summary(news_id, db_path=eff_db)
    pending_cnt = await get_pending_reactions_count(news_id, db_path=eff_db)
    req_enabled = bool(news.get("require_reaction"))

    total = news.get("total_recipients") or 0
    sent = news.get("sent_count") or 0
    failed = news.get("failed_count") or 0
    total_reactions = summary.get("total", 0)

    sent_pct = round((sent / total * 100), 1) if total > 0 else 0
    failed_pct = round((failed / total * 100), 1) if total > 0 else 0
    reaction_pct = round((total_reactions / sent * 100), 1) if sent > 0 else 0

    breakdown = summary.get("breakdown", {})
    r_thumbs = breakdown.get("👍", 0)
    r_fire = breakdown.get("🔥", 0)
    r_laugh = breakdown.get("😁", 0) + breakdown.get("👎", 0)
    r_love = breakdown.get("❤️", 0)
    r_think = breakdown.get("🤔", 0)

    created_at = news.get("created_at") or "—"
    roles_list = news.get("selected_roles") or []
    roles_str = ", ".join(roles_list) if roles_list else "Всі"
    city = news.get("selected_city") or "all"
    city_str = "Усі міста" if city == "all" else city
    clean_news_body = sanitize_telegram_html(news.get('text', ''))
    lock_status_line = (
        f"🔒 Блокування без реакції: <b>Увімкнено</b> (очікують: <b>{pending_cnt}</b> ос.)"
        if req_enabled
        else "🔓 Блокування без реакції: <b>Вимкнено</b>"
    )

    stats_block = (
        f"📊 <b>Статистика новини:</b>\n"
        f"📅 Дата публікації: <b>{created_at}</b>\n"
        f"👥 Аудиторія: <b>{roles_str} ({city_str})</b>\n"
        f"📬 Всього отримувачів: <b>{total}</b>\n"
        f"✅ Успішно доставлено: <b>{sent}</b> ({sent_pct}%)\n"
        f"❌ Не вдалося доставити: <b>{failed}</b> ({failed_pct}%)\n"
        f"💬 Отримано реакцій: <b>{total_reactions}</b> ({reaction_pct}%)\n"
        f"{lock_status_line}\n\n"
        f"<b>Емоції:</b>\n"
        f"👍 {r_thumbs}  |  🔥 {r_fire}  |  😁 {r_laugh}  |  ❤️ {r_love}  |  🤔 {r_think}"
    )

    text = (
        f"📰 <b>Новина #{news_id}</b>\n"
        f"───────────────────\n"
        f"{clean_news_body}\n\n"
        f"{stats_block}"
    )

    toggle_lock_text = "🔓 Зняти блокування" if req_enabled else "🔒 Увімкнути блокування"
    buttons = [
        [InlineKeyboardButton(text=toggle_lock_text, callback_data=f"dev_news_toggle_lock:{news_id}:{back_page}")],
        [InlineKeyboardButton(text="📊 Завантажити звіт (Excel)", callback_data=f"dev_news_report:{news_id}")],
        [InlineKeyboardButton(text="🔙 До списку новин", callback_data=f"dev_news_history:{back_page}")]
    ]
    reply_markup = InlineKeyboardMarkup(inline_keyboard=buttons)

    photo_id = news.get("photo_file_id")
    video_id = news.get("video_file_id")
    media_type = news.get("media_type")

    from bot.services.news_excel import build_safe_news_media_caption

    if (media_type == "video" and video_id) or video_id:
        try:
            if callback.message:
                await callback.message.delete()
        except Exception:
            pass
        caption = build_safe_news_media_caption(news_id, clean_news_body, stats_block, limit=1024)
        try:
            await callback.message.answer_video(video=video_id, caption=caption, reply_markup=reply_markup, parse_mode="HTML")
        except TelegramBadRequest as e:
            if "can't parse entities" in str(e).lower():
                safe_caption = build_safe_news_media_caption(
                    news_id, clean_news_body, stats_block, limit=1024, force_escape_body=True
                )
                try:
                    await callback.message.answer_video(video=video_id, caption=safe_caption, reply_markup=reply_markup, parse_mode="HTML")
                except TelegramBadRequest:
                    await callback.message.answer_video(video=video_id, caption=safe_caption, reply_markup=reply_markup, parse_mode=None)
            else:
                raise
    elif photo_id:
        try:
            if callback.message:
                await callback.message.delete()
        except Exception:
            pass
        caption = build_safe_news_media_caption(news_id, clean_news_body, stats_block, limit=1024)
        try:
            await callback.message.answer_photo(photo=photo_id, caption=caption, reply_markup=reply_markup, parse_mode="HTML")
        except TelegramBadRequest as e:
            if "can't parse entities" in str(e).lower():
                safe_caption = build_safe_news_media_caption(
                    news_id, clean_news_body, stats_block, limit=1024, force_escape_body=True
                )
                try:
                    await callback.message.answer_photo(photo=photo_id, caption=safe_caption, reply_markup=reply_markup, parse_mode="HTML")
                except TelegramBadRequest:
                    await callback.message.answer_photo(photo=photo_id, caption=safe_caption, reply_markup=reply_markup, parse_mode=None)
            else:
                raise
    else:
        await _edit_or_answer(callback.message, text, reply_markup=reply_markup)

    try:
        await callback.answer()
    except Exception:
        pass


async def dev_news_toggle_lock_handler(callback: CallbackQuery):
    """Екстрене перемикання обов'язкової реакції для вже опублікованої новини."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    import database.news as news_db_mod
    from database.news import get_news_by_id, set_news_require_reaction

    parts = callback.data.split(":")
    news_id = int(parts[1])
    back_page = parts[2] if len(parts) > 2 else "1"

    eff_db = news_db_mod.DB_PATH
    news = await get_news_by_id(news_id, db_path=eff_db)
    if not news:
        await callback.answer("Новину не знайдено!", show_alert=True)
        return

    new_state = not bool(news.get("require_reaction"))
    await set_news_require_reaction(news_id, new_state, db_path=eff_db)
    msg = (
        "🔒 Блокування без реакції увімкнено!"
        if new_state
        else "🔓 Блокування знято! Доступ відкрито для всіх отримувачів цієї новини."
    )
    try:
        await callback.answer(msg, show_alert=True)
    except Exception:
        pass

    # Перемальовуємо картку новини з оновленими даними
    callback_copy = callback.model_copy(update={"data": f"dev_news_view:{news_id}:{back_page}"})
    await dev_news_view_handler(callback_copy)


async def dev_news_report_handler(callback: CallbackQuery):
    """Генерує та відправляє Excel-звіт за новиною."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    from bot.services.news_excel import generate_news_report_xlsx
    from aiogram.types import BufferedInputFile

    news_id = int(callback.data.split(":")[1])
    await callback.answer("⏳ Формую Excel-звіт...", show_alert=False)

    try:
        stream = await generate_news_report_xlsx(news_id)
        now_tag = datetime.now().strftime("%Y%m%d_%H%M")
        doc = BufferedInputFile(stream.getvalue(), filename=f"news_report_{news_id}_{now_tag}.xlsx")
        await callback.message.answer_document(
            document=doc,
            caption=(
                f"📊 <b>Excel-звіт за розсилкою новини #{news_id}</b>\n\n"
                f"• <b>Аркуш 1:</b> Загальна статистика та реакції\n"
                f"• <b>Аркуш 2:</b> Список не доставлених з причинами\n"
                f"• <b>Аркуш 3:</b> Персональні реакції співробітників"
            ),
            parse_mode="HTML"
        )
    except Exception as e:
        logger.exception(f"Error generating news report: {e}")
        await callback.message.answer(f"❌ Помилка при генерації звіту: {e}")


async def dev_news_weekly_report_handler(callback: CallbackQuery):
    """Генерує та відправляє тижневий Excel-звіт по всіх новинах за останні 7 днів."""
    if not await _check_news_access(callback):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return

    from bot.services.news_excel import (
        generate_weekly_news_report_xlsx,
        format_weekly_news_summary_caption,
    )
    from aiogram.types import BufferedInputFile

    await callback.answer("⏳ Формую тижневий Excel-звіт по новинах...", show_alert=False)

    try:
        stream, report_data = await generate_weekly_news_report_xlsx(days=7)
        if report_data["news_count"] == 0:
            await callback.message.answer(
                f"ℹ️ За останні 7 днів (<b>{report_data['period_label']}</b>) новин не публікувалось.",
                parse_mode="HTML",
            )
            return

        now_tag = datetime.now().strftime("%Y%m%d_%H%M")
        doc = BufferedInputFile(stream.getvalue(), filename=f"weekly_news_report_{now_tag}.xlsx")
        caption = format_weekly_news_summary_caption(report_data)
        await callback.message.answer_document(
            document=doc,
            caption=caption,
            parse_mode="HTML",
        )
    except Exception as e:
        logger.exception(f"Error generating weekly news report: {e}")
        await callback.message.answer(f"❌ Помилка при генерації тижневого звіту: {e}")


# ==================== Tokens Management ====================



async def developer_tokens_menu(callback: CallbackQuery):
    """Меню управління токенами з поясненнями."""
    if not await _ensure_developer(callback):
        return
    
    stats = await get_token_stats()
    
    text = (
        "🎟 <b>УПРАВЛІННЯ ТОКЕНАМИ</b>\n"
        "───────────────────\n"
        f"📊 <b>Статистика:</b>\n"
        f"• Активні (діючі): <b>{stats.get('active', 0)}</b>\n"
        f"• Використані: <b>{stats.get('used', 0)}</b>\n"
        f"• Прострочені: <b>{stats.get('expired', 0)}</b>\n"
        f"• Всього в базі: <b>{stats.get('total', 0)}</b>\n\n"
        
        f"⚙️ <b>Функції:</b>\n"
        f"🧹 <b>Очищення прострочених:</b> видаляє з бази даних усі посилання-запрошення, термін дії яких (24 години) вже закінчився і які так і не були використані.\n"
        "───────────────────\n"
        "<i>💡 Це допомагає підтримувати базу даних чистою та видаляти неактуальне сміття.</i>"
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧹 Очистити прострочені", callback_data="dev_tokens_cleanup")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_other")],
    ])
    
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def developer_tokens_cleanup(callback: CallbackQuery):
    """Очищення прострочених токенів."""
    if not await _ensure_developer(callback):
        return
    
    count = await cleanup_expired_tokens()
    await callback.answer(f"Оброблено {count} токенів", show_alert=True)

    # Оновлюємо меню зі свіжою статистикою
    stats = await get_token_stats()
    text = (
        "🎟 <b>УПРАВЛІННЯ ТОКЕНАМИ</b>\n"
        "───────────────────\n"
        f"📊 <b>Статистика:</b>\n"
        f"• Активні (діючі): <b>{stats.get('active', 0)}</b>\n"
        f"• Використані: <b>{stats.get('used', 0)}</b>\n"
        f"• Прострочені: <b>{stats.get('expired', 0)}</b>\n"
        f"• Всього в базі: <b>{stats.get('total', 0)}</b>\n\n"
        f"⚙️ <b>Функції:</b>\n"
        f"🧹 <b>Очищення прострочених:</b> видаляє з бази даних усі посилання-запрошення, термін дії яких (24 години) вже закінчився і які так і не були використані.\n"
        "───────────────────\n"
        "<i>💡 Це допомагає підтримувати базу даних чистою та видаляти неактуальне сміття.</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🧹 Очистити прострочені", callback_data="dev_tokens_cleanup")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_other")],
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)


# ==================== Health Status ====================

async def developer_health_status(callback: CallbackQuery):
    """Показує статус здоров'я бота з покращеним інтерфейсом."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    
    status = get_health_status()
    
    health_icon = "🟢" if status["status"] == "healthy" else "🔴"
    scheduler_icon = "✅" if status["scheduler_healthy"] else "❌"
    reminder_icon = "✅" if status["reminder_healthy"] else "❌"
    
    from bot.services.health import health_check
    
    now = datetime.now(pytz.timezone(TIMEZONE))
    
    def format_delta(last_time):
        if not last_time: return "немає даних"
        delta = now - last_time
        minutes = int(delta.total_seconds() / 60)
        if minutes == 0: return "щойно"
        if minutes < 60: return f"{minutes} хв тому"
        return f"{minutes // 60} год {minutes % 60} хв тому"

    scheduler_delta = format_delta(health_check._last_scheduler_heartbeat)
    reminder_delta = format_delta(health_check._last_reminder_heartbeat)
    
    # Форматуємо дату очищення токенів
    token_cleanup = status.get('last_token_cleanup')
    if token_cleanup:
        try:
            token_cleanup = datetime.fromisoformat(str(token_cleanup).replace('Z', '+00:00')).astimezone(pytz.timezone(TIMEZONE)).strftime('%H:%M:%S (%d.%m)')
        except Exception:
            pass

    text = (
        f"🛡 <b>МОНІТОРИНГ СИСТЕМИ</b>\n"
        f"───────────────────\n"
        f"{health_icon} Стан системи: <b>{status['status'].upper()}</b>\n"
        f"⏱ Час роботи: <b>{status['uptime_human']}</b>\n"
        f"❌ Помилок за сесію: <b>{status['errors_count']}</b>\n\n"
        
        f"⚙️ <b>Життєздатність компонентів:</b>\n"
        f"{scheduler_icon} <b>Планувальник (Scheduler):</b>\n"
        f"  └ Активність: {scheduler_delta}\n"
        f"{reminder_icon} <b>Цикл нагадувань:</b>\n"
        f"  └ Активність: {reminder_delta}\n\n"
        
        f"📊 <b>Додаткові дані:</b>\n"
        f"🕒 Сервер: <code>{now.strftime('%H:%M:%S')}</code>\n"
        f"🧹 Очищення токенів: <code>{token_cleanup or 'немає'}</code>\n"
        f"───────────────────\n"
        f"<i>💡 Кнопка «Оновити» перевіряє актуальні дані датчиків активності без перезавантаження сторінки.</i>"
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Оновити статус", callback_data="dev_health_status")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_other")],
    ])
    
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


# ---------- New User Management Handlers (from user profile) ----------

async def _rebuild_user_profile_view(callback: CallbackQuery, user_id: int, state: FSMContext, back_callback: str = "dev_users_menu", ret_code: str = "menu"):
    """Helper to refresh the user profile view after an action."""
    await _show_user_profile_card(callback, user_id, state=state, back_callback=back_callback, ret_code=ret_code)

# --- Learning Days Management ---

async def developer_days_manage_menu(callback: CallbackQuery, state: FSMContext, user_id: Optional[int] = None, ret_code: str = "menu"):
    if user_id is None:
        try:
            parts = callback.data.split(":")
            user_id = int(parts[1])
            if len(parts) > 2:
                ret_code = parts[2]
        except (ValueError, IndexError):
            await callback.answer("Помилка ID користувача.", show_alert=True)
            return

    user = await get_user_details(user_id)
    if not user:
        await callback.answer("Користувача не знайдено.", show_alert=True)
        return

    overview = await get_days_overview(user_id)
    
    buttons = []
    for day, status in overview:
        action = "close" if status == DayStatus.OPEN else "open"
        icon = "🟢" if status == DayStatus.OPEN else "✅" if status == DayStatus.COMPLETED else "🔒"
        buttons.append([InlineKeyboardButton(
            text=f"{icon} День {day}",
            callback_data=f"dev_toggle_day:{user_id}:{day}:{action}:{ret_code}"
        )])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад до профілю", callback_data=f"dev_user_profile_back:{user_id}:{ret_code}")])
    
    await _send_text_screen(
        callback,
        f"<b>Керування днями для {user.get('full_name', 'Користувача')}</b>\nНатисніть на день, щоб змінити його статус (відкрити/закрити).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_toggle_day_status(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        day = int(parts[2])
        action = parts[3]
        ret_code = parts[4] if len(parts) > 4 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка даних.", show_alert=True)
        return

    if action == "open":
        await open_days_for_user(user_id, [day])
    else: # close
        await close_days_for_user(user_id, [day])
    
    await callback.answer(f"День {day}: {'відкрито' if action == 'open' else 'закрито'}")
    # Refresh the menu
    await developer_days_manage_menu(callback, state, user_id=user_id, ret_code=ret_code)

async def developer_user_profile_back(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        ret_code = parts[2] if len(parts) > 2 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    await state.clear()
    if ret_code == "mgr_team" or ret_code.startswith("mgr_team_"):
        has_access, is_admin, is_territorial = await _check_access(callback)
        is_obs = await is_observer_user(callback.from_user.id)
        card_data = await _build_manager_card(user_id, is_admin, is_territorial, is_observer=is_obs, bot=callback.bot)
        if card_data:
            text, kb = card_data
            photo_input = await get_user_avatar_input(callback.bot, user_id)
            await _send_or_edit_card_photo(callback, photo_input, text, reply_markup=kb)
            return
    await _rebuild_user_profile_view(callback, user_id, state, ret_code=ret_code)
    try:
        await callback.answer()
    except Exception:
        pass

# --- Modify User ---

async def developer_user_modify_menu(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        ret_code = parts[2] if len(parts) > 2 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    await state.clear()
    user_details = await get_user_details(user_id) or {}
    current_status = user_details.get("status") or "Стажер"
    target_status = "Працівник" if current_status == "Стажер" else "Стажер"
    status_btn_text = f"🎓 Статус: {current_status} ➔ {target_status}"

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👤 Змінити ПІБ", callback_data=f"dev_change_fullname:{user_id}")],
        [InlineKeyboardButton(text="Змінити керівника", callback_data=f"dev_change_manager:{user_id}")],
        [InlineKeyboardButton(text="Змінити посаду", callback_data=f"dev_change_role:{user_id}")],
        [InlineKeyboardButton(text="Змінити місто", callback_data=f"dev_change_city:{user_id}")],
        [InlineKeyboardButton(text=status_btn_text, callback_data=f"dev_change_status:{user_id}:{ret_code}")],
        [InlineKeyboardButton(text="⬅️ Назад до профілю", callback_data=f"dev_user_profile_back:{user_id}:{ret_code}")]
    ])
    await _send_text_screen(callback, "✍️ <b>Що саме ви хочете змінити?</b>", reply_markup=kb)
    await callback.answer()


async def developer_toggle_user_status(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        ret_code = parts[2] if len(parts) > 2 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    user_details = await get_user_details(user_id)
    if not user_details:
        await callback.answer("Користувача не знайдено.", show_alert=True)
        return

    current_status = user_details.get("status") or "Стажер"
    new_status = "Працівник" if current_status == "Стажер" else "Стажер"

    await update_user_role(user_id, new_status, actor_id=callback.from_user.id)
    await callback.answer(f"✅ Статус оновлено: {new_status}", show_alert=True)

    updated_cb = callback.model_copy(update={"data": f"dev_user_modify:{user_id}:{ret_code}"})
    await developer_user_modify_menu(updated_cb, state)

async def developer_change_fullname_start(callback: CallbackQuery, state: FSMContext):
    try:
        user_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    await state.set_state(DeveloperStates.waiting_change_fullname)
    await state.update_data(user_id_to_modify=user_id)
    await _edit_or_answer(
        callback.message,
        "Введіть нове повне ПІБ користувача (Прізвище Ім'я По батькові):",
        reply_markup=_cancel_keyboard(f"dev_user_modify:{user_id}")
    )
    await callback.answer()

async def developer_process_change_fullname(message: Message, state: FSMContext):
    data = await state.get_data()
    user_id = data.get("user_id_to_modify")
    if not user_id:
        await message.answer("⚠️ Помилка стану: користувача не знайдено.")
        await state.clear()
        return

    raw_text = (message.text or "").strip()
    words = raw_text.split()
    if len(words) < 3:
        await message.answer(
            "❌ ПІБ має містити щонайменше 3 слова (Прізвище, Ім'я, По батькові).\n"
            "Спробуйте ще раз або натисніть «Скасувати»:",
            reply_markup=_cancel_keyboard(f"dev_user_modify:{user_id}")
        )
        return

    new_fullname = " ".join(words)
    user_details = await get_user_details(user_id)
    if not user_details:
        await message.answer("⚠️ Користувача не знайдено.")
        await state.clear()
        return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET full_name = ? WHERE user_id = ?",
            (new_fullname, user_id)
        )
        await db.commit()

    await state.clear()
    await message.answer(f"✅ ПІБ користувача успішно змінено на <b>{html.escape(new_fullname)}</b>!")

    try:
        report = await get_user_days_report(user_id)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Навчальні дні", callback_data=f"dev_days_manage:{user_id}"),
                InlineKeyboardButton(text="✍️ Змінити", callback_data=f"dev_user_modify:{user_id}")
            ],
            [
                InlineKeyboardButton(text="❌ Видалити", callback_data=f"dev_user_delete_confirm:{user_id}"),
                InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_menu")
            ]
        ])
        await message.answer(report, reply_markup=kb)
    except Exception as e:
        logger = get_logger()
        logger.error(f"Failed to display updated user profile after fullname change: {e}")

async def developer_change_manager_start(callback: CallbackQuery, state: FSMContext):
    try:
        user_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    await state.set_state(DeveloperStates.waiting_change_manager_id)
    await state.update_data(user_id_to_modify=user_id)
    await _edit_or_answer(callback.message, "Введіть новий ID керівника:", reply_markup=_cancel_keyboard(f"dev_user_modify:{user_id}"))
    await callback.answer()

async def developer_process_change_manager(message: Message, state: FSMContext):
    data = await state.get_data()
    user_id = data.get("user_id_to_modify")
    if not user_id:
        await message.answer("⚠️ Помилка стану: користувача не знайдено.")
        await state.clear()
        return

    try:
        new_manager_id = int(message.text.strip())
    except ValueError:
        await message.answer("❌ ID має бути числом. Спробуйте ще раз:")
        return

    # Check if manager exists
    manager = await get_manager_by_uid(new_manager_id)
    if not manager:
        await message.answer("⚠️ Керівника з таким ID не знайдено в базі керівників. Спробуйте ще раз:")
        return

    user_details = await get_user_details(user_id)
    if not user_details:
        await message.answer("⚠️ Користувача не знайдено.")
        await state.clear()
        return

    # Update manager_id directly without altering shop or logging added events
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET manager_id = ? WHERE user_id = ?",
            (new_manager_id, user_id)
        )
        await db.commit()

    await state.clear()
    await message.answer(f"✅ Керівника успішно змінено на <b>{manager.get('full_name', new_manager_id)}</b>!")
    
    try:
        report = await get_user_days_report(user_id)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="📅 Навчальні дні", callback_data=f"dev_days_manage:{user_id}"),
                InlineKeyboardButton(text="✍️ Змінити", callback_data=f"dev_user_modify:{user_id}")
            ],
            [
                InlineKeyboardButton(text="❌ Видалити", callback_data=f"dev_user_delete_confirm:{user_id}"),
                InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_users_menu")
            ]
        ])
        await message.answer(report, reply_markup=kb)
    except Exception as e:
        logger = get_logger()
        logger.error(f"Failed to display updated user profile: {e}")

async def developer_change_role_start(callback: CallbackQuery, state: FSMContext):
    try:
        user_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    positions = await get_all_positions()
    role_names = [p["name"] for p in positions] if positions else AVAILABLE_ROLES

    buttons = []
    for idx, role in enumerate(role_names):
        short_name = role[:25] + "..." if len(role) > 28 else role
        buttons.append([InlineKeyboardButton(text=short_name, callback_data=f"dev_set_role:{user_id}:{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_user_modify:{user_id}")])
    await _edit_or_answer(callback.message, "Оберіть нову посаду:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()

async def developer_process_change_role(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        role_idx = int(parts[2])
    except (ValueError, IndexError):
        await callback.answer("Помилка даних.", show_alert=True)
        return

    positions = await get_all_positions()
    role_names = [p["name"] for p in positions] if positions else AVAILABLE_ROLES

    if not (0 <= role_idx < len(role_names)):
        await callback.answer("Невідома посада.", show_alert=True)
        return

    new_role = role_names[role_idx]
    user_details = await get_user_details(user_id)
    if not user_details:
        await callback.answer("Користувача не знайдено.", show_alert=True)
        return

    # Update role and adapt training progress (Worker: all days open; Intern: restart from day 1)
    result = await change_user_role(user_id, new_role)
    if not result.get("success"):
        await callback.answer(f"❌ {result.get('error', 'Помилка зміни посади')}", show_alert=True)
        return

    is_worker = (result.get("status") == "Працівник")
    if is_worker:
        alert_text = (
            f"✅ Посаду для {user_details.get('full_name', '')} змінено на «{new_role}»!\n"
            f"Оскільки це Працівник, усі {result.get('total_days')} днів навчання відкрито для вільного доступу."
        )
    else:
        alert_text = (
            f"✅ Посаду для {user_details.get('full_name', '')} змінено на «{new_role}»!\n"
            f"Старий прогрес очищено. Навчання розпочато заново з 1-го дня нової програми."
        )

    await callback.answer(alert_text, show_alert=True)
    await _rebuild_user_profile_view(callback, user_id, state)

    # Сповіщення користувача
    try:
        bot = callback.bot
        if is_worker:
            user_notify = (
                f"ℹ️ <b>Вашу посаду було змінено на «{new_role}»!</b>\n\n"
                f"Усі матеріали нової посади ({result.get('total_days')} дн.) відкрито у вашому навчальному меню."
            )
        else:
            user_notify = (
                f"ℹ️ <b>Вашу посаду було змінено на «{new_role}»!</b>\n\n"
                f"Навчальну програму оновлено відповідно до нової посади. Навчання розпочато з 1-го дня. Успіхів!"
            )
        await bot.send_message(user_id, user_notify, parse_mode="HTML")
    except Exception:
        pass

async def developer_change_city_start(callback: CallbackQuery, state: FSMContext):
    try:
        user_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    cities_data = await get_all_cities()
    city_names = [c["name"] for c in cities_data] if cities_data else AVAILABLE_CITIES

    buttons = []
    for idx, city in enumerate(city_names):
        buttons.append([InlineKeyboardButton(text=city, callback_data=f"dev_set_city:{user_id}:{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_user_modify:{user_id}")])
    await _edit_or_answer(callback.message, "Оберіть нове місто:", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()

async def developer_process_change_city(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        city_idx = int(parts[2])
    except (ValueError, IndexError):
        await callback.answer("Помилка даних.", show_alert=True)
        return

    cities_data = await get_all_cities()
    city_names = [c["name"] for c in cities_data] if cities_data else AVAILABLE_CITIES

    if not (0 <= city_idx < len(city_names)):
        await callback.answer("Невідоме місто.", show_alert=True)
        return

    new_city = city_names[city_idx]
    user_details = await get_user_details(user_id)
    if not user_details:
        await callback.answer("Користувача не знайдено.", show_alert=True)
        return

    # Update city directly without erasing shop
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE users SET city = ? WHERE user_id = ?",
            (new_city, user_id)
        )
        await db.commit()

    await callback.answer(f"Місто змінено на {new_city}!", show_alert=True)
    await _rebuild_user_profile_view(callback, user_id, state)

# --- Promote User to Worker ---

async def developer_user_promote_prompt_handler(callback: CallbackQuery, state: FSMContext):
    """Показ вікна підтвердження перед переведенням стажера в статус Працівника."""
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        ret_code = parts[2] if len(parts) > 2 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    user = await get_user_details(user_id)
    if not user:
        await callback.answer("Користувача не знайдено.", show_alert=True)
        return

    name = user.get("full_name") or user.get("username") or f"ID {user_id}"
    text = (
        f"🎓 <b>Переведення у статус Працівника</b>\n\n"
        f"Ви дійсно бажаєте перевести стажера <b>{html.escape(name)}</b> у статус <b>Працівника</b>?\n\n"
        f"ℹ️ <i>Всі навчальні дні посади буде автоматично відкрито та зараховано як успішно пройдені. Співробітник отримає святкове повідомлення у боті.</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Так, перевести", callback_data=f"dev_u_promote_confirm:{user_id}:{ret_code}")],
        [InlineKeyboardButton(text="⬅️ Скасувати", callback_data=f"dev_user_profile_back:{user_id}:{ret_code}")]
    ])
    await _send_text_screen(callback, text, reply_markup=kb)
    await callback.answer()

async def developer_user_promote_confirm_handler(callback: CallbackQuery, state: FSMContext):
    """Підтвердження переведення стажера в статус Працівника з панелі адміністратора/розробника."""
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        ret_code = parts[2] if len(parts) > 2 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    user = await get_user_details(user_id)
    if not user:
        await callback.answer("Користувача не знайдено в системі.", show_alert=True)
        return

    from database.users import update_user_role
    await update_user_role(user_id, "Працівник", actor_id=callback.from_user.id)

    # Вітальне повідомлення стажеру
    try:
        congrats_text = (
            "🎉 <b>Вітаємо! Ви стали Працівником Bulka!</b>\n\n"
            "Ваш керівник підтвердив, що ви готові розпочати свій шлях у нашій команді.\n\n"
            "🍞 Ласкаво просимо до родини Bulka - тут починається ваша справжня кар'єра!\n\n"
            "<i>Бажаємо вам натхнення, зростання та яскравих успіхів!</i> 🌟"
        )
        await callback.bot.send_message(user_id, congrats_text, parse_mode="HTML")
    except Exception:
        pass

    await callback.answer("✅ Статус оновлено: Працівник", show_alert=False)
    await _rebuild_user_profile_view(callback, user_id, state, ret_code=ret_code)

# --- Delete User ---

async def developer_user_delete_confirm(callback: CallbackQuery, state: FSMContext):
    try:
        parts = callback.data.split(":")
        user_id = int(parts[1])
        ret_code = parts[2] if len(parts) > 2 else "menu"
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Так, видалити", callback_data=f"dev_user_delete_perform:{user_id}"),
            InlineKeyboardButton(text="❌ Ні, назад", callback_data=f"dev_user_profile_back:{user_id}:{ret_code}")
        ]
    ])
    await _send_text_screen(callback, f"Ви впевнені, що хочете видалити користувача <code>{user_id}</code>?", reply_markup=kb)
    await callback.answer()

async def developer_user_delete_perform(callback: CallbackQuery, state: FSMContext):
    try:
        user_id = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ID користувача.", show_alert=True)
        return

    await delete_user(user_id)
    await callback.answer(f"Користувача {user_id} видалено.", show_alert=True)
    await _edit_or_answer(callback.message, f"✅ Користувача <code>{user_id}</code> видалено.", reply_markup=await _get_users_menu_kb(callback.from_user.id))


# ==================== XLSX Reports ====================

def _subtract_months(dt: datetime, months: int) -> datetime:
    """Повертає дату, зсунуту на `months` місяців назад."""
    year = dt.year
    month = dt.month - months
    while month <= 0:
        month += 12
        year -= 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _report_range_start(now: datetime, months: int) -> datetime:
    # 1 місяць = поточний місяць з 1-го числа
    # 2+ місяці = з 1-го числа місяця, що був N-1 місяців тому
    anchor = _subtract_months(now, max(months - 1, 0))
    return anchor.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _period_label(months: int) -> str:
    mapping = {
        1: "Останній місяць",
        2: "Останні 2 місяці",
        3: "Останні 3 місяці",
        6: "Останні 6 місяців",
        12: "Останній рік",
    }
    return mapping.get(months, f"Останні {months} місяців")

async def developer_xlsx_menu(callback: CallbackQuery):
    """Меню формування XLSX звіту."""
    logger = get_logger()
    logger.debug(f"XLSX menu requested by user {callback.from_user.id}")
    
    try:
        await callback.answer()
    except Exception as e:
        logger.error(f"Failed to answer callback in developer_xlsx_menu: {e}", exc_info=True)
        
    if not await _ensure_developer(callback):
        logger.warning(f"User {callback.from_user.id} FAILED developer check for XLSX menu")
        return
    
    now = datetime.now(pytz.timezone(TIMEZONE))
    default_months = 1
    start_date = _report_range_start(now, default_months)
    text = (
        "📊 <b>Звітність у форматі XLSX</b>\n"
        "───────────────────\n"
        f"📅 Період за замовчуванням: <b>{_period_label(default_months)}</b>\n"
        f"   <b>{start_date.strftime('%d.%m.%Y')} — {now.strftime('%d.%m.%Y')}</b>\n\n"
        "Звіт містить наступні метрики по містах та магазинах:\n"
        "• Кількість нових стажерів\n"
        "• Кількість активних стажерів\n"
        "• Кількість відсіву (не завершили)\n"
        "• Частка запитів до керівників\n"
        "• Детальні списки ПІБ: додались / відсіялись / стали працівниками / відхилені\n"
        "───────────────────\n"
        "<i>💡 Оберіть період для формування звіту.</i>"
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📥 За останній місяць", callback_data="dev_xlsx_send_period:1")],
        [InlineKeyboardButton(text="📥 За 2 місяці", callback_data="dev_xlsx_send_period:2")],
        [InlineKeyboardButton(text="📥 За 3 місяці", callback_data="dev_xlsx_send_period:3")],
        [InlineKeyboardButton(text="📥 За пів року", callback_data="dev_xlsx_send_period:6")],
        [InlineKeyboardButton(text="📥 За рік", callback_data="dev_xlsx_send_period:12")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_analyt")],
    ])
    
    try:
        await _edit_or_answer(callback.message, text, reply_markup=kb)
    except Exception as e:
        logger.error(f"Failed to display XLSX menu: {e}", exc_info=True)
        try:
            await callback.message.answer(text, reply_markup=kb)
        except Exception as e2:
            logger.error(f"Fallback also failed: {e2}", exc_info=True)

async def developer_send_current_report(callback: CallbackQuery):
    """Генерує та надсилає поточний XLSX звіт."""
    await _developer_send_xlsx_report(callback, months=1)


async def developer_send_period_report(callback: CallbackQuery):
    """Генерує та надсилає XLSX звіт за обраний період."""
    try:
        months = int((callback.data or "").split(":")[1])
    except (IndexError, ValueError):
        months = 1
    await _developer_send_xlsx_report(callback, months=months)


async def _developer_send_xlsx_report(callback: CallbackQuery, months: int):
    """Спільна логіка генерації XLSX за обраний період."""
    logger = get_logger()
    logger.debug(f"XLSX report generation requested by user {callback.from_user.id}")
    
    if not await _ensure_developer(callback):
        return
    
    try:
        await callback.answer("⏳ Генерую звіт...", show_alert=False)
    except Exception as e:
        logger.error(f"Failed to answer callback in developer_send_current_report: {e}", exc_info=True)
    
    now = datetime.now(pytz.timezone(TIMEZONE))
    start_date = _report_range_start(now, months)
    
    try:
        logger.debug(f"Getting report data from {start_date} to {now}")
        data = await get_report_data(start_date, now)
        details = await get_report_details(start_date, now)
        has_details = any(details.get(k) for k in ("added", "dropped", "promoted", "rejected"))
        if not data and not has_details:
            await callback.message.answer("❌ За цей період ще немає даних для звіту.")
            logger.debug(f"No data for report for user {callback.from_user.id}")
            return
        
        logger.debug(f"Generating XLSX report with {len(data)} records")
        xlsx_file = generate_xlsx_report(data, start_date, now, details)
        
        filename = f"Bulka_Report_{months}m_{start_date.strftime('%Y%m%d')}_{now.strftime('%Y%m%d')}.xlsx"
        from aiogram.types import BufferedInputFile
        
        await callback.message.answer_document(
            document=BufferedInputFile(xlsx_file.getvalue(), filename=filename),
            caption=(
                f"📊 <b>{_period_label(months)}</b>\n"
                f"{start_date.strftime('%d.%m.%Y')} - {now.strftime('%d.%m.%Y')}"
            ),
        )
        logger.debug(f"Report sent to user {callback.from_user.id}")
    except Exception as e:
        logger.error(f"Помилка генерації або надсилання XLSX звіту: {e}", exc_info=True)
        try:
            await callback.message.answer("❌ Помилка при генерації звіту.")
        except Exception:
            pass

# ==================== Reminder History ====================

async def developer_reminder_history_menu(callback: CallbackQuery):
    """Displays the reminder history with pagination."""
    if not await _ensure_developer(callback):
        return
    
    page = 1
    if callback.data and callback.data.startswith("dev_reminder_history_page:"):
        try:
            page = max(1, int(callback.data.split(":")[-1]))
        except (ValueError, IndexError):
            page = 1

    per_page = 15
    total_count = await get_reminder_history_count()
    total_pages = max(1, math.ceil(total_count / per_page))
    page = min(page, total_pages)
    offset = (page - 1) * per_page

    logs = await get_reminder_history(limit=per_page, offset=offset)
    
    if not logs:
        await _edit_or_answer(
            callback.message,
            "📭 <b>Історія нагадувань порожня.</b>\n\nЩе не було надіслано жодного нагадування.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_analyt")]
            ])
        )
        await callback.answer()
        return

    lines = [
        f"📜 <b>Історія нагадувань</b> (стор. {page}/{total_pages}, всього: {total_count})",
        "───────────────────"
    ]
    
    for log in logs:
        sent_at = log['sent_at']
        intern_name = log['intern_name'] or f"ID {log['intern_id']}"
        source = log['source']
        sender_name = log['sender_name'] or (f"ID {log['sender_id']}" if log['sender_id'] else None)
        
        icon = "🤖"
        if source == "manager":
            icon = "👨‍🏫"
        elif source == "hr":
            icon = "👔"
            
        by_whom = ""
        if source == "auto":
            by_whom = "Автоматично"
        elif sender_name:
            by_whom = f"{sender_name}"
        else:
            by_whom = source.capitalize()
            
        # Екрануємо дані з БД
        e_intern_name = html.escape(intern_name)
        e_by_whom = html.escape(by_whom)
        
        lines.append(f"{icon} <b>{sent_at}</b> → {e_intern_name}")
        lines.append(f"   <i>Від: {e_by_whom}</i>")
        lines.append("───────────────")

    keyboard_rows = []
    
    # Пагінація
    if total_pages > 1:
        nav_row = []
        if page > 1:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_reminder_history_page:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page}/{total_pages}", callback_data="noop"))
        if page < total_pages:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_reminder_history_page:{page + 1}"))
        keyboard_rows.append(nav_row)

    keyboard_rows.append([InlineKeyboardButton(text="🔄 Оновити", callback_data=f"dev_reminder_history_page:{page}")])
    keyboard_rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_analyt")])

    kb = InlineKeyboardMarkup(inline_keyboard=keyboard_rows)
    await _edit_or_answer(callback.message, "\n".join(lines), reply_markup=kb)
    await callback.answer()


# ==================== Analytics ====================

async def developer_analytics_menu(callback: CallbackQuery):
    """Меню вибору аналітичних звітів."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📅 Щоденний дайджест", callback_data="dev_analytics_digest")],
        [InlineKeyboardButton(text="📉 Воронка відсіву", callback_data="dev_analytics_funnel")],
        [InlineKeyboardButton(text="🎓 Навчальний процес", callback_data="dev_training_menu")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_analyt")]
    ])
    
    await _edit_or_answer(
        callback.message,
        "📊 <b>Аналітика</b>\nОберіть тип звіту:",
        reply_markup=kb
    )
    await callback.answer()

async def developer_daily_digest(callback: CallbackQuery):
    """Показує статистику за останні 24 години."""
    if not await _ensure_developer(callback, allow_observer=True):
        return

    stats = await get_daily_stats()

    text = (
        "📅 <b>Щоденний дайджест (останні 24 год)</b>\n"
        "───────────────────\n"
        f"🆕 Нових стажерів: <b>{stats.get('new_users', 0)}</b>\n"
        f"🏃‍♂️ Активних стажерів: <b>{stats.get('active_users', 0)}</b>\n"
        f"👷‍♂️ Активних працівників: <b>{stats.get('active_workers', 0)}</b>\n"
        f"✅ Пройдено тестів/блоків: <b>{stats.get('completions', 0)}</b>\n"
        f"🎓 Переведено в працівники: <b>{stats.get('promoted', 0)}</b>\n"
        f"❌ Відсіялись / відхилені: <b>{stats.get('dropped', 0)}</b>\n"
        "───────────────────"
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Оновити", callback_data="dev_analytics_digest")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_analytics_menu")]
    ])
    
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()

async def developer_dropout_report(callback: CallbackQuery):
    """Показує воронку відсіву користувачів."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
        
    data = await get_dropout_funnel(active_days=3)
    
    # 1. Секція для АКТИВНИХ
    active_total = data['active_users']
    active_dist = data['active_distribution']
    
    lines = [
        "📉 <b>Воронка відсіву (АКТИВНІ до 3 дн)</b>",
        f"Активних стажерів: <b>{active_total}</b>",
        ""
    ]
    
    if active_total > 0:
        for day in range(1, DAYS_TOTAL + 1):
            count = active_dist.get(day, 0)
            percent = (count / active_total * 100)
            bar = "█" * int(percent / 5)
            lines.append(f"День {day}: <b>{count}</b> ({percent:.1f}%)")
            lines.append(f"<code>{bar}</code>")
    else:
        lines.append("<i>Немає активних стажерів за останні 3 дні.</i>")

    lines.append("\n" + "─" * 15 + "\n")

    # 2. Секція для ВСІХ
    total_count = data['total_users']
    total_dist = data['total_distribution']
    
    lines.append("📊 <b>Загальна статистика (стажери в процесі)</b>")
    lines.append(f"Всього у процесі: <b>{total_count}</b>\n")
    
    if total_count > 0:
        for day in range(1, DAYS_TOTAL + 1):
            count = total_dist.get(day, 0)
            percent = (count / total_count * 100)
            bar = "░" * int(percent / 5)
            lines.append(f"День {day}: <b>{count}</b> ({percent:.1f}%)")
            lines.append(f"<code>{bar}</code>")
    
    footer = "* Секція 'Активні' не враховує тих, хто не заходив у бот ≥ 3 дні."
    lines.append(f"\n<i>{html.escape(footer)}</i>")
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Оновити", callback_data="dev_analytics_funnel")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_analytics_menu")]
    ])
    
    await _edit_or_answer(callback.message, "\n".join(lines), reply_markup=kb)
    await callback.answer()


def _range_days_from_token(token: str) -> Optional[int]:
    if token == "7":
        return 7
    if token == "30":
        return 30
    return None


def _safe_name(row: dict) -> str:
    return row.get("full_name") or (f"@{row.get('username')}" if row.get("username") else f"ID {row.get('user_id')}")

async def _resolve_training_added_city(city_token: str) -> Optional[str]:
    if city_token == "all":
        return None
    try:
        city_idx = int(city_token)
    except ValueError:
        return None
    cities = await get_training_added_cities()
    if 0 <= city_idx < len(cities):
        return cities[city_idx]
    return None


async def developer_training_menu(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🆕 Додані стажери", callback_data="dev_training_added:all")],
        [InlineKeyboardButton(text="😴 Залишили навчання", callback_data="dev_training_left")],
        [InlineKeyboardButton(text="👷 Стали працівниками", callback_data="dev_training_promoted:all")],
        [InlineKeyboardButton(text="❌ Відхилені стажери", callback_data="dev_training_rejected:all")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_analytics_menu")],
    ])
    await _edit_or_answer(callback.message, "🎓 <b>Навчальний процес</b>\nОберіть розділ:", reply_markup=kb)
    await callback.answer()


async def _render_training_added(
    callback: CallbackQuery,
    range_token: str,
    city: Optional[str] = None,
    city_idx: Optional[int] = None,
    page: int = 0,
):
    range_days = _range_days_from_token(range_token)
    rows = await get_training_added_interns(range_days=range_days, city=city)
    filter_label = {"7": "останні 7 дн.", "30": "останні 30 дн.", "all": "весь час"}.get(range_token, "весь час")
    city_label = f" | Місто: <b>{html.escape(city)}</b>" if city else ""

    items_per_page = 20
    pages_total = max((len(rows) + items_per_page - 1) // items_per_page, 1)
    curr_page = max(0, min(page, pages_total - 1))
    start = curr_page * items_per_page
    end = start + items_per_page
    page_rows = rows[start:end]

    lines = [
        f"🆕 <b>Додані стажери</b> ({filter_label}){city_label}",
        f"Всього: <b>{len(rows)}</b> | Стор. <b>{curr_page + 1}/{pages_total}</b>",
        "",
    ]
    for idx, row in enumerate(page_rows, start=start + 1):
        name = html.escape(_safe_name(row))
        city_v = html.escape(row.get("city") or "—")
        role_v = html.escape(row.get("role") or "—")
        lines.append(f"{idx}. {name} — {city_v} | {role_v} | {row.get('event_at')}")

    city_param = str(city_idx) if city_idx is not None else "all"

    kb_rows = []
    if pages_total > 1:
        nav_row = []
        if curr_page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_training_added_page:{range_token}:{city_param}:{curr_page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {curr_page + 1}/{pages_total}", callback_data="ignore"))
        if curr_page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_training_added_page:{range_token}:{city_param}:{curr_page + 1}"))
        kb_rows.append(nav_row)

    kb_rows.append([
        InlineKeyboardButton(text="7 дн", callback_data=f"dev_training_added:7:{city_param}"),
        InlineKeyboardButton(text="30 дн", callback_data=f"dev_training_added:30:{city_param}"),
        InlineKeyboardButton(text="Весь час", callback_data=f"dev_training_added:all:{city_param}"),
    ])
    kb_rows.append([InlineKeyboardButton(text="🏙️ За містом", callback_data=f"dev_training_added_city_menu:{range_token}")])

    is_obs = await is_observer_user(callback.from_user.id)
    if not is_obs:
        kb_rows.append([
            InlineKeyboardButton(
                text="📥 Вивантажити",
                callback_data=f"dev_training_added_export:{range_token}:{city_param}",
            )
        ])
        kb_rows.append([
            InlineKeyboardButton(
                text="🧹 Очистити",
                callback_data=f"dev_training_added_clear_ask:{range_token}:{city_param}",
            )
        ])
    kb_rows.append([InlineKeyboardButton(text="⬅️ Навчальний процес", callback_data="dev_training_menu")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await _edit_or_answer(callback.message, "\n".join(lines), reply_markup=kb)


async def developer_training_added(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    city_token = parts[2] if len(parts) > 2 else "all"
    city = None
    city_idx = None
    if city_token != "all":
        try:
            city_idx = int(city_token)
            cities = await get_training_added_cities()
            if 0 <= city_idx < len(cities):
                city = cities[city_idx]
            else:
                city_idx = None
        except ValueError:
            pass
    await _render_training_added(callback, token, city=city, city_idx=city_idx, page=0)
    await callback.answer()


async def developer_training_added_page(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    if len(parts) < 4:
        await callback.answer("Некоректна сторінка.", show_alert=True)
        return
    token = parts[1]
    city_token = parts[2]
    try:
        page = int(parts[3])
    except ValueError:
        await callback.answer("Некоректна сторінка.", show_alert=True)
        return

    city = None
    city_idx = None
    if city_token != "all":
        try:
            city_idx = int(city_token)
            cities = await get_training_added_cities()
            if 0 <= city_idx < len(cities):
                city = cities[city_idx]
            else:
                city_idx = None
        except ValueError:
            pass

    await _render_training_added(callback, token, city=city, city_idx=city_idx, page=page)
    await callback.answer()


async def developer_training_added_city_menu(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    cities = await get_training_added_cities()
    if not cities:
        await callback.answer("У подіях немає міст для фільтра.", show_alert=True)
        return

    rows = [[InlineKeyboardButton(text=city, callback_data=f"dev_training_added_city:{token}:{idx}")] for idx, city in enumerate(cities)]
    rows.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_training_added:{token}:all")])
    await _edit_or_answer(
        callback.message,
        "🏙️ <b>Фільтр доданих стажерів за містом</b>\nОберіть місто:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


async def developer_training_added_city(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    if len(parts) < 4:
        await callback.answer("Некоректний фільтр.", show_alert=True)
        return
    token = parts[2]
    try:
        city_idx = int(parts[3])
    except ValueError:
        await callback.answer("Некоректне місто.", show_alert=True)
        return

    cities = await get_training_added_cities()
    if city_idx < 0 or city_idx >= len(cities):
        await callback.answer("Місто не знайдено.", show_alert=True)
        return

    await _render_training_added(callback, token, city=cities[city_idx], city_idx=city_idx, page=0)
    await callback.answer()


async def developer_training_added_export(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    city_token = parts[2] if len(parts) > 2 else "all"

    city: Optional[str] = None
    if city_token != "all":
        try:
            city_idx = int(city_token)
            cities = await get_training_added_cities()
            if 0 <= city_idx < len(cities):
                city = cities[city_idx]
        except ValueError:
            city = None

    rows = await get_training_added_interns(range_days=_range_days_from_token(token), city=city)
    await _export_training_events_xlsx(callback, rows, "Додані_стажери.xlsx", "Додані стажери")
    await callback.answer()


async def developer_training_added_clear_ask(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    city_token = parts[2] if len(parts) > 2 else "all"
    city = await _resolve_training_added_city(city_token)
    filter_label = {"7": "останні 7 дн.", "30": "останні 30 дн.", "all": "весь час"}.get(token, "весь час")
    city_label = f"\n🏙️ Місто: <b>{html.escape(city)}</b>" if city else ""

    text = (
        "🧹 <b>Підтвердження очищення</b>\n\n"
        "Ви дійсно хочете очистити записи в розділі <b>Додані стажери</b> за цим фільтром?\n"
        f"📅 Період: <b>{filter_label}</b>{city_label}\n\n"
        "Після очищення ці записи не будуть відображатися у звіті."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(
                text="✅ Так, очистити",
                callback_data=f"dev_training_added_clear_confirm:{token}:{city_token}",
            ),
            InlineKeyboardButton(
                text="❌ Скасувати",
                callback_data=f"dev_training_added_clear_cancel:{token}:{city_token}",
            ),
        ]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()


async def developer_training_added_clear_cancel(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    city_token = parts[2] if len(parts) > 2 else "all"
    city = await _resolve_training_added_city(city_token)
    city_idx = int(city_token) if city_token != "all" and city_token.isdigit() else None
    await _render_training_added(callback, token, city=city, city_idx=city_idx, page=0)
    await callback.answer("Скасовано")


async def developer_training_added_clear_confirm(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    city_token = parts[2] if len(parts) > 2 else "all"
    city = await _resolve_training_added_city(city_token)

    deleted_count = await clear_training_added_interns(
        range_days=_range_days_from_token(token),
        city=city,
    )
    city_idx = int(city_token) if city_token != "all" and city_token.isdigit() else None
    await _render_training_added(callback, token, city=city, city_idx=city_idx, page=0)
    await callback.answer(f"Очищено: {deleted_count}", show_alert=True)


async def _render_training_left(callback: CallbackQuery, page: int = 0):
    rows = await get_training_left_inactive(days=3)
    items_per_page = 20
    pages_total = max((len(rows) + items_per_page - 1) // items_per_page, 1)
    curr_page = max(0, min(page, pages_total - 1))
    start = curr_page * items_per_page
    end = start + items_per_page
    page_rows = rows[start:end]

    lines = [
        "😴 <b>Залишили навчання</b> (неактивні ≥ 3 днів)",
        f"Всього: <b>{len(rows)}</b> | Стор. <b>{curr_page + 1}/{pages_total}</b>",
        "",
    ]
    for idx, row in enumerate(page_rows, start=start + 1):
        name = html.escape(_safe_name(row))
        shop = html.escape((row.get("shop") or "—").split(" ")[0])
        if row.get("deleted"):
            lines.append(
                f"{idx}. {name} — неактивний з <b>{row.get('inactive_since') or '—'}</b> | "
                f"магазин: <b>{shop}</b> | статус: <b>Видалено</b> ({row.get('deleted_at') or '—'})"
            )
        else:
            lines.append(
                f"{idx}. {name} — неактивний з <b>{row.get('inactive_since') or '—'}</b> | "
                f"магазин: <b>{shop}</b> | статус: <b>Неактивний</b>"
            )

    kb_rows = []
    if pages_total > 1:
        nav_row = []
        if curr_page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_training_left_page:{curr_page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {curr_page + 1}/{pages_total}", callback_data="ignore"))
        if curr_page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_training_left_page:{curr_page + 1}"))
        kb_rows.append(nav_row)

    kb_rows.append([InlineKeyboardButton(text="🔄 Оновити", callback_data="dev_training_left")])
    kb_rows.append([InlineKeyboardButton(text="⬅️ Навчальний процес", callback_data="dev_training_menu")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await _edit_or_answer(callback.message, "\n".join(lines), reply_markup=kb)


async def developer_training_left(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    await _render_training_left(callback, page=0)
    await callback.answer()


async def developer_training_left_page(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    page = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    await _render_training_left(callback, page=page)
    await callback.answer()


async def _render_training_promoted(callback: CallbackQuery, token: str, page: int = 0):
    rows = await get_training_promoted(range_days=_range_days_from_token(token))
    filter_label = {"7": "останні 7 дн.", "30": "останні 30 дн.", "all": "весь час"}.get(token, "весь час")
    items_per_page = 20
    pages_total = max((len(rows) + items_per_page - 1) // items_per_page, 1)
    curr_page = max(0, min(page, pages_total - 1))
    start = curr_page * items_per_page
    end = start + items_per_page
    page_rows = rows[start:end]

    lines = [
        f"👷 <b>Стали працівниками</b> ({filter_label})",
        f"Всього: <b>{len(rows)}</b> | Стор. <b>{curr_page + 1}/{pages_total}</b>",
        "",
    ]
    for idx, row in enumerate(page_rows, start=start + 1):
        name = html.escape(_safe_name(row))
        role_v = html.escape(row.get("role") or "—")
        lines.append(f"{idx}. {name} — {role_v} | {row.get('event_at')}")

    kb_rows = []
    if pages_total > 1:
        nav_row = []
        if curr_page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_training_promoted_page:{token}:{curr_page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {curr_page + 1}/{pages_total}", callback_data="ignore"))
        if curr_page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_training_promoted_page:{token}:{curr_page + 1}"))
        kb_rows.append(nav_row)
    
    is_obs = await is_observer_user(callback.from_user.id)
    kb_rows.append([
        InlineKeyboardButton(text="7 дн", callback_data="dev_training_promoted:7"),
        InlineKeyboardButton(text="30 дн", callback_data="dev_training_promoted:30"),
        InlineKeyboardButton(text="Весь час", callback_data="dev_training_promoted:all"),
    ])
    if not is_obs:
        kb_rows.append([InlineKeyboardButton(text="📥 Вивантажити", callback_data=f"dev_training_promoted_export:{token}")])
    kb_rows.append([InlineKeyboardButton(text="⬅️ Навчальний процес", callback_data="dev_training_menu")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await _edit_or_answer(callback.message, "\n".join(lines), reply_markup=kb)


async def developer_training_promoted(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    await _render_training_promoted(callback, token, page=0)
    await callback.answer()

async def developer_training_promoted_page(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    if len(parts) < 3:
        await callback.answer("Некоректна сторінка.", show_alert=True)
        return
    token = parts[1]
    try:
        page = int(parts[2])
    except ValueError:
        await callback.answer("Некоректна сторінка.", show_alert=True)
        return
    await _render_training_promoted(callback, token, page=page)
    await callback.answer()


async def _render_training_rejected(callback: CallbackQuery, token: str, page: int = 0):
    rows = await get_training_rejected(range_days=_range_days_from_token(token))
    filter_label = {"7": "останні 7 дн.", "30": "останні 30 дн.", "all": "весь час"}.get(token, "весь час")
    items_per_page = 20
    pages_total = max((len(rows) + items_per_page - 1) // items_per_page, 1)
    curr_page = max(0, min(page, pages_total - 1))
    start = curr_page * items_per_page
    end = start + items_per_page
    page_rows = rows[start:end]

    lines = [
        f"❌ <b>Відхилені стажери</b> ({filter_label})",
        f"Всього: <b>{len(rows)}</b> | Стор. <b>{curr_page + 1}/{pages_total}</b>",
        "",
    ]
    for idx, row in enumerate(page_rows, start=start + 1):
        name = html.escape(_safe_name(row))
        lines.append(f"{idx}. {name} — дата відхилення: <b>{row.get('event_at') or '—'}</b>")

    kb_rows = []
    if pages_total > 1:
        nav_row = []
        if curr_page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_training_rejected_page:{token}:{curr_page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {curr_page + 1}/{pages_total}", callback_data="ignore"))
        if curr_page < pages_total - 1:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_training_rejected_page:{token}:{curr_page + 1}"))
        kb_rows.append(nav_row)

    is_obs = await is_observer_user(callback.from_user.id)
    kb_rows.append([
        InlineKeyboardButton(text="7 дн", callback_data="dev_training_rejected:7"),
        InlineKeyboardButton(text="30 дн", callback_data="dev_training_rejected:30"),
        InlineKeyboardButton(text="Весь час", callback_data="dev_training_rejected:all"),
    ])
    if not is_obs:
        kb_rows.append([InlineKeyboardButton(text="📥 Вивантажити", callback_data=f"dev_training_rejected_export:{token}")])
    kb_rows.append([InlineKeyboardButton(text="⬅️ Навчальний процес", callback_data="dev_training_menu")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await _edit_or_answer(callback.message, "\n".join(lines), reply_markup=kb)


async def developer_training_rejected(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    await _render_training_rejected(callback, token, page=0)
    await callback.answer()


async def developer_training_rejected_page(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = (callback.data or "").split(":")
    if len(parts) < 3:
        await callback.answer("Некоректна сторінка.", show_alert=True)
        return
    token = parts[1]
    try:
        page = int(parts[2])
    except ValueError:
        await callback.answer("Некоректна сторінка.", show_alert=True)
        return
    await _render_training_rejected(callback, token, page=page)
    await callback.answer()


async def _export_training_events_xlsx(callback: CallbackQuery, rows: list[dict], filename: str, title: str):
    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from aiogram.types import BufferedInputFile

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title

    headers = ["Дата", "ПІБ", "Username", "Місто", "Посада", "Керівник ID", "Telegram ID"]
    for idx, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=idx, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill(fill_type="solid", fgColor="305496")
        c.alignment = Alignment(horizontal="center")

    for row_idx, row in enumerate(rows, start=2):
        ws.cell(row=row_idx, column=1, value=row.get("event_at"))
        ws.cell(row=row_idx, column=2, value=row.get("full_name") or "—")
        ws.cell(row=row_idx, column=3, value=row.get("username") or "—")
        ws.cell(row=row_idx, column=4, value=row.get("city") or "—")
        ws.cell(row=row_idx, column=5, value=row.get("role") or "—")
        ws.cell(row=row_idx, column=6, value=row.get("manager_id") or "—")
        ws.cell(row=row_idx, column=7, value=row.get("user_id") or "—")

    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 35
    ws.column_dimensions["C"].width = 20
    ws.column_dimensions["D"].width = 15
    ws.column_dimensions["E"].width = 25
    ws.column_dimensions["F"].width = 14
    ws.column_dimensions["G"].width = 14

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    await callback.message.answer_document(
        document=BufferedInputFile(buf.getvalue(), filename=filename),
        caption=f"📥 <b>Вивантаження</b> — {len(rows)} записів",
        parse_mode="HTML",
    )


async def developer_training_promoted_export(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    rows = await get_training_promoted(range_days=_range_days_from_token(token))
    await _export_training_events_xlsx(callback, rows, "Стали_працівниками.xlsx", "Стали працівниками")
    await callback.answer("Файл готовий ✅")


async def developer_training_rejected_export(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    parts = (callback.data or "").split(":")
    token = parts[1] if len(parts) > 1 else "all"
    rows = await get_training_rejected(range_days=_range_days_from_token(token))
    await _export_training_events_xlsx(callback, rows, "Відхилені_стажери.xlsx", "Відхилені стажери")
    await callback.answer("Файл готовий ✅")



# ==============================================================================
# УПРАВЛІННЯ ПОСАДАМИ
# ==============================================================================

def _positions_keyboard(positions: list, page: int = 1, is_observer: bool = False) -> InlineKeyboardMarkup:
    items_per_page = 6
    total_pages = (len(positions) - 1) // items_per_page + 1
    start_idx = (page - 1) * items_per_page
    end_idx = start_idx + items_per_page
    current_positions = positions[start_idx:end_idx]

    buttons = []
    for pos in current_positions:
        buttons.append([InlineKeyboardButton(text=f"👔 {pos['name']}", callback_data=f"dev_pos_view:{pos['id']}")])
    
    # Пагінація
    nav_row = []
    if page > 1:
        nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_positions_page:{page-1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {page}/{total_pages or 1}", callback_data="ignore"))
    if page < total_pages:
        nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_positions_page:{page+1}"))
    if nav_row:
        buttons.append(nav_row)

    if not is_observer:
        buttons.append([InlineKeyboardButton(text="➕ Додати посаду", callback_data="dev_pos_add")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_main_other")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def dev_positions_menu(callback: CallbackQuery):
    positions = await get_all_positions()
    is_obs = await is_observer_user(callback.from_user.id)
    await _edit_or_answer(
        callback.message,
        "👔 <b>Управління посадами</b>\n" + ("Список доступних посад:" if is_obs else "Оберіть посаду для редагування або додайте нову:"),
        reply_markup=_positions_keyboard(positions, 1, is_observer=is_obs)
    )
    await callback.answer()


async def dev_positions_page(callback: CallbackQuery):
    page = int(callback.data.split(":")[1])
    positions = await get_all_positions()
    is_obs = await is_observer_user(callback.from_user.id)
    await _edit_or_answer(
        callback.message,
        "👔 <b>Управління посадами</b>\n" + ("Список доступних посад:" if is_obs else "Оберіть посаду для редагування або додайте нову:"),
        reply_markup=_positions_keyboard(positions, page, is_observer=is_obs)
    )
    await callback.answer()


async def dev_pos_add_start(callback: CallbackQuery, state: FSMContext):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    await _edit_or_answer(
        callback.message,
        "Введіть назву нової посади:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Скасувати", callback_data="dev_positions_menu")]])
    )
    await state.set_state(DeveloperStates.waiting_add_position_name)
    await callback.answer()


async def dev_pos_add_name(message: Message, state: FSMContext):
    name = message.text.strip()
    await state.update_data(pos_name=name)
    await message.answer(
        f"Посада: <b>{name}</b>\nВведіть кількість днів навчання (за замовчуванням 5):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Залишити 5", callback_data="dev_pos_add_days:5")],
            [InlineKeyboardButton(text="Скасувати", callback_data="dev_positions_menu")]
        ])
    )
    await state.set_state(DeveloperStates.waiting_add_position_days)


async def _dev_pos_prompt_type(message_or_callback, state: FSMContext, pos_name: str, days: int):
    await state.update_data(pos_days=days)
    buttons = [
        [
            InlineKeyboardButton(text="🏪 ТЗ", callback_data="dev_pos_add_type:ТЗ"),
            InlineKeyboardButton(text="🍞 ВВ", callback_data="dev_pos_add_type:ВВ"),
        ],
        [
            InlineKeyboardButton(text="📦 РЦ", callback_data="dev_pos_add_type:РЦ"),
            InlineKeyboardButton(text="🏢 ОФІС", callback_data="dev_pos_add_type:ОФІС"),
        ],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data="dev_positions_menu")]
    ]
    text = (
        f"Посада: <b>{pos_name}</b> ({days} днів)\n\n"
        f"Оберіть тип посади:"
    )
    if isinstance(message_or_callback, CallbackQuery):
        await _edit_or_answer(message_or_callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    else:
        await message_or_callback.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await state.set_state(DeveloperStates.waiting_add_position_type)


async def dev_pos_add_days_text(message: Message, state: FSMContext):
    data = await state.get_data()
    pos_name = data.get('pos_name')
    if not pos_name:
        await state.clear()
        return
        
    try:
        days = int(message.text.strip())
        if days < 1:
            await message.answer("Кількість днів повинна бути не менше 1.")
            return
        await _dev_pos_prompt_type(message, state, pos_name, days)
    except ValueError:
        await message.answer("Будь ласка, введіть числове значення кількості днів.")


async def dev_pos_add_days_callback(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    pos_name = data.get('pos_name')
    if not pos_name:
        await state.clear()
        return
        
    days = int(callback.data.split(":")[1])
    await _dev_pos_prompt_type(callback, state, pos_name, days)
    await callback.answer()


async def dev_pos_add_type_callback(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    pos_name = data.get('pos_name')
    days = data.get('pos_days', 5)
    if not pos_name:
        await state.clear()
        return
        await callback.answer("Дані сесії застаріли.", show_alert=True)
        return

    t_type = callback.data.split(":")[1]
    type_label = POSITION_TYPES.get(t_type, t_type)
    
    success = await add_position(pos_name, days, territorial_type=t_type)
    if success:
        await _edit_or_answer(
            callback.message,
            f"✅ Посаду <b>{pos_name}</b> ({days} днів, {type_label}) успішно додано!"
        )
    else:
        await _edit_or_answer(
            callback.message,
            f"❌ Помилка: посада <b>{pos_name}</b> вже існує або виникла інша помилка."
        )
    await state.clear()
    
    positions = await get_all_positions()
    await callback.message.answer(
        "👔 <b>Управління посадами</b>",
        reply_markup=_positions_keyboard(positions, 1)
    )
    await callback.answer()


async def dev_pos_view(callback: CallbackQuery):
    pos_id = int(callback.data.split(":")[1])
    pos = await get_position_by_id(pos_id)
    if not pos:
        await callback.answer("Посаду не знайдено!", show_alert=True)
        return
        
    stats = await get_position_stats(pos['name'])
    t_type = pos.get('territorial_type', 'ТЗ')
    type_label = POSITION_TYPES.get(t_type, t_type)
    
    text = (
        f"👔 <b>Посада:</b> {pos['name']}\n"
        f"🏷 <b>Тип:</b> {type_label}\n"
        f"📅 <b>Днів навчання:</b> {pos['days_count']}\n\n"
        f"📊 <b>Статистика:</b>\n"
        f"• Працівників: {stats['workers_count']}\n"
        f"• Стажерів: {stats['interns_count']}\n"
        f"• Всього: {stats['total']}"
    )
    
    if await is_observer_user(callback.from_user.id):
        buttons = [
            [InlineKeyboardButton(text="🔙 До списку посад", callback_data="dev_positions_menu")]
        ]
    else:
        from database.hr import is_developer_user
        is_admin = await is_developer_user(callback.from_user.id)
        buttons = [
            [InlineKeyboardButton(text="✏️ Змінити назву", callback_data=f"dev_pos_edit_name:{pos_id}")],
        ]
        if pos['name'] != 'Керівник' or is_admin:
            buttons.append([InlineKeyboardButton(text="✏️ Змінити кількість днів", callback_data=f"dev_pos_edit_days:{pos_id}")])
        buttons.extend([
            [InlineKeyboardButton(text="🏷 Змінити тип", callback_data=f"dev_pos_type_menu:{pos_id}")],
            [InlineKeyboardButton(text="🗑 Видалити посаду", callback_data=f"dev_pos_delete:{pos_id}")],
            [InlineKeyboardButton(text="🔙 До списку посад", callback_data="dev_positions_menu")]
        ])
    
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_pos_type_menu(callback: CallbackQuery):
    """Відображає підменю вибору нового типу посади (сітка 2х2)."""
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return

    pos_id = int(callback.data.split(":")[1])
    pos = await get_position_by_id(pos_id)
    if not pos:
        await callback.answer("Посаду не знайдено!", show_alert=True)
        return

    current_type = pos.get('territorial_type', 'ТЗ')

    def make_btn(code: str) -> InlineKeyboardButton:
        lbl = POSITION_TYPES.get(code, code)
        if code == current_type:
            return InlineKeyboardButton(text=f"{lbl} ✅", callback_data="ignore")
        return InlineKeyboardButton(text=lbl, callback_data=f"dev_pos_set_type:{pos_id}:{code}")

    buttons = [
        [make_btn("ТЗ"), make_btn("ВВ")],
        [make_btn("РЦ"), make_btn("ОФІС")],
        [InlineKeyboardButton(text="🔙 Назад до посади", callback_data=f"dev_pos_view:{pos_id}")]
    ]

    text = (
        f"👔 Посада: <b>{pos['name']}</b>\n"
        f"🏷 Поточний тип: <b>{POSITION_TYPES.get(current_type, current_type)}</b>\n\n"
        f"Оберіть новий тип посади:"
    )
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_pos_set_type(callback: CallbackQuery):
    """Встановлює обраний тип посади та повертає в картку посади."""
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return

    parts = callback.data.split(":")
    pos_id = int(parts[1])
    new_type = parts[2]

    success = await update_position_type(pos_id, new_type)
    if not success:
        await callback.answer("❌ Помилка зміни типу", show_alert=True)
        return

    type_label = POSITION_TYPES.get(new_type, new_type)
    await callback.answer(f"✅ Тип змінено на {type_label}")
    callback = callback.model_copy(update={"data": f"dev_pos_view:{pos_id}"})
    await dev_pos_view(callback)


async def dev_pos_toggle_type(callback: CallbackQuery):
    """Перемикає тип посади (legacy fallback)."""
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    parts = callback.data.split(":")
    pos_id = int(parts[1])
    new_type = parts[2]
    
    success = await update_position_type(pos_id, new_type)
    if not success:
        await callback.answer("❌ Помилка зміни типу", show_alert=True)
        return
    
    type_label = POSITION_TYPES.get(new_type, new_type)
    await callback.answer(f"✅ Тип змінено на {type_label}")
    callback = callback.model_copy(update={"data": f"dev_pos_view:{pos_id}"})
    await dev_pos_view(callback)


async def dev_pos_delete(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    pos_id = int(callback.data.split(":")[1])
    pos = await get_position_by_id(pos_id)
    if not pos:
        await callback.answer("Посаду не знайдено!", show_alert=True)
        return

    # Перевіряємо прив'язаних користувачів
    stats = await get_position_stats(pos['name'])
    total_users = stats.get('total', 0)
    if total_users > 0:
        await callback.answer(
            f"⚠️ Неможливо видалити посаду «{pos['name']}»!\n"
            f"За нею закріплено {total_users} користувачів.\n"
            f"Спочатку переведіть або видаліть користувачів.",
            show_alert=True
        )
        return

    await _edit_or_answer(
        callback.message,
        f"❗️ Ви впевнені, що хочете видалити посаду <b>{pos['name']}</b>?\n\n"
        f"⚠️ <i>Усі навчальні матеріали для цієї посади також буде безповоротно видалено!</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="❌ Ні, скасувати", callback_data=f"dev_pos_view:{pos_id}"),
                InlineKeyboardButton(text="🗑 Так, видалити", callback_data=f"dev_pos_delete_confirm:{pos_id}")
            ]
        ])
    )
    await callback.answer()


async def dev_pos_delete_confirm(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    pos_id = int(callback.data.split(":")[1])
    success, msg = await delete_position(pos_id)
    if success:
        await callback.answer(f"✅ {msg}", show_alert=True)
    else:
        await callback.answer(f"❌ {msg}", show_alert=True)

    positions = await get_all_positions()
    await _edit_or_answer(
        callback.message,
        "👔 <b>Управління посадами</b>",
        reply_markup=_positions_keyboard(positions, 1)
    )


async def dev_pos_edit_name_start(callback: CallbackQuery, state: FSMContext):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    pos_id = int(callback.data.split(":")[1])
    pos = await get_position_by_id(pos_id)
    
    await _edit_or_answer(
        callback.message,
        f"Введіть нову назву для посади <b>{pos['name']}</b>:\n\n"
        f"⚠️ <i>Увага: зміна назви автоматично оновить всіх користувачів, матеріали та історію!</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Скасувати", callback_data=f"dev_pos_view:{pos_id}")]])
    )
    await state.update_data(edit_pos_id=pos_id)
    await state.set_state(DeveloperStates.waiting_edit_position_name)
    await callback.answer()


async def dev_pos_edit_name_process(message: Message, state: FSMContext):
    data = await state.get_data()
    pos_id = data.get('edit_pos_id')
    new_name = message.text.strip()
    
    success = await update_position_name(pos_id, new_name)
    if success:
        await message.answer(f"✅ Назву посади змінено на <b>{new_name}</b>, зв'язані сутності оновлено.")
    else:
        await message.answer("❌ Помилка: можливо посада з такою назвою вже існує.")
        
    await state.clear()
    pos = await get_position_by_id(pos_id)
    
    # Повертаємось до перегляду
    stats = await get_position_stats(pos['name'])
    text = (
        f"👔 <b>Посада:</b> {pos['name']}\n"
        f"📅 <b>Днів навчання:</b> {pos['days_count']}\n\n"
        f"📊 <b>Статистика:</b>\n"
        f"• Працівників: {stats['workers_count']}\n"
        f"• Стажерів: {stats['interns_count']}\n"
        f"• Всього: {stats['total']}"
    )
    buttons = [
        [InlineKeyboardButton(text="✏️ Змінити назву", callback_data=f"dev_pos_edit_name:{pos_id}")],
        [InlineKeyboardButton(text="✏️ Змінити кількість днів", callback_data=f"dev_pos_edit_days:{pos_id}")],
        [InlineKeyboardButton(text="🔙 До списку посад", callback_data="dev_positions_menu")]
    ]
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


async def dev_pos_edit_days_start(callback: CallbackQuery, state: FSMContext):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    pos_id = int(callback.data.split(":")[1])
    pos = await get_position_by_id(pos_id)
    if not pos:
        await callback.answer("Посаду не знайдено!", show_alert=True)
        return
    if pos['name'] == 'Керівник':
        from database.hr import is_developer_user
        if not await is_developer_user(callback.from_user.id):
            await callback.answer("⛔️ Змінювати кількість днів для посади «Керівник» може лише адміністратор!", show_alert=True)
            return
    
    await _edit_or_answer(
        callback.message,
        f"Введіть нову кількість днів навчання для посади <b>{pos['name']}</b> (зараз {pos['days_count']}):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Скасувати", callback_data=f"dev_pos_view:{pos_id}")]])
    )
    await state.update_data(edit_pos_id=pos_id)
    await state.set_state(DeveloperStates.waiting_edit_position_days)
    await callback.answer()


async def dev_pos_edit_days_process(message: Message, state: FSMContext):
    data = await state.get_data()
    pos_id = data.get('edit_pos_id')
    pos = await get_position_by_id(pos_id)
    if pos and pos['name'] == 'Керівник':
        from database.hr import is_developer_user
        if not await is_developer_user(message.from_user.id):
            await message.answer("⛔️ Змінювати кількість днів для посади «Керівник» може лише адміністратор!")
            await state.clear()
            return
    
    try:
        new_days = int(message.text.strip())
        success = await update_position_days(pos_id, new_days)
        if success:
            await message.answer(f"✅ Кількість днів змінено на {new_days}.")
        else:
            await message.answer("❌ Помилка під час оновлення.")
    except ValueError:
        await message.answer("Будь ласка, введіть число.")
        return
        
    await state.clear()
    pos = await get_position_by_id(pos_id)
    
    # Повертаємось до перегляду
    stats = await get_position_stats(pos['name'])
    text = (
        f"👔 <b>Посада:</b> {pos['name']}\n"
        f"📅 <b>Днів навчання:</b> {pos['days_count']}\n\n"
        f"📊 <b>Статистика:</b>\n"
        f"• Працівників: {stats['workers_count']}\n"
        f"• Стажерів: {stats['interns_count']}\n"
        f"• Всього: {stats['total']}"
    )
    from database.hr import is_developer_user
    is_admin = await is_developer_user(message.from_user.id)
    buttons = [
        [InlineKeyboardButton(text="✏️ Змінити назву", callback_data=f"dev_pos_edit_name:{pos_id}")],
    ]
    if pos['name'] != 'Керівник' or is_admin:
        buttons.append([InlineKeyboardButton(text="✏️ Змінити кількість днів", callback_data=f"dev_pos_edit_days:{pos_id}")])
    buttons.append([InlineKeyboardButton(text="🔙 До списку посад", callback_data="dev_positions_menu")])
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


# ==============================================================================
# УПРАВЛІННЯ МІСТАМИ
# ==============================================================================

def _cities_keyboard(cities: list, page: int = 1, is_observer: bool = False) -> InlineKeyboardMarkup:
    items_per_page = 10
    total_pages = (len(cities) - 1) // items_per_page + 1
    start_idx = (page - 1) * items_per_page
    end_idx = start_idx + items_per_page
    current_cities = cities[start_idx:end_idx]

    buttons = []
    for city in current_cities:
        buttons.append([InlineKeyboardButton(text=f"🏙 {city['name']}", callback_data=f"dev_city_view:{city['id']}")])
    
    # Пагінація
    nav_row = []
    if page > 1:
        nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_cities_page:{page-1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {page}/{total_pages or 1}", callback_data="ignore"))
    if page < total_pages:
        nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_cities_page:{page+1}"))
    if nav_row:
        buttons.append(nav_row)

    if not is_observer:
        buttons.append([InlineKeyboardButton(text="➕ Додати місто", callback_data="dev_city_add")])
    buttons.append([InlineKeyboardButton(text="🔙 Назад", callback_data="dev_main_other")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def dev_cities_menu(callback: CallbackQuery):
    cities = await get_all_cities()
    is_obs = await is_observer_user(callback.from_user.id)
    await _edit_or_answer(
        callback.message,
        "🏙 <b>Управління містами</b>\n" + ("Список доступних міст:" if is_obs else "Оберіть місто для редагування або додайте нове:"),
        reply_markup=_cities_keyboard(cities, 1, is_observer=is_obs)
    )
    await callback.answer()


async def dev_cities_page(callback: CallbackQuery):
    page = int(callback.data.split(":")[1])
    cities = await get_all_cities()
    is_obs = await is_observer_user(callback.from_user.id)
    await _edit_or_answer(
        callback.message,
        "🏙 <b>Управління містами</b>\n" + ("Список доступних міст:" if is_obs else "Оберіть місто для редагування або додайте нове:"),
        reply_markup=_cities_keyboard(cities, page, is_observer=is_obs)
    )
    await callback.answer()


async def dev_city_add_start(callback: CallbackQuery, state: FSMContext):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    await _edit_or_answer(
        callback.message,
        "Введіть назву нового міста:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Скасувати", callback_data="dev_cities_menu")]])
    )
    await state.set_state(DeveloperStates.waiting_add_city_name)
    await callback.answer()


async def dev_city_add_name(message: Message, state: FSMContext):
    name = message.text.strip()
    success = await add_city(name)
    if success:
        await message.answer(f"✅ Місто <b>{name}</b> успішно додано!")
    else:
        await message.answer(f"❌ Помилка: місто <b>{name}</b> вже існує.")
    await state.clear()
    
    cities = await get_all_cities()
    await message.answer(
        "🏙 <b>Управління містами</b>",
        reply_markup=_cities_keyboard(cities, 1)
    )


async def dev_city_view(callback: CallbackQuery):
    city_id = int(callback.data.split(":")[1])
    city = await get_city_by_id(city_id)
    if not city:
        await callback.answer("Місто не знайдено!", show_alert=True)
        return
        
    text = f"🏙 <b>Місто:</b> {city['name']}"
    
    if await is_observer_user(callback.from_user.id):
        buttons = [
            [InlineKeyboardButton(text="🔙 До списку міст", callback_data="dev_cities_menu")]
        ]
    else:
        buttons = [
            [InlineKeyboardButton(text="✏️ Змінити назву", callback_data=f"dev_city_edit_name:{city_id}")],
            [InlineKeyboardButton(text="🗑 Видалити місто", callback_data=f"dev_city_delete:{city_id}")],
            [InlineKeyboardButton(text="🔙 До списку міст", callback_data="dev_cities_menu")]
        ]
    
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_city_edit_name_start(callback: CallbackQuery, state: FSMContext):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    city_id = int(callback.data.split(":")[1])
    city = await get_city_by_id(city_id)
    
    await _edit_or_answer(
        callback.message,
        f"Введіть нову назву для міста <b>{city['name']}</b>:\n\n"
        f"⚠️ <i>Увага: зміна назви автоматично оновить всіх користувачів!</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Скасувати", callback_data=f"dev_city_view:{city_id}")]])
    )
    await state.update_data(edit_city_id=city_id)
    await state.set_state(DeveloperStates.waiting_edit_city_name)
    await callback.answer()


async def dev_city_edit_name_process(message: Message, state: FSMContext):
    data = await state.get_data()
    city_id = data.get('edit_city_id')
    new_name = message.text.strip()
    
    success = await update_city_name(city_id, new_name)
    if success:
        await message.answer(f"✅ Назву міста змінено на <b>{new_name}</b>, зв'язані сутності оновлено.")
    else:
        await message.answer("❌ Помилка під час оновлення назви міста.")
        
    await state.clear()
    
    city = await get_city_by_id(city_id)
    text = f"🏙 <b>Місто:</b> {city['name']}"
    buttons = [
        [InlineKeyboardButton(text="✏️ Змінити назву", callback_data=f"dev_city_edit_name:{city_id}")],
        [InlineKeyboardButton(text="🗑 Видалити місто", callback_data=f"dev_city_delete:{city_id}")],
        [InlineKeyboardButton(text="🔙 До списку міст", callback_data="dev_cities_menu")]
    ]
    await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


async def dev_city_delete(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    city_id = int(callback.data.split(":")[1])
    city = await get_city_by_id(city_id)
    
    if not city:
        await callback.answer("Місто не знайдено!", show_alert=True)
        return
        
    await _edit_or_answer(
        callback.message,
        f"❗️ Ви впевнені, що хочете видалити місто <b>{city['name']}</b>?\n\n"
        f"<i>Користувачі з цим містом збережуть його назву, але воно зникне зі списку вибору.</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="❌ Ні, скасувати", callback_data=f"dev_city_view:{city_id}"),
                InlineKeyboardButton(text="✅ Так, видалити", callback_data=f"dev_city_delete_confirm:{city_id}")
            ]
        ])
    )
    await callback.answer()


async def dev_city_delete_confirm(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    city_id = int(callback.data.split(":")[1])
    success = await delete_city(city_id)
    
    if success:
        await callback.answer("Місто видалено!", show_alert=True)
    else:
        await callback.answer("Помилка при видаленні!", show_alert=True)
        
    cities = await get_all_cities()
    await _edit_or_answer(
        callback.message,
        "🏙 <b>Управління містами</b>",
        reply_markup=_cities_keyboard(cities, 1)
    )


# ==============================================================================
# УПРАВЛІННЯ МАГАЗИНАМИ (Shops)
# ==============================================================================

def _shops_cities_keyboard(cities_with_counts: list, is_observer: bool = False) -> InlineKeyboardMarkup:
    buttons = []
    for item in cities_with_counts:
        city = item["city"]
        count = item["shop_count"]
        buttons.append([InlineKeyboardButton(text=f"🏙 {city} ({count})", callback_data=f"dev_shops_city:{city}:1")])

    action_row = []
    if not is_observer:
        action_row.append(InlineKeyboardButton(text="➕ Додати магазин", callback_data="dev_shop_add"))
    action_row.append(InlineKeyboardButton(text="🔙 Назад", callback_data="dev_main_other"))
    buttons.append(action_row)
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _shops_by_city_keyboard(city: str, shops: list, page: int = 1, is_observer: bool = False) -> InlineKeyboardMarkup:
    items_per_page = 6
    total_pages = max(1, (len(shops) - 1) // items_per_page + 1)
    page = max(1, min(page, total_pages))
    start_idx = (page - 1) * items_per_page
    end_idx = start_idx + items_per_page
    current_shops = shops[start_idx:end_idx]

    buttons = []
    for shop in current_shops:
        buttons.append([InlineKeyboardButton(text=f"🏪 {shop['name']}", callback_data=f"dev_shop_view:{shop['id']}")])

    if total_pages > 1:
        nav_row = []
        if page > 1:
            nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_shops_city:{city}:{page-1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page}/{total_pages}", callback_data="ignore"))
        if page < total_pages:
            nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_shops_city:{city}:{page+1}"))
        buttons.append(nav_row)

    bottom_row = []
    if not is_observer:
        bottom_row.append(InlineKeyboardButton(text="➕ Додати магазин", callback_data=f"dev_shop_add_city:{city}"))
    bottom_row.append(InlineKeyboardButton(text="🔙 До списку міст", callback_data="dev_shops_menu"))
    buttons.append(bottom_row)
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def _shop_card_keyboard(shop_id: int, city: str, is_observer: bool = False) -> InlineKeyboardMarkup:
    if is_observer:
        buttons = [
            [InlineKeyboardButton(text="🔙 До списку магазинів", callback_data=f"dev_shops_city:{city}:1")]
        ]
    else:
        buttons = [
            [InlineKeyboardButton(text="✏️ Змінити назву", callback_data=f"dev_shop_edit_name:{shop_id}")],
            [InlineKeyboardButton(text="🏙 Змінити місто", callback_data=f"dev_shop_change_city:{shop_id}")],
            [InlineKeyboardButton(text="👔 Змінити керівника", callback_data=f"dev_shop_change_mgr:{shop_id}")],
            [InlineKeyboardButton(text="🗑 Видалити магазин", callback_data=f"dev_shop_delete:{shop_id}")],
            [InlineKeyboardButton(text="🔙 До списку магазинів", callback_data=f"dev_shops_city:{city}:1")]
        ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def dev_shops_menu(callback: CallbackQuery):
    cities_with_counts = await get_cities_with_shops()
    is_obs = await is_observer_user(callback.from_user.id)
    await _edit_or_answer(
        callback.message,
        "🏪 <b>Управління магазинами</b>\n" + ("Список міст та торгових точок:" if is_obs else "Оберіть місто для перегляду та редагування магазинів:"),
        reply_markup=_shops_cities_keyboard(cities_with_counts, is_observer=is_obs)
    )
    await callback.answer()


async def dev_shops_city_handler(callback: CallbackQuery):
    parts = callback.data.split(":")
    city = parts[1]
    page = int(parts[2]) if len(parts) > 2 else 1
    shops = await get_shops_by_city(city)
    is_obs = await is_observer_user(callback.from_user.id)
    await _edit_or_answer(
        callback.message,
        f"🏪 <b>Магазини: {city}</b>\nУсього торгових точок: <b>{len(shops)}</b>\nОберіть магазин для перегляду деталей:",
        reply_markup=_shops_by_city_keyboard(city, shops, page, is_observer=is_obs)
    )
    await callback.answer()


async def dev_shop_view_handler(callback: CallbackQuery):
    shop_id = int(callback.data.split(":")[1])
    shop = await get_shop_by_id(shop_id)
    if not shop:
        await callback.answer("Магазин не знайдено!", show_alert=True)
        return

    manager = await get_shop_manager(shop["name"])
    user_counts = await count_users_in_shop(shop["name"])
    is_obs = await is_observer_user(callback.from_user.id)

    if manager:
        mgr_str = f"{manager['full_name']} (@{manager['username']})" if manager.get('username') else manager['full_name']
    else:
        mgr_str = "❌ Не закріплено"

    text = (
        f"🏪 <b>Магазин:</b> {shop['name']}\n"
        f"🏙 <b>Місто:</b> {shop['city']}\n"
        f"👔 <b>Керівник:</b> {mgr_str}\n"
        f"👥 <b>Закріплено людей:</b> {user_counts['total']} "
        f"({user_counts['workers']} працівників, {user_counts['interns']} стажерів)"
    )

    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=_shop_card_keyboard(shop_id, shop["city"], is_observer=is_obs)
    )
    await callback.answer()


async def dev_shop_edit_name_start(callback: CallbackQuery, state: FSMContext):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    shop_id = int(callback.data.split(":")[1])
    shop = await get_shop_by_id(shop_id)
    if not shop:
        await callback.answer("Магазин не знайдено!", show_alert=True)
        return

    await _edit_or_answer(
        callback.message,
        f"Введіть нову назву для магазину <b>{shop['name']}</b>:\n\n"
        f"⚠️ <i>Увага: зміна назви автоматично оновлює дані користувачів, токенів та прив'язок керівників!</i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Скасувати", callback_data=f"dev_shop_view:{shop_id}")]
        ])
    )
    await state.update_data(edit_shop_id=shop_id)
    await state.set_state(DeveloperStates.waiting_edit_shop_name)
    await callback.answer()


async def dev_shop_edit_name_process(message: Message, state: FSMContext):
    data = await state.get_data()
    shop_id = data.get('edit_shop_id')
    new_name = message.text.strip()

    success, msg = await rename_shop(shop_id, new_name)
    if success:
        await message.answer(f"✅ {msg}")
    else:
        await message.answer(f"❌ {msg}")
    await state.clear()

    shop = await get_shop_by_id(shop_id)
    if shop:
        manager = await get_shop_manager(shop["name"])
        user_counts = await count_users_in_shop(shop["name"])
        mgr_str = f"{manager['full_name']} (@{manager['username']})" if manager and manager.get('username') else (manager['full_name'] if manager else "❌ Не закріплено")
        text = (
            f"🏪 <b>Магазин:</b> {shop['name']}\n"
            f"🏙 <b>Місто:</b> {shop['city']}\n"
            f"👔 <b>Керівник:</b> {mgr_str}\n"
            f"👥 <b>Закріплено людей:</b> {user_counts['total']} "
            f"({user_counts['workers']} працівників, {user_counts['interns']} стажерів)"
        )
        await message.answer(text, reply_markup=_shop_card_keyboard(shop_id, shop["city"], is_observer=False))


async def dev_shop_change_city_menu(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    shop_id = int(callback.data.split(":")[1])
    shop = await get_shop_by_id(shop_id)
    if not shop:
        await callback.answer("Магазин не знайдено!", show_alert=True)
        return

    all_cities = await get_all_cities()
    buttons = []
    for c in all_cities:
        if c["name"] != shop["city"]:
            buttons.append([InlineKeyboardButton(text=f"🏙 {c['name']}", callback_data=f"dev_shop_set_city:{shop_id}:{c['id']}")])

    buttons.append([InlineKeyboardButton(text="🔙 Скасувати", callback_data=f"dev_shop_view:{shop_id}")])

    await _edit_or_answer(
        callback.message,
        f"Оберіть нове місто для магазину <b>{shop['name']}</b> (поточне: <b>{shop['city']}</b>):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def dev_shop_set_city_handler(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    _, shop_id_str, raw_city = callback.data.split(":", 2)
    shop_id = int(shop_id_str)
    new_city = await _resolve_city_from_callback_val(raw_city) or raw_city
    success, msg = await change_shop_city(shop_id, new_city)
    if success:
        await callback.answer(msg, show_alert=True)
    else:
        await callback.answer(f"Помилка: {msg}", show_alert=True)

    shop = await get_shop_by_id(shop_id)
    if shop:
        manager = await get_shop_manager(shop["name"])
        user_counts = await count_users_in_shop(shop["name"])
        mgr_str = f"{manager['full_name']} (@{manager['username']})" if manager and manager.get('username') else (manager['full_name'] if manager else "❌ Не закріплено")
        text = (
            f"🏪 <b>Магазин:</b> {shop['name']}\n"
            f"🏙 <b>Місто:</b> {shop['city']}\n"
            f"👔 <b>Керівник:</b> {mgr_str}\n"
            f"👥 <b>Закріплено людей:</b> {user_counts['total']} "
            f"({user_counts['workers']} працівників, {user_counts['interns']} стажерів)"
        )
        await _edit_or_answer(callback.message, text, reply_markup=_shop_card_keyboard(shop_id, shop["city"], is_observer=False))


async def dev_shop_change_mgr_menu(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    shop_id = int(callback.data.split(":")[1])
    shop = await get_shop_by_id(shop_id)
    if not shop:
        await callback.answer("Магазин не знайдено!", show_alert=True)
        return

    managers = await get_active_managers_for_city(shop["city"])
    current_manager = await get_shop_manager(shop["name"])
    current_uid = current_manager["uid"] if current_manager else None

    buttons = []
    for m in managers:
        prefix = "✅ " if m["uid"] == current_uid else "👔 "
        buttons.append([InlineKeyboardButton(text=f"{prefix}{m['full_name']}", callback_data=f"dev_shop_set_mgr:{shop_id}:{m['uid']}")])

    if current_uid:
        buttons.append([InlineKeyboardButton(text="❌ Зняти керівника", callback_data=f"dev_shop_set_mgr:{shop_id}:none")])

    buttons.append([InlineKeyboardButton(text="🔙 Скасувати", callback_data=f"dev_shop_view:{shop_id}")])

    await _edit_or_answer(
        callback.message,
        f"Оберіть керівника для магазину <b>{shop['name']}</b> ({shop['city']}):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def dev_shop_set_mgr_handler(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    _, shop_id_str, mgr_str = callback.data.split(":", 2)
    shop_id = int(shop_id_str)
    mgr_uid = None if mgr_str == "none" else int(mgr_str)

    shop = await get_shop_by_id(shop_id)
    if not shop:
        await callback.answer("Магазин не знайдено!", show_alert=True)
        return

    await set_shop_manager(shop["name"], mgr_uid)
    await callback.answer("Керівника успішно оновлено!", show_alert=True)

    manager = await get_shop_manager(shop["name"])
    user_counts = await count_users_in_shop(shop["name"])
    mgr_display = f"{manager['full_name']} (@{manager['username']})" if manager and manager.get('username') else (manager['full_name'] if manager else "❌ Не закріплено")
    text = (
        f"🏪 <b>Магазин:</b> {shop['name']}\n"
        f"🏙 <b>Місто:</b> {shop['city']}\n"
        f"👔 <b>Керівник:</b> {mgr_display}\n"
        f"👥 <b>Закріплено людей:</b> {user_counts['total']} "
        f"({user_counts['workers']} працівників, {user_counts['interns']} стажерів)"
    )
    await _edit_or_answer(callback.message, text, reply_markup=_shop_card_keyboard(shop_id, shop["city"], is_observer=False))


async def dev_shop_delete_start(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    shop_id = int(callback.data.split(":")[1])
    shop = await get_shop_by_id(shop_id)
    if not shop:
        await callback.answer("Магазин не знайдено!", show_alert=True)
        return

    user_counts = await count_users_in_shop(shop["name"])
    total_users = user_counts["total"]

    if total_users == 0:
        text = (
            f"🗑 <b>Видалення магазину</b>\n\n"
            f"Ви дійсно бажаєте видалити магазин <b>«{shop['name']}»</b>?\n"
            f"Закріплених співробітників немає."
        )
        buttons = [
            [InlineKeyboardButton(text="❌ Так, видалити", callback_data=f"dev_shop_del_confirm:{shop_id}")],
            [InlineKeyboardButton(text="Скасувати", callback_data=f"dev_shop_view:{shop_id}")]
        ]
    else:
        other_shops = [s for s in await get_shops_by_city(shop["city"]) if s["id"] != shop_id]
        if not other_shops:
            await callback.answer(
                "Неможливо видалити єдиний магазин у місті, поки в ньому є працівники! Створіть новий магазин перед видаленням.",
                show_alert=True
            )
            return

        text = (
            f"⚠️ <b>Видалення магазину</b>\n\n"
            f"У магазині <b>«{shop['name']}»</b> закріплено <b>{total_users}</b> співробітників.\n"
            f"Оберіть магазин у місті <b>{shop['city']}</b>, куди їх перевести перед видаленням:"
        )
        buttons = []
        for s in other_shops[:8]:
            buttons.append([InlineKeyboardButton(text=f"🏪 {s['name']}", callback_data=f"dev_shop_del_transfer:{shop_id}:{s['id']}")])
        buttons.append([InlineKeyboardButton(text="🔙 Скасувати", callback_data=f"dev_shop_view:{shop_id}")])

    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_shop_del_confirm(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    shop_id = int(callback.data.split(":")[1])
    shop = await get_shop_by_id(shop_id)
    if not shop:
        await callback.answer("Магазин вже не існує.", show_alert=True)
        return
    city = shop["city"]

    success, msg = await delete_shop_and_transfer_users(shop_id, None)
    await callback.answer(msg, show_alert=True)

    shops = await get_shops_by_city(city)
    await _edit_or_answer(
        callback.message,
        f"🏪 <b>Магазини: {city}</b>\nУсього торгових точок: <b>{len(shops)}</b>\nОберіть магазин для перегляду:",
        reply_markup=_shops_by_city_keyboard(city, shops, 1, is_observer=False)
    )


async def dev_shop_del_transfer(callback: CallbackQuery):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return
    _, shop_id_str, target_id_str = callback.data.split(":", 2)
    shop_id = int(shop_id_str)
    target_id = int(target_id_str)

    shop = await get_shop_by_id(shop_id)
    target_shop = await get_shop_by_id(target_id)
    if not shop or not target_shop:
        await callback.answer("Помилка: магазин не знайдено.", show_alert=True)
        return

    city = shop["city"]
    success, msg = await delete_shop_and_transfer_users(shop_id, target_shop["name"])
    await callback.answer(msg, show_alert=True)

    shops = await get_shops_by_city(city)
    await _edit_or_answer(
        callback.message,
        f"🏪 <b>Магазини: {city}</b>\nУсього торгових точок: <b>{len(shops)}</b>\nОберіть магазин для перегляду:",
        reply_markup=_shops_by_city_keyboard(city, shops, 1, is_observer=False)
    )


async def dev_shop_add(callback: CallbackQuery, state: FSMContext):
    if await is_observer_user(callback.from_user.id):
        await callback.answer("⛔️ У вас режим перегляду (тільки читання).", show_alert=True)
        return

    if callback.data == "dev_shop_add":
        cities = await get_all_cities()
        buttons = []
        for c in cities:
            buttons.append([InlineKeyboardButton(text=f"🏙 {c['name']}", callback_data=f"dev_shop_add_city:{c['id']}")])
        buttons.append([InlineKeyboardButton(text="🔙 Скасувати", callback_data="dev_shops_menu")])

        await _edit_or_answer(
            callback.message,
            "🏪 <b>Створення магазину</b>\nОберіть місто для нового магазину:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
        )
        await callback.answer()
        return

    raw_city = callback.data.split(":", 1)[1]
    city = await _resolve_city_from_callback_val(raw_city) or raw_city
    await state.update_data(add_shop_city=city)
    await state.set_state(DeveloperStates.waiting_add_shop_name)

    await _edit_or_answer(
        callback.message,
        f"Введіть назву нового магазину для міста <b>{city}</b>:\n\n<i>Наприклад: <code>B-35 вул. Центральна, 10</code></i>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Скасувати", callback_data=f"dev_shops_city:{city}:1")]
        ])
    )
    await callback.answer()


async def dev_shop_add_name_process(message: Message, state: FSMContext):
    data = await state.get_data()
    city = data.get('add_shop_city')
    name = message.text.strip()

    if not city:
        await message.answer("Помилка стану: місто не обрано.")
        await state.clear()
        return

    success, msg = await add_shop(name, city)
    await state.clear()

    if success:
        shop = await get_shop_by_name(name)
        if shop:
            managers = await get_active_managers_for_city(city)
            if managers:
                buttons = []
                for m in managers:
                    buttons.append([InlineKeyboardButton(text=f"👔 {m['full_name']}", callback_data=f"dev_shop_set_mgr:{shop['id']}:{m['uid']}")])
                buttons.append([InlineKeyboardButton(text="⏩ Пропустити (без керівника)", callback_data=f"dev_shop_view:{shop['id']}")])
                await message.answer(
                    f"✅ {msg}\n\n"
                    f"👔 <b>Оберіть керівника для магазину «{shop['name']}» ({city}):</b>",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
                )
                return
            else:
                await message.answer(f"✅ {msg}")
                user_counts = await count_users_in_shop(shop["name"])
                text = (
                    f"🏪 <b>Магазин:</b> {shop['name']}\n"
                    f"🏙 <b>Місто:</b> {shop['city']}\n"
                    f"👔 <b>Керівник:</b> ❌ Не закріплено\n"
                    f"👥 <b>Закріплено людей:</b> {user_counts['total']} "
                    f"({user_counts['workers']} працівників, {user_counts['interns']} стажерів)"
                )
                await message.answer(text, reply_markup=_shop_card_keyboard(shop["id"], shop["city"], is_observer=False))
                return
    else:
        await message.answer(f"❌ {msg}")

    shops = await get_shops_by_city(city)
    await message.answer(
        f"🏪 <b>Магазини: {city}</b>",
        reply_markup=_shops_by_city_keyboard(city, shops, 1, is_observer=False)
    )



# =========================================================
# ТЕРИТОРІАЛИ (Territorials)
# =========================================================
from database.managers import get_all_territorials, update_manager_responsible, reassign_city_managers_to_territorial, get_territorials_by_city

TERRITORIAL_TYPES = {"ТЗ": "🏪 Торговий зал", "ВВ": "🍞 Власне виробництво"}

async def _build_territorials_team_view(bot: Optional[Bot] = None, is_observer: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    """Builds the view for the Territorials management panel with inline cards and Telegram sync."""
    territorials = await get_all_territorials()
    
    city_abbr = {
        "Хмельницький": "ХМ",
        "Камʼянець-Подільський": "КП"
    }
    
    lines = [
        f"🗺 <b>Команда Територіалів (всього: {len(territorials)})</b>",
        "Натисніть на територіала для перегляду картки:",
        ""
    ]
    buttons = []
    if not territorials:
        lines.append("  У системі поки немає територіалів.")
    else:
        for t in territorials:
            name, username = await _format_identity(
                t["uid"], t.get("full_name"), t.get("username"), bot=bot
            )
            city = t.get("city", "")
            abbr = city_abbr.get(city, city or "??")
            t_type = t.get("territorial_type") or "ТЗ"
            
            btn_text = f"🗺 {name} | {username} | {abbr} · {t_type}"
            buttons.append([InlineKeyboardButton(
                text=btn_text,
                callback_data=f"dev_territorial_view:{t['uid']}"
            )])
            
    if not is_observer:
        buttons.append([InlineKeyboardButton(text="➕ Додати територіала", callback_data="dev_territorial_add")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")])
    
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


def _territorials_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Додати територіала", callback_data="dev_territorial_add")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")]
    ])


async def developer_territorials_menu(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    is_obs = await is_observer_user(callback.from_user.id)
    text, kb = await _build_territorials_team_view(bot=callback.bot, is_observer=is_obs)
    await _show_admin_photo_menu(
        callback,
        "admin_spus.jpg",
        text,
        kb,
    )


async def developer_list_territorials(callback: CallbackQuery):
    await developer_territorials_menu(callback)


async def developer_territorial_view(callback: CallbackQuery):
    if not await _ensure_developer(callback, allow_observer=True):
        return
    t_uid = int(callback.data.split(":")[1])
    manager = await get_manager_by_uid(t_uid)
    if not manager:
        await callback.answer("Територіала не знайдено!", show_alert=True)
        return

    bot = callback.bot
    t_type = manager.get('territorial_type') or 'ТЗ'
    type_label = TERRITORIAL_TYPES.get(t_type, t_type)
    city = manager.get('city', '')

    name, username = await _format_identity(t_uid, manager.get("full_name"), manager.get("username"), bot=bot)

    # Підлеглі керівники
    subordinate_managers = await get_managers_by_responsible(t_uid)
    managers_count = len(subordinate_managers)

    # Збираємо унікальні магазини серед підлеглих керівників та власні магазини територіала
    shops_set = set()
    own_shops = manager.get('shops') or []
    if isinstance(own_shops, str):
        try:
            own_shops = json.loads(own_shops)
        except Exception:
            own_shops = []
    for s in own_shops:
        if s and s != "[]":
            shops_set.add(s)

    for m in subordinate_managers:
        m_shops = m.get('shops') or []
        if isinstance(m_shops, str):
            try:
                m_shops = json.loads(m_shops)
            except Exception:
                m_shops = []
        for s in m_shops:
            if s and s != "[]":
                shops_set.add(s)
    shops_count = len(shops_set)

    # Рахуємо стажерів та працівників з урахуванням типу посади (ВВ або ТЗ)
    from database.users import get_users_by_city, get_users_by_position_type
    from bot.services.positions import get_all_positions

    is_all_cities = city in ('Всі міста', 'all', 'Мережа', 'Вся мережа')
    if is_all_cities:
        city_display = "🌐 Вся мережа (Всі міста)"
        all_type_users = await get_users_by_position_type(t_type)
        workers_count = sum(1 for u in all_type_users if u.get("status") == "Працівник")
        trainees_count = sum(1 for u in all_type_users if u.get("status") != "Працівник")
    else:
        city_display = html.escape(city or 'не вказано')
        positions = await get_all_positions()
        pos_type_map = {p["name"]: p.get("territorial_type", "ТЗ") for p in positions}

        city_users = await get_users_by_city(city) if city else []
        workers_count = 0
        trainees_count = 0
        for u in city_users:
            u_pos = u.get("role") or u.get("position") or ""
            u_type = pos_type_map.get(u_pos, "ТЗ")
            if u_type == t_type:
                if u.get("status") == "Працівник":
                    workers_count += 1
                else:
                    trainees_count += 1

    total_subordinates = managers_count + workers_count + trainees_count

    text = (
        f"🗺 <b>Територіал:</b> {html.escape(name)}\n"
        f"👤 <b>Username:</b> {html.escape(username)}\n"
        f"🆔 <b>Telegram ID:</b> <code>{manager.get('uid')}</code>\n"
        f"🏙 <b>Місто:</b> {city_display}\n"
        f"🏷 <b>Тип:</b> {type_label} ({t_type})\n\n"
        f"📊 <b>Статистика по напрямку ({t_type} - {city_display}):</b>\n"
        f"• 👔 Підлеглих керівників: {managers_count}\n"
        f"• 🏪 Закріплених магазинів: {shops_count}\n"
        f"• 🎓 Стажерів ({t_type}): {trainees_count}\n"
        f"• 👷 Працівників ({t_type}): {workers_count}\n"
        f"• 👥 Всього людей у структурі: {total_subordinates}"
    )

    is_obs = await is_observer_user(callback.from_user.id)
    buttons = [
        [InlineKeyboardButton(text="👔 Керівники Територіала", callback_data=f"dev_territorial_managers:{t_uid}:0")],
    ]
    if not is_obs:
        buttons.append([InlineKeyboardButton(text="✍️ Редагувати", callback_data=f"dev_terr_edit_menu:{t_uid}")])
        buttons.append([InlineKeyboardButton(text="🔄 Перенести керівників", callback_data=f"dev_territorial_reassign_prompt:{t_uid}")])
        buttons.append([InlineKeyboardButton(text="🗑 Видалити", callback_data=f"dev_territorial_del:{t_uid}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_territorials_menu")])

    photo_input = await get_user_avatar_input(bot, t_uid)
    await _send_or_edit_card_photo(
        callback,
        photo_input,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )

async def developer_territorial_reassign_prompt(callback: CallbackQuery):
    """Показує попередній перегляд керівників перед перенесенням під цього Територіала."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    t_uid = int(callback.data.split(":")[1])
    manager = await get_manager_by_uid(t_uid)
    if not manager:
        await callback.answer("Територіала не знайдено!", show_alert=True)
        return

    from database.managers import get_potential_managers_to_reassign
    potential = await get_potential_managers_to_reassign(t_uid)
    t_name = manager.get("full_name") or f"UID {t_uid}"
    t_type = manager.get("territorial_type") or "ТЗ"

    if not potential:
        await _edit_or_answer(
            callback.message,
            f"ℹ️ <b>Перенесення керівників ({t_type})</b>\n\n"
            f"Для Територіала <b>{html.escape(t_name)}</b> не знайдено керівників, яких можна перепідпорядкувати.\n"
            f"Усі керівники цього напрямку вже закріплені за нею або відсутні у базі.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Назад до картки", callback_data=f"dev_territorial_view:{t_uid}")]
            ])
        )
        await callback.answer()
        return

    mgr_lines = []
    for m in potential[:15]:
        city_lbl = m.get("city") or "Без міста"
        mgr_lines.append(f"• <b>{html.escape(m.get('full_name') or 'Керівник')}</b> ({html.escape(city_lbl)})")
    if len(potential) > 15:
        mgr_lines.append(f"<i>...та ще {len(potential) - 15} керівників</i>")

    text = (
        f"🔄 <b>Перенесення керівників під Територіала</b>\n\n"
        f"Територіал: <b>{html.escape(t_name)}</b> ({t_type})\n"
        f"Знайдено кандидатів на перепідпорядкування ({len(potential)} осіб):\n\n"
        + "\n".join(mgr_lines) +
        f"\n\n❓ Закріпити цих керівників за Територіалом {html.escape(t_name)}?"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Підтвердити перенесення", callback_data=f"dev_territorial_reassign_confirm:{t_uid}")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_territorial_view:{t_uid}")]
    ])
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer()

async def developer_territorial_reassign_confirm(callback: CallbackQuery):
    """Виконує перенесення керівників під цього Територіала."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    t_uid = int(callback.data.split(":")[1])
    manager = await get_manager_by_uid(t_uid)
    if not manager:
        await callback.answer("Територіала не знайдено!", show_alert=True)
        return

    from database.managers import reassign_direction_managers_to_territorial
    count, names = await reassign_direction_managers_to_territorial(t_uid)

    await callback.answer(f"✅ Успішно перенесено {count} керівників!", show_alert=True)
    await developer_territorial_view(callback)

async def developer_territorial_managers(callback: CallbackQuery):
    """Список керівників конкретного Територіала з пагінацією."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    parts = callback.data.split(":")
    t_uid = int(parts[1])
    page = int(parts[2]) if len(parts) > 2 else 0

    manager_info = await get_manager_by_uid(t_uid)
    t_name = manager_info.get('full_name', f'UID {t_uid}') if manager_info else f'UID {t_uid}'

    subordinates = await get_managers_by_responsible(t_uid)

    if not subordinates:
        await _edit_or_answer(
            callback.message,
            f"👔 <b>Керівники Територіала {t_name}</b>\n\nПоки що немає жодного керівника.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_territorial_view:{t_uid}")]
            ])
        )
        await callback.answer()
        return

    per_page = 10
    total = len(subordinates)
    pages = (total + per_page - 1) // per_page
    page = max(0, min(page, pages - 1))
    chunk = subordinates[page * per_page:(page + 1) * per_page]

    lines = []
    for m in chunk:
        name = m.get('full_name', 'Без імені')
        shops = m.get('shops') or []
        if isinstance(shops, str):
            import json
            try:
                shops = json.loads(shops)
            except Exception:
                shops = []
        shop_str = ', '.join(shops) if shops else '—'
        lines.append(f"• <b>{name}</b> | {shop_str}")

    text = (
        f"👔 <b>Керівники Територіала {t_name}</b> ({page+1}/{pages}):\n\n"
        + "\n".join(lines)
    )

    nav_buttons = []
    if page > 0:
        nav_buttons.append(InlineKeyboardButton(text="◀️", callback_data=f"dev_territorial_managers:{t_uid}:{page-1}"))
    if page < pages - 1:
        nav_buttons.append(InlineKeyboardButton(text="▶️", callback_data=f"dev_territorial_managers:{t_uid}:{page+1}"))

    buttons = []
    if nav_buttons:
        buttons.append(nav_buttons)
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"dev_territorial_view:{t_uid}")])

    await _edit_or_answer(
        callback.message,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_territorial_del(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    t_uid = int(callback.data.split(":")[1])
    manager = await get_manager_by_uid(t_uid)
    if not manager:
        await callback.answer("Територіала не знайдено!", show_alert=True)
        return

    name = manager.get('full_name', 'Без імені')
    city = manager.get('city', '—')
    t_type = manager.get('territorial_type') or '—'

    # Підтвердження видалення
    buttons = [
        [InlineKeyboardButton(text="✅ Так, видалити", callback_data=f"dev_territorial_del_confirm:{t_uid}")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_territorial_view:{t_uid}")]
    ]
    await _edit_or_answer(
        callback.message,
        f"⚠️ Видалити Територіала <b>{name}</b> ({city} · {t_type})?\n\n"
        f"Всі підлеглі керівники повернуться до Адміністратора (без сповіщень).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()

async def developer_territorial_del_confirm(callback: CallbackQuery):
    if not await _ensure_developer(callback):
        return
    t_uid = int(callback.data.split(":")[1])
    await delete_manager_by_uid(t_uid)
    await callback.answer("Територіала видалено! Підлеглих передано Адміністратору.", show_alert=True)
    await developer_list_territorials(callback)


# EDITING TERRITORIAL (ПІБ, місто, напрям)
async def developer_territorial_edit_menu(callback: CallbackQuery, state: FSMContext):
    """Підменю редагування територіального керівника."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        t_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    manager = await get_manager_by_uid(t_uid)
    if not manager:
        await callback.answer("Територіала не знайдено!", show_alert=True)
        return

    await state.clear()
    curr_type = (manager.get("territorial_type") or "ТЗ").strip()
    target_type = "ВВ" if curr_type == "ТЗ" else "ТЗ"
    type_btn_text = f"🏷 Напрям: {curr_type} ➔ {target_type}"

    text = (
        f"✏️ <b>Редагування територіала {html.escape(manager.get('full_name') or str(t_uid))}</b>\n\n"
        f"🏙 Місто: <b>{html.escape(manager.get('city') or 'Не вказано')}</b>\n"
        f"🏷 Напрям: <b>{curr_type}</b>\n\n"
        f"Оберіть дію:"
    )
    buttons = [
        [
            InlineKeyboardButton(text="👤 Змінити ПІБ", callback_data=f"dev_terr_ch_name:{t_uid}"),
            InlineKeyboardButton(text="🏙 Змінити місто", callback_data=f"dev_terr_ch_city:{t_uid}")
        ],
        [
            InlineKeyboardButton(text=type_btn_text, callback_data=f"dev_terr_ch_type:{t_uid}")
        ],
        [
            InlineKeyboardButton(text="⬅️ Назад до картки", callback_data=f"dev_territorial_view:{t_uid}")
        ]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_terr_change_name_start(callback: CallbackQuery, state: FSMContext):
    """Початок зміни ПІБ територіала."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        t_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    mgr = await get_manager_by_uid(t_uid)
    if not mgr:
        await callback.answer("Територіала не знайдено!", show_alert=True)
        return

    await state.update_data(edit_terr_uid=t_uid)
    await state.set_state(DeveloperStates.waiting_edit_territorial_name)
    await _edit_or_answer(
        callback.message,
        f"Введіть нове ПІБ для територіального керівника <b>{html.escape(mgr.get('full_name') or '')}</b> (мінімум 2 слова):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_terr_edit_menu:{t_uid}")]
        ])
    )
    await callback.answer()


async def dev_terr_change_name_process(message: Message, state: FSMContext):
    """Обробка нового ПІБ територіала."""
    data = await state.get_data()
    t_uid = data.get("edit_terr_uid")
    if not t_uid:
        await state.clear()
        return

    new_name = (message.text or "").strip()
    if len(new_name.split()) < 2:
        await message.answer(
            "Будь ласка, введіть повне ім'я та прізвище (мінімум 2 слова).\nСпробуйте ще раз:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_terr_edit_menu:{t_uid}")]
            ])
        )
        return

    await update_manager_name(t_uid, new_name)
    await state.clear()
    await message.answer(
        f"✅ ПІБ територіала успішно змінено на <b>{html.escape(new_name)}</b>!",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ До картки територіала", callback_data=f"dev_territorial_view:{t_uid}")]
        ])
    )


async def dev_terr_change_city_start(callback: CallbackQuery, state: FSMContext):
    """Початок зміни міста територіала."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        t_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    mgr = await get_manager_by_uid(t_uid)
    if not mgr:
        await callback.answer("Територіала не знайдено!", show_alert=True)
        return

    current_city = (mgr.get("city") or "").strip()
    active_cities = await _get_active_city_names()

    buttons = []
    all_net_label = "🌐 Вся мережа (поточне)" if current_city in ('Всі міста', 'all', 'Мережа', 'Вся мережа', '🌐 Вся мережа') else "🌐 Вся мережа"
    buttons.append([InlineKeyboardButton(text=all_net_label, callback_data=f"dev_terr_city_set:{t_uid}:all_network")])

    for idx, c in enumerate(active_cities):
        label = f"🏙️ {c} (поточне)" if c.lower() == current_city.lower() else c
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"dev_terr_city_set:{t_uid}:{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Скасувати", callback_data=f"dev_terr_edit_menu:{t_uid}")])

    await _edit_or_answer(
        callback.message,
        f"🏙️ <b>Зміна міста для територіала {html.escape(mgr.get('full_name') or str(t_uid))}</b>\n\n"
        f"Поточне місто: <b>{html.escape(current_city or 'Не вказано')}</b>\n\n"
        f"Оберіть нове місто або закріплення на всю мережу:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


async def dev_terr_process_city_set(callback: CallbackQuery, state: FSMContext):
    """Обробка вибору міста територіала."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        parts = callback.data.split(":")
        t_uid = int(parts[1])
        raw_city = parts[2]
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)

    mgr = await get_manager_by_uid(t_uid)
    if not mgr:
        return await callback.answer("Територіала не знайдено!", show_alert=True)

    if raw_city == "all_network":
        new_city = "🌐 Вся мережа"
    else:
        new_city = await _resolve_city_from_callback_val(raw_city)
        if not new_city:
            return await callback.answer("Помилка розпізнавання міста.", show_alert=True)

    current_city = (mgr.get("city") or "").strip()
    if new_city.lower() == current_city.lower():
        return await callback.answer("Територіал уже закріплений за цим містом.", show_alert=True)

    success = await update_territorial_city(t_uid, new_city)
    if success:
        await callback.answer(f"✅ Місто змінено на: {new_city}", show_alert=True)
    else:
        await callback.answer("⚠️ Помилка оновлення міста.", show_alert=True)

    updated_cb = callback.model_copy(update={"data": f"dev_terr_edit_menu:{t_uid}"})
    await developer_territorial_edit_menu(updated_cb, state)


async def dev_terr_toggle_type_handler(callback: CallbackQuery, state: FSMContext):
    """Перемикання напряму територіала (ТЗ <-> ВВ)."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        t_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        return await callback.answer("Помилка ідентифікатора.", show_alert=True)

    mgr = await get_manager_by_uid(t_uid)
    if not mgr:
        return await callback.answer("Територіала не знайдено!", show_alert=True)

    curr_type = (mgr.get("territorial_type") or "ТЗ").strip()
    target_type = "ВВ" if curr_type == "ТЗ" else "ТЗ"

    success = await update_territorial_type(t_uid, target_type)
    if success:
        await callback.answer(f"✅ Напрям оновлено: {target_type}", show_alert=True)
    else:
        await callback.answer("⚠️ Помилка оновлення напряму.", show_alert=True)

    updated_cb = callback.model_copy(update={"data": f"dev_terr_edit_menu:{t_uid}"})
    await developer_territorial_edit_menu(updated_cb, state)

# ADDING TERRITORIAL — 24H INVITE LINK WIZARD: city → type → transfer prompt → generate link
async def developer_add_territorial_start(callback: CallbackQuery, state: FSMContext):
    """Початок створення інвайт-посилання для Територіала (тільки для Адміністраторів)."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("Ця дія доступна лише Адміністратору.", show_alert=True)
        return

    await state.clear()
    cities = await get_all_cities()
    if not cities:
        await callback.answer("У базі немає міст. Додайте міста спочатку.", show_alert=True)
        return

    buttons = [
        [InlineKeyboardButton(text="🌐 Всі міста (Вся мережа)", callback_data="dev_t_city:all")]
    ]
    for c in cities:
        buttons.append([InlineKeyboardButton(text=c['name'], callback_data=f"dev_t_city:{c['id']}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_territorials_menu")])

    await _edit_or_answer(
        callback.message,
        "🗺 <b>Створення посилання для Територіала</b>\n\nОберіть місто для цього територіала:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await state.set_state(DeveloperStates.waiting_add_territorial_city)
    await callback.answer()

async def developer_add_territorial_city(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір міста і пропонує обрати тип територіала."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("Ця дія доступна лише Адміністратору.", show_alert=True)
        return

    raw_city = callback.data.split(":")[1]
    if raw_city == "all":
        city_name = "Всі міста"
    else:
        city_id = int(raw_city)
        city_data = await get_city_by_id(city_id)
        city_name = city_data['name']

    await state.update_data(t_city=city_name)

    # Перевіряємо, які типи вже є в цьому місті
    existing = await get_territorials_by_city(city_name)
    existing_types = {t.get('territorial_type') for t in existing}

    buttons = []
    for code, label in TERRITORIAL_TYPES.items():
        if code in existing_types:
            buttons.append([InlineKeyboardButton(
                text=f"{label} ({code}) — вже існує ⚠️",
                callback_data=f"dev_t_type:{code}"
            )])
        else:
            buttons.append([InlineKeyboardButton(
                text=f"{label} ({code})",
                callback_data=f"dev_t_type:{code}"
            )])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_territorial_add")])

    warning = ""
    if existing_types:
        warning = f"\n\n⚠️ У місті <b>{city_name}</b> вже є: {', '.join(existing_types)}."

    await _edit_or_answer(
        callback.message,
        f"🗺 <b>Створення посилання для Територіала</b>\n\nОберіть тип Територіала для міста <b>{city_name}</b>:{warning}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await state.set_state(DeveloperStates.waiting_add_territorial_type)
    await callback.answer()

async def developer_add_territorial_type(callback: CallbackQuery, state: FSMContext):
    """Обробляє вибір типу територіала та запитує про перенесення керівників міста."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("Ця дія доступна лише Адміністратору.", show_alert=True)
        return

    t_type = callback.data.split(":")[1]  # "ТЗ" або "ВВ"
    await state.update_data(t_type=t_type)
    data = await state.get_data()
    city_name = data.get("t_city")

    buttons = [
        [InlineKeyboardButton(text="✅ Так, перенести", callback_data="dev_t_transfer:yes")],
        [InlineKeyboardButton(text="❌ Ні, залишити як є", callback_data="dev_t_transfer:no")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_territorial_add")]
    ]

    type_label = TERRITORIAL_TYPES.get(t_type, t_type)
    await _edit_or_answer(
        callback.message,
        f"🗺 <b>Створення посилання для Територіала</b>\n\n"
        f"Перенести <b>всіх керівників</b> міста <b>{city_name}</b> під управління цього Територіала ({type_label}) після його реєстрації?\n\n"
        f"💡 Після проходження реєстрації за посиланням керівники міста автоматично закріпляться за новим територіалом.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await state.set_state(DeveloperStates.waiting_add_territorial_transfer)
    await callback.answer()

async def developer_add_territorial_finish(callback: CallbackQuery, state: FSMContext):
    """Генерує 24-годинний інвайт-токен та виводить посилання для Територіала."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or not is_admin:
        await callback.answer("Ця дія доступна лише Адміністратору.", show_alert=True)
        return

    transfer = callback.data.split(":")[1] == "yes"
    data = await state.get_data()
    city = data.get("t_city")
    t_type = data.get("t_type")
    creator_id = callback.from_user.id

    extra_data = {
        "territorial_type": t_type,
        "transfer_on_reg": 1 if transfer else 0
    }

    token = await generate_token(
        manager_id=creator_id,
        role="Територіал",
        city=city,
        shop=None,
        expires_in_hours=24,
        extra_data=extra_data,
        transfer_on_reg=1 if transfer else 0
    )

    bot_user = await callback.bot.get_me()
    bot_username = bot_user.username
    invite_link = f"https://t.me/{bot_username}?start={creator_id}-{token}"

    type_label = TERRITORIAL_TYPES.get(t_type, t_type)
    transfer_label = "✅ Так (автоматично при реєстрації)" if transfer else "❌ Ні (залишити як є)"

    text = (
        f"🔗 <b>Посилання для запрошення Територіала створено!</b>\n\n"
        f"🏙️ <b>Місто:</b> {city}\n"
        f"💼 <b>Тип:</b> {type_label} ({t_type})\n"
        f"👔 <b>Перенесення керівників міста:</b> {transfer_label}\n"
        f"⏱️ <b>Термін дії:</b> 24 години\n\n"
        f"Надішліть це посилання майбутньому територіалу для проходження реєстрації:\n"
        f"{invite_link}"
    )

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ До списку територіалів", callback_data="dev_territorials_menu")]
    ])

    await state.clear()
    await _edit_or_answer(callback.message, text, reply_markup=kb)
    await callback.answer("✅ Посилання успішно згенеровано!", show_alert=True)




# ==============================================================================
# УПРАВЛІННЯ ПРАЦІВНИКАМИ ОФІСУ (ПУНКТ 6)
# ==============================================================================

async def _build_observers_menu_view(page: int = 0, bot: Optional[Bot] = None, is_observer: bool = False) -> tuple[str, InlineKeyboardMarkup]:
    """Будує інтерфейс списку працівників офісу для адмін-панелі."""
    observers = await get_all_observers()
    
    PER_PAGE = 6
    total_count = len(observers)
    pages_total = max(1, (total_count + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages_total - 1))
    
    start = page * PER_PAGE
    paginated_obs = observers[start:start + PER_PAGE]
    
    lines = [
        f"👁 <b>Команда Працівників офісу (всього: {total_count})</b>",
        "Працівники офісу мають доступ лише до перегляду матеріалів та аналітики.",
        ""
    ]
    
    if not observers:
        lines.append("  <i>У системі поки немає призначених працівників офісу.</i>")
    
    buttons = []
    for obs in paginated_obs:
        name, username = await _format_identity(obs["uid"], obs.get("full_name"), obs.get("username"), bot=bot)
        btn_text = f"👁 {name} | {username}"
        buttons.append([InlineKeyboardButton(text=btn_text, callback_data=f"dev_obs_view:{obs['uid']}")])
    
    # Кнопки пагінації
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️", callback_data=f"dev_obs_page:{page - 1}"))
    if pages_total > 1:
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{pages_total}", callback_data="ignore"))
    if page < pages_total - 1:
        nav_row.append(InlineKeyboardButton(text="➡️", callback_data=f"dev_obs_page:{page + 1}"))
    
    if nav_row:
        buttons.append(nav_row)
        
    if not is_observer:
        buttons.append([InlineKeyboardButton(text="➕ Додати одного (одноразове)", callback_data="dev_obs_create_invite")])
        buttons.append([InlineKeyboardButton(text="🏢 Спільне посилання для офісу (24 год)", callback_data="dev_obs_office_invite")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="dev_main_team")])
    
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=buttons)


async def developer_observers_menu(callback: CallbackQuery):
    """Показує список працівників офісу."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    page = 0
    if callback.data and callback.data.startswith("dev_obs_page:"):
        try:
            page = int(callback.data.split(":")[1])
        except (ValueError, IndexError):
            page = 0
            
    is_obs = await is_observer_user(callback.from_user.id)
    text, kb = await _build_observers_menu_view(page=page, bot=callback.bot, is_observer=is_obs)
    await _show_admin_photo_menu(callback, "admin_spus.jpg", text, kb)


async def developer_observer_create_invite(callback: CallbackQuery):
    """Генерує одноразовий токен та посилання для нового працівника офісу."""
    if not await _ensure_developer(callback):
        return
    
    admin_uid = callback.from_user.id
    token = await generate_token(manager_id=admin_uid, role="Працівник офісу", expires_in_hours=24)
    bot_info = await callback.bot.get_me()
    bot_username = bot_info.username
    invite_link = f"https://t.me/{bot_username}?start={admin_uid}-{token}"
    
    text = (
        "👁 <b>Персональне запрошення для Працівника офісу</b>\n\n"
        "🔗 <b>Одноразове посилання:</b>\n"
        f"{invite_link}\n\n"
        "⏳ <b>Термін дії:</b> 24 години (на 1 людину).\n"
        "👤 Надішліть це посилання людині, яку призначаєте Працівником офісу.\n"
        "Після переходу за посиланням користувач введе своє ПІБ та автоматично отримає роль <b>Працівник офісу</b>."
    )
    
    buttons = [
        [InlineKeyboardButton(text="⬅️ До списку працівників офісу", callback_data="dev_observers_menu")]
    ]
    
    await _show_admin_photo_menu(callback, "admin_spus.jpg", text, InlineKeyboardMarkup(inline_keyboard=buttons))


async def developer_observer_office_invite(callback: CallbackQuery):
    """Показує активне або генерує нове багаторазове (офісне) посилання для працівників офісу на 24 години."""
    if not await _ensure_developer(callback):
        return

    admin_uid = callback.from_user.id
    force_regen = callback.data == "dev_obs_regen_office_invite"

    active_tok = await get_active_multi_use_token(role="Працівник офісу")
    if force_regen and active_tok:
        await revoke_token(active_tok["token"])
        active_tok = None

    if active_tok:
        token = active_tok["token"]
        inviter_uid = active_tok.get("manager_id") or admin_uid
        expires_at_str = active_tok.get("expires_at") or "24 години"
        used_count = active_tok.get("used_count", 0)
        if force_regen:
            await callback.answer("🔄 Створено нове спільне посилання!", show_alert=False)
    else:
        token = await generate_token(
            manager_id=admin_uid,
            role="Працівник офісу",
            expires_in_hours=24,
            extra_data={"multi_use": True, "used_by_list": []}
        )
        inviter_uid = admin_uid
        active_tok_new = await get_active_multi_use_token(role="Працівник офісу")
        expires_at_str = active_tok_new.get("expires_at") if active_tok_new else "24 години"
        used_count = 0
        if force_regen:
            await callback.answer("🔄 Попереднє посилання деактивовано, створено нове!", show_alert=False)

    bot_info = await callback.bot.get_me()
    bot_username = bot_info.username
    invite_link = f"https://t.me/{bot_username}?start={inviter_uid}-{token}"

    text = (
        "🏢 <b>Спільне посилання для офісу (Працівники офісу)</b>\n\n"
        "🔗 <b>Багаторазове посилання:</b>\n"
        f"{invite_link}\n\n"
        f"⏳ <b>Діє до:</b> {expires_at_str} (24 год)\n"
        f"👥 <b>Вже приєдналося за цим посиланням:</b> {used_count} осіб\n"
        "♾ <b>Ліміт переходів:</b> Без обмежень (для всього офісу)\n\n"
        "📌 Надішліть це посилання у робочий чат офісу. Кожен співробітник, який перейде за ним і введе своє ПІБ, автоматично отримає роль <b>Працівник офісу</b>.\n"
        "Ви можете будь-коли зупинити дію посилання кнопкою нижче."
    )

    buttons = [
        [InlineKeyboardButton(text="🛑 Деактивувати посилання", callback_data=f"dev_obs_revoke_office_invite:{token}")],
        [InlineKeyboardButton(text="🔄 Перегенерувати нове", callback_data="dev_obs_regen_office_invite")],
        [InlineKeyboardButton(text="⬅️ До списку працівників офісу", callback_data="dev_observers_menu")]
    ]

    await _show_admin_photo_menu(callback, "admin_spus.jpg", text, InlineKeyboardMarkup(inline_keyboard=buttons))


async def developer_observer_revoke_office_invite(callback: CallbackQuery):
    """Ручна деактивація спільного офісного посилання працівників офісу."""
    if not await _ensure_developer(callback):
        return

    try:
        token = callback.data.split(":", 1)[1]
    except IndexError:
        await callback.answer("Помилка токена.", show_alert=True)
        return

    await revoke_token(token)
    await callback.answer("🛑 Спільне посилання для офісу успішно деактивовано!", show_alert=True)
    text, kb = await _build_observers_menu_view(page=0, bot=callback.bot, is_observer=False)
    await _show_admin_photo_menu(callback, "admin_spus.jpg", text, kb)


async def developer_observer_view(callback: CallbackQuery):
    """Показує картку працівника офісу з фото."""
    if not await _ensure_developer(callback, allow_observer=True):
        return
    try:
        obs_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return
        
    obs = await get_observer_by_uid(obs_uid)
    if not obs:
        await callback.answer("Працівника офісу не знайдено або він вже видалений.", show_alert=True)
        return
        
    name, username = await _format_identity(obs["uid"], obs.get("full_name"), obs.get("username"), bot=callback.bot)
    
    resp_name = "Адміністратор"
    if obs.get("responsible_uid"):
        resp_mgr = await get_manager_by_uid(obs["responsible_uid"])
        if resp_mgr and resp_mgr.get("full_name"):
            resp_name = resp_mgr["full_name"]
            
    text = (
        f"👁 <b>Картка Працівника офісу</b>\n\n"
        f"👤 <b>ПІБ:</b> {html.escape(name)}\n"
        f"🆔 <b>Telegram ID:</b> <code>{obs['uid']}</code>\n"
        f"📱 <b>Username:</b> {html.escape(username)}\n"
        f"👑 <b>Призначив:</b> {html.escape(resp_name)}\n"
        f"🟢 <b>Статус:</b> Активний (лише перегляд)"
    )
    
    is_obs = await is_observer_user(callback.from_user.id)
    buttons = []
    if not is_obs:
        buttons.append([InlineKeyboardButton(text="✍️ Редагувати", callback_data=f"dev_obs_edit_menu:{obs_uid}")])
        buttons.append([InlineKeyboardButton(text="🗑 Видалити працівника офісу", callback_data=f"dev_obs_del_confirm:{obs_uid}")])
    buttons.append([InlineKeyboardButton(text="⬅️ До списку працівників офісу", callback_data="dev_observers_menu")])
    
    photo_input = await get_user_avatar_input(callback.bot, obs_uid)
    await _send_or_edit_card_photo(callback, photo_input, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


async def developer_observer_delete_confirm(callback: CallbackQuery):
    """Підтвердження видалення працівника офісу."""
    if not await _ensure_developer(callback):
        return
    try:
        obs_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return
        
    obs = await get_observer_by_uid(obs_uid)
    if not obs:
        await callback.answer("Працівника офісу не знайдено.", show_alert=True)
        return
        
    name, _ = await _format_identity(obs["uid"], obs.get("full_name"))
    
    text = (
        f"⚠️ <b>Видалення Працівника офісу</b>\n\n"
        f"Ви впевнені, що хочете видалити працівника офісу <b>{html.escape(name)}</b>?\n"
        f"Користувач втратить доступ до панелі працівника офісу."
    )
    
    buttons = [
        [InlineKeyboardButton(text="🗑 Так, видалити", callback_data=f"dev_obs_del_do:{obs_uid}")],
        [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_obs_view:{obs_uid}")]
    ]
    
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def developer_observer_delete_do(callback: CallbackQuery):
    """Виконує видалення працівника офісу."""
    if not await _ensure_developer(callback):
        return
    try:
        obs_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return
        
    await delete_observer_by_uid(obs_uid)
    await callback.answer("✅ Працівника офісу успішно видалено.", show_alert=True)
    text, kb = await _build_observers_menu_view(page=0)
    await _edit_or_answer(callback.message, text, reply_markup=kb)


# EDITING OBSERVER (ПІБ)
async def developer_observer_edit_menu(callback: CallbackQuery, state: FSMContext):
    """Підменю редагування працівника офісу."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        obs_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    obs = await get_observer_by_uid(obs_uid)
    if not obs:
        await callback.answer("Працівника офісу не знайдено!", show_alert=True)
        return

    await state.clear()
    text = (
        f"✏️ <b>Редагування працівника офісу {html.escape(obs.get('full_name') or str(obs_uid))}</b>\n\n"
        f"Оберіть дію:"
    )
    buttons = [
        [InlineKeyboardButton(text="👤 Змінити ПІБ", callback_data=f"dev_obs_ch_name:{obs_uid}")],
        [InlineKeyboardButton(text="⬅️ Назад до картки", callback_data=f"dev_obs_view:{obs_uid}")]
    ]
    await _edit_or_answer(callback.message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


async def dev_obs_change_name_start(callback: CallbackQuery, state: FSMContext):
    """Початок зміни ПІБ працівника офісу."""
    if not await _ensure_developer(callback, allow_observer=False):
        return
    try:
        obs_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    obs = await get_observer_by_uid(obs_uid)
    if not obs:
        await callback.answer("Працівника офісу не знайдено!", show_alert=True)
        return

    await state.update_data(edit_obs_uid=obs_uid)
    await state.set_state(DeveloperStates.waiting_edit_observer_name)
    await _edit_or_answer(
        callback.message,
        f"Введіть нове ПІБ для працівника офісу <b>{html.escape(obs.get('full_name') or '')}</b> (мінімум 2 слова):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_obs_edit_menu:{obs_uid}")]
        ])
    )
    await callback.answer()


async def dev_obs_change_name_process(message: Message, state: FSMContext):
    """Обробка нового ПІБ працівника офісу."""
    data = await state.get_data()
    obs_uid = data.get("edit_obs_uid")
    if not obs_uid:
        await state.clear()
        return

    new_name = (message.text or "").strip()
    if len(new_name.split()) < 2:
        await message.answer(
            "Будь ласка, введіть повне ім'я та прізвище (мінімум 2 слова).\nСпробуйте ще раз:",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="❌ Скасувати", callback_data=f"dev_obs_edit_menu:{obs_uid}")]
            ])
        )
        return

    await update_observer_name(obs_uid, new_name)
    await state.clear()
    await message.answer(
        f"✅ ПІБ працівника офісу успішно змінено на <b>{html.escape(new_name)}</b>!",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⬅️ До картки працівника офісу", callback_data=f"dev_obs_view:{obs_uid}")]
        ])
    )


async def developer_promote_manager_handler(callback: CallbackQuery):
    """Обробляє рішення територіала перевести керівника-стажера в статус 'Керівник'."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (not is_admin and not is_territorial):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
        
    try:
        manager_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return
        
    mgr = await get_manager_by_uid(manager_uid)
    if not mgr:
        await callback.answer("Керівника не знайдено.", show_alert=True)
        return
        
    await promote_manager_trainee(manager_uid)
    name, _ = await _format_identity(mgr["uid"], mgr.get("full_name"), mgr.get("username"))
    
    updated_text = (
        f"✅ <b>Керівника успішно переведено!</b>\n\n"
        f"👤 <b>Керівник:</b> {html.escape(name)}\n"
        f"🟢 <b>Новий статус:</b> Керівник\n"
        f"🕒 <b>Дата переведення:</b> {datetime.now(pytz.timezone(TIMEZONE)).strftime('%Y-%m-%d %H:%M')}"
    )
    
    try:
        if callback.message.photo:
            await callback.message.edit_caption(caption=updated_text, reply_markup=None)
        else:
            await callback.message.edit_text(updated_text, reply_markup=None)
    except Exception:
        pass
        
    await callback.answer("✅ Керівника переведено в статус «Керівник»!", show_alert=True)
    
    # Сповіщення самому керівнику
    try:
        congrats_text = (
            "🎉 <b>Вітаємо!</b>\n\n"
            "Ваш територіальний керівник підтвердив успішне проходження навчального курсу.\n"
            "Вам офіційно присвоєно статус <b>Керівник</b>! 👔✨\n\n"
            "Всі навчальні матеріали залишаються доступними для перегляду в <b>Панелі керівника</b>."
        )
        await callback.bot.send_message(manager_uid, congrats_text, parse_mode="HTML")
    except Exception:
        pass


async def developer_keep_manager_trainee_handler(callback: CallbackQuery):
    """Обробляє рішення територіала залишити керівника стажером."""
    has_access, is_admin, is_territorial = await _check_access(callback)
    if not has_access or (not is_admin and not is_territorial):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return
        
    try:
        manager_uid = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return
        
    mgr = await get_manager_by_uid(manager_uid)
    name = mgr.get("full_name") or f"ID {manager_uid}" if mgr else f"ID {manager_uid}"
    
    updated_text = (
        f"⏳ <b>Рішення зафіксовано</b>\n\n"
        f"👤 <b>Керівник:</b> {html.escape(name)}\n"
        f"🟡 <b>Поточний статус:</b> Керівник Стажер (навчання продовжується)\n"
        f"Ви зможете перевести його у статус «Керівник» пізніше в меню управління керівниками."
    )
    
    try:
        if callback.message.photo:
            await callback.message.edit_caption(caption=updated_text, reply_markup=None)
        else:
            await callback.message.edit_text(updated_text, reply_markup=None)
    except Exception:
        pass
        
    await callback.answer("Статус керівника залишено без змін.", show_alert=True)


def register_developer_menu_handlers(dp: Dispatcher):

    # Manager Trainee Promotion (Пункт 6)
    dp.callback_query.register(developer_promote_manager_handler, lambda c: c.data and c.data.startswith("dev_promote_mgr:"))
    dp.callback_query.register(developer_keep_manager_trainee_handler, lambda c: c.data and c.data.startswith("dev_keep_mgr_trainee:"))

    # Observers (Пункт 6)
    dp.callback_query.register(developer_observers_menu, lambda c: c.data == "dev_observers_menu" or (c.data and c.data.startswith("dev_obs_page:")))
    dp.callback_query.register(developer_observer_create_invite, lambda c: c.data == "dev_obs_create_invite")
    dp.callback_query.register(developer_observer_office_invite, lambda c: c.data in ("dev_obs_office_invite", "dev_obs_regen_office_invite"))
    dp.callback_query.register(developer_observer_revoke_office_invite, lambda c: c.data and c.data.startswith("dev_obs_revoke_office_invite:"))
    dp.callback_query.register(developer_observer_view, lambda c: c.data and c.data.startswith("dev_obs_view:"))
    dp.callback_query.register(developer_observer_delete_confirm, lambda c: c.data and c.data.startswith("dev_obs_del_confirm:"))
    dp.callback_query.register(developer_observer_delete_do, lambda c: c.data and c.data.startswith("dev_obs_del_do:"))
    dp.callback_query.register(developer_observer_edit_menu, lambda c: c.data and c.data.startswith("dev_obs_edit_menu:"))
    dp.callback_query.register(dev_obs_change_name_start, lambda c: c.data and c.data.startswith("dev_obs_ch_name:"))
    dp.message.register(dev_obs_change_name_process, DeveloperStates.waiting_edit_observer_name)

    # Territorials
    dp.callback_query.register(developer_territorials_menu, lambda c: c.data == "dev_territorials_menu")
    dp.callback_query.register(developer_list_territorials, lambda c: c.data == "dev_territorials_list")
    dp.callback_query.register(developer_territorial_view, lambda c: c.data and c.data.startswith("dev_territorial_view:"))
    dp.callback_query.register(developer_territorial_managers, lambda c: c.data and c.data.startswith("dev_territorial_managers:"))
    dp.callback_query.register(developer_territorial_reassign_prompt, lambda c: c.data and c.data.startswith("dev_territorial_reassign_prompt:"))
    dp.callback_query.register(developer_territorial_reassign_confirm, lambda c: c.data and c.data.startswith("dev_territorial_reassign_confirm:"))
    dp.callback_query.register(developer_territorial_del, lambda c: c.data and c.data.startswith("dev_territorial_del:") and not c.data.startswith("dev_territorial_del_confirm:"))
    dp.callback_query.register(developer_territorial_del_confirm, lambda c: c.data and c.data.startswith("dev_territorial_del_confirm:"))
    dp.callback_query.register(developer_territorial_edit_menu, lambda c: c.data and c.data.startswith("dev_terr_edit_menu:"))
    dp.callback_query.register(dev_terr_change_name_start, lambda c: c.data and c.data.startswith("dev_terr_ch_name:"))
    dp.message.register(dev_terr_change_name_process, DeveloperStates.waiting_edit_territorial_name)
    dp.callback_query.register(dev_terr_change_city_start, lambda c: c.data and c.data.startswith("dev_terr_ch_city:"))
    dp.callback_query.register(dev_terr_process_city_set, lambda c: c.data and c.data.startswith("dev_terr_city_set:"))
    dp.callback_query.register(dev_terr_toggle_type_handler, lambda c: c.data and c.data.startswith("dev_terr_ch_type:"))

    dp.callback_query.register(developer_add_territorial_start, lambda c: c.data == "dev_territorial_add")
    dp.callback_query.register(developer_add_territorial_city, DeveloperStates.waiting_add_territorial_city, lambda c: c.data and c.data.startswith("dev_t_city:"))
    dp.callback_query.register(developer_add_territorial_type, DeveloperStates.waiting_add_territorial_type, lambda c: c.data and c.data.startswith("dev_t_type:"))
    dp.callback_query.register(developer_add_territorial_finish, DeveloperStates.waiting_add_territorial_transfer, lambda c: c.data and c.data.startswith("dev_t_transfer:"))

    # Positions
    dp.callback_query.register(dev_positions_menu, lambda c: c.data == "dev_positions_menu")
    dp.callback_query.register(dev_positions_page, lambda c: c.data and c.data.startswith("dev_positions_page:"))
    dp.callback_query.register(dev_pos_add_start, lambda c: c.data == "dev_pos_add")
    dp.message.register(dev_pos_add_name, DeveloperStates.waiting_add_position_name)
    dp.message.register(dev_pos_add_days_text, DeveloperStates.waiting_add_position_days)
    dp.callback_query.register(dev_pos_add_days_callback, DeveloperStates.waiting_add_position_days, lambda c: c.data and c.data.startswith("dev_pos_add_days:"))
    dp.callback_query.register(dev_pos_add_type_callback, DeveloperStates.waiting_add_position_type, lambda c: c.data and c.data.startswith("dev_pos_add_type:"))
    dp.callback_query.register(dev_pos_view, lambda c: c.data and c.data.startswith("dev_pos_view:"))
    dp.callback_query.register(dev_pos_type_menu, lambda c: c.data and c.data.startswith("dev_pos_type_menu:"))
    dp.callback_query.register(dev_pos_set_type, lambda c: c.data and c.data.startswith("dev_pos_set_type:"))
    dp.callback_query.register(dev_pos_edit_name_start, lambda c: c.data and c.data.startswith("dev_pos_edit_name:"))
    dp.message.register(dev_pos_edit_name_process, DeveloperStates.waiting_edit_position_name)
    dp.callback_query.register(dev_pos_edit_days_start, lambda c: c.data and c.data.startswith("dev_pos_edit_days:"))
    dp.message.register(dev_pos_edit_days_process, DeveloperStates.waiting_edit_position_days)
    dp.callback_query.register(dev_pos_toggle_type, lambda c: c.data and c.data.startswith("dev_pos_toggle_type:"))
    dp.callback_query.register(dev_pos_delete, lambda c: c.data and c.data.startswith("dev_pos_delete:"))
    dp.callback_query.register(dev_pos_delete_confirm, lambda c: c.data and c.data.startswith("dev_pos_delete_confirm:"))

    # Cities
    dp.callback_query.register(dev_cities_menu, lambda c: c.data == "dev_cities_menu")
    dp.callback_query.register(dev_cities_page, lambda c: c.data and c.data.startswith("dev_cities_page:"))
    dp.callback_query.register(dev_city_add_start, lambda c: c.data == "dev_city_add")
    dp.message.register(dev_city_add_name, DeveloperStates.waiting_add_city_name)
    dp.callback_query.register(dev_city_view, lambda c: c.data and c.data.startswith("dev_city_view:"))
    dp.callback_query.register(dev_city_edit_name_start, lambda c: c.data and c.data.startswith("dev_city_edit_name:"))
    dp.message.register(dev_city_edit_name_process, DeveloperStates.waiting_edit_city_name)
    dp.callback_query.register(dev_city_delete, lambda c: c.data and c.data.startswith("dev_city_delete:"))
    dp.callback_query.register(dev_city_delete_confirm, lambda c: c.data and c.data.startswith("dev_city_delete_confirm:"))

    # Shops
    dp.callback_query.register(dev_shops_menu, lambda c: c.data in ("dev_shops_menu", "dev_shops_cities_menu"))
    dp.callback_query.register(dev_shops_city_handler, lambda c: c.data and c.data.startswith("dev_shops_city:"))
    dp.callback_query.register(dev_shop_view_handler, lambda c: c.data and c.data.startswith("dev_shop_view:"))
    dp.callback_query.register(dev_shop_edit_name_start, lambda c: c.data and c.data.startswith("dev_shop_edit_name:"))
    dp.message.register(dev_shop_edit_name_process, DeveloperStates.waiting_edit_shop_name)
    dp.callback_query.register(dev_shop_change_city_menu, lambda c: c.data and c.data.startswith("dev_shop_change_city:"))
    dp.callback_query.register(dev_shop_set_city_handler, lambda c: c.data and c.data.startswith("dev_shop_set_city:"))
    dp.callback_query.register(dev_shop_change_mgr_menu, lambda c: c.data and c.data.startswith("dev_shop_change_mgr:"))
    dp.callback_query.register(dev_shop_set_mgr_handler, lambda c: c.data and c.data.startswith("dev_shop_set_mgr:"))
    dp.callback_query.register(dev_shop_delete_start, lambda c: c.data and c.data.startswith("dev_shop_delete:"))
    dp.callback_query.register(dev_shop_del_confirm, lambda c: c.data and c.data.startswith("dev_shop_del_confirm:"))
    dp.callback_query.register(dev_shop_del_transfer, lambda c: c.data and c.data.startswith("dev_shop_del_transfer:"))
    dp.callback_query.register(dev_shop_add, lambda c: c.data == "dev_shop_add" or (c.data and c.data.startswith("dev_shop_add_city:")))
    dp.message.register(dev_shop_add_name_process, DeveloperStates.waiting_add_shop_name)

    # XLSX Reports (Priority)
    dp.callback_query.register(developer_xlsx_menu, lambda c: c.data == "dev_xlsx_menu")
    dp.callback_query.register(developer_send_current_report, lambda c: c.data == "dev_xlsx_send_current")
    dp.callback_query.register(developer_send_period_report, lambda c: c.data and c.data.startswith("dev_xlsx_send_period:"))

    dp.callback_query.register(developer_menu_callback, lambda c: c.data == "developer_menu")
    dp.callback_query.register(dev_main_study_handler, lambda c: c.data == "dev_main_study")
    dp.callback_query.register(dev_main_analyt_handler, lambda c: c.data == "dev_main_analyt")
    dp.callback_query.register(dev_main_team_handler, lambda c: c.data == "dev_main_team")
    dp.callback_query.register(dev_main_other_handler, lambda c: c.data == "dev_main_other")
    dp.callback_query.register(dev_service_functions_handler, lambda c: c.data == "dev_service_functions_menu")

    # Users
    dp.callback_query.register(developer_users_menu, lambda c: c.data == "dev_users_menu")
    dp.callback_query.register(developer_users_staff_menu, lambda c: c.data == "dev_users_staff")
    dp.callback_query.register(developer_users_filters_menu, lambda c: c.data == "dev_users_filters")
    dp.callback_query.register(developer_list_users, lambda c: c.data == "dev_users_list")
    dp.callback_query.register(developer_list_interns, lambda c: c.data == "dev_users_interns")
    dp.callback_query.register(developer_list_workers, lambda c: c.data == "dev_users_workers")
    dp.callback_query.register(developer_list_interns_no_manager, lambda c: c.data == "dev_users_interns_no_mgr")
    dp.callback_query.register(developer_list_workers_no_manager, lambda c: c.data == "dev_users_workers_no_mgr")
    dp.callback_query.register(developer_interns_export_xlsx, lambda c: c.data == "dev_interns_export_xlsx")
    dp.callback_query.register(developer_workers_export_xlsx, lambda c: c.data == "dev_workers_export_xlsx")
    dp.callback_query.register(developer_bulk_promote_completed_interns, lambda c: c.data == "dev_users_bulk_promote")
    
    # Active/Inactive users
    dp.callback_query.register(developer_active_users, lambda c: c.data == "dev_users_active")
    dp.callback_query.register(developer_inactive_users, lambda c: c.data == "dev_users_inactive")
    
    # City filter
    dp.callback_query.register(developer_users_by_city_menu, lambda c: c.data == "dev_users_by_city")
    dp.callback_query.register(developer_users_filter_city, lambda c: c.data and c.data.startswith("dev_users_filter_city:"))

    # Shop filter
    dp.callback_query.register(developer_users_by_shop_menu, lambda c: c.data == "dev_users_by_shop")
    dp.callback_query.register(developer_users_shop_city_select, lambda c: c.data and c.data.startswith("dev_u_cshop:"))
    dp.callback_query.register(developer_users_shop_selected, lambda c: c.data and c.data.startswith("dev_u_shop:"))

    # Manager filter
    dp.callback_query.register(developer_users_by_manager_menu, lambda c: c.data == "dev_users_by_manager")
    dp.callback_query.register(developer_users_manager_selected, lambda c: c.data and c.data.startswith("dev_u_mgr:"))

    # Type filter
    dp.callback_query.register(developer_users_by_type_menu, lambda c: c.data == "dev_users_by_type")
    dp.callback_query.register(developer_users_filter_type, lambda c: c.data and c.data.startswith("dev_users_filter_type:"))

    # User profile card
    dp.callback_query.register(developer_user_card_handler, lambda c: c.data and c.data.startswith("dev_u_card:"))
    dp.callback_query.register(developer_user_card_back_handler, lambda c: c.data and c.data.startswith("dev_u_cback:"))
    
    # Updated pagination
    dp.callback_query.register(developer_users_pagination_handler, lambda c: c.data and (c.data.startswith("dev_users_pag:") or c.data.startswith("dev_users_page:")))
    
    dp.callback_query.register(developer_request_user_search, lambda c: c.data == "dev_users_search")
    dp.callback_query.register(developer_request_delete_user, lambda c: c.data == "dev_users_delete")
    dp.message.register(developer_process_user_search, DeveloperStates.waiting_user_search)
    dp.message.register(developer_process_delete_user, DeveloperStates.waiting_delete_user)

    # Add user / intern token invite
    dp.callback_query.register(developer_users_add_start, lambda c: c.data == "dev_users_add")
    dp.callback_query.register(developer_users_add_city, lambda c: c.data and c.data.startswith("dev_users_add_city:"))
    dp.callback_query.register(developer_users_add_shop, lambda c: c.data and c.data.startswith("dev_users_add_shop:"))
    dp.callback_query.register(developer_users_add_sup_more, lambda c: c.data == "dev_users_add_sup_more")
    dp.callback_query.register(developer_users_add_sup_choose, lambda c: c.data and c.data.startswith("dev_users_add_sup:"))
    dp.callback_query.register(developer_users_add_back_sup, lambda c: c.data == "dev_users_add_back_sup")
    dp.callback_query.register(developer_users_add_role, lambda c: c.data and c.data.startswith("dev_users_add_role:"))

    # Managers Team Management
    dp.callback_query.register(developer_manage_managers_menu, lambda c: c.data == "dev_manage_managers")
    dp.callback_query.register(developer_managers_pagination_handler, lambda c: c.data and c.data.startswith("dev_mgr_page:"))
    dp.callback_query.register(developer_list_managers, lambda c: c.data == "dev_managers_list")
    dp.callback_query.register(developer_request_add_manager, lambda c: c.data == "dev_add_manager")
    dp.callback_query.register(developer_process_add_manager_city, lambda c: c.data and c.data.startswith("dev_mgr_city_select:"))
    dp.callback_query.register(developer_process_shop_selection, lambda c: c.data and c.data.startswith("dev_mgr_shop_toggle:"))
    dp.callback_query.register(developer_finish_shop_selection, lambda c: c.data == "dev_mgr_shop_done")
    dp.callback_query.register(developer_mgr_link_transfer_choice, lambda c: c.data and c.data.startswith("dev_mgr_link_tr:"))
    dp.callback_query.register(developer_mgr_back_to_shops, lambda c: c.data == "dev_mgr_back_to_shops")
    dp.callback_query.register(developer_remove_manager_menu, lambda c: c.data == "dev_remove_manager_menu")
    dp.callback_query.register(developer_remove_manager, lambda c: c.data and c.data.startswith("mgr_remove:"))
    dp.callback_query.register(manager_cancel_add, lambda c: c.data == "mgr_cancel_add")
    dp.callback_query.register(manager_team_back, lambda c: c.data == "mgr_team_back")

    # Manager Search & Card Management Handlers (Point 5)
    dp.callback_query.register(dev_mgr_search_start, lambda c: c.data == "dev_mgr_search_start")
    dp.message.register(dev_mgr_search_process, DeveloperStates.waiting_search_manager)
    dp.callback_query.register(dev_mgr_view, lambda c: c.data and c.data.startswith("dev_mgr_view:"))
    dp.callback_query.register(dev_mgr_promote_ask, lambda c: c.data and c.data.startswith("dev_mgr_promote_ask:"))
    dp.callback_query.register(dev_mgr_promote_confirm, lambda c: c.data and c.data.startswith("dev_mgr_promote_confirm:"))
    dp.callback_query.register(dev_mgr_edit_menu, lambda c: c.data and c.data.startswith("dev_mgr_edit_menu:"))
    dp.callback_query.register(dev_mgr_change_name_start, lambda c: c.data and c.data.startswith("dev_mgr_ch_name:"))
    dp.message.register(dev_mgr_change_name_process, DeveloperStates.waiting_edit_manager_name)
    dp.callback_query.register(dev_mgr_change_shops_start, lambda c: c.data and c.data.startswith("dev_mgr_ch_shops:"))
    dp.callback_query.register(dev_mgr_change_city_start, lambda c: c.data and c.data.startswith("dev_mgr_ch_city:"))
    dp.callback_query.register(dev_mgr_process_city_set, lambda c: c.data and c.data.startswith("dev_mgr_city_set:"))
    dp.callback_query.register(dev_mgr_toggle_status_handler, lambda c: c.data and c.data.startswith("dev_mgr_ch_status:"))
    dp.callback_query.register(dev_mgr_edit_shop_toggle, DeveloperStates.waiting_edit_manager_shops, lambda c: c.data and c.data.startswith("dev_mgr_eshop_toggle:"))
    dp.callback_query.register(dev_mgr_edit_shop_done, DeveloperStates.waiting_edit_manager_shops, lambda c: c.data and c.data.startswith("dev_mgr_eshop_done:"))
    dp.callback_query.register(dev_mgr_transfer_shops_yes, lambda c: c.data and c.data.startswith("dev_mgr_tr_yes:"))
    dp.callback_query.register(dev_mgr_fire_ask, lambda c: c.data and c.data.startswith("dev_mgr_fire_ask:"))
    dp.callback_query.register(dev_mgr_fire_confirm, lambda c: c.data and c.data.startswith("dev_mgr_fire_confirm:"))
    dp.callback_query.register(dev_mgr_reassign_menu, lambda c: c.data and c.data.startswith("dev_mgr_reassign_menu:"))
    dp.callback_query.register(dev_mgr_reassign_set, lambda c: c.data and c.data.startswith("dev_mgr_reassign_set:"))
    
    # HR Team Management (moved up or handled here)
    dp.callback_query.register(developer_request_add_hr, lambda c: c.data == "dev_add_hr")
    dp.message.register(developer_process_add_hr, DeveloperStates.waiting_add_hr)
    dp.callback_query.register(hr_cancel_add_role, lambda c: c.data == "hr_cancel_add_role")
    dp.callback_query.register(hr_team_member_handler, lambda c: c.data and c.data.startswith("hr_team_member_"))
    dp.callback_query.register(hr_remove_member, lambda c: c.data and c.data.startswith("hr_remove_"))
    dp.callback_query.register(hr_team_back, lambda c: c.data == "hr_team_back")

    # Tokens & Health
    dp.callback_query.register(developer_tokens_menu, lambda c: c.data == "dev_tokens_menu")
    dp.callback_query.register(developer_tokens_cleanup, lambda c: c.data == "dev_tokens_cleanup")
    dp.callback_query.register(developer_health_status, lambda c: c.data == "dev_health_status")

    # Days picker pagination (Materials, Videos, Photos, Tests)
    dp.callback_query.register(developer_days_page_callback, lambda c: c.data and any(c.data.startswith(p) for p in ["dev_mat_day_pg|", "dev_test_day_pg|", "dev_video_day_pg|", "dev_photo_day_pg|"]))

    # Material Acknowledgment Analytics (Point 8)
    dp.callback_query.register(developer_ack_analytics_menu, lambda c: c.data == "dev_an_ack_menu")
    dp.callback_query.register(developer_ack_events_list_view, lambda c: c.data and c.data.startswith("dev_ack_events_list:"))
    dp.callback_query.register(developer_ack_event_card_view, lambda c: c.data and c.data.startswith("dev_ack_ev:"))
    dp.callback_query.register(developer_ack_shop_users_view, lambda c: c.data and c.data.startswith("dev_ack_shop:"))
    dp.callback_query.register(developer_ack_changes_view, lambda c: c.data and c.data.startswith("dev_ack_changes:"))
    dp.callback_query.register(developer_ack_export_xlsx_callback, lambda c: c.data and c.data.startswith("dev_ack_export_xlsx:"))

    # Materials Editor
    dp.callback_query.register(developer_materials_menu, lambda c: c.data == "dev_materials_menu" or (c.data and c.data.startswith("dev_mat_roles_pg|")))
    dp.callback_query.register(developer_materials_select_day, lambda c: c.data and c.data.startswith("dev_mat_role|"))
    dp.callback_query.register(developer_materials_select_type, lambda c: c.data and c.data.startswith("dev_mat_day|"))
    dp.callback_query.register(developer_materials_view, lambda c: c.data and c.data.startswith("dev_mat_type|"))
    dp.callback_query.register(developer_materials_full_view, lambda c: c.data and c.data.startswith("dev_mat_full_view|"))
    dp.callback_query.register(developer_pagination_handler, lambda c: c.data and c.data.startswith("dev_pag:")) # NEW
    dp.callback_query.register(developer_pagination_jump_start, lambda c: c.data and c.data.startswith("dev_pag_jump:"))
    dp.callback_query.register(developer_pagination_jump_cancel, lambda c: c.data == "dev_pag_jump_cancel")
    dp.message.register(developer_pagination_jump_process, DeveloperStates.waiting_page_jump)
    dp.callback_query.register(developer_material_fix_start, lambda c: c.data and c.data.startswith("dev_mat_fix:"))
    dp.callback_query.register(developer_material_delete_request, lambda c: c.data and c.data.startswith("dev_mat_del_req:"))
    dp.callback_query.register(developer_material_delete_confirm, lambda c: c.data and c.data.startswith("dev_mat_del_conf:"))
    dp.message.register(developer_process_fix_page, DeveloperStates.waiting_fix_page)
    
    # Complement handlers
    dp.callback_query.register(developer_material_complement_menu, lambda c: c.data and c.data.startswith("dev_mat_complement|"))
    dp.callback_query.register(developer_material_complement_start, lambda c: c.data and c.data.startswith("dev_comp_type:"))
    dp.message.register(developer_process_insert_start_idx, DeveloperStates.waiting_insert_start_idx)
    dp.message.register(developer_process_insert_end_idx, DeveloperStates.waiting_insert_end_idx)
    dp.message.register(developer_process_complement_content, DeveloperStates.waiting_complement_content)
    dp.callback_query.register(developer_material_menu_back, lambda c: c.data == "dev_mat_menu_back")
    
    # Array insert and range replace handlers
    dp.callback_query.register(developer_process_insert_mode, lambda c: c.data and c.data.startswith("dev_ins_mode:"))
    dp.message.register(developer_process_insert_array_content, DeveloperStates.waiting_insert_array_content)
    dp.callback_query.register(developer_process_insert_array_done, lambda c: c.data == "dev_ins_array_done")
    
    dp.callback_query.register(developer_material_replace_range_start, lambda c: c.data and c.data.startswith("dev_mat_replace|"))
    dp.message.register(developer_process_replace_range, DeveloperStates.waiting_replace_range)
    dp.message.register(developer_process_replace_array_content, DeveloperStates.waiting_replace_array_content)
    dp.callback_query.register(developer_process_replace_array_done, lambda c: c.data == "dev_rep_array_done")

    dp.callback_query.register(developer_material_replace_all_start, lambda c: c.data and c.data.startswith("dev_mat_replace_all|"))
    dp.message.register(developer_process_replace_all_parts, DeveloperStates.waiting_replace_all_parts)
    dp.callback_query.register(developer_process_replace_all_done, lambda c: c.data == "dev_rep_all_done")

    dp.callback_query.register(developer_notify_preview_page, lambda c: c.data and c.data.startswith("dev_notify_preview:"))
    dp.callback_query.register(developer_notify_preview_back, lambda c: c.data == "dev_notify_preview_back")
    dp.callback_query.register(developer_notify_edit_page_start, lambda c: c.data and c.data.startswith("dev_notify_edit_page:"))
    dp.message.register(developer_notify_edit_page_process, DeveloperStates.waiting_preview_page_edit)
    dp.callback_query.register(developer_notify_revert, lambda c: c.data == "dev_notify_revert")

    dp.callback_query.register(developer_process_notify_decision, lambda c: c.data and c.data.startswith("dev_notify:"))
    dp.callback_query.register(developer_draft_announce, lambda c: c.data == "dev_draft_announce")
    dp.callback_query.register(developer_draft_clear, lambda c: c.data == "dev_draft_clear")
    dp.callback_query.register(developer_announce_mode_select, lambda c: c.data and c.data.startswith("dev_ann_mode:"))
    dp.callback_query.register(developer_announce_comment_choice, lambda c: c.data and c.data.startswith("dev_ann_comment:"))
    dp.callback_query.register(developer_announce_back_mode, lambda c: c.data == "dev_ann_back_mode")
    dp.callback_query.register(developer_announce_preview_page, lambda c: c.data and c.data.startswith("dev_ann_preview:"))
    dp.callback_query.register(developer_announce_preview_back, lambda c: c.data == "dev_ann_preview_back")
    dp.callback_query.register(developer_announce_confirm_send, lambda c: c.data == "dev_ann_confirm_send")
    dp.callback_query.register(developer_announce_cancel, lambda c: c.data == "dev_ann_cancel")
    dp.message.register(developer_process_announce_comment, DeveloperStates.waiting_announce_comment)
    
    dp.callback_query.register(developer_materials_edit_start, lambda c: c.data and c.data.startswith("dev_mat_edit|"))
    dp.message.register(developer_process_material_parts, DeveloperStates.waiting_material_parts)
    dp.message.register(developer_process_material_video, DeveloperStates.waiting_material_video)


    # Video Editor
    dp.callback_query.register(developer_videos_menu, lambda c: c.data == "dev_videos_menu")
    dp.callback_query.register(developer_videos_select_day, lambda c: c.data and c.data.startswith("dev_video_role|"))
    dp.callback_query.register(developer_videos_view, lambda c: c.data and c.data.startswith("dev_video_day|"))
    dp.callback_query.register(developer_video_edit_start, lambda c: c.data == "dev_video_edit")
    dp.message.register(developer_process_video_uploads, DeveloperStates.waiting_video_uploads)

    # Photo Editor
    dp.callback_query.register(developer_photos_menu, lambda c: c.data == "dev_photos_menu")
    dp.callback_query.register(developer_photos_select_day, lambda c: c.data and c.data.startswith("dev_photo_role|"))
    dp.callback_query.register(developer_photos_view, lambda c: c.data and c.data.startswith("dev_photo_day|"))
    dp.callback_query.register(developer_photo_edit_start, lambda c: c.data == "dev_photo_edit")
    dp.message.register(developer_process_photo_uploads, DeveloperStates.waiting_photo_uploads)

    # Syllabus Editor
    dp.callback_query.register(developer_syllabus_menu, lambda c: c.data == "dev_syllabus_menu")
    dp.callback_query.register(developer_syllabus_view, lambda c: c.data and c.data.startswith("dev_syl_role|"))
    dp.callback_query.register(developer_syllabus_toggle, lambda c: c.data and c.data.startswith("dev_syl_toggle:"))
    dp.callback_query.register(developer_syllabus_edit, lambda c: c.data == "dev_syl_edit")
    dp.message.register(developer_process_syllabus, DeveloperStates.waiting_syllabus_text)

    # Tests Editor
    dp.callback_query.register(developer_tests_menu, lambda c: c.data == "dev_tests_menu")
    dp.callback_query.register(developer_tests_select_day, lambda c: c.data and c.data.startswith("dev_test_role|"))
    dp.callback_query.register(developer_tests_view, lambda c: c.data and c.data.startswith("dev_test_day|"))
    dp.callback_query.register(developer_test_toggle, lambda c: c.data and c.data.startswith("dev_test_toggle:"))
    dp.callback_query.register(developer_tests_edit_start, lambda c: c.data == "dev_test_edit")
    dp.message.register(developer_tests_process_input, DeveloperStates.waiting_test_input)

    # Notification handlers
    dp.callback_query.register(notify_decision_yes, lambda c: c.data == "notify_yes")
    dp.callback_query.register(notify_decision_no, lambda c: c.data == "notify_no")
    dp.callback_query.register(notify_cancel, lambda c: c.data == "notify_cancel")
    dp.message.register(process_notify_message, DeveloperStates.waiting_notify_message)

    # Days
    dp.callback_query.register(developer_days_menu, lambda c: c.data == "dev_days_menu")
    dp.callback_query.register(developer_request_days_status, lambda c: c.data == "dev_days_status")
    dp.callback_query.register(developer_request_days_open, lambda c: c.data == "dev_days_open")
    dp.callback_query.register(developer_request_days_close, lambda c: c.data == "dev_days_close")
    dp.callback_query.register(developer_request_days_reset, lambda c: c.data == "dev_days_reset")
    dp.message.register(developer_process_days_status, DeveloperStates.waiting_days_status)
    dp.message.register(developer_process_days_open, DeveloperStates.waiting_days_open)
    dp.message.register(developer_process_days_close, DeveloperStates.waiting_days_close)
    dp.message.register(developer_process_days_reset, DeveloperStates.waiting_days_reset)

    # Dev Team Management
    dp.callback_query.register(developer_dev_team_menu, lambda c: c.data == "dev_team_menu")
    dp.callback_query.register(developer_admin_view, lambda c: c.data and c.data.startswith("dev_admin_view:"))
    dp.callback_query.register(developer_admin_edit_menu, lambda c: c.data and c.data.startswith("dev_admin_edit_menu:"))
    dp.callback_query.register(dev_admin_change_name_start, lambda c: c.data and c.data.startswith("dev_admin_ch_name:"))
    dp.message.register(dev_admin_change_name_process, DeveloperStates.waiting_edit_developer_name)
    dp.callback_query.register(developer_request_add_dev, lambda c: c.data == "dev_add_dev")
    dp.callback_query.register(developer_remove_dev_menu, lambda c: c.data == "dev_remove_dev_menu")
    dp.callback_query.register(developer_remove_dev, lambda c: c.data and c.data.startswith("dev_remove_confirm:"))
    dp.callback_query.register(developer_cancel_add_role, lambda c: c.data == "dev_cancel_add_role")
    dp.message.register(developer_process_add_dev, DeveloperStates.waiting_add_developer)
    dp.message.register(developer_process_add_dev_name, DeveloperStates.waiting_add_developer_name)

    # New User Profile Actions
    dp.callback_query.register(developer_days_manage_menu, lambda c: c.data and c.data.startswith("dev_days_manage:"))
    dp.callback_query.register(developer_toggle_day_status, lambda c: c.data and c.data.startswith("dev_toggle_day:"))
    dp.callback_query.register(developer_user_profile_back, lambda c: c.data and c.data.startswith("dev_user_profile_back:"))
    dp.callback_query.register(developer_user_modify_menu, lambda c: c.data and c.data.startswith("dev_user_modify:"))
    dp.callback_query.register(developer_toggle_user_status, lambda c: c.data and c.data.startswith("dev_change_status:"))
    dp.callback_query.register(developer_change_fullname_start, lambda c: c.data and c.data.startswith("dev_change_fullname:"))
    dp.message.register(developer_process_change_fullname, DeveloperStates.waiting_change_fullname)
    dp.callback_query.register(developer_change_manager_start, lambda c: c.data and c.data.startswith("dev_change_manager:"))
    dp.message.register(developer_process_change_manager, DeveloperStates.waiting_change_manager_id)
    dp.callback_query.register(developer_change_role_start, lambda c: c.data and c.data.startswith("dev_change_role:"))
    dp.callback_query.register(developer_process_change_role, lambda c: c.data and (c.data.startswith("dev_process_change_role:") or c.data.startswith("dev_set_role:")))
    dp.callback_query.register(developer_change_city_start, lambda c: c.data and c.data.startswith("dev_change_city:"))
    dp.callback_query.register(developer_process_change_city, lambda c: c.data and (c.data.startswith("dev_process_change_city:") or c.data.startswith("dev_set_city:")))
    dp.callback_query.register(developer_user_promote_prompt_handler, lambda c: c.data and c.data.startswith("dev_u_promote_prompt:"))
    dp.callback_query.register(developer_user_promote_confirm_handler, lambda c: c.data and c.data.startswith("dev_u_promote_confirm:"))
    dp.callback_query.register(developer_user_delete_confirm, lambda c: c.data and c.data.startswith("dev_user_delete_confirm:"))
    dp.callback_query.register(developer_user_delete_perform, lambda c: c.data and c.data.startswith("dev_user_delete_perform:"))
    
    # HR Team Management
    dp.callback_query.register(developer_manage_hrs_menu, lambda c: c.data == "dev_hr_team_menu")
    
    # Legacy/Unified handlers (keep for MAIN_DEVELOPER_ID or specific access)
    # Removed duplicate manager handlers as they are now handled in the 'Managers' section above

    # The following handlers were moved or replaced:
    # dp.callback_query.register(developer_manage_managers_menu, lambda c: c.data == "dev_manage_managers")
    # dp.callback_query.register(developer_request_add_manager, lambda c: c.data == "dev_add_manager")
    # dp.message.register(developer_process_add_manager_id, DeveloperStates.waiting_add_manager_id)
    # dp.callback_query.register(developer_process_shop_selection, DeveloperStates.waiting_add_manager_shops, lambda c: c.data.startswith("dev_mgr_shop_toggle:"))
    # dp.callback_query.register(developer_finish_shop_selection, DeveloperStates.waiting_add_manager_shops, lambda c: c.data == "dev_mgr_shop_done")
    dp.callback_query.register(developer_remove_manager_menu, lambda c: c.data == "dev_remove_manager_menu")
    dp.callback_query.register(developer_remove_manager, lambda c: c.data and c.data.startswith("mgr_remove:"))
    dp.callback_query.register(manager_cancel_add, lambda c: c.data == "mgr_cancel_add")
    dp.callback_query.register(manager_team_back, lambda c: c.data == "mgr_team_back")

    # Analytics
    dp.callback_query.register(developer_analytics_menu, lambda c: c.data == "dev_analytics_menu")
    dp.callback_query.register(developer_daily_digest, lambda c: c.data == "dev_analytics_digest")
    dp.callback_query.register(developer_dropout_report, lambda c: c.data == "dev_analytics_funnel")
    dp.callback_query.register(developer_training_menu, lambda c: c.data == "dev_training_menu")
    dp.callback_query.register(developer_training_added, lambda c: c.data and c.data.startswith("dev_training_added:"))
    dp.callback_query.register(developer_training_added_page, lambda c: c.data and c.data.startswith("dev_training_added_page:"))
    dp.callback_query.register(developer_training_added_city_menu, lambda c: c.data and c.data.startswith("dev_training_added_city_menu:"))
    dp.callback_query.register(developer_training_added_city, lambda c: c.data and c.data.startswith("dev_training_added_city:"))
    dp.callback_query.register(developer_training_added_export, lambda c: c.data and c.data.startswith("dev_training_added_export:"))
    dp.callback_query.register(developer_training_added_clear_ask, lambda c: c.data and c.data.startswith("dev_training_added_clear_ask:"))
    dp.callback_query.register(developer_training_added_clear_cancel, lambda c: c.data and c.data.startswith("dev_training_added_clear_cancel:"))
    dp.callback_query.register(developer_training_added_clear_confirm, lambda c: c.data and c.data.startswith("dev_training_added_clear_confirm:"))
    dp.callback_query.register(developer_training_left, lambda c: c.data == "dev_training_left")
    dp.callback_query.register(developer_training_left_page, lambda c: c.data and c.data.startswith("dev_training_left_page:"))
    dp.callback_query.register(developer_training_promoted, lambda c: c.data and c.data.startswith("dev_training_promoted:"))
    dp.callback_query.register(developer_training_promoted_page, lambda c: c.data and c.data.startswith("dev_training_promoted_page:"))
    dp.callback_query.register(developer_training_rejected, lambda c: c.data and c.data.startswith("dev_training_rejected:"))
    dp.callback_query.register(developer_training_rejected_page, lambda c: c.data and c.data.startswith("dev_training_rejected_page:"))
    dp.callback_query.register(developer_training_promoted_export, lambda c: c.data and c.data.startswith("dev_training_promoted_export:"))
    dp.callback_query.register(developer_training_rejected_export, lambda c: c.data and c.data.startswith("dev_training_rejected_export:"))
    dp.callback_query.register(developer_reminder_history_menu, lambda c: c.data and (c.data == "dev_reminder_history" or c.data.startswith("dev_reminder_history_page:")))

    # Broadcasts & Surveys Handlers
    dp.callback_query.register(dev_main_broadcasts_handler, lambda c: c.data == "dev_broadcasts_menu")
    dp.callback_query.register(dev_surveys_menu_handler, lambda c: c.data == "dev_surveys_menu")
    dp.callback_query.register(dev_survey_create_start, lambda c: c.data == "dev_survey_create_start")
    dp.message.register(dev_survey_process_title, SurveyCreationStates.waiting_title)
    dp.callback_query.register(dev_survey_ask_photo_yes, lambda c: c.data == "dev_survey_ask_photo_yes")
    dp.callback_query.register(dev_survey_ask_photo_skip, lambda c: c.data == "dev_survey_ask_photo_skip")
    dp.callback_query.register(dev_survey_remove_photo, lambda c: c.data == "dev_survey_remove_photo")
    dp.message.register(dev_survey_process_photo, SurveyCreationStates.waiting_photo_decision)
    dp.message.register(dev_survey_process_photo, SurveyCreationStates.waiting_photo)
    dp.message.register(dev_survey_process_template, SurveyCreationStates.waiting_template)
    dp.callback_query.register(dev_survey_back_to_summary, lambda c: c.data == "dev_survey_back_to_summary")
    dp.callback_query.register(dev_survey_toggle_qtype, lambda c: c.data and c.data.startswith("dev_survey_toggle_qtype:"))
    dp.callback_query.register(dev_survey_reenter_template, lambda c: c.data == "dev_survey_reenter_template")
    dp.callback_query.register(dev_survey_preview_look, lambda c: c.data == "dev_survey_preview_look")
    dp.callback_query.register(dev_survey_to_roles, lambda c: c.data == "dev_survey_to_roles")
    dp.callback_query.register(dev_survey_toggle_role, lambda c: c.data and c.data.startswith("dev_survey_toggle_role:"))
    dp.callback_query.register(dev_survey_to_city, lambda c: c.data == "dev_survey_to_city")
    dp.callback_query.register(dev_survey_select_city, lambda c: c.data and c.data.startswith("dev_survey_select_city:"))
    dp.callback_query.register(dev_survey_launch, SurveyCreationStates.confirm_launch, lambda c: c.data == "dev_survey_launch")
    dp.callback_query.register(dev_surveys_list_handler, lambda c: c.data and c.data.startswith("dev_surveys_list:"))
    dp.callback_query.register(dev_survey_card_handler, lambda c: c.data and c.data.startswith("dev_survey_card:"))
    dp.callback_query.register(dev_survey_export_xlsx_handler, lambda c: c.data and c.data.startswith("dev_survey_export_xlsx:"))
    dp.callback_query.register(dev_survey_del_confirm_handler, lambda c: c.data and c.data.startswith("dev_survey_del_confirm:"))
    dp.callback_query.register(dev_survey_del_do_handler, lambda c: c.data and c.data.startswith("dev_survey_del_do:"))
    dp.callback_query.register(dev_surveys_clear_closed_confirm_handler, lambda c: c.data == "dev_surveys_clear_closed_confirm")
    dp.callback_query.register(dev_surveys_clear_closed_do_handler, lambda c: c.data == "dev_surveys_clear_closed_do")

    # News & Categories Handlers
    dp.callback_query.register(dev_news_menu_handler, lambda c: c.data == "dev_news_menu")
    dp.callback_query.register(dev_news_categories_menu_handler, lambda c: c.data == "dev_news_categories_menu")
    dp.callback_query.register(dev_news_cat_add_start, lambda c: c.data == "dev_news_cat_add")
    dp.message.register(dev_news_cat_process_name, NewsCategoryStates.waiting_name)
    dp.callback_query.register(dev_news_cat_delete_handler, lambda c: c.data and c.data.startswith("dev_news_cat_del:"))

    dp.callback_query.register(dev_news_create_start, lambda c: c.data == "dev_news_create_start")
    dp.message.register(dev_news_process_content, NewsCreationStates.waiting_content)
    dp.callback_query.register(dev_news_toggle_cat_handler, lambda c: c.data and c.data.startswith("dev_news_toggle_cat:"))
    dp.callback_query.register(dev_news_to_roles_handler, lambda c: c.data == "dev_news_to_roles")
    dp.callback_query.register(dev_news_back_to_cats_handler, lambda c: c.data == "dev_news_back_to_cats")
    dp.callback_query.register(dev_news_toggle_role_handler, lambda c: c.data and c.data.startswith("dev_news_toggle_role:"))
    dp.callback_query.register(dev_news_to_city_handler, lambda c: c.data == "dev_news_to_city")
    dp.callback_query.register(dev_news_select_city_handler, lambda c: c.data and c.data.startswith("dev_news_select_city:"))
    dp.callback_query.register(dev_news_ai_improve_handler, lambda c: c.data == "dev_news_ai_improve")
    dp.callback_query.register(dev_news_revert_orig_handler, lambda c: c.data == "dev_news_revert_orig")
    dp.callback_query.register(dev_news_toggle_req_handler, lambda c: c.data == "dev_news_toggle_req")
    dp.callback_query.register(dev_news_launch_handler, NewsCreationStates.confirm_dispatch, lambda c: c.data == "dev_news_launch")
    dp.callback_query.register(dev_news_history_handler, lambda c: c.data and (c.data == "dev_news_history" or c.data.startswith("dev_news_history:")))
    dp.callback_query.register(dev_news_view_handler, lambda c: c.data and c.data.startswith("dev_news_view:"))
    dp.callback_query.register(dev_news_toggle_lock_handler, lambda c: c.data and c.data.startswith("dev_news_toggle_lock:"))
    dp.callback_query.register(dev_news_report_handler, lambda c: c.data and c.data.startswith("dev_news_report:"))
    dp.callback_query.register(dev_news_weekly_report_handler, lambda c: c.data == "dev_news_weekly_report")

    # Attestation Handlers
    from bot.menus.attestation import register_attestation_handlers
    register_attestation_handlers(dp)

    # Raffles Handlers
    from bot.menus.raffles import register_raffle_handlers
    register_raffle_handlers(dp)

    # Instructions Handlers
    from bot.menus.instructions import register_instructions_handlers
    register_instructions_handlers(dp)
