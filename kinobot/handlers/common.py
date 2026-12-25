from __future__ import annotations

from telegram import ReplyKeyboardMarkup, Update
from telegram.error import BadRequest

from kinobot.config import BotConfig
from kinobot.database import Database
from kinobot.logging_utils import ActivityLogger

BTN_ALL_MOVIES = "🎬 Barcha kinolar"
BTN_SEARCH = "🔍 Qidirish"
BTN_GENRES = "🎭 Janrlar"
BTN_TOP = "🔥 Top kinolar"
BTN_RANDOM = "🎲 Tasodifiy kino"
BTN_FAVORITES = "⭐ Saqlanganlar"
BTN_HISTORY = "🕘 Ko'rilganlar"
BTN_REQUEST = "📩 Kino buyurtma"
BTN_ADMIN = "👑 Admin Panel"

ALL_MENU_BUTTONS = {
    BTN_ALL_MOVIES,
    BTN_SEARCH,
    BTN_GENRES,
    BTN_TOP,
    BTN_RANDOM,
    BTN_FAVORITES,
    BTN_HISTORY,
    BTN_REQUEST,
    BTN_ADMIN,
}


def build_main_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [BTN_ALL_MOVIES, BTN_SEARCH],
        [BTN_GENRES, BTN_TOP],
        [BTN_RANDOM, BTN_FAVORITES],
        [BTN_HISTORY, BTN_REQUEST],
    ]
    if is_admin:
        rows.append([BTN_ADMIN])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def is_admin_user(user_id: int | None, config: BotConfig) -> bool:
    return user_id is not None and user_id in config.admin_ids


def sync_user(update: Update, db: Database, logger: ActivityLogger) -> bool:
    user = update.effective_user
    if user is None:
        return False
    is_new = db.upsert_user(
        user_id=user.id,
        username=user.username or "",
        full_name=user.full_name or user.first_name or "",
    )
    if is_new:
        logger.log_activity("registered", user.id)
    return is_new


async def safe_edit_or_reply(query, text: str, reply_markup=None, parse_mode: str = "HTML") -> None:
    """Edit callback message text or caption safely, falling back to a new reply when needed."""
    msg = query.message
    try:
        if msg is not None and getattr(msg, "caption", None) is not None and getattr(msg, "text", None) is None:
            await query.edit_message_caption(caption=text, reply_markup=reply_markup, parse_mode=parse_mode)
            return
        await query.edit_message_text(text=text, reply_markup=reply_markup, parse_mode=parse_mode)
    except BadRequest as exc:
        if "message is not modified" in str(exc).lower():
            return
        if msg is not None:
            await msg.reply_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
