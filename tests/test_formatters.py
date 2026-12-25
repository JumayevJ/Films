import unittest

from kinobot.formatters import (
    MAX_CAPTION_LENGTH,
    MAX_TEXT_LENGTH,
    build_episodes_keyboard,
    build_genres_keyboard,
    build_movie_card_keyboard,
    build_movie_list_keyboard,
    format_movie_card,
    genre_callback_token,
)


class FormatterTests(unittest.TestCase):
    def _sample_movie(self, **overrides):
        base = {
            "id": 1,
            "code": "42",
            "title": "Inception <Director's Cut>",
            "description": "Dreams & reality",
            "genre": "Fantastika, Triller",
            "year": 2010,
            "language": "O'zbekcha",
            "quality": "1080p",
            "duration": "2 soat 28 daq",
            "video_file_id": "vid_abc",
            "video_media_type": "video",
            "poster_file_id": None,
            "trailer_url": "https://t.me/trailers/1",
            "link": "https://t.me/kinolar/42",
            "is_series": 0,
            "views_count": 15,
            "avg_rating": 4.5,
            "rating_count": 2,
            "episode_count": 0,
        }
        base.update(overrides)
        return base

    def test_format_movie_card_escapes_html_and_respects_caption_limit(self):
        long_desc = "A" * 2000
        text = format_movie_card(self._sample_movie(description=long_desc), for_caption=True)
        self.assertIn("&lt;Director&#x27;s Cut&gt;", text)
        self.assertIn("42", text)
        self.assertIn("4.5", text)
        self.assertLessEqual(len(text), MAX_CAPTION_LENGTH)

    def test_format_movie_card_respects_text_limit(self):
        long_desc = "B" * 6000
        text = format_movie_card(self._sample_movie(description=long_desc), for_caption=False)
        self.assertLessEqual(len(text), MAX_TEXT_LENGTH)

    def test_movie_card_keyboard_includes_watch_trailer_link_fav_rate_and_share(self):
        kb = build_movie_card_keyboard(
            self._sample_movie(),
            is_fav=True,
            user_rating=5,
            bot_username="KinoTestBot",
        )
        flat = [btn for row in kb.inline_keyboard for btn in row]
        callbacks = [btn.callback_data for btn in flat if btn.callback_data]
        urls = [btn.url for btn in flat if btn.url]
        self.assertIn("watch:1", callbacks)
        self.assertIn("fav:1", callbacks)
        self.assertIn("rate_menu:1", callbacks)
        self.assertIn("https://t.me/kinolar/42", urls)
        self.assertIn("https://t.me/trailers/1", urls)
        self.assertTrue(any(btn.switch_inline_query == "42" for btn in flat))

    def test_movie_list_keyboard_paginates_cleanly(self):
        movies = [self._sample_movie(id=i, code=str(i), title=f"Film {i}") for i in range(1, 7)]
        kb = build_movie_list_keyboard(movies, page=1, total=18, page_size=6, prefix="list")
        flat = [btn for row in kb.inline_keyboard for btn in row]
        callbacks = [btn.callback_data for btn in flat if btn.callback_data]
        self.assertIn("list:0", callbacks)
        self.assertIn("list:2", callbacks)
        self.assertIn("movie:1", callbacks)

    def test_genres_keyboard_uses_short_safe_callback_data(self):
        genres = [("Fantastika va Sarguzashtlar Dunyosi Juda Uzun Janr", 5), ("Drama", 2)]
        kb = build_genres_keyboard(genres)
        for row in kb.inline_keyboard:
            for btn in row:
                self.assertLessEqual(len(btn.callback_data.encode("utf-8")), 64)
        self.assertEqual(len(genre_callback_token("Fantastika")), 10)

    def test_episodes_keyboard_includes_episodes_and_back_button(self):
        episodes = [
            {"id": 10, "season": 1, "episode_number": 1, "title": "Start"},
            {"id": 11, "season": 1, "episode_number": 2, "title": "Next"},
        ]
        kb = build_episodes_keyboard(movie_id=5, episodes=episodes, page=0)
        flat = [btn for row in kb.inline_keyboard for btn in row]
        callbacks = [btn.callback_data for btn in flat if btn.callback_data]
        self.assertIn("ep_watch:10", callbacks)
        self.assertIn("ep_watch:11", callbacks)
        self.assertIn("movie:5", callbacks)


if __name__ == "__main__":
    unittest.main()
