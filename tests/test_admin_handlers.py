import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from telegram.error import Forbidden, RetryAfter
from telegram.ext import ConversationHandler

from kinobot.config import BotConfig
from kinobot.database import Database
from kinobot.handlers.admin import (
    ADD_CODE,
    ADD_DESC,
    ADD_GENRE,
    ADD_LANG_QUALITY,
    ADD_LINK,
    ADD_POSTER,
    ADD_TITLE,
    ADD_VIDEO,
    ADD_YEAR,
    AdminHandlers,
)
from kinobot.logging_utils import ActivityLogger


def _make_user(user_id=999, username="admin", full_name="Bot Admin"):
    return SimpleNamespace(id=user_id, username=username, full_name=full_name, first_name=full_name)


def _make_message(*, text="", user=None, video=None, photo=None, document=None):
    msg = MagicMock()
    msg.text = text
    msg.caption = ""
    msg.from_user = user or _make_user()
    msg.video = video
    msg.photo = photo or []
    msg.document = document
    msg.reply_text = AsyncMock()
    msg.copy = AsyncMock()
    return msg


def _make_update(*, text="", user=None, callback_data=None, video=None, photo=None):
    usr = user or _make_user()
    upd = MagicMock()
    upd.effective_user = usr
    upd.channel_post = None
    if callback_data is not None:
        query = MagicMock()
        query.data = callback_data
        query.from_user = usr
        query.message = _make_message(user=usr)
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        upd.callback_query = query
        upd.message = None
    else:
        upd.message = _make_message(text=text, user=usr, video=video, photo=photo)
        upd.callback_query = None
    return upd


def _make_context(args=None):
    ctx = MagicMock()
    ctx.args = args or []
    ctx.user_data = {}
    ctx.bot = MagicMock()
    ctx.bot.send_message = AsyncMock()
    return ctx


class AdminHandlerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        tmp = Path(temporary.name)
        self.config = BotConfig(
            token="123:test",
            admin_id=999,
            admin_ids=(999,),
            database_path=tmp / "films.db",
            logs_file=tmp / "activity.log",
            archive_channel_id=-100777,
        )
        self.db = Database(self.config.database_path)
        self.db.init_schema()
        self.logger = ActivityLogger(self.config.logs_file)
        self.addCleanup(self.logger.close)
        self.admin = AdminHandlers(self.config, self.db, self.logger)

    async def test_non_admin_is_blocked_from_admin_panel_and_callbacks(self):
        non_admin = _make_user(user_id=123, username="guest", full_name="Guest")
        upd = _make_update(text="/admin", user=non_admin)
        ctx = _make_context()
        await self.admin.admin_panel(upd, ctx)
        self.assertIn("Ruxsat yo'q", upd.message.reply_text.call_args.args[0])

        cb_upd = _make_update(user=non_admin, callback_data="adm:stats")
        await self.admin.handle_callback(cb_upd, ctx)
        cb_upd.callback_query.answer.assert_awaited()
        cb_upd.callback_query.edit_message_text.assert_not_awaited()

    async def test_admin_stats_and_protect_toggle_callbacks_work(self):
        self.db.upsert_user(10, "u1", "User 1")
        self.db.add_movie(
            title="Test Movie",
            description="Desc",
            genre="Drama",
            year=2023,
            added_by=999,
            video_file_id="vid_1",
        )
        ctx = _make_context()

        stats_upd = _make_update(callback_data="adm:stats")
        await self.admin.handle_callback(stats_upd, ctx)
        stats_text = stats_upd.callback_query.edit_message_text.call_args.kwargs.get(
            "text",
            stats_upd.callback_query.edit_message_text.call_args.args[0]
            if stats_upd.callback_query.edit_message_text.call_args.args
            else "",
        )
        self.assertIn("Jami foydalanuvchilar", stats_text)
        self.assertIn("1", stats_text)

        prot_upd = _make_update(callback_data="adm:toggle_protect")
        await self.admin.handle_callback(prot_upd, ctx)
        self.assertEqual(self.db.get_setting("protect_content"), "1")

    async def test_add_movie_wizard_creates_video_movie_with_auto_code(self):
        ctx = _make_context()
        state = await self.admin.add_movie_start(_make_update(text="/addmovie"), ctx)
        self.assertEqual(state, ADD_TITLE)

        state = await self.admin.add_movie_title(_make_update(text="Dune"), ctx)
        self.assertEqual(state, ADD_DESC)

        state = await self.admin.add_movie_desc(_make_update(text="Desert planet"), ctx)
        self.assertEqual(state, ADD_GENRE)

        state = await self.admin.add_movie_genre(_make_update(text="Fantastika"), ctx)
        self.assertEqual(state, ADD_YEAR)

        bad_year_state = await self.admin.add_movie_year(_make_update(text="1800"), ctx)
        self.assertEqual(bad_year_state, ADD_YEAR)

        state = await self.admin.add_movie_year(_make_update(text="2021"), ctx)
        self.assertEqual(state, ADD_LANG_QUALITY)

        state = await self.admin.add_movie_lang_quality(_make_update(callback_data="skip_lang"), ctx)
        self.assertEqual(state, ADD_VIDEO)

        video_obj = SimpleNamespace(file_id="video_dune_2021")
        state = await self.admin.add_movie_video(_make_update(video=video_obj), ctx)
        self.assertEqual(state, ADD_POSTER)

        state = await self.admin.add_movie_poster(_make_update(callback_data="skip_poster"), ctx)
        self.assertEqual(state, ADD_LINK)

        state = await self.admin.add_movie_link(_make_update(callback_data="skip_link"), ctx)
        self.assertEqual(state, ADD_CODE)

        state = await self.admin.add_movie_code(_make_update(callback_data="auto_code"), ctx)
        self.assertEqual(state, ConversationHandler.END)

        movie = self.db.get_movie_by_code("1")
        self.assertIsNotNone(movie)
        self.assertEqual(movie["title"], "Dune")
        self.assertEqual(movie["video_file_id"], "video_dune_2021")

    async def test_broadcast_handles_forbidden_and_retry_after(self):
        self.db.upsert_user(101, "ok", "OK")
        self.db.upsert_user(102, "blocked", "Blocked")
        self.db.upsert_user(103, "rl", "Rate Limited")

        ctx = _make_context(args=["Yangi", "kino", "qo'shildi!"])
        calls = {"103": 0}

        async def send_side_effect(chat_id, text, parse_mode=None):
            self.assertEqual(parse_mode, "HTML")
            if chat_id == 102:
                raise Forbidden("bot was blocked by the user")
            if chat_id == 103 and calls["103"] == 0:
                calls["103"] += 1
                raise RetryAfter(0)
            return MagicMock()

        ctx.bot.send_message = AsyncMock(side_effect=send_side_effect)
        upd = _make_update(text="/broadcast Yangi kino qo'shildi!")
        await self.admin.broadcast_command(upd, ctx)

        summary = upd.message.reply_text.call_args_list[-1].args[0]
        self.assertIn("3 ta", summary)
        self.assertIn("1 ta", summary)

    async def test_delete_movie_and_archive_channel_auto_index(self):
        mid = self.db.add_movie(
            title="Temp",
            description="To delete",
            genre="Drama",
            year=2020,
            added_by=999,
            video_file_id="vid_del",
        )
        ctx = _make_context()
        await self.admin.handle_callback(_make_update(callback_data=f"adm:del_yes:{mid}"), ctx)
        self.assertIsNone(self.db.get_movie_by_id(mid))

        post_upd = MagicMock()
        post_upd.effective_user = None
        post_upd.channel_post = SimpleNamespace(
            chat_id=-100777,
            caption="Inception (2010)\nBest sci-fi movie",
            video=SimpleNamespace(file_id="arch_vid_1"),
            document=None,
            photo=[],
            link="https://t.me/c/777/5",
        )
        await self.admin.handle_archive_channel_post(post_upd, ctx)
        added = self.db.get_movie_by_code("1")
        self.assertIsNotNone(added)
        self.assertEqual(added["title"], "Inception")
        self.assertEqual(added["year"], 2010)
        self.assertEqual(added["video_file_id"], "arch_vid_1")

    async def test_channel_management_and_movie_editing_and_request_closure(self):
        mid = self.db.add_movie(
            title="Old Title",
            description="Old desc",
            genre="Drama",
            year=2019,
            added_by=999,
            video_file_id="vid_old",
            code="10",
        )
        ctx = _make_context()

        edit_cb = _make_update(callback_data=f"adm:edit:{mid}:title")
        await self.admin.edit_field_start(edit_cb, ctx)
        await self.admin.edit_field_save(_make_update(text="New Title"), ctx)
        self.assertEqual(self.db.get_movie_by_id(mid)["title"], "New Title")

        await self.admin.channel_add_start(_make_update(callback_data="adm:ch_add"), ctx)
        await self.admin.channel_chat_id(_make_update(text="@kino_uz"), ctx)
        await self.admin.channel_title(_make_update(text="Kino UZ"), ctx)
        await self.admin.channel_link(_make_update(text="t.me/kino_uz"), ctx)
        self.assertEqual(len(self.db.list_required_channels()), 1)

        await self.admin.handle_callback(_make_update(callback_data="adm:ch_toggle"), ctx)
        self.assertEqual(self.db.get_setting("force_sub_enabled"), "1")

        req_id = self.db.create_request(555, "Avatar 3")
        await self.admin.handle_callback(_make_update(callback_data=f"adm:req_done:{req_id}"), ctx)
        self.assertEqual(self.db.list_requests(status="open")[1], 0)

        await self.admin.episode_add_start(_make_update(callback_data=f"adm:ep_add:{mid}"), ctx)
        await self.admin.episode_season(_make_update(text="1"), ctx)
        await self.admin.episode_num(_make_update(text="2"), ctx)
        await self.admin.episode_title(_make_update(callback_data="ep_skip_title"), ctx)
        await self.admin.episode_video(_make_update(video=SimpleNamespace(file_id="ep_vid_2")), ctx)
        eps = self.db.list_episodes(mid)
        self.assertEqual(len(eps), 1)
        self.assertEqual(eps[0]["episode_number"], 2)


if __name__ == "__main__":
    unittest.main()
