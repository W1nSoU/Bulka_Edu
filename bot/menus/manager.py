import asyncio
import html
import json
from datetime import datetime, timedelta
import pytz

from pathlib import Path
from typing import Optional, Union

from aiogram import Dispatcher
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    Message,
    InputMediaPhoto,
    InputMediaVideo,
    FSInputFile
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import StatesGroup, State
from aiogram.exceptions import TelegramBadRequest

from bot.config import TIMEZONE, DAYS_TOTAL
from bot.state import SearchStates
from database.hr import is_privileged_user
from database.users import (
    get_manager_interns, 
    get_user_details, 
    get_user_by_username,
    get_interns_in_progress_for_manager,
    get_inactive_interns_for_manager,
    register_user,
    set_intern_extra,
    delete_user,
    update_user_role,
    log_training_event,
    get_user_progress,
    get_manager_team_users,
    get_manager_workers,
    get_manager_interns_full,
)
from bot.services.developer_actions import get_user_days_report, _format_last_activity
from bot.constants import AVAILABLE_ROLES, AVAILABLE_CITIES, AVAILABLE_SHOPS
from database.positions import get_searchable_roles
from database.tokens import generate_token
from database.shops import get_shops_by_city
from bot.utils import get_user_avatar_input, _send_or_edit_card_photo

class ManagerStates(StatesGroup):
    waiting_search_intern = State()
    waiting_search_worker = State()
    waiting_add_intern_city = State()
    waiting_add_intern_shop = State()
    waiting_add_intern_role = State()
    waiting_confirm_remove = State()
    waiting_remind_topic_select = State()

async def _ensure_manager(callback: CallbackQuery) -> bool:
    user_id = callback.from_user.id
    from database.managers import is_manager_user
    from database.hr import is_developer_user, is_hr_user
    if not (await is_manager_user(user_id) or await is_hr_user(user_id) or await is_developer_user(user_id)):
        await callback.answer("⛔️ Доступ заборонено.", show_alert=True)
        return False
    return True

PAGE_SIZE = 10

MANAGER_IMG_DIR = Path("img/manager")
PHOTO_MGR_MAIN = MANAGER_IMG_DIR / "kerivn_option1_bakery.jpg"
PHOTO_MGR_PANEL = MANAGER_IMG_DIR / "kerivn_sweets_menu.jpg"
PHOTO_MGR_TEAM = MANAGER_IMG_DIR / "kerivn_lists_clipboard.jpg"
PHOTO_MGR_STUDY = MANAGER_IMG_DIR / "kerivn_learning_format.jpg"
PHOTO_MGR_MATERIALS = MANAGER_IMG_DIR / "kerivn_books_study.jpg"
PHOTO_MGR_TRAINING = MANAGER_IMG_DIR / "kerivn_training_v2.jpg"

MANAGER_PHOTO_PATH = PHOTO_MGR_PANEL if PHOTO_MGR_PANEL.exists() else (Path("img/k_menu.jpg") if Path("img/k_menu.jpg").exists() else Path("img/kerivn.png"))
_MANAGER_PHOTO_FILE_IDS: dict[str, str] = {}

def _decode_manager_card_back(ret_code: str) -> str:
    if not ret_code or ret_code == "team":
        return "mgr_my_team"
    if ret_code == "active":
        return "mgr_active"
    if ret_code == "completed":
        return "mgr_completed"
    if ret_code == "inactive":
        return "mgr_inactive"
    if ret_code == "filters":
        return "mgr_filters_menu"
    if ret_code in ("all", "all_in"):
        return "mgr_all_workers_menu"
    if ret_code.startswith("role_"):
        r_idx = ret_code.split("_", 1)[1]
        return f"mgr_filter_role:{r_idx}"
    if ret_code.startswith("city_"):
        c_idx = ret_code.split("_", 1)[1]
        return f"mgr_filter_city:{c_idx}"
    if ret_code.startswith("in_"):
        p = ret_code.split("_", 1)[1]
        return f"mgr_interns_list:{p}"
    if ret_code.startswith("wk_"):
        p = ret_code.split("_", 1)[1]
        return f"mgr_workers_list:{p}"
    if ret_code.startswith("mgr_"):
        return ret_code
    return "mgr_my_team"

def _manager_main_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="👥 Мої працівники", callback_data="mgr_my_team")],
        [InlineKeyboardButton(text="📚 Навчання", callback_data="mgr_study_root")],
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="main_menu")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

async def _edit_menu_message(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup,
    as_photo: bool = True,
    photo_path: Optional[Union[str, Path]] = None,
):
    """
    Helper to edit manager menu messages:
    - If as_photo=True and message has photo:
        - If current photo matches target photo, edits caption in place.
        - If current photo is different (e.g. intern card avatar or other section), edits media to target photo.
    - If as_photo=True and message is text (or edit fails):
        - Deletes old text message and sends answer_photo.
    - If as_photo=False (for long text lists):
        - If message had photo, deletes and sends text.
        - Otherwise edits text in place.
    """
    global _MANAGER_PHOTO_FILE_IDS
    if not message:
        return

    target_path = Path(photo_path) if photo_path else MANAGER_PHOTO_PATH
    if not target_path.exists():
        target_path = MANAGER_PHOTO_PATH

    has_photo = bool(getattr(message, "photo", None))
    current_file_id = message.photo[-1].file_id if has_photo and message.photo else None
    target_key = str(target_path)
    cached_file_id = _MANAGER_PHOTO_FILE_IDS.get(target_key)

    # Text-only screen requested (e.g. large text list):
    if not as_photo:
        if has_photo:
            try:
                await message.delete()
            except Exception:
                pass
            await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
            return
        try:
            await message.edit_text(text, reply_markup=reply_markup, parse_mode="HTML")
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return
            try:
                await message.delete()
            except Exception:
                pass
            await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
            return
        except Exception:
            try:
                await message.delete()
            except Exception:
                pass
            await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
            return

    # as_photo=True:
    if has_photo and target_path.exists():
        # If we know target photo file_id and it matches current message, edit caption in place
        if cached_file_id and current_file_id == cached_file_id:
            try:
                await message.edit_caption(caption=text, reply_markup=reply_markup, parse_mode="HTML")
                return
            except TelegramBadRequest as e:
                if "message is not modified" in str(e):
                    return
                if "message caption is too long" in str(e):
                    try:
                        await message.delete()
                    except Exception:
                        pass
                    await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
                    return
            except Exception:
                pass

        # Otherwise (photo is different or first visit), edit media to target section photo
        photo_media = cached_file_id if cached_file_id else FSInputFile(str(target_path))
        try:
            media = InputMediaPhoto(media=photo_media, caption=text, parse_mode="HTML")
            res = await message.edit_media(media=media, reply_markup=reply_markup)
            if res and hasattr(res, "photo") and res.photo:
                _MANAGER_PHOTO_FILE_IDS[target_key] = res.photo[-1].file_id
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return
            if "message caption is too long" in str(e):
                try:
                    await message.delete()
                except Exception:
                    pass
                await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
                return
            if cached_file_id:
                try:
                    media = InputMediaPhoto(media=FSInputFile(str(target_path)), caption=text, parse_mode="HTML")
                    res = await message.edit_media(media=media, reply_markup=reply_markup)
                    if res and hasattr(res, "photo") and res.photo:
                        _MANAGER_PHOTO_FILE_IDS[target_key] = res.photo[-1].file_id
                    return
                except Exception:
                    pass
            try:
                await message.edit_caption(caption=text, reply_markup=reply_markup, parse_mode="HTML")
                return
            except Exception:
                pass
        except Exception:
            pass

    # Message was text-only or edit failed: delete old and send photo
    try:
        await message.delete()
    except Exception:
        pass

    if target_path.exists():
        try:
            photo_media = cached_file_id if cached_file_id else FSInputFile(str(target_path))
            res = await message.answer_photo(
                photo=photo_media,
                caption=text,
                reply_markup=reply_markup,
                parse_mode="HTML"
            )
            if res and hasattr(res, "photo") and res.photo:
                _MANAGER_PHOTO_FILE_IDS[target_key] = res.photo[-1].file_id
            return
        except Exception:
            if cached_file_id:
                try:
                    res = await message.answer_photo(
                        photo=FSInputFile(str(target_path)),
                        caption=text,
                        reply_markup=reply_markup,
                        parse_mode="HTML"
                    )
                    if res and hasattr(res, "photo") and res.photo:
                        _MANAGER_PHOTO_FILE_IDS[target_key] = res.photo[-1].file_id
                    return
                except Exception:
                    pass

    await message.answer(text, reply_markup=reply_markup, parse_mode="HTML")

