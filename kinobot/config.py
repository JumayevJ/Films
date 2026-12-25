from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_FILE = Path("config.json")
DEFAULT_DATABASE_PATH = Path("data/films.db")
DEFAULT_LOGS_FILE = Path("data/activity.log")
DEFAULT_LEGACY_MOVIES_FILE = Path("data/movies.json")
DEFAULT_LEGACY_USERS_FILE = Path("data/users.json")


@dataclass(frozen=True)
class BotConfig:
    """Validated runtime configuration for the Telegram movie bot."""

    token: str
    admin_id: int
    admin_ids: tuple[int, ...]
    database_path: Path = DEFAULT_DATABASE_PATH
    logs_file: Path = DEFAULT_LOGS_FILE
    archive_channel_id: int | None = None
    legacy_movies_file: Path = DEFAULT_LEGACY_MOVIES_FILE
    legacy_users_file: Path = DEFAULT_LEGACY_USERS_FILE


def _read_local_config(config_path: Path) -> dict[str, Any]:
    try:
        raw_text = config_path.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise ValueError("Could not read config.json as JSON.") from None
    if not isinstance(parsed, dict):
        raise ValueError("config.json must contain a JSON object.")
    return parsed


def _parse_positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(
            f"Set {field_name} to a positive integer or update your local config.json."
        )
    try:
        parsed = int(str(value).strip())
    except ValueError:
        parsed = 0
    if parsed <= 0:
        raise ValueError(
            f"Set {field_name} to a positive integer or update your local config.json."
        )
    return parsed


def _parse_admin_ids(raw_extra: Any, primary_admin_id: int) -> tuple[int, ...]:
    ids: list[int] = [primary_admin_id]
    items: list[Any] = []
    if isinstance(raw_extra, str):
        items = [part.strip() for part in raw_extra.split(",") if part.strip()]
    elif isinstance(raw_extra, list):
        items = raw_extra
    elif raw_extra is not None:
        raise ValueError("TELEGRAM_ADMIN_IDS must be a comma-separated list of positive integers.")

    for item in items:
        parsed = _parse_positive_int(item, "TELEGRAM_ADMIN_IDS")
        if parsed not in ids:
            ids.append(parsed)
    return tuple(ids)


def _parse_optional_channel_id(raw_value: Any) -> int | None:
    if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
        return None
    if isinstance(raw_value, bool) or not isinstance(raw_value, (int, str)):
        raise ValueError("TELEGRAM_ARCHIVE_CHANNEL_ID must be an integer channel ID.")
    try:
        return int(str(raw_value).strip())
    except ValueError:
        raise ValueError("TELEGRAM_ARCHIVE_CHANNEL_ID must be an integer channel ID.") from None


def load_config(config_file: str | Path = DEFAULT_CONFIG_FILE) -> BotConfig:
    """Load configuration with environment variables taking precedence over local config.json."""
    config_path = Path(config_file)
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    admin_id_raw: Any = os.environ.get("TELEGRAM_ADMIN_ID")
    admin_ids_raw: Any = os.environ.get("TELEGRAM_ADMIN_IDS")
    archive_raw: Any = os.environ.get("TELEGRAM_ARCHIVE_CHANNEL_ID")
    db_path_raw: Any = os.environ.get("DATABASE_PATH")
    logs_path_raw: Any = os.environ.get("LOGS_FILE")

    need_local = token is None or admin_id_raw is None
    local_config: dict[str, Any] = {}
    if need_local:
        local_config = _read_local_config(config_path)
    elif config_path.exists():
        # Optional extras may still come from config.json when valid, unless core vars only are used.
        try:
            local_config = _read_local_config(config_path)
        except ValueError:
            local_config = {}

    if token is None:
        token = local_config.get("token")
    if admin_id_raw is None:
        admin_id_raw = local_config.get("admin_id")
    if admin_ids_raw is None:
        admin_ids_raw = local_config.get("admin_ids")
    if archive_raw is None:
        archive_raw = local_config.get("archive_channel_id")
    if db_path_raw is None:
        db_path_raw = local_config.get("database_path")
    if logs_path_raw is None:
        logs_path_raw = local_config.get("logs_file")

    if not isinstance(token, str) or not token.strip():
        raise ValueError("Set TELEGRAM_BOT_TOKEN or add a token to your local config.json.")

    admin_id = _parse_positive_int(admin_id_raw, "TELEGRAM_ADMIN_ID")
    admin_ids = _parse_admin_ids(admin_ids_raw, admin_id)
    archive_channel_id = _parse_optional_channel_id(archive_raw)

    database_path = Path(str(db_path_raw).strip()) if db_path_raw else DEFAULT_DATABASE_PATH
    logs_file = Path(str(logs_path_raw).strip()) if logs_path_raw else DEFAULT_LOGS_FILE

    return BotConfig(
        token=token.strip(),
        admin_id=admin_id,
        admin_ids=admin_ids,
        database_path=database_path,
        logs_file=logs_file,
        archive_channel_id=archive_channel_id,
    )
