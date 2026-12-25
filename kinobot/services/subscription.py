from __future__ import annotations

from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError

from kinobot.database import Database
from kinobot.logging_utils import ActivityLogger

SUBSCRIBED_STATUSES = {"member", "administrator", "creator"}


async def get_missing_channels(
    bot: Any,
    user_id: int,
    db: Database,
    logger: ActivityLogger | None = None,
) -> list[dict[str, Any]]:
    """Return required channels the user has not joined yet when force-sub is enabled."""
    if db.get_setting("force_sub_enabled", "0") != "1":
        return []

    channels = db.list_required_channels()
    if not channels:
        return []

    missing: list[dict[str, Any]] = []
    for channel in channels:
        chat_target: str | int = channel["chat_id"]
        if isinstance(chat_target, str) and chat_target.lstrip("-").isdigit():
            chat_target = int(chat_target)
        try:
            member = await bot.get_chat_member(chat_id=chat_target, user_id=user_id)
        except TelegramError as exc:
            if logger is not None:
                logger.log_warning(f"Subscription check skipped for channel {channel['chat_id']}: {type(exc).__name__}")
            continue

        status = str(getattr(member, "status", "")).lower()
        is_member = status in SUBSCRIBED_STATUSES or (
            status == "restricted" and bool(getattr(member, "is_member", False))
        )
        if not is_member:
            missing.append(channel)
    return missing


def build_subscription_keyboard(
    missing_channels: list[dict[str, Any]],
    retry_callback: str,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(f"➕ {ch['title']}", url=ch["invite_link"])]
        for ch in missing_channels
    ]
    rows.append([InlineKeyboardButton("✅ A'zo bo'ldim, tekshirish", callback_data=retry_callback)])
    return InlineKeyboardMarkup(rows)
