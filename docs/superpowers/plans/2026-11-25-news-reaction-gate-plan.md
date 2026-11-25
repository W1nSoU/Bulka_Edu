# План імплементації: News Reaction Gate (Обов'язкова реакція на новину)

**Специфікація:** [2026-11-25-news-reaction-gate-design.md](file:///Users/daniildusinskij/All/Dev/Bulka_Edu/docs/superpowers/specs/2026-11-25-news-reaction-gate-design.md)
**Дата:** 2026-11-25

---

## Крок 1. Схема та функції бази даних (`database/news.py`)
1. В `init_news_db`:
   - Додати міграцію `ALTER TABLE news ADD COLUMN require_reaction INTEGER DEFAULT 0` (якщо відсутня у `PRAGMA table_info(news)`), а також у початковий `CREATE TABLE IF NOT EXISTS news`.
   - Додати індекси:
     - `idx_news_deliveries_user_status ON news_deliveries(user_id, status)`
     - `idx_news_reactions_user_news ON news_reactions(user_id, news_id)`
2. Оновити `create_news(...)`:
   - Додати опційний параметр `require_reaction: bool = False` і зберігати `1 if require_reaction else 0` у колонку `require_reaction`.
3. В `record_delivery` та `record_deliveries_batch`:
   - Для записів зі `status == "delivered"` викликати інвалідацію кешу `invalidate_users_news_gate(...)` з `bot.news_gate_middleware` (через безпечний lazy import, щоб уникнути циклічних імпортів).
4. Додати нові функції БД:
   - `get_pending_required_news_for_user(user_id: int, db_path: str = DB_PATH) -> List[Dict[str, Any]]` - повертає список невідреагованих обов'язкових доставлених новин у порядку `n.id ASC` (з `MAX(d.message_id)` та метаданими медіа/тексту).
   - `get_pending_reactions_count(news_id: int, db_path: str = DB_PATH) -> int` - кількість унікальних доставлених отримувачів без реакції.
   - `set_news_require_reaction(news_id: int, require_reaction: bool, db_path: str = DB_PATH) -> bool` - змінює прапорець та очищає кеш `invalidate_all_news_gate()`.
   - `update_delivery_message_id(news_id: int, user_id: int, new_message_id: int, db_path: str = DB_PATH) -> None` - оновлює `message_id` для `(news_id, user_id)` зі `status = 'delivered'`.

## Крок 2. Middleware блокування та відновлення новин (`bot/news_gate_middleware.py` та `main.py`)
1. Створити `bot/news_gate_middleware.py`:
   - In-memory кеш `_clean_users: set[int]`, TTL-кеш імунітету ролей `_exempt_cache: dict[int, tuple[bool, float]]` (60с) та антиспам-кулдаун нагадувань `_reminder_cooldown: dict[int, tuple[int, float]]` (15с), плюс кулдаун перевідправки `_resend_cooldown: dict[tuple[int, int], float]` (10с).
   - Хелпери `invalidate_users_news_gate`, `invalidate_all_news_gate`, `mark_user_clean_news_gate`, `is_news_gate_exempt_user`.
   - Функція `resend_news_to_user(bot, user_id, news_id, db_path=None)`:
     - Завантажує новину, актуальний лічильник `get_news_reactions_summary`, поточну реакцію (якщо є), надсилає медіа (`photo` / `video`) + текст новини з `get_news_reaction_keyboard(news_id)` та оновлює `message_id` через `update_delivery_message_id`.
   - Функція `send_news_gate_prompt(bot, user_id, pending_item, total_pending, prefix_note=None, db_path=None)`:
     - Намагається відправити ввічливе повідомлення-нагадування з `ReplyParameters(message_id=mid, allow_sending_without_reply=False)` і кнопкою `📩 Показати новину знову` (`news_resend:{news_id}`).
     - Якщо `mid` немає або Telegram відхиляє reply (`message to be replied not found`), автоматично викликає `resend_news_to_user` і слідом коротку підказку.
   - Клас `NewsReactionGateMiddleware(BaseMiddleware)`:
     - Розпаковує `Message` / `CallbackQuery` як із `Update`, так і напряму.
     - Пропускає `CallbackQuery` з `news_react:*` та `news_resend:*`.
     - Пропускає `RegistrationStates.waiting_for_full_name` і команду `/start` для користувачів, у яких немає доставлених новин.
     - Пропускає звільнених керівників (`status == 'fired'` обробляється `AccessMiddleware`) та ролі з імунітетом (`MAIN_DEVELOPER_ID`, `EXCLUDED_OBSERVER_IDS`, `is_developer_user`).
     - Перевіряє `_clean_users` -> `get_pending_required_news_for_user(user_id)`.
     - При наявності боргів: для `CallbackQuery` показує `show_alert=True`, з урахуванням 15-секундного кулдауну викликає `send_news_gate_prompt` і повертає `None` без зміни `FSMContext`.
2. Оновити `AccessMiddleware` (`bot/middleware.py`) та `main.py`:
   - Перевірити, щоб `AccessMiddleware` також коректно розпаковував `Update` або працював у парі з `NewsReactionGateMiddleware`, і зареєструвати `dp.message.outer_middleware.register(NewsReactionGateMiddleware())` та `dp.callback_query.outer_middleware.register(NewsReactionGateMiddleware())` у `main.py`!
   - *(Примітка: реєстрація саме на `dp.message.outer_middleware` і `dp.callback_query.outer_middleware` у `aiogram 3` гарантує, що `data["state"]` (`FSMContext`) уже сформований `FSMContextMiddleware` диспетчера, а `event` гарантовано є `Message` або `CallbackQuery`!)*

## Крок 3. Обробники реакції та повторного показу (`bot/handlers.py`)
1. Оновити `news_reaction_handler(callback: CallbackQuery, state: FSMContext = None)`:
   - Перед `upsert_news_reaction` зчитати `prev_reaction = await get_user_news_reaction(news_id, user_id)` та `news_row = await get_news_by_id(news_id)`.
   - Після успішного збереження реакції та оновлення тексту/кнопок новини:
     - Якщо `prev_reaction is None` і `news_row` мав `require_reaction`:
       - Зчитати `remaining = await get_pending_required_news_for_user(user_id)`.
       - Якщо `remaining` є -> викликати `send_news_gate_prompt(..., prefix_note="✅ <b>Реакцію враховано!</b>")`.
       - Якщо `remaining` порожній -> `mark_user_clean_news_gate(user_id)`:
         - Якщо `state` має активний `await state.get_state()` -> надіслати `🔓 <b>Дякуємо за реакцію!</b> Тепер можете продовжити поточну дію в боті.`
         - Інакше -> надіслати `🔓 <b>Дякуємо за реакцію!</b> Доступ до всіх функцій бота відкрито.` із кнопкою `🏠 Головне меню` (`main_menu`).
2. Додати `news_resend_handler(callback: CallbackQuery)`:
   - Парсить `news_resend:{news_id}`, перевіряє кулдаун, викликає `resend_news_to_user`, відповідає `callback.answer("📩 Новину надіслано нижче")`.
   - Зареєструвати в `register_handlers(dp)`.

## Крок 4. Адмін-меню створення та перегляду новин (`bot/menus/developer.py`)
1. У `dev_news_create_start`: ініціалізувати `require_reaction=True` в `state.update_data(...)`.
2. У `_show_news_preview`:
   - Відображати рядок `🔒 <b>Обов'язкова реакція:</b> Так / Ні` у метаданих прев'ю.
   - Додати кнопку `🔒 Обов'язкова реакція: Так ✅` / `🔓 Обов'язкова реакція: Ні` (`callback_data="dev_news_toggle_req"`).
3. Додати `dev_news_toggle_req_handler(callback, state)` та зареєструвати в `register_developer_menu_handlers`.
4. У `dev_news_launch_handler`: передавати `require_reaction=bool(data.get("require_reaction", True))` у `create_news(...)` та вказувати режим блокування в повідомленні адміну.
5. У `dev_news_view_handler`:
   - Додати в `stats_block` інформацію про статус блокування та кількість тих, хто ще не відреагував (`get_pending_reactions_count(news_id)`).
   - Додати кнопку `🔓 Зняти блокування` / `🔒 Увімкнути блокування` (`dev_news_toggle_lock:{news_id}:{back_page}`).
6. Додати `dev_news_toggle_lock_handler(callback)` та зареєструвати в `register_developer_menu_handlers`.

## Крок 5. Верифікація та тести (`tests/test_news_reaction_gate.py`)
1. Написати комплексні тести в `tests/test_news_reaction_gate.py` для всіх 9 сценаріїв зі спеки.
2. Прогнати `./venv/bin/python -m unittest discover -s tests -p "test_news*.py" -v` (та перевірити суміжні тести).
3. Перевірити `git diff` та зробити чистий коміт усіх змін.