async def manager_menu(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_manager(callback):
        return
    
    await state.clear()
    text = "👔 <b>Панель Керівника</b>\n\nОберіть потрібний розділ:"
    kb = _manager_main_keyboard()
    
    await _edit_menu_message(callback.message, text, kb, photo_path=PHOTO_MGR_PANEL)     
    await callback.answer()

# --- Section 1: Мої працівники ---

async def manager_my_team_menu(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_manager(callback):
        return
    await state.clear()
    text = (
        "👥 <b>Мої працівники</b>\n\n"
        "Керування працівниками та стажерами вашого магазину.\n"
        "Оберіть дію:"
    )
    buttons = [
        [InlineKeyboardButton(text="👥 Усі працівники", callback_data="mgr_all_workers_menu")],
        [InlineKeyboardButton(text="🔎 Пошук", callback_data="mgr_search_worker")],
        [InlineKeyboardButton(text="🔍 Фільтри", callback_data="mgr_filters_menu")],
        [InlineKeyboardButton(text="➕ Додати стажера", callback_data="mgr_add")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="manager_menu")]
    ]
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_all_workers_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    text = (
        "👥 <b>Усі працівники та стажери</b>\n\n"
        "Оберіть формат перегляду команди вашого магазину:"
    )
    buttons = [
        [InlineKeyboardButton(text="📋 Список усіх (текстом)", callback_data="mgr_list_all_text")],
        [InlineKeyboardButton(text="🎓 Стажери (картки)", callback_data="mgr_interns_list:0")],
        [InlineKeyboardButton(text="💼 Працівники (картки)", callback_data="mgr_workers_list:0")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_my_team")]
    ]
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_list_all_text(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    team = await get_manager_team_users(callback.from_user.id)
    if not team:
        await _edit_menu_message(
            callback.message,
            "📭 У вашому магазині поки що немає закріплених працівників або стажерів.",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_all_workers_menu")]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer()
        return

    interns = [u for u in team if not u.get("is_worker") and u.get("role") != "Працівник" and u.get("status") != "Працівник"]
    workers = [u for u in team if u.get("is_worker") or u.get("role") == "Працівник" or u.get("status") == "Працівник"]

    lines = ["📋 <b>Список команди вашого магазину:</b>\n"]
    if interns:
        lines.append(f"🎓 <b>Стажери ({len(interns)}):</b>")
        for idx, u in enumerate(interns, 1):
            name = html.escape(u.get("full_name") or u.get("username") or f"ID {u.get('user_id')}")
            role = html.escape(u.get("role") or "Стажер")
            day = u.get("current_block") or 1
            lines.append(f"{idx}. {name} — <i>{role}</i> (День {day})")
        lines.append("")

    if workers:
        lines.append(f"💼 <b>Працівники ({len(workers)}):</b>")
        for idx, u in enumerate(workers, 1):
            name = html.escape(u.get("full_name") or u.get("username") or f"ID {u.get('user_id')}")
            role = html.escape(u.get("role") or "Працівник")
            lines.append(f"{idx}. {name} — <i>{role}</i>")
        lines.append("")

    lines.append(f"<i>Всього людей у команді: {len(team)}</i>")
    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3950] + "\n\n<i>...частину списку скорочено...</i>"

    buttons = [[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_all_workers_menu")]]
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), as_photo=False)
    await callback.answer()

async def manager_interns_list(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    page = int(callback.data.split(":")[1])
    interns = await get_manager_interns_full(callback.from_user.id)
    if not interns:
        await _edit_menu_message(
            callback.message,
            "📭 Немає стажерів у вашому магазині.",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_all_workers_menu")]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer()
        return

    total = len(interns)
    total_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(0, min(page, total_pages - 1))
    slice_interns = interns[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]

    buttons = []
    for intern in slice_interns:
        name = intern.get("full_name") or intern.get("username") or f"ID {intern.get('user_id')}"
        uid = intern.get("user_id")
        day = intern.get("current_block", 1)
        buttons.append([InlineKeyboardButton(
            text=f"🎓 {name} (День {day})",
            callback_data=f"mgr_view_intern_{uid}:in_{page}"
        )])

    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Попередня", callback_data=f"mgr_interns_list:{page - 1}"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Наступна ➡️", callback_data=f"mgr_interns_list:{page + 1}"))
    if nav_row:
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_all_workers_menu")])
    text = f"🎓 <b>Стажери магазину</b> (Стор. {page + 1}/{total_pages})\nОберіть для перегляду картки:"
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_workers_list(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    page = int(callback.data.split(":")[1])
    workers = await get_manager_workers(callback.from_user.id)
    if not workers:
        await _edit_menu_message(
            callback.message,
            "📭 Немає постійних працівників у вашому магазині.",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_all_workers_menu")]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer()
        return

    total = len(workers)
    total_pages = (total + PAGE_SIZE - 1) // PAGE_SIZE
    page = max(0, min(page, total_pages - 1))
    slice_workers = workers[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]

    buttons = []
    for worker in slice_workers:
        name = worker.get("full_name") or worker.get("username") or f"ID {worker.get('user_id')}"
        uid = worker.get("user_id")
        role = worker.get("role") or "Працівник"
        buttons.append([InlineKeyboardButton(
            text=f"💼 {name} ({role})",
            callback_data=f"mgr_view_intern_{uid}:wk_{page}"
        )])

    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Попередня", callback_data=f"mgr_workers_list:{page - 1}"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Наступна ➡️", callback_data=f"mgr_workers_list:{page + 1}"))
    if nav_row:
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_all_workers_menu")])
    text = f"💼 <b>Працівники магазину</b> (Стор. {page + 1}/{total_pages})\nОберіть для перегляду картки:"
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

# --- Isolated Search ---

async def manager_search_worker_start(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_manager(callback):
        return
    await state.set_state(ManagerStates.waiting_search_worker)
    text = (
        "🔎 <b>Пошук працівника або стажера</b>\n\n"
        "Введіть Telegram ID або ім'я/прізвище людини для пошуку серед працівників вашого магазину:"
    )
    buttons = [[InlineKeyboardButton(text="❌ Скасувати", callback_data="mgr_my_team")]]
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_search_worker_process(message: Message, state: FSMContext):
    user_id = message.from_user.id
    from database.managers import is_manager_user
    from database.hr import is_developer_user, is_hr_user
    if not (await is_manager_user(user_id) or await is_hr_user(user_id) or await is_developer_user(user_id)):
        return

    query = (message.text or "").strip().lower()
    await state.clear()

    team = await get_manager_team_users(user_id)
    matched = []
    for u in team:
        uid_str = str(u.get("user_id", ""))
        full_name = (u.get("full_name") or "").lower()
        username = (u.get("username") or "").lower()
        if query == uid_str or query in full_name or query in username:
            matched.append(u)

    if not matched:
        await message.answer(
            f"🔍 За запитом «{message.text}» серед команди вашого магазину нікого не знайдено.\n\n"
            "<i>Зверніть увагу: пошук здійснюється виключно серед працівників та стажерів вашого магазину.</i>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🔎 Спробувати знову", callback_data="mgr_search_worker")],
                [InlineKeyboardButton(text="👥 До працівників", callback_data="mgr_my_team")]
            ]),
            parse_mode="HTML"
        )
        return

    buttons = []
    for u in matched[:15]:
        name = u.get("full_name") or u.get("username") or f"ID {u.get('user_id')}"
        uid = u.get("user_id")
        role = u.get("role") or ("Працівник" if u.get("is_worker") else "Стажер")
        prefix = "💼" if (u.get("is_worker") or role == "Працівник") else "🎓"
        buttons.append([InlineKeyboardButton(text=f"{prefix} {name} ({role})", callback_data=f"mgr_view_intern_{uid}:team")])

    buttons.append([InlineKeyboardButton(text="👥 До працівників", callback_data="mgr_my_team")])
    await message.answer(
        f"🔍 <b>Знайдено ({len(matched)}):</b>\nОберіть для перегляду картки:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        parse_mode="HTML"
    )

# --- Filters Menu ---

async def manager_filters_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    text = (
        "🔍 <b>Фільтри працівників</b>\n\n"
        "Оберіть критерій для фільтрації:"
    )
    buttons = [
        [InlineKeyboardButton(text="💼 За посадою", callback_data="mgr_by_role")],
        [InlineKeyboardButton(text="🚀 Активні стажери", callback_data="mgr_active")],
        [InlineKeyboardButton(text="🎉 Завершили навчання", callback_data="mgr_completed")],
        [InlineKeyboardButton(text="⏱️ Активні працівники (взаємодія)", callback_data="mgr_filter_recent_activity")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_my_team")]
    ]
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_filter_recent_activity(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    team = await get_manager_team_users(callback.from_user.id)
    if not team:
        await _edit_menu_message(
            callback.message,
            "📭 Немає працівників чи стажерів у вашому магазині.",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_filters_menu")]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer()
        return

    lines = ["⏱️ <b>Активність команди (остання взаємодія з ботом):</b>\n"]
    for idx, u in enumerate(team, 1):
        name = html.escape(u.get("full_name") or u.get("username") or f"ID {u.get('user_id')}")
        role = html.escape(u.get("role") or ("Працівник" if u.get("is_worker") else "Стажер"))
        last_act = _format_last_activity(u.get("last_activity"))
        prefix = "💼" if (u.get("is_worker") or role == "Працівник") else "🎓"
        lines.append(f"{idx}. {prefix} <b>{name}</b> ({role})\n    🕒 {last_act}")

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3950] + "\n\n<i>...частину списку скорочено...</i>"

    buttons = [[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_filters_menu")]]
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), as_photo=False)
    await callback.answer()

# --- Helper to list interns ---
async def _list_interns_generic(
    callback: CallbackQuery,
    interns: list,
    title: str,
    empty_msg: str,
    *,
    mark_completed: bool = False,
    back_callback: str = "mgr_my_team",
    ret_code: str = "team"
):
    if not interns:
        await _edit_menu_message(
            callback.message,
            f"{empty_msg}",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer()
        return

    text = f"{title}\n\n"
    buttons = []
    
    for intern in interns[:50]:
        name = intern.get("full_name") or intern.get("username") or f"ID {intern.get('user_id')}"
        uid = intern.get("user_id")
        role = intern.get("role", "Стажер")
        is_worker = intern.get("is_worker") or role == "Працівник" or intern.get("status") == "Працівник"
        if is_worker:
            suffix = f"Працівник ({role})"
            prefix = "💼"
        elif mark_completed:
            suffix = "Завершено"
            prefix = "🎉"
        else:
            current_block = intern.get("current_block", 1)
            suffix = f"День {current_block}"
            prefix = "🎓"
        buttons.append([InlineKeyboardButton(
            text=f"{prefix} {name} ({suffix})",
            callback_data=f"mgr_view_intern_{uid}:{ret_code}"
        )])
    
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)])
    
    await _edit_menu_message(
        callback.message,
        text + "Оберіть людину для перегляду деталей:", 
        InlineKeyboardMarkup(inline_keyboard=buttons),
        photo_path=PHOTO_MGR_TEAM
    )
    await callback.answer()

