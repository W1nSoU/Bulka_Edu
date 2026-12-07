import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message, User

import database.news as news_db
from bot.config import MAIN_DEVELOPER_ID
from bot.handlers import news_reaction_handler, news_resend_handler
from bot.news_gate_middleware import (
    NewsReactionGateMiddleware,
    invalidate_all_news_gate,
)
from database.news import (
    EXCLUDED_OBSERVER_IDS,
    create_news,
    get_news_by_id,
    get_pending_reactions_count,
    get_pending_required_news_for_user,
    init_news_db,
    record_deliveries_batch,
    set_news_require_reaction,
)


def _make_message(user_id: int, text: str = "Привіт", bot: MagicMock = None) -> MagicMock:
    msg = MagicMock(spec=Message)
    msg.from_user = User(id=user_id, is_bot=False, first_name="TestUser")
    msg.text = text
    msg.bot = bot or MagicMock()
    return msg


def _make_callback(user_id: int, data: str, bot: MagicMock = None, message_id: int = 700) -> MagicMock:
    cb = MagicMock(spec=CallbackQuery)
    cb.from_user = User(id=user_id, is_bot=False, first_name="TestUser")
    cb.data = data
    cb.bot = bot or MagicMock()
    cb.answer = AsyncMock()
    cb.message = MagicMock()
    cb.message.message_id = message_id
    cb.message.photo = None
    cb.message.text = "<b>Новина</b>\n\n0 👍 | 0 🔥 | 0 😁 | 0 ❤️ | 0 🤔"
    cb.message.html_text = cb.message.text
    cb.message.reply_markup = None
    cb.message.edit_text = AsyncMock()
    cb.message.edit_caption = AsyncMock()
    return cb


