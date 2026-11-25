# Специфікація: Обов'язкова реакція на новину перед взаємодією з ботом (News Reaction Gate)

**Дата:** 2026-11-25
**Проєкт:** Bulka Edu (`Telegram Bot` на `aiogram 3.x` + `aiosqlite`)
**Статус:** Затверджено до планування

---

## 1. Мета та бізнес-правила

Забезпечити 100% ознайомлення персоналу з корпоративними новинами: після фактичної доставки обов'язкової новини користувач не може виконувати жодних дій у боті (навчання, тести, атестації, опитування, меню керівника, ШІ-пошук, команди), доки не натисне одну з 5 інлайн-кнопок реакцій під цією новиною (`👍`, `🔥`, `😁`, `❤️`, `🤔`).

### Ключові рішення:
1. **Які новини блокують:**
   - Усі нові публікації, створені через адмін-меню новин, мають прапорець `require_reaction = 1` за замовчуванням із можливістю вимкнути його на екрані попереднього перегляду перед запуском.
   - Усі історичні новини, створені до впровадження фічі, отримують `require_reaction = 0` під час міграції БД і нікого не блокують.
   - Автоматичні новини про старт розіграшів (`bot/menus/raffles.py`) створюються з `require_reaction = 0`.
2. **Умова блокування отримувача:**
   - Новина має `require_reaction = 1`.
   - Новина **фактично доставлена** цьому користувачу (`news_deliveries.status = 'delivered'`). Отримувачі наступних хвиль (до моменту доставки їхньої хвилі) та користувачі зі `status = 'failed'` не блокуються.
   - У таблиці `news_reactions` відсутній запис для пари `(news_id, user_id)`.
3. **Що вважається реакцією:**
   - Виключно натискання однієї з 5 інлайн-кнопок під новиною (`callback_data = news_react:{news_id}:{emoji}`), щоб зберігати цілісність живих лічильників та структури тижневого Excel-звіту.
4. **Ролі та винятки (хто НЕ блокується ніколи):**
   - Головний розробник (`MAIN_DEVELOPER_ID` у `bot/config.py`).
   - Адміністратори / Розробники (`is_developer_user(user_id)` з `database/hr.py`).
   - Власники у списку `EXCLUDED_OBSERVER_IDS` (`440984923` - Сегеда Олександр Леонідович, `201151447` - Радецький Владислав Леонідович).
   - Усі інші отримувачі доставленої новини (**Стажери, Працівники, Керівники магазинів, Територіали, HR, інші Наглядачі**) підпадають під блокування.
5. **Активні FSM-стани (тести, атестації, опитування, пошук):**
   - Блокування спрацьовує миттєво навіть за наявності активного `FSMContext` (виняток - стан первинної реєстрації ПІБ `RegistrationStates.waiting_for_full_name`).
   - Middleware **не викликає `state.clear()`**: прогрес поточного тесту чи опитування зберігається, і одразу після натискання реакції користувач продовжує з того самого кроку.
6. **Черга кількох пропущених новин:**
   - Якщо працівник пропустив декілька обов'язкових новин (наприклад, у відпустці), він має відреагувати на **всі** пропущені обов'язкові новини у хронологічному порядку від найстарішої до найновішої (`ORDER BY n.id ASC`).
   - В адмін-картці кожної новини додається кнопка екстреного зняття/увімкнення блокування (`🔓 Зняти блокування` / `🔒 Увімкнути блокування`).

---

## 2. Архітектура та компоненти

Обрано **Підхід 1**: ізольований `NewsReactionGateMiddleware` поверх існуючих таблиць `news`, `news_deliveries`, `news_reactions` з легким in-memory кешем «чистих» користувачів.

### 2.1. Схема та функції БД (`database/news.py`)

1. **Міграція у `init_news_db`:**
   - Перевірка `PRAGMA table_info(news)`: якщо колонки `require_reaction` немає - виконується:
     `ALTER TABLE news ADD COLUMN require_reaction INTEGER DEFAULT 0`
   - Створення індексів для швидкої перевірки на кожному апдейті:
     - `CREATE INDEX IF NOT EXISTS idx_news_deliveries_user_status ON news_deliveries(user_id, status)`
     - `CREATE INDEX IF NOT EXISTS idx_news_reactions_user_news ON news_reactions(user_id, news_id)`