# --- Handlers for filter buttons ---

async def manager_active_interns(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    interns = await get_interns_in_progress_for_manager(callback.from_user.id)
    await _list_interns_generic(
        callback, 
        interns, 
        "🚀 <b>Активні стажери:</b>", 
        "📭 Немає активних стажерів.",
        back_callback="mgr_filters_menu",
        ret_code="active"
    )

async def manager_completed_interns(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    
    all_interns = await get_manager_interns(callback.from_user.id)
    completed = []
    
    from database.positions import get_days_count_for_role
    for intern in all_interns:
        progress = await get_user_progress(intern['user_id'])
        completed_count = sum(1 for p in progress if p.get('completed'))
        role = intern.get('role')
        role_days = await get_days_count_for_role(role) if role else DAYS_TOTAL
        if completed_count >= role_days:
            completed.append(intern)
            
    await _list_interns_generic(
        callback,
        completed,
        "🎉 <b>Завершили навчання:</b>",
        "📭 Немає стажерів, що завершили навчання.",
        mark_completed=True,
        back_callback="mgr_filters_menu",
        ret_code="completed"
    )

async def manager_inactive_interns(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    interns = await get_inactive_interns_for_manager(callback.from_user.id, days=3)
    await _list_interns_generic(
        callback, 
        interns, 
        "😴 <b>Неактивні ≥3 дн.:</b>", 
        "🎉 Всі стажери активні!",
        back_callback="mgr_filters_menu",
        ret_code="inactive"
    )

async def manager_all_interns(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    interns = await get_manager_interns(callback.from_user.id)
    await _list_interns_generic(
        callback, 
        interns, 
        "📋 <b>Усі стажери:</b>", 
        "📭 Список стажерів порожній.",
        back_callback="mgr_all_workers_menu",
        ret_code="all_in"
    )

async def manager_by_city_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    interns = await get_manager_interns(callback.from_user.id)
    cities_in_db = set(i.get('city') for i in interns if i.get('city'))
    
    buttons = []
    for i, city in enumerate(AVAILABLE_CITIES):
        if city in cities_in_db:
            buttons.append([InlineKeyboardButton(text=city, callback_data=f"mgr_filter_city:{i}")])
    
    if not buttons:
        await callback.answer("Міста не вказані у стажерів.", show_alert=True)
        return

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_filters_menu")])
    await _edit_menu_message(callback.message, "🏙️ Оберіть місто:", InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_filter_city(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    try:
        city_idx = int(callback.data.split(":", 1)[1])
        city = AVAILABLE_CITIES[city_idx]
    except (ValueError, IndexError):
        await callback.answer("Помилка вибору міста.", show_alert=True)
        return

    interns = await get_manager_interns(callback.from_user.id)
    filtered = [i for i in interns if i.get('city') == city]
    await _list_interns_generic(
        callback, 
        filtered, 
        f"🏙️ <b>Стажери: {city}</b>", 
        "📭 Немає стажерів у цьому місті.",
        back_callback="mgr_by_city",
        ret_code=f"city_{city_idx}"
    )

FORBIDDEN_MANAGER_ASSIGN_ROLES_LOWER = {
    "керівник",
    "керівник стажер",
    "територіал",
    "працівник офісу",
    "наглядач",
    "developer",
    "dev",
    "адміністратор",
    "hr",
}


def is_forbidden_manager_assign_role(role: Optional[str]) -> bool:
    """Перевіряє, чи є роль системною/керівною, яку керівник не має права призначати стажерам."""
    if not role:
        return True
    return role.strip().casefold() in FORBIDDEN_MANAGER_ASSIGN_ROLES_LOWER


async def _get_manager_add_roles() -> list[str]:
    """
    Повертає список доступних для вибору посад (без Керівника, Адміністратора, Developer та інших системних ролей).
    Джерело правди: таблиця positions у БД.
    Якщо в БД порожньо або виникла помилка — fallback до AVAILABLE_ROLES.
    """
    try:
        from database.positions import get_all_positions
        positions = await get_all_positions()
        db_roles = [
            p["name"].strip() for p in positions
            if p.get("name") and not is_forbidden_manager_assign_role(p["name"])
        ]
        if db_roles:
            seen = set()
            unique_roles = []
            for r in db_roles:
                if r not in seen:
                    seen.add(r)
                    unique_roles.append(r)
            return unique_roles
    except Exception:
        pass
    return [r for r in AVAILABLE_ROLES if not is_forbidden_manager_assign_role(r)]


def _render_add_roles_keyboard(
    roles: list[str],
    page: int = 0,
    page_size: int = 8,
    back_target: str = "mgr_add"
) -> InlineKeyboardMarkup:
    total_pages = max(1, (len(roles) + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))

    start_idx = page * page_size
    page_roles = roles[start_idx:start_idx + page_size]

    buttons = []
    i = 0
    while i < len(page_roles):
        r1 = page_roles[i]
        idx1 = start_idx + i
        label1 = r1[:30] + "..." if len(r1) > 30 else r1

        if len(r1) > 22 or (i + 1 >= len(page_roles)):
            buttons.append([InlineKeyboardButton(text=f"💼 {label1}", callback_data=f"add_role:{idx1}")])
            i += 1
        else:
            r2 = page_roles[i + 1]
            idx2 = start_idx + i + 1
            if len(r2) > 22:
                buttons.append([InlineKeyboardButton(text=f"💼 {label1}", callback_data=f"add_role:{idx1}")])
                i += 1
            else:
                label2 = r2[:30] + "..." if len(r2) > 30 else r2
                buttons.append([
                    InlineKeyboardButton(text=f"💼 {label1}", callback_data=f"add_role:{idx1}"),
                    InlineKeyboardButton(text=f"💼 {label2}", callback_data=f"add_role:{idx2}")
                ])
                i += 2

    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton(text="⬅️ Попередня", callback_data=f"add_role_page:{page - 1}"))
        nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="add_role_noop"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton(text="Наступна ➡️", callback_data=f"add_role_page:{page + 1}"))
        buttons.append(nav_row)

    back_text = "⬅️ Назад (до міст)" if back_target == "mgr_add" else "⬅️ Назад"
    buttons.append([InlineKeyboardButton(text=back_text, callback_data=back_target)])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def manager_by_role_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    team = await get_manager_team_users(callback.from_user.id)
    roles_in_db = set(i.get('role') for i in team if i.get('role'))
    all_roles = await _get_manager_add_roles()

    buttons = []
    for i, role in enumerate(all_roles):
        if role in roles_in_db:
            label = role[:30] + "..." if len(role) > 30 else role
            buttons.append([InlineKeyboardButton(text=f"💼 {label}", callback_data=f"mgr_filter_role:{i}")])
    
    if not buttons:
        await _edit_menu_message(
            callback.message,
            "📭 У працівників вашого магазину ще не вказано посад.",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_filters_menu")]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer()
        return

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_filters_menu")])
    await _edit_menu_message(callback.message, "💼 <b>Фільтр за посадою</b>\n\nОберіть посаду:", InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_filter_role(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    try:
        role_idx = int(callback.data.split(":", 1)[1])
        all_roles = await _get_manager_add_roles()
        role = all_roles[role_idx]
    except (ValueError, IndexError):
        await callback.answer("Помилка вибору посади.", show_alert=True)
        return

    team = await get_manager_team_users(callback.from_user.id)
    filtered = [i for i in team if i.get('role') == role]
    await _list_interns_generic(
        callback, 
        filtered, 
        f"💼 <b>Працівники та стажери: {role}</b>", 
        "📭 Немає людей на цій посаді.",
        back_callback="mgr_by_role",
        ret_code=f"role_{role_idx}"
    )

# --- Section 2: Навчання (Курс керівника & Матеріали) ---

async def manager_study_root_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    text = (
        "📚 <b>Розділ «Навчання»</b>\n\n"
        "Оберіть необхідний розділ:\n\n"
        "• <b>Навчання керівника</b> — програма навчання та матеріали курсу для посади «Керівник»\n"
        "• <b>Матеріали</b> — навчальні матеріали інших посад (режим читання) та нагадування тем"
    )
    buttons = [
        [InlineKeyboardButton(text="🎓 Навчання керівника", callback_data="mgr_training_course")],
        [InlineKeyboardButton(text="📚 Матеріали", callback_data="mgr_materials_catalog")],
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="manager_menu")]
    ]
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_STUDY)
    await callback.answer()

async def manager_training_course_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    role = "Керівник"
    from database.materials import get_days_for_role
    days = await get_days_for_role(role)
    if not days:
        days = [1, 2, 3, 4, 5]
    else:
        days = sorted(set(days))

    text = (
        "🎓 <b>Навчання керівника</b>\n\n"
        "Матеріали та завдання навчального курсу для посади «Керівник».\n"
        "Оберіть день для перегляду:"
    )
    buttons = []
    row = []
    for d in days:
        row.append(InlineKeyboardButton(text=f"День {d}", callback_data=f"mgr_tr_day:{d}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_study_root")])
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TRAINING)
    await callback.answer()

def _parse_media_file_list(content: str) -> list[str]:
    """Parses a JSON array of Telegram file IDs into non-empty strings."""
    if not content:
        return []
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item).strip() for item in parsed if str(item).strip()]


def _parse_text_pages(content: str) -> list[dict]:
    """Parses text material content and filters out completely empty pages."""
    if not content:
        return []
    from bot.handlers import parse_material_content

    pages = parse_material_content(content)
    return [
        p for p in pages
        if (p.get("text") or "").strip() or p.get("photo")
    ]