class TestNewsReactionGate(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_gate.db")
        self._orig_db_path = news_db.DB_PATH
        news_db.DB_PATH = self.db_path
        invalidate_all_news_gate()
        await init_news_db(self.db_path)

        self.bot = MagicMock()
        sent_msg = MagicMock()
        sent_msg.message_id = 9999
        self.bot.send_message = AsyncMock(return_value=sent_msg)
        self.bot.send_photo = AsyncMock()
        self.bot.send_video = AsyncMock()

        self.middleware = NewsReactionGateMiddleware(db_path=self.db_path)

    async def asyncTearDown(self):
        news_db.DB_PATH = self._orig_db_path
        invalidate_all_news_gate()
        self.temp_dir.cleanup()

    async def test_1_migration_legacy_and_raffle_default_off(self):
        """Старі новини (міграція) та виклики create_news за замовчуванням (розіграші) мають require_reaction=0."""
        legacy_db = os.path.join(self.temp_dir.name, "legacy.db")
        async with aiosqlite.connect(legacy_db) as db:
            await db.execute(
                """
                CREATE TABLE news (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    text TEXT NOT NULL,
                    photo_file_id TEXT,
                    selected_roles TEXT,
                    selected_city TEXT,
                    total_recipients INTEGER DEFAULT 0,
                    sent_count INTEGER DEFAULT 0,
                    failed_count INTEGER DEFAULT 0,
                    total_waves INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'completed',
                    created_at TIMESTAMP,
                    created_by INTEGER
                )
                """
            )
            await db.execute("INSERT INTO news (text, created_at) VALUES ('Стара новина', '2026-01-01 12:00:00')")
            await db.commit()

        await init_news_db(legacy_db)
        old_item = await get_news_by_id(1, db_path=legacy_db)
        self.assertEqual(old_item["require_reaction"], 0)

        # Нова новина без прапорця (як у raffles.py) -> 0
        raffle_nid = await create_news(text="Розіграш!", db_path=self.db_path)
        self.assertEqual((await get_news_by_id(raffle_nid, db_path=self.db_path))["require_reaction"], 0)

        # Нова обов'язкова новина -> 1
        req_nid = await create_news(text="Обов'язкова новина", require_reaction=True, db_path=self.db_path)
        self.assertEqual((await get_news_by_id(req_nid, db_path=self.db_path))["require_reaction"], 1)

    @patch("bot.news_gate_middleware.get_manager_by_uid", new_callable=AsyncMock, return_value=None)
    @patch("bot.news_gate_middleware.is_developer_user", new_callable=AsyncMock, return_value=False)
    async def test_2_waves_and_failed_deliveries_not_blocked(self, _mock_dev, _mock_mgr):
        """Користувачі наступних хвиль (ще не delivered) і failed-доставки НЕ блокуються."""
        nid = await create_news(text="Новина хвилями", require_reaction=True, db_path=self.db_path)
        await record_deliveries_batch(
            [
                {"news_id": nid, "user_id": 101, "status": "delivered", "message_id": 501},
                {"news_id": nid, "user_id": 102, "status": "failed", "error_reason": "blocked"},
            ],
            db_path=self.db_path,
        )

        handler = AsyncMock(return_value="OK")

        # 103 (ще в 2-й хвилі, запису немає) -> проходить вільно
        res_wave2 = await self.middleware(handler, _make_message(103, bot=self.bot), {"bot": self.bot})
        self.assertEqual(res_wave2, "OK")

        # 102 (failed) -> проходить вільно
        res_failed = await self.middleware(handler, _make_message(102, bot=self.bot), {"bot": self.bot})
        self.assertEqual(res_failed, "OK")

        # 101 (delivered) -> БЛОКУЄТЬСЯ!
        handler.reset_mock()
        res_delivered = await self.middleware(handler, _make_message(101, bot=self.bot), {"bot": self.bot})
        self.assertIsNone(res_delivered)
        handler.assert_not_awaited()
        self.bot.send_message.assert_awaited()

        # Коли 2-га хвиля доставила новину користувачу 103 -> кеш інвалідується і 103 тепер теж заблокований!
        await record_deliveries_batch(
            [{"news_id": nid, "user_id": 103, "status": "delivered", "message_id": 503}],
            db_path=self.db_path,
        )
        res_wave2_after = await self.middleware(handler, _make_message(103, bot=self.bot), {"bot": self.bot})
        self.assertIsNone(res_wave2_after)

    @patch("bot.news_gate_middleware.get_manager_by_uid", new_callable=AsyncMock)
    @patch("bot.news_gate_middleware.is_developer_user", new_callable=AsyncMock)
    async def test_3_roles_blocking_and_exemptions(self, mock_is_dev, mock_get_mgr):
        """Перевіряє блокування Працівників, Керівників, Територіалів, Наглядачів та імунітет Dev і Сегеди/Радецького."""
        nid = await create_news(text="Важливий наказ", require_reaction=True, db_path=self.db_path)

        seheda_id, radetskiy_id = sorted(EXCLUDED_OBSERVER_IDS)
        dev_uid = 777001
        manager_uid = 888001
        territorial_uid = 888002
        observer_uid = 888003
        worker_uid = 888004

        all_uids = [MAIN_DEVELOPER_ID, seheda_id, radetskiy_id, dev_uid, manager_uid, territorial_uid, observer_uid, worker_uid]
        await record_deliveries_batch(
            [{"news_id": nid, "user_id": u, "status": "delivered", "message_id": 1000 + idx} for idx, u in enumerate(all_uids)],
            db_path=self.db_path,
        )

        async def dev_side_effect(uid: int) -> bool:
            return uid == dev_uid

        async def mgr_side_effect(uid: int):
            if uid == manager_uid:
                return {"uid": uid, "process": "Керівник", "status": "active"}
            if uid == territorial_uid:
                return {"uid": uid, "process": "Територіал", "status": "active"}
            if uid == observer_uid:
                return {"uid": uid, "process": "Наглядач", "status": "active"}
            return None

        mock_is_dev.side_effect = dev_side_effect
        mock_get_mgr.side_effect = mgr_side_effect

        handler = AsyncMock(return_value="ALLOWED")

        # Винятки проходять без блокування
        for exempt_uid in (MAIN_DEVELOPER_ID, seheda_id, radetskiy_id, dev_uid):
            res = await self.middleware(handler, _make_message(exempt_uid, bot=self.bot), {"bot": self.bot})
            self.assertEqual(res, "ALLOWED", f"Exempt user {exempt_uid} should not be blocked")

        # Керівник, Територіал, звичайний Наглядач і Працівник БЛОКУЮТЬСЯ
        for blocked_uid in (manager_uid, territorial_uid, observer_uid, worker_uid):
            cb = _make_callback(blocked_uid, "continue_learning", bot=self.bot)
            res = await self.middleware(handler, cb, {"bot": self.bot})
            self.assertIsNone(res, f"User {blocked_uid} MUST be blocked")
            cb.answer.assert_awaited()

    @patch("bot.news_gate_middleware.get_manager_by_uid", new_callable=AsyncMock, return_value=None)
    @patch("bot.news_gate_middleware.is_developer_user", new_callable=AsyncMock, return_value=False)
    async def test_4_fsm_state_preserved_during_test_and_resumed_after_reaction(self, _mock_dev, _mock_mgr):
        """Активний FSMContext (наприклад, проходження тесту) блокується, НЕ очищається і продовжується після реакції."""
        nid = await create_news(text="Термінова новина", require_reaction=True, db_path=self.db_path)
        await record_deliveries_batch(
            [{"news_id": nid, "user_id": 201, "status": "delivered", "message_id": 601, "delivered_at": "2026-01-01 10:00:00"}],
            db_path=self.db_path,
        )

        mock_state = MagicMock()
        mock_state.get_state = AsyncMock(return_value="TestingStates:answering_question")
        mock_state.clear = AsyncMock()

        handler = AsyncMock(return_value="NEXT_QUESTION")
        test_cb = _make_callback(201, "answer_q:2", bot=self.bot)

        # 1. Клік по відповіді тесту перехоплюється, але state.clear() НЕ викликається!
        res_blocked = await self.middleware(handler, test_cb, {"bot": self.bot, "state": mock_state})
        self.assertIsNone(res_blocked)
        mock_state.clear.assert_not_called()

        # 2. Клік по news_react пропускається middleware
        react_cb = _make_callback(201, f"news_react:{nid}:🔥", bot=self.bot, message_id=601)
        res_react_pass = await self.middleware(
            lambda ev, d: news_reaction_handler(ev, state=d.get("state")),
            react_cb,
            {"bot": self.bot, "state": mock_state},
        )
        self.assertIsNone(res_react_pass)
        mock_state.clear.assert_not_called()

        # Повідомлення про розблокування враховує активний стан (не перезаписує його)
        unlock_texts = [c.kwargs.get("text", "") for c in self.bot.send_message.call_args_list]
        self.assertTrue(any("продовжити поточну дію" in t for t in unlock_texts))

        # 3. Повторний клік у тесті тепер вільно доходить до хендлера!
        res_resumed = await self.middleware(handler, test_cb, {"bot": self.bot, "state": mock_state})
        self.assertEqual(res_resumed, "NEXT_QUESTION")

    @patch("bot.news_gate_middleware.get_manager_by_uid", new_callable=AsyncMock, return_value=None)
    @patch("bot.news_gate_middleware.is_developer_user", new_callable=AsyncMock, return_value=False)
    async def test_5_fifo_queue_for_multiple_missed_news(self, _mock_dev, _mock_mgr):
        """Якщо пропущено 2 обов'язкові новини, працівник розблоковується лише після реакції на ОБИДВІ по черзі."""
        n1 = await create_news(text="Новина 1", require_reaction=True, db_path=self.db_path)
        n2 = await create_news(text="Новина 2", require_reaction=True, db_path=self.db_path)
        await record_deliveries_batch(
            [
                {"news_id": n1, "user_id": 301, "status": "delivered", "message_id": 701, "delivered_at": "2026-01-01 10:00:00"},
                {"news_id": n2, "user_id": 301, "status": "delivered", "message_id": 702, "delivered_at": "2026-01-01 10:00:00"},
            ],
            db_path=self.db_path,
        )

        pending = await get_pending_required_news_for_user(301, db_path=self.db_path)
        self.assertEqual([p["news_id"] for p in pending], [n1, n2])

        handler = AsyncMock(return_value="MENU_OK")

        # Досі заблокований
        self.assertIsNone(await self.middleware(handler, _make_message(301, bot=self.bot), {"bot": self.bot}))

        # Ставить реакцію на першу новину -> отримує нагадування про другу новину, досі заблокований!
        cb1 = _make_callback(301, f"news_react:{n1}:👍", bot=self.bot, message_id=701)
        await news_reaction_handler(cb1, state=None)
        self.assertIsNone(await self.middleware(handler, _make_message(301, bot=self.bot), {"bot": self.bot}))

        # Ставить реакцію на другу новину -> повністю розблокований!
        cb2 = _make_callback(301, f"news_react:{n2}:❤️", bot=self.bot, message_id=702)
        await news_reaction_handler(cb2, state=None)
        self.assertEqual(await self.middleware(handler, _make_message(301, bot=self.bot), {"bot": self.bot}), "MENU_OK")

        # Зміна реакції на вже оціненій новині НЕ шле повторного спаму про відкриття доступу
        calls_before = self.bot.send_message.call_count
        cb2_change = _make_callback(301, f"news_react:{n2}:🔥", bot=self.bot, message_id=702)
        await news_reaction_handler(cb2_change, state=None)
        self.assertEqual(self.bot.send_message.call_count, calls_before)

    @patch("bot.news_gate_middleware.get_manager_by_uid", new_callable=AsyncMock, return_value=None)
    @patch("bot.news_gate_middleware.is_developer_user", new_callable=AsyncMock, return_value=False)
    async def test_6_deleted_message_auto_resend_and_manual_resend_button(self, _mock_dev, _mock_mgr):
        """Якщо працівник видалив повідомлення новини, бот автоматично надсилає її заново й оновлює message_id."""
        nid = await create_news(
            text="Новина з фото",
            photo_file_id="photo_abc",
            media_type="photo",
            require_reaction=True,
            db_path=self.db_path,
        )
        await record_deliveries_batch(
            [{"news_id": nid, "user_id": 401, "status": "delivered", "message_id": 801}],
            db_path=self.db_path,
        )

        # Перший виклик send_message (спроба reply на видалений 801) падає, наступні проходять і повертають message_id=9500
        resent_msg = MagicMock()
        resent_msg.message_id = 9500
        hint_msg = MagicMock()
        hint_msg.message_id = 9501
        self.bot.send_message = AsyncMock(
            side_effect=[
                TelegramBadRequest(method=MagicMock(), message="Bad Request: message to be replied not found"),
                resent_msg,
                hint_msg,
            ]
        )

        handler = AsyncMock()
        await self.middleware(handler, _make_message(401, bot=self.bot), {"bot": self.bot})

        # Перевіряємо, що фото і текст новини відправлені заново, а message_id у БД оновлено на 9500!
        self.bot.send_photo.assert_awaited_once_with(chat_id=401, photo="photo_abc")
        updated_pending = await get_pending_required_news_for_user(401, db_path=self.db_path)
        self.assertEqual(updated_pending[0]["message_id"], 9500)

        # Перевірка ручної кнопки news_resend:{nid}
        manual_msg = MagicMock()
        manual_msg.message_id = 9600
        self.bot.send_message = AsyncMock(return_value=manual_msg)
        resend_cb = _make_callback(401, f"news_resend:{nid}", bot=self.bot)
        await news_resend_handler(resend_cb)
        self.assertEqual((await get_pending_required_news_for_user(401, db_path=self.db_path))[0]["message_id"], 9600)

    @patch("bot.news_gate_middleware.get_manager_by_uid", new_callable=AsyncMock, return_value=None)
    @patch("bot.news_gate_middleware.is_developer_user", new_callable=AsyncMock, return_value=False)
    async def test_7_admin_toggle_unlocks_everyone_immediately(self, _mock_dev, _mock_mgr):
        """Кнопка «🔓 Зняти блокування» (set_news_require_reaction=False) миттєво розблоковує отримувачів."""
        nid = await create_news(text="Новина для розблокування", require_reaction=True, db_path=self.db_path)
        await record_deliveries_batch(
            [{"news_id": nid, "user_id": 501, "status": "delivered", "message_id": 901}],
            db_path=self.db_path,
        )
        self.assertEqual(await get_pending_reactions_count(nid, db_path=self.db_path), 1)

        handler = AsyncMock(return_value="UNLOCKED_OK")
        self.assertIsNone(await self.middleware(handler, _make_message(501, bot=self.bot), {"bot": self.bot}))

        # Адмін знімає блокування
        await set_news_require_reaction(nid, False, db_path=self.db_path)
        self.assertEqual(await self.middleware(handler, _make_message(501, bot=self.bot), {"bot": self.bot}), "UNLOCKED_OK")

    @patch("bot.menus.developer._check_news_access", new_callable=AsyncMock, return_value=True)
    @patch("database.news.get_matching_news_recipients", new_callable=AsyncMock, return_value=[101, 102])
    async def test_8_admin_preview_and_view_lock_toggles(self, _mock_recip, _mock_access):
        """Перевіряє кнопки керування обов'язковою реакцією в прев'ю та в історії новин адмін-панелі."""
        from bot.menus.developer import (
            _show_news_preview,
            dev_news_toggle_lock_handler,
            dev_news_toggle_req_handler,
            dev_news_view_handler,
        )

        # 1. Тест прев'ю та перемикача dev_news_toggle_req
        state_data = {"text_content": "Тест прев'ю", "require_reaction": True}
        mock_state = MagicMock()
        mock_state.get_data = AsyncMock(side_effect=lambda: dict(state_data))
        mock_state.update_data = AsyncMock(side_effect=lambda **kw: state_data.update(kw))

        cb_prev = _make_callback(MAIN_DEVELOPER_ID, "dev_news_toggle_req", bot=self.bot)
        cb_prev.message.video = None
        await _show_news_preview(cb_prev, mock_state)
        kb1 = cb_prev.message.edit_text.call_args.kwargs["reply_markup"]
        btn_texts_1 = [b.text for row in kb1.inline_keyboard for b in row]
        self.assertIn("🔒 Обов'язкова реакція: Так ✅", btn_texts_1)

        await dev_news_toggle_req_handler(cb_prev, mock_state)
        self.assertFalse(state_data["require_reaction"])
        kb2 = cb_prev.message.edit_text.call_args.kwargs["reply_markup"]
        btn_texts_2 = [b.text for row in kb2.inline_keyboard for b in row]
        self.assertIn("🔓 Обов'язкова реакція: Ні", btn_texts_2)

        # 2. Тест картки новини та кнопки «🔓 Зняти блокування»
        nid = await create_news(text="Новина в історії", require_reaction=True, db_path=self.db_path)
        await record_deliveries_batch(
            [{"news_id": nid, "user_id": 101, "status": "delivered", "message_id": 333}],
            db_path=self.db_path,
        )
        cb_view = _make_callback(MAIN_DEVELOPER_ID, f"dev_news_view:{nid}:1", bot=self.bot)
        cb_view.message.video = None
        cb_view.model_copy = lambda update: _make_callback(MAIN_DEVELOPER_ID, update["data"], bot=self.bot)

        await dev_news_view_handler(cb_view)
        view_text = cb_view.message.edit_text.call_args.args[0]
        view_kb = cb_view.message.edit_text.call_args.kwargs["reply_markup"]
        self.assertIn("Увімкнено", view_text)
        self.assertIn("очікують: <b>1</b> ос.", view_text)
        self.assertEqual(view_kb.inline_keyboard[0][0].text, "🔓 Зняти блокування")

        cb_toggle = _make_callback(MAIN_DEVELOPER_ID, f"dev_news_toggle_lock:{nid}:1", bot=self.bot)
        cb_toggle.message.video = None
        cb_toggle.model_copy = lambda update: _make_callback(MAIN_DEVELOPER_ID, update["data"], bot=self.bot)
        await dev_news_toggle_lock_handler(cb_toggle)
        self.assertEqual((await get_news_by_id(nid, db_path=self.db_path))["require_reaction"], 0)

    @patch("bot.news_gate_middleware.get_manager_by_uid", new_callable=AsyncMock, return_value=None)
    @patch("bot.news_gate_middleware.is_developer_user", new_callable=AsyncMock, return_value=False)
    async def test_9_min_read_timer_blocks_instant_click_and_allows_after_10s(self, _mock_dev, _mock_mgr):
        """Перша реакція на обов'язкову новину раніше 10 сек після доставки відхиляється; після 10 сек розблоковує."""
        import aiosqlite
        from database.news import get_user_news_reaction

        nid = await create_news(text="Важливе правило", require_reaction=True, db_path=self.db_path)
        await record_deliveries_batch(
            [{"news_id": nid, "user_id": 901, "status": "delivered", "message_id": 9001}],
            db_path=self.db_path,
        )

        # 1. Миттєвий клік (< 10 сек) блокується з alert, реакція НЕ зберігається, меню лишається заблокованим
        early_cb = _make_callback(901, f"news_react:{nid}:👍", bot=self.bot, message_id=9001)
        await news_reaction_handler(early_cb, state=None)
        early_cb.answer.assert_awaited()
        alert_text = early_cb.answer.call_args.args[0]
        self.assertIn("уважно прочитайте новину", alert_text)
        self.assertTrue(early_cb.answer.call_args.kwargs.get("show_alert"))
        self.assertIsNone(await get_user_news_reaction(nid, 901, db_path=self.db_path))

        handler = AsyncMock(return_value="MENU_OK")
        self.assertIsNone(await self.middleware(handler, _make_message(901, "/start", bot=self.bot), {"bot": self.bot}))

        # 2. Після спливу 10 секунд реакція приймається і бот розблоковується
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "UPDATE news_deliveries SET delivered_at = '2026-01-01 10:00:00' WHERE news_id = ? AND user_id = ?",
                (nid, 901),
            )
            await db.commit()

        valid_cb = _make_callback(901, f"news_react:{nid}:👍", bot=self.bot, message_id=9001)
        await news_reaction_handler(valid_cb, state=None)
        self.assertEqual(await get_user_news_reaction(nid, 901, db_path=self.db_path), "👍")
        self.assertEqual(
            await self.middleware(handler, _make_message(901, "/start", bot=self.bot), {"bot": self.bot}),
            "MENU_OK",
        )


if __name__ == "__main__":
    unittest.main()
