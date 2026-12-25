import json
import tempfile
import unittest
from pathlib import Path

from kinobot.config import BotConfig
from main import MovieBot


class MovieBotIntegrationTests(unittest.TestCase):
    def test_movie_bot_initializes_sqlite_migrates_legacy_json_and_registers_handlers(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            movies_json = root / "movies.json"
            users_json = root / "users.json"
            movies_json.write_text(
                json.dumps(
                    [
                        {
                            "id": 7,
                            "title": "Legacy Hero",
                            "description": "Migrated automatically",
                            "genre": "Jangari",
                            "year": "2022",
                            "link": "t.me/kinokanal/7",
                            "added_by": 999,
                        }
                    ]
                ),
                encoding="utf-8",
            )
            users_json.write_text(json.dumps([501, 502]), encoding="utf-8")

            cfg = BotConfig(
                token="123456:TESTTOKEN",
                admin_id=999,
                admin_ids=(999,),
                database_path=root / "films.db",
                logs_file=root / "activity.log",
                legacy_movies_file=movies_json,
                legacy_users_file=users_json,
            )
            bot = MovieBot(bot_config=cfg)
            self.addCleanup(bot.logger.close)

            self.assertTrue(bot.is_admin(999))
            self.assertFalse(bot.is_admin(501))
            migrated = bot.db.get_movie_by_code("7")
            self.assertIsNotNone(migrated)
            self.assertEqual(migrated["title"], "Legacy Hero")
            self.assertEqual(sorted(bot.db.list_active_user_ids()), [501, 502])
            self.assertGreaterEqual(len(bot.app.handlers[0]), 10)


if __name__ == "__main__":
    unittest.main()
