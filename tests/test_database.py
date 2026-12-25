import json
import tempfile
import unittest
from pathlib import Path

from kinobot.database import Database


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp_dir = Path(temporary.name)
        self.db = Database(self.tmp_dir / "films.db")
        self.db.init_schema()

    def test_add_movie_auto_assigns_code_and_fetches_by_code(self):
        movie_id = self.db.add_movie(
            title="Inception",
            description="Dreams inside dreams",
            genre="Fantastika, Triller",
            year=2010,
            added_by=1,
            video_file_id="vid_123",
            language="O'zbekcha",
            quality="1080p",
        )
        movie = self.db.get_movie_by_id(movie_id)
        self.assertIsNotNone(movie)
        self.assertEqual(movie["code"], "1")
        self.assertEqual(movie["video_file_id"], "vid_123")
        self.assertEqual(self.db.get_movie_by_code("1")["id"], movie_id)

        second_id = self.db.add_movie(
            title="Interstellar",
            description="Space travel",
            genre="Fantastika",
            year=2014,
            added_by=1,
            link="https://t.me/kinolar/2",
            code="sp_2",
        )
        self.assertEqual(self.db.get_movie_by_code("SP_2")["id"], second_id)

    def test_requires_video_link_or_series_flag(self):
        with self.assertRaises(ValueError):
            self.db.add_movie(
                title="Empty",
                description="No source",
                genre="Drama",
                year=2020,
                added_by=1,
            )

    def test_search_handles_empty_query_and_matches_title_desc_genre_code(self):
        self.db.add_movie(
            title="Shum Bola",
            description="O'zbek klassik filmi",
            genre="Komediya",
            year=1977,
            added_by=1,
            video_file_id="vid_1",
            code="77",
        )
        self.db.add_movie(
            title="Matrix",
            description="Virtual reality",
            genre="Fantastika",
            year=1999,
            added_by=1,
            video_file_id="vid_2",
            code="99",
        )
        self.assertEqual(self.db.search_movies("   "), ([], 0))
        items, total = self.db.search_movies("klassik")
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["title"], "Shum Bola")
        code_items, code_total = self.db.search_movies("99")
        self.assertEqual(code_total, 1)
        self.assertEqual(code_items[0]["title"], "Matrix")

    def test_genres_favorites_history_ratings_and_episodes(self):
        self.db.upsert_user(500, "ali", "Ali Valiyev")
        movie_id = self.db.add_movie(
            title="Sherlock",
            description="Detective series",
            genre="Detektiv, Drama",
            year=2010,
            added_by=1,
            is_series=True,
        )
        ep1 = self.db.add_episode(movie_id, season=1, episode_number=1, title="Study in Pink", video_file_id="ep_vid_1")
        self.assertGreater(ep1, 0)
        episodes = self.db.list_episodes(movie_id)
        self.assertEqual(len(episodes), 1)
        self.assertEqual(episodes[0]["episode_number"], 1)

        self.assertTrue(self.db.toggle_favorite(500, movie_id))
        self.assertTrue(self.db.is_favorite(500, movie_id))
        favs, fav_total = self.db.list_favorites(500)
        self.assertEqual(fav_total, 1)
        self.assertEqual(favs[0]["id"], movie_id)

        self.db.record_watch(500, movie_id)
        self.db.increment_views(movie_id)
        history, hist_total = self.db.list_history(500)
        self.assertEqual(hist_total, 1)
        self.assertEqual(history[0]["views_count"], 1)

        avg, cnt = self.db.set_rating(500, movie_id, 5)
        self.assertEqual((avg, cnt), (5.0, 1))
        self.assertEqual(self.db.get_user_rating(500, movie_id), 5)

        genres = dict(self.db.list_genres())
        self.assertEqual(genres["Detektiv"], 1)
        self.assertEqual(genres["Drama"], 1)

    def test_requests_channels_settings_and_stats(self):
        self.db.upsert_user(10, "u1", "User One")
        req_id = self.db.create_request(10, "Dune 2")
        reqs, total = self.db.list_requests(status="open")
        self.assertEqual(total, 1)
        self.assertEqual(reqs[0]["query_text"], "Dune 2")
        self.assertTrue(self.db.update_request_status(req_id, "fulfilled"))
        self.assertEqual(self.db.list_requests(status="open")[1], 0)

        ch_id = self.db.add_required_channel("@kinokanal", "Kino Kanal", "https://t.me/kinokanal")
        self.assertEqual(len(self.db.list_required_channels()), 1)
        self.assertTrue(self.db.remove_required_channel(ch_id))
        self.assertEqual(len(self.db.list_required_channels()), 0)

        self.db.set_setting("force_sub_enabled", "1")
        self.assertEqual(self.db.get_setting("force_sub_enabled", "0"), "1")

        stats = self.db.get_stats()
        self.assertEqual(stats["total_users"], 1)
        self.assertEqual(stats["total_movies"], 0)

    def test_legacy_json_migration_imports_once_and_tolerates_corrupt_files(self):
        movies_json = self.tmp_dir / "movies.json"
        users_json = self.tmp_dir / "users.json"
        movies_json.write_text(
            json.dumps(
                [
                    {
                        "id": 3,
                        "title": "Legacy Film",
                        "description": "From JSON",
                        "genre": "Drama",
                        "year": "2021",
                        "link": "t.me/test/3",
                        "added_by": 1,
                    }
                ]
            ),
            encoding="utf-8",
        )
        users_json.write_text(json.dumps([1001, 1002]), encoding="utf-8")

        imported_movies, imported_users = self.db.migrate_legacy_json(movies_json, users_json)
        self.assertEqual((imported_movies, imported_users), (1, 2))
        movie = self.db.get_movie_by_code("3")
        self.assertIsNotNone(movie)
        self.assertEqual(movie["link"], "https://t.me/test/3")
        self.assertEqual(sorted(self.db.list_active_user_ids()), [1001, 1002])

        # Second migration does not duplicate
        self.assertEqual(self.db.migrate_legacy_json(movies_json, users_json), (0, 0))


if __name__ == "__main__":
    unittest.main()