2. **Оновлення `create_news(...)`:**
   - Новий параметр `require_reaction: bool = False` (за замовчуванням `False` для зворотної сумісності викликів із `raffles.py` та старих тестів; в адмін-меню `dev_news_launch_handler` передається значення з прев'ю, де за замовчуванням `True`).
3. **Нові функції запитів:**
   - `get_pending_required_news_for_user(user_id: int, db_path: str = DB_PATH) -> List[Dict[str, Any]]`:
     Повертає впорядкований за `n.id ASC` список словників `{news_id, message_id, text, photo_file_id, video_file_id, media_type, created_at}` для всіх новин, де `n.require_reaction = 1`, існує доставка `d.status = 'delivered'` для `user_id` (з групуванням `GROUP BY n.id` та `MAX(d.message_id)` на випадок перевідправок), і немає рядка в `news_reactions`.
   - `get_pending_reactions_count(news_id: int, db_path: str = DB_PATH) -> int`:
     Повертає кількість унікальних `user_id`, яким новину доставлено (`status = 'delivered'`), але які ще не залишили реакцію (для відображення в адмін-картці новини).
   - `set_news_require_reaction(news_id: int, require_reaction: bool, db_path: str = DB_PATH) -> bool`:
     Оновлює `news.require_reaction = 1/0` та викликає інвалідацію кешу `NewsReactionGateMiddleware`.
   - `update_delivery_message_id(news_id: int, user_id: int, new_message_id: int, db_path: str = DB_PATH) -> None`:
     Оновлює `message_id` для доставленого запису `(news_id, user_id)` після повторної відправки видаленої новини, щоб `NewsReactionSyncQueue` оновлював актуальне повідомлення.

### 2.2. Middleware блокування та кеш (`bot/news_gate_middleware.py`)

Клас `NewsReactionGateMiddleware(BaseMiddleware)` реєструється у `main.py` на `dp.update.outer_middleware` **одразу після** `AccessMiddleware`:
- Завдяки цьому звільнені керівники (`status == 'fired'`) та сторонні користувачі без інвайту відсікаються ще в `AccessMiddleware`.
- Водночас `AccessMiddleware` пропускає валідних працівників, керівників та активні FSM-стани далі в ланцюжок, де їх перехоплює `NewsReactionGateMiddleware`.

**Алгоритм роботи `NewsReactionGateMiddleware.__call__`:**
1. Визначає `Message` або `CallbackQuery` з об'єкта `Update` (якщо підключено на `dp.update.outer_middleware`, або напряму при реєстрації на `dp.message.outer_middleware` і `dp.callback_query.outer_middleware` - використовуємо реєстрацію на `dp.update.outer_middleware` аналогічно `AccessMiddleware`, коректно розпаковуючи `event.message` / `event.callback_query` або прямий `Message` / `CallbackQuery`).
2. **Дозволені події без перевірки:**
   - `CallbackQuery` із `data`, що починається на `news_react:` або `news_resend:`.
   - Активний FSM-стан `RegistrationStates.waiting_for_full_name` або стартова реєстрація за інвайт-токеном `/start <token>` для ще не зареєстрованого користувача (якому новини ще не доставлялись).
3. **Перевірка ролей-винятків (з TTL-кешем 60 сек):**
   - Якщо `user_id == MAIN_DEVELOPER_ID` або `user_id in EXCLUDED_OBSERVER_IDS` або `await is_developer_user(user_id)` -> пропускаємо.
4. **Швидка перевірка in-memory кешу:**
   - Множина `_clean_users: set[int]` зберігає `user_id`, для яких останній запит показав відсутність боргів по реакціях.
   - Інвалідація кешу через модульні хелпери:
     - `invalidate_users_news_gate(user_ids: Iterable[int])` - викликається у `record_delivery` та `record_deliveries_batch` для всіх успішно доставлених `user_id`.
     - `invalidate_all_news_gate()` - викликається у `set_news_require_reaction` (та у тестах при зміні БД).
     - `mark_user_clean_news_gate(user_id: int)` - викликається, коли список невідреагованих новин порожній.
5. **Дія при виявленні невідреагованих новин (`pending_list` непорожній):**
   - Береться перша новина зі списку `oldest = pending_list[0]`, `total_pending = len(pending_list)`.
   - Якщо це `CallbackQuery`: викликається `await callback.answer("🔒 Спочатку поставте реакцію (👍 🔥 😁 ❤️ 🤔) під новиною!", show_alert=True)`.
   - Перевіряється антиспам-кулдаун нагадувань `_reminder_cooldown[user_id]` (15 секунд для того самого `news_id`): якщо кулдаун не минув і це `CallbackQuery`, нове повідомлення в чат не дублюється (достатньо `show_alert=True`). Для текстового `Message` або першого кліку виконується `send_news_gate_prompt(bot, user_id, oldest, total_pending)`.
   - Повертається `None` (хендлер не викликається, `FSMContext` залишається недоторканим).

### 2.3. Допоміжний сервіс відправки нагадування та відновлення новини (`bot/news_gate_middleware.py` + `bot/handlers.py`)

1. **`send_news_gate_prompt(bot, user_id, pending_news, total_pending)`:**
   - Формує ввічливий текст блокування:
     - Якщо `total_pending == 1`:
       `🔒 <b>Доступ тимчасово призупинено</b>\n\nЩоб продовжити роботу з ботом, ознайомтесь із новиною та натисніть одну з кнопок-реакцій (👍 🔥 😁 ❤️ 🤔) під нею.`
     - Якщо `total_pending > 1`:
       додає рядок `📌 <i>Неопрацьованих обов'язкових новин: <b>{total_pending}</b></i>`.
   - Інлайн-клавіатура під нагадуванням: `[[InlineKeyboardButton(text="📩 Показати новину знову", callback_data=f"news_resend:{news_id}")]]`.
   - Якщо є `message_id`: намагається надіслати це нагадування з `ReplyParameters(message_id=message_id, allow_sending_without_reply=False)`.
   - Якщо `message_id` відсутній або Telegram повертає `TelegramBadRequest` (повідомлення видалене користувачем) -> автоматично викликає `resend_news_to_user(bot, user_id, news_id)` (надсилає фото/відео + текст новини з актуальним рядком лічильника реакцій + кнопки `get_news_reaction_keyboard(news_id)` та оновлює `message_id` у `news_deliveries`).
2. **Обробник кнопки `news_resend:{news_id}` (`bot/handlers.py`):**
   - Викликає `resend_news_to_user(callback.bot, user_id, news_id)` (із захистом від спаму раз на 10 сек), відповідає `callback.answer("📩 Новину надіслано нижче")`.
3. **Розширення `news_reaction_handler` (`bot/handlers.py`):**
   - Перевіряє, чи була це перша реакція користувача на цю новину (`prev_reaction = await get_user_news_reaction(news_id, user_id)` перед `upsert_news_reaction`), щоб не спамити повідомленням «Доступ відкрито», коли вже розблокований користувач просто змінює `👍` на `🔥`.
   - Якщо `prev_reaction is None` і новина мала `require_reaction == 1`:
     - Перевіряє залишок `remaining = await get_pending_required_news_for_user(user_id)`.
     - Якщо `remaining` непорожній -> викликає `send_news_gate_prompt` для наступної новини (`remaining[0]`, `len(remaining)`), інформуючи, що реакцію враховано і залишилось ознайомитись із наступною новиною.
     - Якщо `remaining` порожній -> викликає `mark_user_clean_news_gate(user_id)`:
       - Перевіряє `current_state = await state.get_state()` (додаємо `state: FSMContext` у сигнатуру `news_reaction_handler`).
       - Якщо `current_state` активний -> надсилає коротке повідомлення `🔓 <b>Дякуємо за реакцію!</b> Тепер можете продовжити поточну дію в боті.` без зміни стану.
       - Якщо `current_state is None` -> надсилає `🔓 <b>Дякуємо за реакцію!</b> Доступ до всіх функцій бота відкрито.` з інлайн-кнопкою `🏠 Головне меню` (`callback_data="main_menu"`).

### 2.4. Інтерфейс Адміністратора (`bot/menus/developer.py`)

1. **Попередній перегляд перед публікацією (`_show_news_preview` та пов'язані хендлери):**
   - У `FSMContext` при старті створення новини (`require_reaction=True` за замовчуванням).
   - На екрані прев'ю додається кнопка:
     - `🔒 Обов'язкова реакція: Так ✅` (якщо `True`) або `🔓 Обов'язкова реакція: Ні` (якщо `False`), `callback_data="dev_news_toggle_req"`.
   - Хендлер `dev_news_toggle_req_handler` інвертує значення в `state` та перемальовує `_show_news_preview`.
   - У `dev_news_launch_handler` значення `require_reaction = bool(data.get("require_reaction", True))` передається в `create_news(...)` та відображається в стартовому повідомленні про запуск розсилки.
2. **Детальний перегляд новини в Історії (`dev_news_view_handler`):**
   - Показує статус блокування у статистиці:
     - Якщо `news["require_reaction"]`: `🔒 Блокування без реакції: <b>Увімкнено</b> (очікують: <b>{pending_cnt}</b> ос.)`
     - Якщо вимкнено: `🔓 Блокування без реакції: <b>Вимкнено</b>`
   - Над кнопкою звіту додається інлайн-кнопка керування:
     - `🔓 Зняти блокування` (якщо увімкнено) або `🔒 Увімкнути блокування` (якщо вимкнено), `callback_data=f"dev_news_toggle_lock:{news_id}:{back_page}"`.
   - Хендлер `dev_news_toggle_lock_handler` викликає `set_news_require_reaction(news_id, not current)`, показує `callback.answer(...)` і оновлює картку `dev_news_view_handler`.

---

## 3. Обробка помилок та граничні випадки

- **Видалене повідомлення новини у чаті працівника:** автоматично детектується через `allow_sending_without_reply=False` при спробі reply і замінюється повною перевідправкою новини з оновленням `message_id` у `news_deliveries`.
- **Зміна реакції (`👍` -> `❤️`):** оновлює реакцію та живі лічильники як і раніше, але не надсилає повторних сповіщень про розблокування, оскільки `prev_reaction` вже існував.
- **Багаторазові кліки по заблокованих кнопках:** `CallbackQuery` завжди миттєво гасить індикатор завантаження через `show_alert=True`, а текстове reply-нагадування обмежене 15-секундним кулдауном.
- **Хвильова розсилка (5-10 хв між хвилями):** працівник із 3-ї хвилі вільно користується ботом, доки новина реально не прилетить йому і не запишеться зі статусом `delivered`.
- **Звільнені працівники / сторонні користувачі:** відсікаються в `AccessMiddleware` до виклику `NewsReactionGateMiddleware`.

---

## 4. План верифікації та тестування

Новий тестовий модуль `tests/test_news_reaction_gate.py` покриває:
1. Міграцію БД (`require_reaction = 0` для існуючих записів та авто-новин розіграшів; `require_reaction = 1` при створенні обов'язкової новини).
2. Відсутність блокування для користувачів до фактичної доставки хвилі та при помилці доставки (`status = 'failed'`).
3. Повне блокування `Message` і `CallbackQuery` для Стажера, Працівника, Керівника, Територіала та звичайного Наглядача після `status = 'delivered'`.
4. Імунітет до блокування для `MAIN_DEVELOPER_ID`, адміністраторів (`is_developer_user`) та власників (`440984923`, `201151447`).
5. Збереження активного `FSMContext` (наприклад, під час проходження тесту): клік по питанню блокується, стан не очищається, після `news_react` тест продовжується з того самого стану.
6. Послідовне проходження черги з 2+ пропущених обов'язкових новин у порядку `FIFO` (`id ASC`) та відсутність повторного повідомлення про розблокування при зміні емодзі.
7. Автоматичне повторне надсилання новини (з медіа та кнопками реакцій) і оновлення `message_id`, якщо оригінальне повідомлення новини було видалене користувачем, а також за кліком `news_resend:{news_id}`.
8. Миттєве розблокування всіх отримувачів при натисканні адміном кнопки `🔓 Зняти блокування` (`set_news_require_reaction(news_id, False)`).
9. Запуск усіх існуючих тестів `tests/test_news_*.py` для підтвердження відсутності регресій.