def _summarize_material_item(material: dict) -> tuple[str, str, int]:
    """Returns (icon, count_label, item_count) for a day overview material row."""
    m_type = material.get("content_type") or ""
    content = material.get("content") or ""
    url = (material.get("resource_url") or "").strip()

    if m_type == "text":
        count = len(_parse_text_pages(content))
        return ("📖", f"{count} стор.", count)
    if m_type == "photo_files":
        count = len(_parse_media_file_list(content))
        return ("🖼", f"{count} фото", count)
    if m_type == "video_files":
        count = len(_parse_media_file_list(content))
        return ("🎬", f"{count} відео", count)
    if m_type == "video":
        has_link = bool(url or content.strip())
        return ("🎬", "посилання" if has_link else "порожньо", 1 if has_link else 0)
    return ("📄", "матеріал", 1)


def _truncate_button_title(title: str, max_len: int = 36) -> str:
    clean = (title or "").strip()
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 1].rstrip() + "…"


def _build_manager_material_keyboard(
    scope: str,
    day: int,
    material_id: int,
    page: int,
    total_pages: int,
    back_to_day_cb: str,
) -> InlineKeyboardMarkup:
    buttons = []
    if total_pages > 1:
        nav_row = []
        if page > 0:
            nav_row.append(
                InlineKeyboardButton(
                    text="⬅️",
                    callback_data=f"mgr_mat_read:{scope}:{day}:{material_id}:{page - 1}",
                )
            )
        nav_row.append(
            InlineKeyboardButton(
                text=f"{page + 1}/{total_pages}",
                callback_data="mgr_mat_noop",
            )
        )
        if page < total_pages - 1:
            nav_row.append(
                InlineKeyboardButton(
                    text="➡️",
                    callback_data=f"mgr_mat_read:{scope}:{day}:{material_id}:{page + 1}",
                )
            )
        buttons.append(nav_row)

    buttons.append([InlineKeyboardButton(text="⬅️ До матеріалів дня", callback_data=back_to_day_cb)])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


async def _delete_message_safely(message: Optional[Message]) -> None:
    if not message:
        return
    try:
        await message.delete()
    except Exception:
        pass


async def _send_or_edit_manager_text_page(
    message: Optional[Message],
    text: str,
    reply_markup: InlineKeyboardMarkup,
    *,
    allow_edit: bool = True,
) -> None:
    if not message:
        return
    truncated = text[:4000]
    has_media = bool(
        getattr(message, "photo", None)
        or getattr(message, "video", None)
        or getattr(message, "document", None)
    )
    if allow_edit and not has_media and getattr(message, "text", None) is not None:
        try:
            await message.edit_text(truncated, reply_markup=reply_markup, parse_mode="HTML")
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return
            if "can't parse entities" in str(e).lower():
                try:
                    await message.edit_text(truncated, reply_markup=reply_markup, parse_mode=None)
                    return
                except Exception:
                    pass
        except Exception:
            pass

    if allow_edit:
        await _delete_message_safely(message)
    try:
        await message.answer(truncated, reply_markup=reply_markup, parse_mode="HTML")
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            await message.answer(truncated, reply_markup=reply_markup, parse_mode=None)
        else:
            raise


async def _send_or_edit_manager_media_page(
    message: Optional[Message],
    media_type: str,
    file_id: str,
    caption: str,
    reply_markup: InlineKeyboardMarkup,
) -> None:
    if not message:
        return
    is_photo = media_type == "photo"
    current_matches = bool(getattr(message, "photo", None)) if is_photo else bool(getattr(message, "video", None))

    if current_matches:
        media = (
            InputMediaPhoto(media=file_id, caption=caption, parse_mode="HTML")
            if is_photo
            else InputMediaVideo(media=file_id, caption=caption, parse_mode="HTML")
        )
        try:
            await message.edit_media(media=media, reply_markup=reply_markup)
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return
        except Exception:
            pass

    await _delete_message_safely(message)
    send_fn = message.answer_photo if is_photo else message.answer_video
    media_kw = {"photo": file_id} if is_photo else {"video": file_id}
    try:
        await send_fn(**media_kw, caption=caption, reply_markup=reply_markup, parse_mode="HTML")
    except TelegramBadRequest as e:
        if "can't parse entities" in str(e).lower():
            await send_fn(**media_kw, caption=caption, reply_markup=reply_markup, parse_mode=None)
        else:
            raise


async def _render_manager_day_materials(
    callback: CallbackQuery,
    *,
    scope: str,
    role: str,
    day: int,
    header: str,
    empty_text: str,
    test_text: str,
    back_buttons: list[list[InlineKeyboardButton]],
    photo_path: Path,
) -> None:
    """Renders a clean day materials summary with clickable buttons instead of raw DB JSON."""
    from database.materials import get_materials_for_day, get_test_by_role_and_day

    materials = await get_materials_for_day(role, day)
    test = await get_test_by_role_and_day(role, day)

    lines = [f"{header}\n"]
    buttons: list[list[InlineKeyboardButton]] = []

    if not materials and not test:
        lines.append(empty_text)
    else:
        if materials:
            for idx, m in enumerate(materials, 1):
                m_type = m.get("content_type", "матеріал")
                title = m.get("title") or f"{m_type.capitalize()} #{idx}"
                icon, count_label, _ = _summarize_material_item(m)
                lines.append(f"{idx}. {icon} <b>{html.escape(title)}</b> ({html.escape(count_label)})")
                mat_id = m.get("id")
                if mat_id is not None:
                    short_title = _truncate_button_title(title)
                    buttons.append([
                        InlineKeyboardButton(
                            text=f"{icon} {short_title} ({count_label})",
                            callback_data=f"mgr_mat_read:{scope}:{day}:{mat_id}:0",
                        )
                    ])
            lines.append("\n<i>Оберіть матеріал нижче для перегляду:</i>")
        if test:
            if materials:
                lines.append("")
            lines.append(test_text)

    text = "\n".join(lines)
    if len(text) > 4000:
        text = text[:3950] + "\n\n<i>...список скорочено...</i>"

    buttons.extend(back_buttons)
    await _edit_menu_message(
        callback.message,
        text,
        InlineKeyboardMarkup(inline_keyboard=buttons),
        photo_path=photo_path,
    )
    await callback.answer()


