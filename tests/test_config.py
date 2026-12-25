import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kinobot.config import BotConfig, load_config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.config_path = Path(temporary.name) / "config.json"

    def test_loads_from_env_and_supports_multiple_admins(self):
        env = {
            "TELEGRAM_BOT_TOKEN": "  bot-secret-token  ",
            "TELEGRAM_ADMIN_ID": "111",
            "TELEGRAM_ADMIN_IDS": "222, 333, 111",
            "TELEGRAM_ARCHIVE_CHANNEL_ID": "-100999888",
            "DATABASE_PATH": "custom/films.db",
        }
        with patch.dict("os.environ", env, clear=True):
            cfg = load_config(self.config_path)

        self.assertIsInstance(cfg, BotConfig)
        self.assertEqual(cfg.token, "bot-secret-token")
        self.assertEqual(cfg.admin_id, 111)
        self.assertEqual(cfg.admin_ids, (111, 222, 333))
        self.assertEqual(cfg.archive_channel_id, -100999888)
        self.assertEqual(cfg.database_path, Path("custom/films.db"))

    def test_env_overrides_corrupt_local_config(self):
        self.config_path.write_text("{not valid json", encoding="utf-8")
        env = {"TELEGRAM_BOT_TOKEN": "tok", "TELEGRAM_ADMIN_ID": "42"}
        with patch.dict("os.environ", env, clear=True):
            cfg = load_config(self.config_path)
        self.assertEqual(cfg.token, "tok")
        self.assertEqual(cfg.admin_id, 42)

    def test_falls_back_to_local_config_file(self):
        self.config_path.write_text(
            json.dumps(
                {
                    "token": "local-tok",
                    "admin_id": 77,
                    "admin_ids": [88],
                    "archive_channel_id": -100123,
                }
            ),
            encoding="utf-8",
        )
        with patch.dict("os.environ", {}, clear=True):
            cfg = load_config(self.config_path)
        self.assertEqual(cfg.token, "local-tok")
        self.assertEqual(cfg.admin_id, 77)
        self.assertEqual(cfg.admin_ids, (77, 88))
        self.assertEqual(cfg.archive_channel_id, -100123)

    def test_rejects_invalid_admin_id_without_leaking_secrets(self):
        env = {"TELEGRAM_BOT_TOKEN": "secret-tok", "TELEGRAM_ADMIN_ID": "abc-bad"}
        with patch.dict("os.environ", env, clear=True):
            with self.assertRaisesRegex(ValueError, "TELEGRAM_ADMIN_ID") as ctx:
                load_config(self.config_path)
        self.assertNotIn("abc-bad", str(ctx.exception))
        self.assertNotIn("secret-tok", str(ctx.exception))

    def test_rejects_invalid_archive_channel_id(self):
        env = {
            "TELEGRAM_BOT_TOKEN": "secret-tok",
            "TELEGRAM_ADMIN_ID": "42",
            "TELEGRAM_ARCHIVE_CHANNEL_ID": "not-an-id",
        }
        with patch.dict("os.environ", env, clear=True):
            with self.assertRaisesRegex(ValueError, "TELEGRAM_ARCHIVE_CHANNEL_ID"):
                load_config(self.config_path)


if __name__ == "__main__":
    unittest.main()
