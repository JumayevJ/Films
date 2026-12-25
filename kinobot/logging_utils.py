from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path


class ActivityLogger:
    """Writes bot activity and sanitized operational warnings to a rotating-ready file logger."""

    def __init__(self, log_file: str | Path = "data/activity.log"):
        self.log_file = Path(log_file)
        logger_name = f"films.activity.{os.path.abspath(self.log_file)}"
        self.logger = logging.getLogger(logger_name)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False
        self._ensure_handler()

    def _ensure_handler(self) -> None:
        resolved = os.path.abspath(self.log_file)
        for existing in list(self.logger.handlers):
            if isinstance(existing, logging.FileHandler) and os.path.abspath(existing.baseFilename) == resolved:
                return
            self.logger.removeHandler(existing)
            existing.close()

        parent = self.log_file.parent
        if str(parent) and str(parent) != ".":
            os.makedirs(parent, exist_ok=True)
        handler = logging.FileHandler(self.log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s - %(levelname)s - %(message)s"))
        self.logger.addHandler(handler)

    def log_activity(self, action: str, user_id: int) -> None:
        self.logger.info("User %s %s at %s", user_id, action, datetime.now().isoformat(timespec="seconds"))

    def log_warning(self, message: str) -> None:
        self.logger.warning("%s", message)

    def close(self) -> None:
        for handler in list(self.logger.handlers):
            self.logger.removeHandler(handler)
            handler.close()