async def manager_training_day_view(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    try:
        day = int(callback.data.split(":")[1])
    except (ValueError, IndexError):
        await callback.answer("Некоректний день.", show_alert=True)
        return

    back_buttons = [
        [InlineKeyboardButton(text="⬅️ До днів навчання", callback_data="mgr_training_course")],
        [InlineKeyboardButton(text="📚 Навчання", callback_data="mgr_study_root")],
    ]
    await _render_manager_day_materials(
        callback,
        scope="tr",
        role="Керівник",
        day=day,
        header=f"🎓 <b>Курс керівника: День {day}</b>",
        empty_text="<i>Для цього дня курсу керівника поки що немає матеріалів.</i>",
        test_text="📝 <b>Тест для керівника наявний.</b>",
        back_buttons=back_buttons,
        photo_path=PHOTO_MGR_TRAINING,
    )

async def manager_materials_catalog(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    filtered_roles = await _get_manager_add_roles()

    text = (
        "📚 <b>Матеріали навчання за посадами</b>\n\n"
        "Доступний перегляд матеріалів усіх посад у режимі читання (без редагування):\n"
        "<i>(Оберіть посаду або скористайтесь швидким нагадуванням теми)</i>"
    )
    buttons = []
    row = []
    for idx, role in enumerate(filtered_roles):
        row.append(InlineKeyboardButton(text=f"👤 {role}", callback_data=f"mgr_mat_role:{idx}"))
        if len(row) == 2:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append([InlineKeyboardButton(text="🧠 Нагадати тему", callback_data="remind_topic_global")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_study_root")])
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_MATERIALS)
    await callback.answer()

async def manager_materials_role_days(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    try:
        role_idx = int(callback.data.split(":")[1])
        filtered_roles = await _get_manager_add_roles()
        role = filtered_roles[role_idx]
    except (ValueError, IndexError):
        await callback.answer("Некоректна посада.", show_alert=True)
        return

    from database.materials import get_days_for_role
    days = await get_days_for_role(role)
    if not days:
        days = [1, 2, 3, 4, 5]
    else:
        days = sorted(set(days))

    text = (
        f"📖 <b>Матеріали: {role}</b>\n\n"
        "Оберіть день для перегляду матеріалів (режим читання):"
    )
    buttons = []
    row = []
    for d in days:
        row.append(InlineKeyboardButton(text=f"День {d}", callback_data=f"mgr_mat_view:{role_idx}:{d}"))
        if len(row) == 3:
            buttons.append(row)
            row = []
    if row:
        buttons.append(row)

    buttons.append([InlineKeyboardButton(text="⬅️ Назад до посад", callback_data="mgr_materials_catalog")])
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_MATERIALS)
    await callback.answer()

async def manager_material_view_day(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    try:
        parts = callback.data.split(":")
        role_idx = int(parts[1])
        day = int(parts[2])
    except (ValueError, IndexError):
        await callback.answer("Некоректні параметри.", show_alert=True)
        return

    filtered_roles = await _get_manager_add_roles()
    if role_idx < 0 or role_idx >= len(filtered_roles):
        await callback.answer("Роль не знайдено.", show_alert=True)
        return
    role = filtered_roles[role_idx]

    back_buttons = [
        [InlineKeyboardButton(text="⬅️ До днів посади", callback_data=f"mgr_mat_role:{role_idx}")],
        [InlineKeyboardButton(text="📚 До каталогу посад", callback_data="mgr_materials_catalog")],
    ]
    await _render_manager_day_materials(
        callback,
        scope=str(role_idx),
        role=role,
        day=day,
        header=f"📖 <b>Матеріали: {html.escape(role)} · День {day}</b>",
        empty_text="<i>Для цього дня поки що немає матеріалів.</i>",
        test_text="📝 <b>Тест доступний:</b> перевірочні запитання наявні.",
        back_buttons=back_buttons,
        photo_path=PHOTO_MGR_MATERIALS,
    )


async def _resolve_manager_material_scope(scope: str, day: int) -> tuple[Optional[str], str]:
    if scope == "tr":
        return "Керівник", f"mgr_tr_day:{day}"
    try:
        role_idx = int(scope)
    except ValueError:
        return None, "mgr_materials_catalog"
    filtered_roles = await _get_manager_add_roles()
    if role_idx < 0 or role_idx >= len(filtered_roles):
        return None, "mgr_materials_catalog"
    return filtered_roles[role_idx], f"mgr_mat_view:{role_idx}:{day}"


async def manager_material_read_page(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    try:
        _, scope, day_str, mat_id_str, page_str = callback.data.split(":", 4)
        day = int(day_str)
        material_id = int(mat_id_str)
        page = int(page_str)
    except (ValueError, IndexError):
        await callback.answer("Некоректні дані матеріалу.", show_alert=True)
        return

    role, back_to_day_cb = await _resolve_manager_material_scope(scope, day)
    if not role:
        await callback.answer("Посаду не знайдено.", show_alert=True)
        return

    from database.materials import get_materials_for_day

    materials = await get_materials_for_day(role, day)
    material = next((m for m in materials if m.get("id") == material_id), None)
    if not material:
        await callback.answer("Матеріал не знайдено.", show_alert=True)
        return

    m_type = material.get("content_type") or "text"
    title = material.get("title") or "Матеріал"
    url = (material.get("resource_url") or "").strip()

    if m_type == "text":
        pages = _parse_text_pages(material.get("content") or "")
        if not pages:
            body = f"🔗 {html.escape(url)}" if url else "<i>Матеріал порожній.</i>"
            kb = _build_manager_material_keyboard(scope, day, material_id, 0, 1, back_to_day_cb)
            await _send_or_edit_manager_text_page(
                callback.message,
                f"📖 <b>{html.escape(title)}</b>\n\n{body}",
                kb,
            )
            await callback.answer()
            return

        total_pages = len(pages)
        page = max(0, min(page, total_pages - 1))
        page_data = pages[page]
        page_text = (page_data.get("text") or "").strip()
        page_photo = page_data.get("photo")
        if url and page == total_pages - 1:
            link_line = f"🔗 {html.escape(url)}"
            page_text = f"{page_text}\n\n{link_line}" if page_text else link_line

        header_line = f"📖 <b>{html.escape(title)}</b>" + (f" ({page + 1}/{total_pages})" if total_pages > 1 else "")
        full_text = f"{header_line}\n\n{page_text}".strip() if page_text else header_line
        kb = _build_manager_material_keyboard(scope, day, material_id, page, total_pages, back_to_day_cb)

        if page_photo:
            if len(full_text) <= 1024:
                await _send_or_edit_manager_media_page(
                    callback.message,
                    "photo",
                    str(page_photo),
                    full_text,
                    kb,
                )
            else:
                await _delete_message_safely(callback.message)
                if callback.message:
                    await callback.message.answer_photo(
                        photo=str(page_photo),
                        caption=header_line[:1024],
                        parse_mode="HTML",
                    )
                    await _send_or_edit_manager_text_page(
                        callback.message,
                        full_text,
                        kb,
                        allow_edit=False,
                    )
        else:
            await _send_or_edit_manager_text_page(callback.message, full_text, kb)
        await callback.answer()
        return

    if m_type in ("photo_files", "video_files"):
        media_kind = "photo" if m_type == "photo_files" else "video"
        media_label = "Фото" if media_kind == "photo" else "Відео"
        media_icon = "🖼" if media_kind == "photo" else "🎬"
        files = _parse_media_file_list(material.get("content") or "")
        if not files:
            kb = _build_manager_material_keyboard(scope, day, material_id, 0, 1, back_to_day_cb)
            await _send_or_edit_manager_text_page(
                callback.message,
                f"{media_icon} <b>{html.escape(title)}</b>\n\n<i>Медіафайли відсутні.</i>",
                kb,
            )
            await callback.answer()
            return

        total_pages = len(files)
        page = max(0, min(page, total_pages - 1))
        caption = f"{media_icon} <b>{html.escape(title)}</b> · {media_label} {page + 1}/{total_pages}"
        kb = _build_manager_material_keyboard(scope, day, material_id, page, total_pages, back_to_day_cb)
        await _send_or_edit_manager_media_page(callback.message, media_kind, files[page], caption, kb)
        await callback.answer()
        return

    # "video" URL or fallback non-JSON material
    body_parts = []
    parsed_fallback = _parse_text_pages(material.get("content") or "")
    if parsed_fallback:
        fallback_text = "\n\n".join((p.get("text") or "").strip() for p in parsed_fallback if (p.get("text") or "").strip())
        if fallback_text:
            body_parts.append(fallback_text)
    if url:
        body_parts.append(f"🔗 Посилання: {html.escape(url)}")
    if not body_parts:
        body_parts.append("<i>Вміст матеріалу відсутній.</i>")

    header_icon = "🎬" if m_type == "video" else "📄"
    full_text = f"{header_icon} <b>{html.escape(title)}</b>\n\n" + "\n\n".join(body_parts)
    kb = _build_manager_material_keyboard(scope, day, material_id, 0, 1, back_to_day_cb)
    await _send_or_edit_manager_text_page(callback.message, full_text, kb)
    await callback.answer()


async def manager_material_noop(callback: CallbackQuery):
    await callback.answer()

# --- Legacy Reports (Kept for compatibility) ---
async def manager_report(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    
    interns = await get_manager_interns(callback.from_user.id)
    if not interns:
        await callback.answer("Немає стажерів для звіту.", show_alert=True)
        return

    total = len(interns)
    completed_list = []
    from database.positions import get_days_count_for_role
    for i in interns:
        progress = await get_user_progress(i['user_id'])
        completed_count = sum(1 for p in progress if p.get('completed'))
        role = i.get('role')
        role_days = await get_days_count_for_role(role) if role else DAYS_TOTAL
        if completed_count >= role_days:
            completed_list.append(i)
    completed = len(completed_list)
    
    active_list = await get_interns_in_progress_for_manager(callback.from_user.id, active_only=True)
    active = len(active_list)
    
    inactive_list = await get_inactive_interns_for_manager(callback.from_user.id, days=3)
    inactive = len(inactive_list)
    
    report_text = (
        "📊 <b>Загальний звіт по стажерах</b>\n\n"
        f"👥 Всього: <b>{total}</b>\n"
        f"🚀 Активні (менше 3 дн.): <b>{active}</b>\n"
        f"🎉 Завершили навчання: <b>{completed}</b>\n"
        f"😴 Неактивні (3 дні і більше): <b>{inactive}</b>\n\n"
    )
    
    await _edit_menu_message(
        callback.message,
        report_text,
        InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_filters_menu")]]),
        photo_path=PHOTO_MGR_TEAM
    )
    await callback.answer()

async def manager_remind_menu(callback: CallbackQuery, state: Optional[FSMContext] = None):
    if not await _ensure_manager(callback):
        return
    all_roles = await get_searchable_roles(exclude_manager_roles=True)
    if state is not None:
        await state.update_data(mgr_remind_roles_list=all_roles)
    buttons = []
    for i, role in enumerate(all_roles):
        label = role[:30] + "..." if len(role) > 30 else role
        buttons.append([InlineKeyboardButton(text=label, callback_data=f"mgr_remind_role:{i}")])
    buttons.append([InlineKeyboardButton(text="🌐 Всі посади", callback_data="mgr_remind_role:ALL")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_study_root")])
    await _edit_menu_message(
        callback.message,
        "🧠 <b>База знань</b>\n\nОберіть посаду для пошуку матеріалів:", 
        InlineKeyboardMarkup(inline_keyboard=buttons),
        photo_path=PHOTO_MGR_MATERIALS
    )
    await callback.answer()

async def manager_process_remind_role(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_manager(callback):
        return
    role_part = callback.data.split(":", 1)[1] if ":" in (callback.data or "") else ""
    if role_part == "ALL":
        role = None
        role_label = "всіх посад"
    else:
        try:
            role_idx = int(role_part)
            data = await state.get_data()
            all_roles = data.get("mgr_remind_roles_list") or await get_searchable_roles(exclude_manager_roles=True)
            role = all_roles[role_idx]
            role_label = role
        except (ValueError, IndexError):
            await callback.answer("Некоректна посада.", show_alert=True)
            return

    await state.update_data(role=role, mode="manager_global")
    await state.set_state(SearchStates.waiting_for_query)
    await _edit_menu_message(
        callback.message,
        f"🧠 <b>Пошук матеріалів ({html.escape(role_label)})</b>\n\n"
        "Введи ключові слова або питання, щоб знайти інформацію:",
        InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_remind_menu")]]),
        photo_path=PHOTO_MGR_MATERIALS
    )
    await callback.answer()

# --- Add Intern (New Logic) ---
async def _get_manager_add_cities() -> list[str]:
    try:
        from database.shops import get_cities_with_shops
        cities_with_shops = await get_cities_with_shops()
        if cities_with_shops:
            names = [c["city"] for c in cities_with_shops if c.get("city")]
            if names:
                return names
    except Exception:
        pass
    return AVAILABLE_CITIES

async def manager_add_intern(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_manager(callback):
        return
    await state.clear()
    
    cities = await _get_manager_add_cities()
    buttons = []
    for city in cities:
        buttons.append([InlineKeyboardButton(text=city, callback_data=f"add_city:{city}")])
    buttons.append([InlineKeyboardButton(text="❌ Скасувати", callback_data="mgr_my_team")])
    
    await _edit_menu_message(
        callback.message,
        "🏙️ <b>Звідки стажер?</b>\n\nОберіть місто:",
        InlineKeyboardMarkup(inline_keyboard=buttons),
        photo_path=PHOTO_MGR_TEAM
    )
    await state.set_state(ManagerStates.waiting_add_intern_city)
    await callback.answer()

async def manager_process_add_city_callback(callback: CallbackQuery, state: FSMContext):
    try:
        _, city = callback.data.split(":", 1)
    except ValueError:
        await callback.answer("Помилка даних міста.", show_alert=True)
        return

    await state.update_data(add_city=city)
    
    # Отримуємо список магазинів для обраного міста з бази даних
    db_shops = await get_shops_by_city(city)
    if not db_shops:
        norm = city.replace("'", "ʼ") if "'" in city else city.replace("ʼ", "'")
        db_shops = await get_shops_by_city(norm)
    shops = [s["name"] for s in db_shops] if db_shops else AVAILABLE_SHOPS.get(city, [])
    
    buttons = []
    if shops:
        for i in range(0, len(shops), 2):
            row = []
            shop1 = shops[i]
            label1 = shop1[:30] + "..." if len(shop1) > 30 else shop1
            row.append(InlineKeyboardButton(text=label1, callback_data=f"add_shop:{i}"))
            
            if i + 1 < len(shops):
                shop2 = shops[i+1]
                label2 = shop2[:30] + "..." if len(shop2) > 30 else shop2
                row.append(InlineKeyboardButton(text=label2, callback_data=f"add_shop:{i+1}"))
            buttons.append(row)
    
    if not buttons:
        # Fallback to roles if no shops defined
        filtered_roles = await _get_manager_add_roles()
        await state.update_data(add_roles=filtered_roles, add_role_page=0, add_shop=None)
        kb = _render_add_roles_keyboard(filtered_roles, page=0, back_target="mgr_add")

        await _edit_menu_message(
            callback.message,
            f"🏙️ Місто: <b>{city}</b>\n(Підрозділи / магазини не знайдено)\n\n💼 <b>Яка посада у стажера?</b>",
            kb,
            photo_path=PHOTO_MGR_TEAM
        )
        await state.set_state(ManagerStates.waiting_add_intern_role)
    else:
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="mgr_add")])
        await _edit_menu_message(
            callback.message,
            f"🏙️ Місто: <b>{city}</b>\n\n🏪 <b>Оберіть підрозділ / магазин:</b>",
            InlineKeyboardMarkup(inline_keyboard=buttons),
            photo_path=PHOTO_MGR_TEAM
        )
        await state.set_state(ManagerStates.waiting_add_intern_shop)

    await callback.answer()

async def manager_process_add_shop_callback(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    city = data.get("add_city")
    if not city:
        mgr = await get_user_details(callback.from_user.id)
        if mgr and mgr.get("city"):
            city = mgr["city"]
            await state.update_data(add_city=city)
        else:
            await callback.answer("Сесію скинуто після перезапуску бота. Будь ласка, оберіть місто знову.", show_alert=True)
            await manager_add_intern(callback, state)
            return

    try:
        _, shop_idx_str = callback.data.split(":", 1)
        shop_idx = int(shop_idx_str)

        db_shops = await get_shops_by_city(city)
        if not db_shops:
            norm = city.replace("'", "ʼ") if "'" in city else city.replace("ʼ", "'")
            db_shops = await get_shops_by_city(norm)
        shops = [s["name"] for s in db_shops] if db_shops else AVAILABLE_SHOPS.get(city, [])
        if not (0 <= shop_idx < len(shops)):
            await callback.answer("Магазин не знайдено або список оновлено.", show_alert=True)
            await manager_add_intern(callback, state)
            return
        shop = shops[shop_idx]
    except (ValueError, IndexError):
        await callback.answer("Помилка даних магазину.", show_alert=True)
        await manager_add_intern(callback, state)
        return

    await state.update_data(add_shop=shop)

    filtered_roles = await _get_manager_add_roles()
    await state.update_data(add_roles=filtered_roles, add_role_page=0)
    kb = _render_add_roles_keyboard(filtered_roles, page=0, back_target="mgr_add")

    await _edit_menu_message(
        callback.message,
        f"🏙️ Місто: <b>{city}</b>\n🏪 Підрозділ / Магазин: <b>{shop}</b>\n\n💼 <b>Яка посада у стажера?</b>",
        kb,
        photo_path=PHOTO_MGR_TEAM
    )
    await state.set_state(ManagerStates.waiting_add_intern_role)
    await callback.answer()

async def manager_process_add_role_page_callback(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_manager(callback):
        return
    try:
        page = int(callback.data.split(":", 1)[1])
    except (ValueError, IndexError):
        page = 0
    data = await state.get_data()
    city = data.get("add_city", "")
    shop = data.get("add_shop")
    roles = data.get("add_roles") or await _get_manager_add_roles()
    await state.update_data(add_role_page=page)
    kb = _render_add_roles_keyboard(roles, page=page, back_target="mgr_add")

    shop_text = f"🏪 Підрозділ / Магазин: <b>{shop}</b>\n" if shop else ""
    await _edit_menu_message(
        callback.message,
        f"🏙️ Місто: <b>{city}</b>\n{shop_text}\n💼 <b>Яка посада у стажера?</b>",
        kb,
        photo_path=PHOTO_MGR_TEAM
    )
    await callback.answer()

async def manager_add_role_noop(callback: CallbackQuery):
    await callback.answer()

async def manager_process_add_role_callback(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    city = data.get("add_city")
    if not city:
        mgr = await get_user_details(callback.from_user.id)
        if mgr and mgr.get("city"):
            city = mgr["city"]
            await state.update_data(add_city=city)
        else:
            await callback.answer("Сесію скинуто. Будь ласка, оберіть місто знову.", show_alert=True)
            await manager_add_intern(callback, state)
            return

    try:
        _, role_idx_str = callback.data.split(":", 1)
        role_idx = int(role_idx_str)
        roles = data.get("add_roles") or await _get_manager_add_roles()
        if not (0 <= role_idx < len(roles)):
            await callback.answer("Помилка вибору посади. Спробуйте ще раз.", show_alert=True)
            return
        role = roles[role_idx]
    except (ValueError, IndexError):
        await callback.answer("Помилка даних посади.", show_alert=True)
        return

    if is_forbidden_manager_assign_role(role):
        await callback.answer(
            "⛔️ Керівники не можуть створювати запрошення на системні ролі (Адміністратор, Developer тощо).",
            show_alert=True,
        )
        return

    data = await state.get_data()
    city = data.get("add_city")
    shop = data.get("add_shop")
    manager_id = callback.from_user.id
    
    token = await generate_token(manager_id, role, city, shop=shop)
    
    try:
        bot_user = await callback.bot.get_me()
        bot_username = bot_user.username
    except Exception:
        bot_username = "BulkaBot" # Fallback if get_me fails

    link = f"https://t.me/{bot_username}?start={manager_id}-{token}"
    
    shop_text = f"\n🏪 Підрозділ / Магазин: <b>{shop}</b>" if shop else ""
    
    await _edit_menu_message(
        callback.message,
        f"✅ <b>Посилання створено!</b>\n\n"
        f"🏙️ Місто: <b>{city}</b>{shop_text}\n"
        f"💼 Посада: <b>{role}</b>\n\n"
        f"🔗 <b>Посилання для стажера:</b>\n"
        f"{link}\n\n"
        f"⚠️ Посилання діє 24 години і лише для одного користувача.",
        InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="👔 До панелі", callback_data="manager_menu")]]),
        photo_path=PHOTO_MGR_TEAM
    )
    await state.clear()
    await callback.answer()

# --- Remove Intern ---
async def manager_remove_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    interns = await get_manager_interns(callback.from_user.id)
    
    if not interns:
        await callback.answer("Немає стажерів для видалення.", show_alert=True)
        return

    text = "❌ <b>Оберіть стажера для видалення:</b>\n"
    buttons = []
    for intern in interns:
        name = intern.get("full_name", "Без імені")
        uid = intern.get("user_id")
        buttons.append([InlineKeyboardButton(
            text=f"❌ {name}", 
            callback_data=f"mgr_confirm_remove_{uid}"
        )])
    
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="manager_menu")])
    
    await _edit_menu_message(callback.message, text, InlineKeyboardMarkup(inline_keyboard=buttons), photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_confirm_remove(callback: CallbackQuery, state: FSMContext):
    try:
        user_id = int(callback.data.split("_")[-1])
    except ValueError:
        return
    
    # Store ID in state to confirm
    await state.update_data(remove_user_id=user_id)
    
    await _edit_menu_message(
        callback.message,
        f"⚠️ <b>Ви впевнені, що хочете видалити стажера {user_id}?</b>\nЦе видалить всі дані про його прогрес.",
        InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Так, видалити", callback_data="mgr_perform_remove")],
            [InlineKeyboardButton(text="❌ Ні, скасувати", callback_data="manager_menu")]
        ]),
        photo_path=PHOTO_MGR_TEAM
    )
    await callback.answer()

async def manager_perform_remove(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    user_id = data.get("remove_user_id")
    
    if user_id:
        await delete_user(user_id)
        await callback.answer("Стажера видалено.", show_alert=True)
    
    await manager_menu(callback, state)

# --- View Intern Detail (Existing) ---
async def manager_view_intern(callback: CallbackQuery, state: FSMContext):
    if not await _ensure_manager(callback):
        return
    
    data = callback.data or ""
    ret_code = "team"
    if data.startswith("mgr_view_intern:"):
        parts = data.split(":", 2)
        uid_part = parts[1] if len(parts) > 1 else ""
        ret_code = parts[2] if len(parts) > 2 else "team"
    elif data.startswith("mgr_view_intern_"):
        raw = data[len("mgr_view_intern_"):]
        if ":" in raw:
            uid_part, ret_code = raw.split(":", 1)
        else:
            uid_part = raw
    else:
        uid_part = data.split("_")[-1]

    try:
        intern_id = int(uid_part)
    except (ValueError, IndexError):
        await callback.answer("Некоректний ID.", show_alert=True)
        return
    
    back_cb = _decode_manager_card_back(ret_code)
    await _show_intern_details(callback, intern_id, back_callback=back_cb)
    try:
        await callback.answer()
    except Exception:
        pass

async def manager_manage_days_menu(callback: CallbackQuery):
    if not await _ensure_manager(callback):
        return
    
    manager_id = callback.from_user.id
    interns = await get_manager_interns(manager_id)
    
    if not interns:
        await _edit_menu_message(
            callback.message,
            "📭 У вас немає стажерів для керування днями.",
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ Назад", callback_data="manager_menu")]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer()
        return

    text = "📅 <b>Оберіть стажера для керування навчальними днями:</b>\n\n"
    buttons = []
    for intern in interns:
        name = intern.get("full_name", "Без імені")
        uid = intern.get("user_id")
        buttons.append([InlineKeyboardButton(
            text=f"{name} (ID: {uid})",
            callback_data=f"manager_intern_learning_{uid}"
        )])
    
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="manager_menu")])
    
    await _edit_menu_message(
        callback.message,
        text, 
        InlineKeyboardMarkup(inline_keyboard=buttons),
        photo_path=PHOTO_MGR_TEAM
    )
    await callback.answer()

async def _show_intern_details(
    event: Union[CallbackQuery, Message],
    intern_id: int,
    back_callback: str = "mgr_my_team"
):
    bot = event.bot
    report = await get_user_days_report(intern_id, bot=bot)
    
    user = await get_user_details(intern_id)
    buttons = []
    if user and user.get("status") != "Працівник":
        buttons.append([InlineKeyboardButton(text="🎓 Перевести у працівники", callback_data=f"mgr_promote_prompt:{intern_id}:{back_callback}")])
    buttons.append([InlineKeyboardButton(text="❌ Звільнити", callback_data=f"mgr_fire_prompt:{intern_id}:{back_callback}")])
    if back_callback and back_callback != "mgr_my_team":
        buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=back_callback)])
    buttons.append([InlineKeyboardButton(text="👥 До працівників", callback_data="mgr_my_team")])
    buttons.append([InlineKeyboardButton(text="🏠 Головне меню", callback_data="manager_menu")])
    
    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    photo_input = await get_user_avatar_input(bot, intern_id)
    
    if isinstance(event, CallbackQuery):
        await _send_or_edit_card_photo(event, photo_input, report, reply_markup=kb)
    else:
        if photo_input:
            try:
                await event.answer_photo(
                    photo=photo_input,
                    caption=report,
                    reply_markup=kb,
                    parse_mode="HTML"
                )
                return
            except Exception:
                pass
        await event.answer(report, reply_markup=kb, parse_mode="HTML")

