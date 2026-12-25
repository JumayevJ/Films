from __future__ import annotations

from telegram.ext import Application, ApplicationBuilder

from kinobot.config import (
    DEFAULT_CONFIG_FILE,
    DEFAULT_LOGS_FILE,
    BotConfig,
    load_config,
)
from kinobot.database import Database
from kinobot.handlers.admin import AdminHandlers
from kinobot.handlers.user import UserHandlers
from kinobot.logging_utils import ActivityLogger

CONFIG_FILE = DEFAULT_CONFIG_FILE
LOGS_FILE = DEFAULT_LOGS_FILE


class Logger(ActivityLogger):
    """Backward-compatible activity logger wrapper respecting main.LOGS_FILE."""

    def __init__(self, log_file=None):
        super().__init__(log_file or LOGS_FILE)


class MovieBot:
    """Assembles configuration, SQLite storage, and Telegram handlers for the movie bot."""

    def __init__(self, bot_config: BotConfig | None = None):
        if bot_config is None:
            raw = self.load_config()
            bot_config = load_config(CONFIG_FILE)
            if bot_config.token != raw["token"] or bot_config.admin_id != raw["admin_id"]:
                bot_config = BotConfig(
                    token=str(raw["token"]),
                    admin_id=int(raw["admin_id"]),
                    admin_ids=(int(raw["admin_id"]),),
                )

        self.bot_config = bot_config
        self.config = {"token": bot_config.token, "admin_id": bot_config.admin_id}
        self.db = Database(bot_config.database_path)
        self.db.init_schema()
        self.db.migrate_legacy_json(bot_config.legacy_movies_file, bot_config.legacy_users_file)
        self.logger = ActivityLogger(bot_config.logs_file)

        self.user_handlers = UserHandlers(bot_config, self.db, self.logger)
        self.admin_handlers = AdminHandlers(bot_config, self.db, self.logger)

        self.app: Application = ApplicationBuilder().token(bot_config.token).build()
        self._register_handlers()

    @staticmethod
    def load_config() -> dict[str, int | str]:
        cfg = load_config(CONFIG_FILE)
        return {"token": cfg.token, "admin_id": cfg.admin_id}

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.bot_config.admin_ids

    def _register_handlers(self) -> None:
        # Register admin and user conversations/commands before catch-all text routing.
        for handler in self.admin_handlers.build_handlers():
            self.app.add_handler(handler)
        for handler in self.user_handlers.build_handlers():
            self.app.add_handler(handler)
        self.app.add_handler(self.user_handlers.build_fallback_text_handler())

    def run(self) -> None:
        self.app.run_polling()


if __name__ == "__main__":
    try:
        bot = MovieBot()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    bot.run()
