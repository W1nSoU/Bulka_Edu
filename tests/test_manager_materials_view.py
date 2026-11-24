import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram import Dispatcher
from aiogram.types import InputMediaPhoto, InputMediaVideo

import bot.menus.manager as mgr_menu


def _make_fake_message(*, has_photo=False, has_video=False, has_text=True):
    msg = SimpleNamespace(
        photo=[SimpleNamespace(file_id="old_photo")] if has_photo else None,
        video=SimpleNamespace(file_id="old_video") if has_video else None,
        document=None,
        text="old text" if has_text and not has_photo and not has_video else None,
        edit_text=AsyncMock(),
        edit_media=AsyncMock(),
        answer=AsyncMock(),
        answer_photo=AsyncMock(),
        answer_video=AsyncMock(),
        delete=AsyncMock(),
    )
    return msg


def _make_callback(data: str, *, message=None, user_id: int = 1001):
    return SimpleNamespace(
        data=data,
        from_user=SimpleNamespace(id=user_id),
        message=message or _make_fake_message(has_photo=True, has_text=False),
        answer=AsyncMock(),
    )


def _flatten_callbacks(reply_markup) -> list[tuple[str, str]]:
    items = []
    for row in reply_markup.inline_keyboard:
        for btn in row:
            items.append((btn.text, btn.callback_data))
    return items


class ManagerMaterialsViewTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sample_materials = [
            {
                "id": 101,
                "content_type": "photo_files",
                "title": "День 1 — Фото",
                "content": json.dumps(["AgACAgIAAphoto1", "AgACAgIAAphoto2"]),
                "resource_url": "",
            },
            {
                "id": 102,
                "content_type": "video_files",
                "title": "День 1 — Відео",
                "content": json.dumps(["BAACAgIAAvideo1", "BAACAgIAAvideo2"]),
                "resource_url": "",
            },
            {
                "id": 103,
                "content_type": "text",
                "title": "День 1 — Текст",
                "content": json.dumps([
                    {"text": "<b>Стандарт 1</b>\n\nВітай покупця з посмішкою."},
                    {"text": "   "},
                    {"text": "Стандарт 2: чистота робочого місця."},
                ]),
                "resource_url": "https://example.com/guide",
            },
        ]

    async def test_manager_material_view_day_hides_raw_json_and_builds_read_buttons(self):
        captured = {}

        async def fake_edit_menu(message, text, kb, **kwargs):
            captured["text"] = text
            captured["kb"] = kb

        cb = _make_callback("mgr_mat_view:0:1")
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("bot.menus.manager._get_manager_add_roles", AsyncMock(return_value=["Продавець-консультант (каса)"])),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
            patch("database.materials.get_test_by_role_and_day", AsyncMock(return_value={"id": 9})),
            patch("bot.menus.manager._edit_menu_message", side_effect=fake_edit_menu),
        ):
            await mgr_menu.manager_material_view_day(cb)

        rendered = captured["text"]
        self.assertNotIn("AgACAgIAA", rendered)
        self.assertNotIn("BAACAgIAA", rendered)
        self.assertNotIn('[{"text":', rendered)
        self.assertIn("2 фото", rendered)
        self.assertIn("2 відео", rendered)
        self.assertIn("2 стор.", rendered)
        self.assertIn("Тест доступний", rendered)

        btns = _flatten_callbacks(captured["kb"])
        cb_datas = [c for _, c in btns]
        self.assertIn("mgr_mat_read:0:1:101:0", cb_datas)
        self.assertIn("mgr_mat_read:0:1:102:0", cb_datas)
        self.assertIn("mgr_mat_read:0:1:103:0", cb_datas)
        self.assertIn("mgr_mat_role:0", cb_datas)
        self.assertIn("mgr_materials_catalog", cb_datas)
        cb.answer.assert_awaited_once()

    async def test_manager_training_day_view_hides_raw_json_and_builds_tr_buttons(self):
        captured = {}

        async def fake_edit_menu(message, text, kb, **kwargs):
            captured["text"] = text
            captured["kb"] = kb

        cb = _make_callback("mgr_tr_day:2")
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
            patch("database.materials.get_test_by_role_and_day", AsyncMock(return_value=None)),
            patch("bot.menus.manager._edit_menu_message", side_effect=fake_edit_menu),
        ):
            await mgr_menu.manager_training_day_view(cb)

        rendered = captured["text"]
        self.assertNotIn("AgACAgIAA", rendered)
        self.assertNotIn('[{"text":', rendered)
        btns = _flatten_callbacks(captured["kb"])
        cb_datas = [c for _, c in btns]
        self.assertIn("mgr_mat_read:tr:2:101:0", cb_datas)
        self.assertIn("mgr_mat_read:tr:2:102:0", cb_datas)
        self.assertIn("mgr_mat_read:tr:2:103:0", cb_datas)
        self.assertIn("mgr_training_course", cb_datas)
        self.assertIn("mgr_study_root", cb_datas)

    async def test_read_page_text_renders_clean_pages_with_pagination(self):
        # From photo overview message -> should delete and send clean text message
        msg_from_photo = _make_fake_message(has_photo=True, has_text=False)
        cb0 = _make_callback("mgr_mat_read:0:1:103:0", message=msg_from_photo)
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("bot.menus.manager._get_manager_add_roles", AsyncMock(return_value=["Продавець-консультант (каса)"])),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
        ):
            await mgr_menu.manager_material_read_page(cb0)

        msg_from_photo.delete.assert_awaited_once()
        msg_from_photo.answer.assert_awaited_once()
        sent_text = msg_from_photo.answer.call_args.args[0]
        sent_kb = msg_from_photo.answer.call_args.kwargs["reply_markup"]
        self.assertIn("Вітай покупця з посмішкою", sent_text)
        self.assertIn("(1/2)", sent_text)
        self.assertNotIn('[{"text":', sent_text)
        self.assertNotIn("https://example.com/guide", sent_text)
        self.assertIn("mgr_mat_read:0:1:103:1", [c for _, c in _flatten_callbacks(sent_kb)])

        # Navigate to page 1 from text message -> should edit_text in place and show resource_url on last page
        msg_text = _make_fake_message(has_photo=False, has_text=True)
        cb1 = _make_callback("mgr_mat_read:0:1:103:1", message=msg_text)
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("bot.menus.manager._get_manager_add_roles", AsyncMock(return_value=["Продавець-консультант (каса)"])),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
        ):
            await mgr_menu.manager_material_read_page(cb1)

        msg_text.edit_text.assert_awaited_once()
        edited_text = msg_text.edit_text.call_args.args[0]
        edited_kb = msg_text.edit_text.call_args.kwargs["reply_markup"]
        self.assertIn("Стандарт 2: чистота робочого місця.", edited_text)
        self.assertIn("(2/2)", edited_text)
        self.assertIn("https://example.com/guide", edited_text)
        cb_datas = [c for _, c in _flatten_callbacks(edited_kb)]
        self.assertIn("mgr_mat_read:0:1:103:0", cb_datas)
        self.assertIn("mgr_mat_view:0:1", cb_datas)

    async def test_read_page_photo_files_sends_or_edits_photo_media(self):
        msg_photo = _make_fake_message(has_photo=True, has_text=False)
        cb0 = _make_callback("mgr_mat_read:0:1:101:0", message=msg_photo)
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("bot.menus.manager._get_manager_add_roles", AsyncMock(return_value=["Продавець-консультант (каса)"])),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
        ):
            await mgr_menu.manager_material_read_page(cb0)

        msg_photo.edit_media.assert_awaited_once()
        media = msg_photo.edit_media.call_args.kwargs["media"]
        self.assertIsInstance(media, InputMediaPhoto)
        self.assertEqual(media.media, "AgACAgIAAphoto1")
        self.assertIn("Фото 1/2", media.caption)
        msg_photo.answer.assert_not_awaited()

        # From text message -> answer_photo
        msg_text = _make_fake_message(has_photo=False, has_text=True)
        cb1 = _make_callback("mgr_mat_read:0:1:101:1", message=msg_text)
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("bot.menus.manager._get_manager_add_roles", AsyncMock(return_value=["Продавець-консультант (каса)"])),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
        ):
            await mgr_menu.manager_material_read_page(cb1)

        msg_text.answer_photo.assert_awaited_once()
        self.assertEqual(msg_text.answer_photo.call_args.kwargs["photo"], "AgACAgIAAphoto2")
        self.assertIn("Фото 2/2", msg_text.answer_photo.call_args.kwargs["caption"])

    async def test_read_page_video_files_sends_or_edits_video_media(self):
        msg_from_photo = _make_fake_message(has_photo=True, has_text=False)
        cb0 = _make_callback("mgr_mat_read:0:1:102:0", message=msg_from_photo)
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("bot.menus.manager._get_manager_add_roles", AsyncMock(return_value=["Продавець-консультант (каса)"])),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
        ):
            await mgr_menu.manager_material_read_page(cb0)

        msg_from_photo.delete.assert_awaited_once()
        msg_from_photo.answer_video.assert_awaited_once()
        self.assertEqual(msg_from_photo.answer_video.call_args.kwargs["video"], "BAACAgIAAvideo1")
        self.assertIn("Відео 1/2", msg_from_photo.answer_video.call_args.kwargs["caption"])

        msg_video = _make_fake_message(has_photo=False, has_video=True, has_text=False)
        cb1 = _make_callback("mgr_mat_read:0:1:102:1", message=msg_video)
        with (
            patch("bot.menus.manager._ensure_manager", AsyncMock(return_value=True)),
            patch("bot.menus.manager._get_manager_add_roles", AsyncMock(return_value=["Продавець-консультант (каса)"])),
            patch("database.materials.get_materials_for_day", AsyncMock(return_value=self.sample_materials)),
        ):
            await mgr_menu.manager_material_read_page(cb1)

        msg_video.edit_media.assert_awaited_once()
        media = msg_video.edit_media.call_args.kwargs["media"]
        self.assertIsInstance(media, InputMediaVideo)
        self.assertEqual(media.media, "BAACAgIAAvideo2")
        self.assertIn("Відео 2/2", media.caption)

    async def test_register_manager_handlers_registers_read_and_noop(self):
        dp = Dispatcher()
        mgr_menu.register_manager_handlers(dp)
        callbacks = [h.callback for h in dp.callback_query.handlers]
        self.assertIn(mgr_menu.manager_material_read_page, callbacks)
        self.assertIn(mgr_menu.manager_material_noop, callbacks)


if __name__ == "__main__":
    unittest.main()