async def manager_remind_all_lagging(callback: CallbackQuery):
    """Нагадує всім відстаючим стажерам з щоденного звіту."""
    if not await _ensure_manager(callback):
        return
    
    from bot.services.reminders import send_intern_reminder
    from bot.services.logger import get_logger
    
    logger = get_logger()
    manager_id = callback.from_user.id
    
    try:
        interns = await get_interns_in_progress_for_manager(manager_id)
        sent_count = 0
        failed_count = 0
        
        logger.debug(f"Manager {manager_id} initiating reminders for {len(interns)} interns")
        
        for intern in interns:
            uid = intern['user_id']
            current_block = intern.get('current_block', 1)
            
            progress_rows = await get_user_progress(uid)
            is_completed = False
            for row in progress_rows:
                if row['day'] == current_block and row['completed']:
                    is_completed = True
                    break
            
            if not is_completed:
                # Send reminder
                try:
                    if await send_intern_reminder(callback.bot, uid, source="manager", sender_id=manager_id):
                        sent_count += 1
                        logger.debug(f"Reminder sent to intern {uid}")
                    else:
                        failed_count += 1
                        logger.debug(f"Reminder failed for intern {uid}")
                except Exception as e:
                    failed_count += 1
                    logger.error(f"Error sending reminder to intern {uid}: {e}")
        
        result_text = f"✅ <b>Нагадування надіслано!</b>\n\n"
        result_text += f"📨 Успішно: {sent_count} стажерів\n"
        if failed_count > 0:
            result_text += f"❌ Не вдалося: {failed_count} стажерів\n"
        result_text += f"\n<i>Стажери отримали повідомлення про продовження навчання</i>"
        
        await _edit_menu_message(
            callback.message,
            result_text,
            InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="👌 Добре", callback_data="mgr_dismiss_report")]]),
            photo_path=PHOTO_MGR_TEAM
        )
        await callback.answer("✅ Нагадування відправлено")
        
        logger.info(f"Manager {manager_id} sent reminders: {sent_count} success, {failed_count} failed")
        
    except Exception as e:
        logger.error(f"Error in manager_remind_all_lagging: {e}", exc_info=True)
        await callback.answer("❌ Помилка при відправці нагадувань", show_alert=True)

