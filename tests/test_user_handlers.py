import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from kinobot.config import BotConfig
from kinobot.database import Database
from kinobot.handlers.user import UserHandlers
from kinobot.logging_utils import ActivityLogger


def _make_user(user_id=101, username="viewer", full_name="Ali Viewer"):
    return SimpleNamespace(id=user_id, username=username, full_name=full_name, first_name=full_name)


def _make_message(text="", user=None):
    msg = MagicMock()
    msg.text = text
    msg.from_user = user or _make_user()
    msg.reply_text = AsyncMock()
    msg.reply_photo = AsyncMock()
    msg.reply_video = AsyncMock()
    msg.reply_document = AsyncMock()
    return msg


def _make_update(text="", user=None, callback_data=None):
    usr = user or _make_user()
    upd = MagicMock()
    upd.effective_user = usr
    if callback_data is None:
        upd.message = _make_message(text=text, user=usr)
        upd.callback_query = None
    else:
        query = MagicMock()
        query.data = callback_data
        query.from_user = usr
        query.message = _make_message(user=usr)
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.edit_message_caption = AsyncMock()
        query.edit_message_reply_markup = AsyncMock()
        upd.callback_query = query
        upd.message = None
    return upd


def _make_context(args=None, bot_username="KinoBot", member_status="member"):
    ctx = MagicMock()
    ctx.args = args or []
    ctx.user_data = {}
    ctx.bot = MagicMock()
    ctx.bot.username = bot_username
    ctx.bot.get_chat_member = AsyncMock(return_value=SimpleNamespace(status=member_status))
    ctx.bot.send_message = AsyncMock()
    return ctx


class UserHandlerTests(unittest.IsolatedAsyncioTestCase):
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
        )
        self.db = Database(self.config.database_path)
        self.db.init_schema()
        self.logger = ActivityLogger(self.config.logs_file)
        self.addCleanup(self.logger.close)
        self.handlers = UserHandlers(self.config, self.db, self.logger)

        self.movie_id = self.db.add_movie(
            title="Interstellar",
            description="Space exploration",
            genre="Fantastika",
            year=2014,
            added_by=999,
            code="42",
            video_file_id="vid_interstellar",
            link="https://t.me/kinolar/42",
        )

    async def test_start_deep_link_opens_movie_by_code(self):
        upd = _make_update(text="/start movie_42")
        ctx = _make_context(args=["movie_42"])
        await self.handlers.start(upd, ctx)
        upd.message.reply_text.assert_awaited()
        sent_text = upd.message.reply_text.call_args.args[0]
        self.assertIn("Interstellar", sent_text)
        self.assertIn("42", sent_text)

    async def test_search_without_args_explains_usage_instead_of_dumping_all(self):
        upd = _make_update(text="/search")
        ctx = _make_context(args=[])
        await self.handlers.search_command(upd, ctx)
        sent = upd.message.reply_text.call_args.args[0]
        self.assertIn("nomi", sent.lower())

    async def test_plain_text_code_opens_movie_card(self):
        upd = _make_update(text="42")
        ctx = _make_context()
        await self.handlers.handle_text_message(upd, ctx)
        sent = upd.message.reply_text.call_args.args[0]
        self.assertIn("Interstellar", sent)

    async def test_watch_callback_blocks_when_subscription_missing_and_delivers_when_joined(self):
        self.db.add_required_channel("@kinokanal", "Kino Kanal", "https://t.me/kinokanal")
        self.db.set_setting("force_sub_enabled", "1")

        upd_blocked = _make_update(callback_data=f"watch:{self.movie_id}")
        ctx_blocked = _make_context(member_status="left")
        await self.handlers.handle_callback(upd_blocked, ctx_blocked)
        upd_blocked.callback_query.message.reply_text.assert_awaited()
        blocked_text = upd_blocked.callback_query.message.reply_text.call_args.args[0]
        self.assertIn("a'zo", blocked_text.lower())
        upd_blocked.callback_query.message.reply_video.assert_not_awaited()

        upd_ok = _make_update(callback_data=f"watch:{self.movie_id}")
        ctx_ok = _make_context(member_status="member")
        await self.handlers.handle_callback(upd_ok, ctx_ok)
        upd_ok.callback_query.message.reply_video.assert_awaited_once()
        movie = self.db.get_movie_by_id(self.movie_id)
        self.assertEqual(movie["views_count"], 1)

    async def test_favorite_and_rating_callbacks_persist_to_db(self):
        upd_fav = _make_update(callback_data=f"fav:{self.movie_id}")
        ctx = _make_context()
        await self.handlers.handle_callback(upd_fav, ctx)
        self.assertTrue(self.db.is_favorite(101, self.movie_id))

        upd_rate = _make_update(callback_data=f"rate:{self.movie_id}:5")
        await self.handlers.handle_callback(upd_rate, ctx)
        self.assertEqual(self.db.get_user_rating(101, self.movie_id), 5)

    async def test_inline_query_returns_matching_movie(self):
        upd = MagicMock()
        upd.effective_user = _make_user()
        upd.inline_query = MagicMock()
        upd.inline_query.query = "Inter"
        upd.inline_query.answer = AsyncMock()
        ctx = _make_context(bot_username="KinoBot")

        await self.handlers.inline_query(upd, ctx)
        upd.inline_query.answer.assert_awaited_once()
        results = upd.inline_query.answer.call_args.args[0]
        self.assertEqual(len(results), 1)
        self.assertIn("Interstellar", results[0].title)

    async def test_series_episodes_genre_browsing_and_movie_request(self):
        series_id = self.db.add_movie(
            title="Dark",
            description="Time travel mystery",
            genre="Detektiv",
            year=2017,
            added_by=999,
            code="77",
            is_series=True,
        )
        ep_id = self.db.add_episode(series_id, season=1, episode_number=1, title="Secrets", video_file_id="ep_dark_1")

        ctx = _make_context()
        ep_list_upd = _make_update(callback_data=f"episodes:{series_id}:0")
        await self.handlers.handle_callback(ep_list_upd, ctx)
        ep_list_upd.callback_query.edit_message_text.assert_awaited()

        ep_watch_upd = _make_update(callback_data=f"ep_watch:{ep_id}")
        await self.handlers.handle_callback(ep_watch_upd, ctx)
        ep_watch_upd.callback_query.message.reply_video.assert_awaited_once()

        from kinobot.formatters import genre_callback_token

        genre_upd = _make_update(callback_data=f"genre:{genre_callback_token('Detektiv')}:0")
        await self.handlers.handle_callback(genre_upd, ctx)
        genre_text = genre_upd.callback_query.edit_message_text.call_args.kwargs.get("text", "")
        self.assertIn("Detektiv", genre_text)

        req_upd = _make_update(text="Dune Part Two (2024)")
        await self.handlers.request_movie_save(req_upd, ctx)
        reqs, total = self.db.list_requests(status="open")
        self.assertEqual(total, 1)
        self.assertEqual(reqs[0]["query_text"], "Dune Part Two (2024)")


if __name__ == "__main__":
    unittest.main()
