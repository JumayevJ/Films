import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from main import Logger, MovieBot


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.config = Path(temporary.name) / "config.json"
        path_override = patch("main.CONFIG_FILE", self.config)
        path_override.start()
        self.addCleanup(path_override.stop)

    def test_environment_overrides_local_configuration(self):
        self.config.write_text("invalid json", encoding="utf-8")
        environment = {"TELEGRAM_BOT_TOKEN": "example-token", "TELEGRAM_ADMIN_ID": "123"}
        with patch.dict("os.environ", environment, clear=True):
            self.assertEqual(MovieBot.load_config(), {"token": "example-token", "admin_id": 123})

    def test_local_configuration_remains_supported(self):
        config = {"token": "example-token", "admin_id": 123}
        self.config.write_text(json.dumps(config), encoding="utf-8")
        with patch.dict("os.environ", clear=True):
            self.assertEqual(MovieBot.load_config(), config)

    def test_invalid_admin_id_reports_the_field_without_showing_input(self):
        environment = {"TELEGRAM_BOT_TOKEN": "example-token", "TELEGRAM_ADMIN_ID": "invalid-id"}
        with patch.dict("os.environ", environment, clear=True):
            with self.assertRaisesRegex(ValueError, "TELEGRAM_ADMIN_ID") as error:
                MovieBot.load_config()
        self.assertNotIn("invalid-id", str(error.exception))
        self.assertNotIn("example-token", str(error.exception))


class ActivityLogTests(unittest.TestCase):
    def test_first_run_creates_the_log_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "data" / "activity.log"
            with patch("main.LOGS_FILE", log):
                logger = Logger()
                self.assertIsInstance(logger.logger, logging.Logger)
                try:
                    logger.log_activity("opened the catalog", 123)
                    self.assertIn("opened the catalog", log.read_text(encoding="utf-8"))
                finally:
                    for handler in list(logger.logger.handlers):
                        logger.logger.removeHandler(handler)
                        handler.close()


if __name__ == "__main__":
    unittest.main()