async def manager_dismiss_report(callback: CallbackQuery):
    try:
        await callback.message.delete()
    except Exception:
        pass
    await callback.answer()

async def intern_promote_handler(callback: CallbackQuery):
    """Переводить стажера в статус Працівника."""
    try:
        intern_id = int(callback.data.split("_")[-1])
    except (ValueError, IndexError):
        await callback.answer("Помилка даних.", show_alert=True)
        return

    intern = await get_user_details(intern_id)
    if not intern:
        await callback.answer("Стажера не знайдено в системі.", show_alert=True)
        try:
            await callback.message.delete()
        except Exception:
            pass
        return

    await update_user_role(intern_id, "Працівник", actor_id=callback.from_user.id)
    full_name = intern.get("full_name") or intern.get("username") or f"ID {intern_id}"

    # Повідомлення керівнику
    try:
        await callback.message.edit_text(
            f"✅ <b>{full_name}</b> тепер має статус <b>Працівника</b>.\n\nВітаємо з новим членом команди! 🎉",
            parse_mode="HTML"
        )
    except Exception:
        pass

    # Вітальне повідомлення стажеру
    try:
        congrats_text = (
            "🎉 <b>Вітаємо! Ви стали Працівником Bulka!</b>\n\n"
            "Ваш керівник підтвердив, що ви готові розпочати свій шлях у нашій команді.\n\n"
            "🍞 Ласкаво просимо до родини Bulka — тут починається ваша справжня кар'єра!\n\n"
            "<i>Бажаємо вам натхнення, зростання та яскравих успіхів!</i> 🌟"
        )
        await callback.bot.send_message(intern_id, congrats_text, parse_mode="HTML")
    except Exception:
        pass

    await callback.answer("Статус оновлено ✅")

async def intern_dismiss_handler(callback: CallbackQuery):
    """Видаляє стажера з системи після завершення навчання."""
    try:
        intern_id = int(callback.data.split("_")[-1])
    except (ValueError, IndexError):
        await callback.answer("Помилка даних.", show_alert=True)
        return

    intern = await get_user_details(intern_id)
    full_name = intern.get("full_name") or intern.get("username") or f"ID {intern_id}" if intern else f"ID {intern_id}"

    if intern:
        await log_training_event(
            user_id=intern_id,
            event_type="rejected",
            actor_id=callback.from_user.id,
            full_name=intern.get("full_name"),
            username=intern.get("username"),
            city=intern.get("city"),
            shop=intern.get("shop"),
            role=intern.get("role"),
            manager_id=intern.get("manager_id"),
        )

    await delete_user(intern_id)

    try:
        await callback.message.edit_text(
            f"❌ <b>{full_name}</b> видалено з системи.",
            parse_mode="HTML"
        )
    except Exception:
        pass
    await callback.answer("Видалено ❌")

async def manager_fire_prompt_handler(callback: CallbackQuery):
    """Показує вікно підтвердження звільнення працівника з картки."""
    if not await _ensure_manager(callback):
        return
    try:
        parts = callback.data.split(":", 2)
        intern_id = int(parts[1])
        back_cb = parts[2] if len(parts) > 2 else "mgr_my_team"
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    intern = await get_user_details(intern_id)
    name = intern.get("full_name") or intern.get("username") or f"ID {intern_id}" if intern else f"ID {intern_id}"
    
    text = (
        f"⚠️ <b>Підтвердження звільнення</b>\n\n"
        f"Ви дійсно бажаєте звільнити працівника <b>{html.escape(name)}</b>?\n\n"
        f"<i>Цю дію неможливо буде скасувати. Співробітника буде видалено з системи навчальної платформи.</i>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Так, звільнити", callback_data=f"mgr_fire_confirm:{intern_id}:{back_cb}")],
        [InlineKeyboardButton(text="⬅️ Скасувати", callback_data=f"mgr_view_intern_{intern_id}:{back_cb}")]
    ])
    await _edit_menu_message(callback.message, text, reply_markup=kb, photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_fire_confirm_handler(callback: CallbackQuery):
    """Підтвердження звільнення працівника: видалення з БД та логування."""
    if not await _ensure_manager(callback):
        return
    try:
        parts = callback.data.split(":", 2)
        intern_id = int(parts[1])
        back_cb = parts[2] if len(parts) > 2 else "mgr_my_team"
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    intern = await get_user_details(intern_id)
    name = intern.get("full_name") or intern.get("username") or f"ID {intern_id}" if intern else f"ID {intern_id}"

    if intern:
        await log_training_event(
            user_id=intern_id,
            event_type="fired",
            actor_id=callback.from_user.id,
            full_name=intern.get("full_name"),
            username=intern.get("username"),
            city=intern.get("city"),
            shop=intern.get("shop"),
            role=intern.get("role"),
            manager_id=intern.get("manager_id"),
        )

    await delete_user(intern_id)
    await callback.answer("✅ Працівника успішно звільнено.", show_alert=True)
    
    text = f"✅ Працівника <b>{html.escape(name)}</b> успішно звільнено та видалено з бази."
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👥 До працівників", callback_data="mgr_my_team")],
        [InlineKeyboardButton(text="🏠 Головне меню", callback_data="manager_menu")]
    ])
    await _edit_menu_message(callback.message, text, reply_markup=kb, photo_path=PHOTO_MGR_TEAM)

async def manager_promote_prompt_handler(callback: CallbackQuery):
    """Екран підтвердження переведення стажера в статус Працівника."""
    if not await _ensure_manager(callback):
        return
    try:
        parts = callback.data.split(":", 2)
        intern_id = int(parts[1])
        back_cb = parts[2] if len(parts) > 2 else "mgr_my_team"
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    intern = await get_user_details(intern_id)
    if not intern:
        await callback.answer("Стажера не знайдено в системі.", show_alert=True)
        return

    name = intern.get("full_name") or intern.get("username") or f"ID {intern_id}"
    text = (
        f"🎓 <b>Переведення у статус Працівника</b>\n\n"
        f"Ви дійсно бажаєте перевести стажера <b>{html.escape(name)}</b> у статус <b>Працівника</b>?\n\n"
        f"ℹ️ <i>Всі навчальні дні посади буде автоматично відкрито та зараховано як успішно пройдені. Співробітник отримає святкове повідомлення у боті.</i>"
    )
    cancel_cb = f"manager_intern_profile_{intern_id}" if back_cb == "profile" else f"mgr_view_intern_{intern_id}:{back_cb}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Так, перевести", callback_data=f"mgr_promote_confirm:{intern_id}:{back_cb}")],
        [InlineKeyboardButton(text="⬅️ Скасувати", callback_data=cancel_cb)]
    ])
    await _edit_menu_message(callback.message, text, reply_markup=kb, photo_path=PHOTO_MGR_TEAM)
    await callback.answer()

async def manager_promote_confirm_handler(callback: CallbackQuery):
    """Підтвердження переведення стажера в статус Працівника."""
    if not await _ensure_manager(callback):
        return
    try:
        parts = callback.data.split(":", 2)
        intern_id = int(parts[1])
        back_cb = parts[2] if len(parts) > 2 else "mgr_my_team"
    except (ValueError, IndexError):
        await callback.answer("Помилка ідентифікатора.", show_alert=True)
        return

    intern = await get_user_details(intern_id)
    if not intern:
        await callback.answer("Стажера не знайдено в системі.", show_alert=True)
        return

    await update_user_role(intern_id, "Працівник", actor_id=callback.from_user.id)
    full_name = intern.get("full_name") or intern.get("username") or f"ID {intern_id}"

    # Вітальне повідомлення стажеру
    try:
        congrats_text = (
            "🎉 <b>Вітаємо! Ви стали Працівником Bulka!</b>\n\n"
            "Ваш керівник підтвердив, що ви готові розпочати свій шлях у нашій команді.\n\n"
            "🍞 Ласкаво просимо до родини Bulka - тут починається ваша справжня кар'єра!\n\n"
            "<i>Бажаємо вам натхнення, зростання та яскравих успіхів!</i> 🌟"
        )
        await callback.bot.send_message(intern_id, congrats_text, parse_mode="HTML")
    except Exception:
        pass

    await callback.answer("✅ Статус оновлено: Працівник", show_alert=False)
    if back_cb == "profile":
        from bot.handlers import manager_intern_profile_handler
        updated_cb = callback.model_copy(update={"data": f"manager_intern_profile_{intern_id}"})
        await manager_intern_profile_handler(updated_cb)
    else:
        await _show_intern_details(callback, intern_id, back_callback=back_cb)

# --- Register ---
def register_manager_handlers(dp: Dispatcher):
    dp.callback_query.register(manager_menu, lambda c: c.data == "manager_menu")
    
    # Restructured Manager Navigation
    dp.callback_query.register(manager_my_team_menu, lambda c: c.data == "mgr_my_team")
    dp.callback_query.register(manager_all_workers_menu, lambda c: c.data == "mgr_all_workers_menu")
    dp.callback_query.register(manager_list_all_text, lambda c: c.data == "mgr_list_all_text")
    dp.callback_query.register(manager_interns_list, lambda c: c.data and c.data.startswith("mgr_interns_list:"))
    dp.callback_query.register(manager_workers_list, lambda c: c.data and c.data.startswith("mgr_workers_list:"))
    
    # Isolated Search
    dp.callback_query.register(manager_search_worker_start, lambda c: c.data == "mgr_search_worker")
    dp.message.register(manager_search_worker_process, ManagerStates.waiting_search_worker)

    # Filters
    dp.callback_query.register(manager_filters_menu, lambda c: c.data == "mgr_filters_menu")
    dp.callback_query.register(manager_filter_recent_activity, lambda c: c.data == "mgr_filter_recent_activity")

    # Training & Materials
    dp.callback_query.register(manager_study_root_menu, lambda c: c.data == "mgr_study_root")
    dp.callback_query.register(manager_training_course_menu, lambda c: c.data == "mgr_training_course")
    dp.callback_query.register(manager_training_day_view, lambda c: c.data and c.data.startswith("mgr_tr_day:"))
    dp.callback_query.register(manager_materials_catalog, lambda c: c.data == "mgr_materials_catalog")
    dp.callback_query.register(manager_materials_role_days, lambda c: c.data and c.data.startswith("mgr_mat_role:"))
    dp.callback_query.register(manager_material_view_day, lambda c: c.data and c.data.startswith("mgr_mat_view:"))
    dp.callback_query.register(manager_material_read_page, lambda c: c.data and c.data.startswith("mgr_mat_read:"))
    dp.callback_query.register(manager_material_noop, lambda c: c.data == "mgr_mat_noop")

    # Daily Report Actions
    dp.callback_query.register(manager_remind_all_lagging, lambda c: c.data == "mgr_remind_all_lagging")
    dp.callback_query.register(manager_dismiss_report, lambda c: c.data == "mgr_dismiss_report")

    # Training completion — promote / dismiss
    dp.callback_query.register(intern_promote_handler, lambda c: c.data and c.data.startswith("intern_promote_"))
    dp.callback_query.register(intern_dismiss_handler, lambda c: c.data and c.data.startswith("intern_dismiss_"))
    
    # Promote from card
    dp.callback_query.register(manager_promote_prompt_handler, lambda c: c.data and c.data.startswith("mgr_promote_prompt:"))
    dp.callback_query.register(manager_promote_confirm_handler, lambda c: c.data and c.data.startswith("mgr_promote_confirm:"))

    # Fire from card
    dp.callback_query.register(manager_fire_prompt_handler, lambda c: c.data and c.data.startswith("mgr_fire_prompt:"))
    dp.callback_query.register(manager_fire_confirm_handler, lambda c: c.data and c.data.startswith("mgr_fire_confirm:"))
    
    # Lists
    dp.callback_query.register(manager_active_interns, lambda c: c.data == "mgr_active")
    dp.callback_query.register(manager_completed_interns, lambda c: c.data == "mgr_completed")
    dp.callback_query.register(manager_inactive_interns, lambda c: c.data == "mgr_inactive")
    dp.callback_query.register(manager_all_interns, lambda c: c.data == "mgr_all")
    
    # Filters by city/role
    dp.callback_query.register(manager_by_city_menu, lambda c: c.data == "mgr_by_city")
    dp.callback_query.register(manager_filter_city, lambda c: c.data and c.data.startswith("mgr_filter_city:"))
    dp.callback_query.register(manager_by_role_menu, lambda c: c.data == "mgr_by_role")
    dp.callback_query.register(manager_filter_role, lambda c: c.data and c.data.startswith("mgr_filter_role:"))
    
    # Report & Remind
    dp.callback_query.register(manager_report, lambda c: c.data == "mgr_report")
    dp.callback_query.register(manager_remind_menu, lambda c: c.data == "mgr_remind_menu")
    dp.callback_query.register(manager_process_remind_role, lambda c: c.data and c.data.startswith("mgr_remind_role:"))
    
    # Add Intern (New logic)
    dp.callback_query.register(manager_add_intern, lambda c: c.data == "mgr_add")
    dp.callback_query.register(manager_process_add_city_callback, lambda c: c.data and c.data.startswith("add_city:"))
    dp.callback_query.register(manager_process_add_shop_callback, lambda c: c.data and c.data.startswith("add_shop:"))
    dp.callback_query.register(manager_add_role_noop, lambda c: c.data == "add_role_noop")
    dp.callback_query.register(manager_process_add_role_page_callback, lambda c: c.data and c.data.startswith("add_role_page:"))
    dp.callback_query.register(manager_process_add_role_callback, lambda c: c.data and c.data.startswith("add_role:"))
    
    # Remove Intern
    dp.callback_query.register(manager_remove_menu, lambda c: c.data == "mgr_remove_menu")
    dp.callback_query.register(manager_confirm_remove, lambda c: c.data and c.data.startswith("mgr_confirm_remove_"))
    dp.callback_query.register(manager_perform_remove, lambda c: c.data == "mgr_perform_remove")
    
    dp.callback_query.register(manager_manage_days_menu, lambda c: c.data == "mgr_manage_days")
    
    # View Detail
    dp.callback_query.register(manager_view_intern, lambda c: c.data and (c.data.startswith("mgr_view_intern_") or c.data.startswith("mgr_view_intern:")))
