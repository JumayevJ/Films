from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import Forbidden, RetryAfter, TelegramError
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from kinobot.config import BotConfig
from kinobot.database import Database
from kinobot.formatters import (
    DEFAULT_PAGE_SIZE,
    build_movie_list_keyboard,
    escape_html,
    format_stats_message,
    truncate_text,
)
from kinobot.handlers.common import ALL_MENU_BUTTONS, BTN_ADMIN, build_main_menu, is_admin_user, safe_edit_or_reply, sync_user
from kinobot.logging_utils import ActivityLogger
from kinobot.validators import normalize_link, validate_code, validate_non_empty_text, validate_year

(
    ADD_TITLE,
    ADD_DESC,
    ADD_GENRE,
    ADD_YEAR,
    ADD_LANG_QUALITY,
    ADD_VIDEO,
    ADD_POSTER,
    ADD_LINK,
    ADD_CODE,
    BCAST_MSG,
    CH_CHAT_ID,
    CH_TITLE,
    CH_LINK,
    EDIT_VALUE,
    EP_SEASON,
    EP_NUM,
    EP_TITLE,
    EP_VIDEO,
) = range(200, 218)

ARCHIVE_TITLE_YEAR_RE = re.compile(r"^(?P<title>.+?)\s*\((?P<year>\d{4})\)\s*$")


def _extract_video_from_message(message) -> tuple[str | None, str]:
    if message is None:
        return None, "video"
    if getattr(message, "video", None) is not None:
        return message.video.file_id, "video"
    doc = getattr(message, "document", None)
    if doc is not None:
        mime = (getattr(doc, "mime_type", None) or "").lower()
        name = (getattr(doc, "file_name", None) or "").lower()
        if mime.startswith("video/") or name.endswith((".mp4", ".mkv", ".avi", ".mov", ".webm")):
            return doc.file_id, "document"
    return None, "video"


class AdminHandlers:
    """Admin dashboard, catalog CRUD, episode uploads, broadcast, channels, and requests."""

    def __init__(self, config: BotConfig, db: Database, logger: ActivityLogger):
        self.config = config
        self.db = db
        self.logger = logger

    def _is_admin(self, update: Update) -> bool:
        user = update.effective_user
        return is_admin_user(user.id if user else None, self.config)

    def _dashboard_markup(self) -> InlineKeyboardMarkup:
        protect_on = self.db.get_setting("protect_content", "0") == "1"
        protect_label = "🔒 Himoya: Yoqilgan" if protect_on else "🔓 Himoya: O'chirilgan"
        return InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton("➕ Kino qo'shish", callback_data="adm:add_start"),
                    InlineKeyboardButton("🎬 Kinolarni boshqarish", callback_data="adm:movies:0"),
                ],
                [
                    InlineKeyboardButton("📊 Statistika", callback_data="adm:stats"),
                    InlineKeyboardButton("📣 Xabar yuborish", callback_data="adm:bcast_start"),
                ],
                [
                    InlineKeyboardButton("📢 Majburiy obuna", callback_data="adm:channels"),
                    InlineKeyboardButton("📥 Buyurtmalar", callback_data="adm:reqs:0"),
                ],
                [InlineKeyboardButton(protect_label, callback_data="adm:toggle_protect")],
            ]
        )

    async def admin_panel(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None:
            return
        if not self._is_admin(update):
            await update.message.reply_text("⚠️ Ruxsat yo'q!")
            return
        await update.message.reply_text(
            "👑 <b>Admin Boshqaruv Paneli</b>\nKerakli bo'limni tanlang:",
            reply_markup=self._dashboard_markup(),
            parse_mode="HTML",
        )

    # ------------------ ADD MOVIE WIZARD ------------------ #
    async def add_movie_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.callback_query:
            await update.callback_query.answer()
        if not self._is_admin(update):
            if update.message:
                await update.message.reply_text("⚠️ Ruxsat yo'q!")
            return ConversationHandler.END

        context.user_data["add_movie"] = {}
        target = update.callback_query.message if update.callback_query else update.message
        if target:
            await target.reply_text(
                "🎥 <b>Yangi kino qo'shish (1/9)</b>\nKino sarlavhasini kiriting:\n\nBekor qilish: /cancel",
                parse_mode="HTML",
            )
        return ADD_TITLE

    async def add_movie_title(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return ADD_TITLE
        try:
            title = validate_non_empty_text(update.message.text or "", "Sarlavha", max_length=200)
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return ADD_TITLE
        context.user_data.setdefault("add_movie", {})["title"] = title
        await update.message.reply_text("📝 <b>(2/9)</b> Kino tavsifini kiriting:", parse_mode="HTML")
        return ADD_DESC

    async def add_movie_desc(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return ADD_DESC
        try:
            desc = validate_non_empty_text(update.message.text or "", "Tavsif", max_length=2000)
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return ADD_DESC
        context.user_data.setdefault("add_movie", {})["description"] = desc
        await update.message.reply_text(
            "🎭 <b>(3/9)</b> Janrni kiriting (masalan: <code>Jangari, Fantastika</code>):",
            parse_mode="HTML",
        )
        return ADD_GENRE

    async def add_movie_genre(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return ADD_GENRE
        try:
            genre = validate_non_empty_text(update.message.text or "", "Janr", max_length=120)
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return ADD_GENRE
        context.user_data.setdefault("add_movie", {})["genre"] = genre
        await update.message.reply_text("📅 <b>(4/9)</b> Chiqarilgan yilini kiriting (masalan: <code>2024</code>):", parse_mode="HTML")
        return ADD_YEAR

    async def add_movie_year(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return ADD_YEAR
        try:
            year = validate_year(update.message.text or "")
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return ADD_YEAR
        context.user_data.setdefault("add_movie", {})["year"] = year
        markup = InlineKeyboardMarkup(
            [[InlineKeyboardButton("⏭️ Standart (O'zbekcha • HD)", callback_data="skip_lang")]]
        )
        await update.message.reply_text(
            "🌐 <b>(5/9)</b> Til va sifatni yuboring (masalan: <code>O'zbekcha | 1080p</code>) yoki standartni tanlang:",
            reply_markup=markup,
            parse_mode="HTML",
        )
        return ADD_LANG_QUALITY

    async def add_movie_lang_quality(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        draft = context.user_data.setdefault("add_movie", {})
        if update.callback_query:
            await update.callback_query.answer()
            draft["language"] = "O'zbekcha"
            draft["quality"] = "HD"
            target = update.callback_query.message
        else:
            raw = (update.message.text or "").strip() if update.message else ""
            parts = [p.strip() for p in re.split(r"[|•,/]+", raw, maxsplit=1) if p.strip()]
            draft["language"] = parts[0] if parts else "O'zbekcha"
            draft["quality"] = parts[1] if len(parts) > 1 else "HD"
            target = update.message

        markup = InlineKeyboardMarkup([[InlineKeyboardButton("⏭️ O'tkazib yuborish (videosiz/serial)", callback_data="skip_video")]])
        if target:
            await target.reply_text(
                "🎬 <b>(6/9)</b> Endi kino <b>video faylini</b> yuboring (yoki arxiv kanalingizdan forward qiling):",
                reply_markup=markup,
                parse_mode="HTML",
            )
        return ADD_VIDEO

    async def add_movie_video(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        draft = context.user_data.setdefault("add_movie", {})
        if update.callback_query:
            await update.callback_query.answer()
            draft["video_file_id"] = None
            draft["video_media_type"] = "video"
            target = update.callback_query.message
        else:
            file_id, media_type = _extract_video_from_message(update.message)
            if not file_id:
                if update.message:
                    await update.message.reply_text("🚫 Iltimos video fayl yuboring yoki «O'tkazib yuborish» tugmasini bosing.")
                return ADD_VIDEO
            draft["video_file_id"] = file_id
            draft["video_media_type"] = media_type
            target = update.message

        markup = InlineKeyboardMarkup([[InlineKeyboardButton("⏭️ Postersiz davom etish", callback_data="skip_poster")]])
        if target:
            await target.reply_text(
                "🖼️ <b>(7/9)</b> Kino posteri (muqova rasmi)ni yuboring yoki o'tkazib yuboring:",
                reply_markup=markup,
                parse_mode="HTML",
            )
        return ADD_POSTER

    async def add_movie_poster(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        draft = context.user_data.setdefault("add_movie", {})
        if update.callback_query:
            await update.callback_query.answer()
            draft["poster_file_id"] = None
            target = update.callback_query.message
        else:
            photos = getattr(update.message, "photo", None) or []
            if not photos:
                if update.message:
                    await update.message.reply_text("🚫 Iltimos rasm yuboring yoki «Postersiz davom etish» tugmasini bosing.")
                return ADD_POSTER
            draft["poster_file_id"] = photos[-1].file_id
            target = update.message

        buttons = []
        if draft.get("video_file_id"):
            buttons.append([InlineKeyboardButton("⏭️ Havolasiz davom etish", callback_data="skip_link")])
        else:
            buttons.append([InlineKeyboardButton("📺 Serial sifatida qo'shish (qismlar keyin)", callback_data="mark_series")])
        markup = InlineKeyboardMarkup(buttons)
        if target:
            await target.reply_text(
                "🔗 <b>(8/9)</b> Telegram kanal havolasini yuboring (masalan <code>https://t.me/kanal/10</code>):",
                reply_markup=markup,
                parse_mode="HTML",
            )
        return ADD_LINK

    async def add_movie_link(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        draft = context.user_data.setdefault("add_movie", {})
        if update.callback_query:
            await update.callback_query.answer()
            if update.callback_query.data == "mark_series":
                draft["is_series"] = True
                draft["link"] = None
            elif draft.get("video_file_id"):
                draft["link"] = None
            else:
                if update.callback_query.message:
                    await update.callback_query.message.reply_text("🚫 Video bo'lmagani uchun havola yuborish yoki serialni tanlash shart.")
                return ADD_LINK
            target = update.callback_query.message
        else:
            raw_link = (update.message.text or "").strip() if update.message else ""
            try:
                draft["link"] = normalize_link(raw_link)
            except ValueError as exc:
                if update.message:
                    await update.message.reply_text(f"🚫 {exc}")
                return ADD_LINK
            target = update.message

        markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔢 Avtomatik kod berish", callback_data="auto_code")]])
        if target:
            await target.reply_text(
                "🔢 <b>(9/9)</b> Kino kodini kiriting (masalan: <code>105</code>) yoki avtomatik kod bering:",
                reply_markup=markup,
                parse_mode="HTML",
            )
        return ADD_CODE

    async def add_movie_code(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        draft = context.user_data.get("add_movie") or {}
        user = update.effective_user
        if user is None:
            return ConversationHandler.END

        custom_code: str | None = None
        if update.callback_query:
            await update.callback_query.answer()
            target = update.callback_query.message
        else:
            raw_code = (update.message.text or "").strip() if update.message else ""
            try:
                custom_code = validate_code(raw_code)
            except ValueError as exc:
                if update.message:
                    await update.message.reply_text(f"🚫 {exc}")
                return ADD_CODE
            target = update.message

        try:
            movie_id = self.db.add_movie(
                title=draft["title"],
                description=draft["description"],
                genre=draft["genre"],
                year=draft["year"],
                added_by=user.id,
                code=custom_code,
                language=draft.get("language", "O'zbekcha"),
                quality=draft.get("quality", "HD"),
                video_file_id=draft.get("video_file_id"),
                video_media_type=draft.get("video_media_type", "video"),
                poster_file_id=draft.get("poster_file_id"),
                link=draft.get("link"),
                is_series=bool(draft.get("is_series")),
            )
        except ValueError as exc:
            if target:
                await target.reply_text(f"🚫 {exc}\nBoshqa kod kiriting yoki avtomatik kod tugmasini bosing.")
            return ADD_CODE

        movie = self.db.get_movie_by_id(movie_id)
        context.user_data.pop("add_movie", None)
        self.logger.log_activity(f"added movie #{movie['code']}", user.id)
        if target:
            await target.reply_text(
                f"✅ <b>Kino muvaffaqiyatli qo'shildi!</b>\n"
                f"🎬 {escape_html(movie['title'])} ({movie['year']})\n"
                f"🔢 Kod: <code>{escape_html(movie['code'])}</code>",
                parse_mode="HTML",
            )
        return ConversationHandler.END

    # ------------------ EDIT MOVIE & ADD EPISODE ------------------ #
    async def edit_field_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        query = update.callback_query
        if query is None or query.data is None:
            return ConversationHandler.END
        await query.answer()
        if not self._is_admin(update):
            return ConversationHandler.END

        _, _, movie_id_s, field = query.data.split(":")
        context.user_data["edit_movie"] = {"movie_id": int(movie_id_s), "field": field}
        prompts = {
            "title": "✏️ Yangi sarlavhani kiriting:",
            "description": "📝 Yangi tavsifni kiriting:",
            "genre": "🎭 Yangi janrni kiriting:",
            "year": "📅 Yangi yilni kiriting:",
            "code": "🔢 Yangi kino kodini kiriting:",
            "link": "🔗 Yangi havolani kiriting (yoki olib tashlash uchun <code>-</code>):",
            "video": "🎬 Yangi video faylni yuboring:",
            "poster": "🖼️ Yangi poster rasmini yuboring:",
        }
        if query.message:
            await query.message.reply_text(
                f"{prompts.get(field, 'Yangi qiymatni yuboring:')}\n\nBekor qilish: /cancel",
                parse_mode="HTML",
            )
        return EDIT_VALUE

    async def edit_field_save(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return ConversationHandler.END
        edit_info = context.user_data.get("edit_movie") or {}
        movie_id = edit_info.get("movie_id")
        field = edit_info.get("field")
        if not movie_id or not field:
            return ConversationHandler.END

        try:
            if field == "video":
                file_id, media_type = _extract_video_from_message(update.message)
                if not file_id:
                    await update.message.reply_text("🚫 Video fayl yuboring.")
                    return EDIT_VALUE
                self.db.update_movie(movie_id, video_file_id=file_id, video_media_type=media_type)
            elif field == "poster":
                photos = getattr(update.message, "photo", None) or []
                if not photos:
                    await update.message.reply_text("🚫 Rasm yuboring.")
                    return EDIT_VALUE
                self.db.update_movie(movie_id, poster_file_id=photos[-1].file_id)
            else:
                raw = (update.message.text or "").strip()
                if field == "link" and raw == "-":
                    self.db.update_movie(movie_id, link=None)
                elif field in {"title", "description", "genre"}:
                    cleaned = validate_non_empty_text(raw, field, max_length=2000)
                    self.db.update_movie(movie_id, **{field: cleaned})
                else:
                    self.db.update_movie(movie_id, **{field: raw})
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return EDIT_VALUE

        context.user_data.pop("edit_movie", None)
        await update.message.reply_text("✅ Ma'lumot yangilandi!")
        return ConversationHandler.END

    async def episode_add_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        query = update.callback_query
        if query is None or query.data is None:
            return ConversationHandler.END
        await query.answer()
        if not self._is_admin(update):
            return ConversationHandler.END
        movie_id = int(query.data.split(":")[2])
        context.user_data["add_ep"] = {"movie_id": movie_id}
        if query.message:
            await query.message.reply_text(
                "📺 <b>Yangi qism qo'shish</b>\nFasl raqamini kiriting (masalan: <code>1</code>):\n\nBekor qilish: /cancel",
                parse_mode="HTML",
            )
        return EP_SEASON

    async def episode_season(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return EP_SEASON
        raw = (update.message.text or "").strip()
        if not raw.isdigit() or int(raw) < 1:
            await update.message.reply_text("🚫 Musbat fasl raqamini kiriting (masalan: 1).")
            return EP_SEASON
        context.user_data.setdefault("add_ep", {})["season"] = int(raw)
        await update.message.reply_text("🔢 Qism raqamini kiriting (masalan: <code>1</code>):", parse_mode="HTML")
        return EP_NUM

    async def episode_num(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return EP_NUM
        raw = (update.message.text or "").strip()
        if not raw.isdigit() or int(raw) < 1:
            await update.message.reply_text("🚫 Musbat qism raqamini kiriting (masalan: 1).")
            return EP_NUM
        context.user_data.setdefault("add_ep", {})["episode_number"] = int(raw)
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("⏭️ Nomsiz davom etish", callback_data="ep_skip_title")]])
        await update.message.reply_text(
            "📝 Qism nomini kiriting yoki «Nomsiz davom etish» tugmasini bosing:",
            reply_markup=markup,
        )
        return EP_TITLE

    async def episode_title(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        ep = context.user_data.setdefault("add_ep", {})
        if update.callback_query:
            await update.callback_query.answer()
            ep["title"] = ""
            target = update.callback_query.message
        else:
            ep["title"] = (update.message.text or "").strip()[:120] if update.message else ""
            target = update.message
        if target:
            await target.reply_text("🎬 Qism videosini (yoki Telegram havolasini) yuboring:")
        return EP_VIDEO

    async def episode_video(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return EP_VIDEO
        ep = context.user_data.get("add_ep") or {}
        file_id, media_type = _extract_video_from_message(update.message)
        link: str | None = None
        if not file_id:
            raw = (update.message.text or "").strip()
            try:
                link = normalize_link(raw)
            except ValueError:
                await update.message.reply_text("🚫 Iltimos qism videosini yoki to'g'ri Telegram havolasini yuboring.")
                return EP_VIDEO

        try:
            self.db.add_episode(
                movie_id=int(ep["movie_id"]),
                season=int(ep["season"]),
                episode_number=int(ep["episode_number"]),
                title=str(ep.get("title") or ""),
                video_file_id=file_id,
                video_media_type=media_type,
                link=link,
            )
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return ConversationHandler.END

        context.user_data.pop("add_ep", None)
        await update.message.reply_text(
            f"✅ {ep['season']}-fasl {ep['episode_number']}-qism muvaffaqiyatli qo'shildi!"
        )
        return ConversationHandler.END

    # ------------------ CHANNELS WIZARD ------------------ #
    async def channel_add_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        query = update.callback_query
        if query is None:
            return ConversationHandler.END
        await query.answer()
        if not self._is_admin(update):
            return ConversationHandler.END
        context.user_data["add_ch"] = {}
        if query.message:
            await query.message.reply_text(
                "📢 <b>Majburiy obuna kanali qo'shish</b>\n"
                "Kanal username yoki ID sini yuboring (masalan: <code>@kinokanal</code> yoki <code>-1001234567890</code>).\n"
                "Eslatma: bot o'sha kanalda admin bo'lishi kerak!\n\nBekor qilish: /cancel",
                parse_mode="HTML",
            )
        return CH_CHAT_ID

    async def channel_chat_id(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return CH_CHAT_ID
        raw = (update.message.text or "").strip()
        if not raw or (not raw.startswith("@") and not raw.lstrip("-").isdigit()):
            await update.message.reply_text("🚫 Kanal `@username` yoki raqamli `-100...` ID bo'lishi kerak.")
            return CH_CHAT_ID
        context.user_data.setdefault("add_ch", {})["chat_id"] = raw
        await update.message.reply_text("🏷️ Kanal tugmasida ko'rinadigan nomini kiriting (masalan: <code>Asosiy Kino Kanal</code>):", parse_mode="HTML")
        return CH_TITLE

    async def channel_title(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return CH_TITLE
        try:
            title = validate_non_empty_text(update.message.text or "", "Kanal nomi", max_length=60)
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return CH_TITLE
        context.user_data.setdefault("add_ch", {})["title"] = title
        await update.message.reply_text("🔗 Kanalga kirish havolasini yuboring (masalan: <code>https://t.me/kinokanal</code>):", parse_mode="HTML")
        return CH_LINK

    async def channel_link(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return CH_LINK
        ch = context.user_data.get("add_ch") or {}
        try:
            self.db.add_required_channel(
                chat_id=str(ch["chat_id"]),
                title=str(ch["title"]),
                invite_link=update.message.text or "",
            )
        except ValueError as exc:
            await update.message.reply_text(f"🚫 {exc}")
            return CH_LINK
        context.user_data.pop("add_ch", None)
        await update.message.reply_text("✅ Kanal qo'shildi! Endi «📢 Majburiy obuna» bo'limidan yoqib qo'yishingiz mumkin.")
        return ConversationHandler.END

    # ------------------ BROADCAST ------------------ #
    async def broadcast_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None:
            return
        if not self._is_admin(update):
            await update.message.reply_text("⚠️ Ruxsat yo'q!")
            return
        message_text = " ".join(context.args).strip()
        if not message_text:
            await update.message.reply_text("📝 Xabar matnini kiriting: /broadcast <xabar> yoki /admin -> Xabar yuborish")
            return
        await self._send_broadcast(update.message, context, text=f"📢 <b>Admin xabari:</b>\n\n{escape_html(message_text)}")

    async def broadcast_wizard_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        query = update.callback_query
        if query is None:
            return ConversationHandler.END
        await query.answer()
        if not self._is_admin(update):
            return ConversationHandler.END
        if query.message:
            await query.message.reply_text(
                "📣 <b>Barcha foydalanuvchilarga xabar yuborish</b>\n"
                "Yubormoqchi bo'lgan matn, rasm yoki videoni shu yerga tashlang.\n\nBekor qilish: /cancel",
                parse_mode="HTML",
            )
        return BCAST_MSG

    async def broadcast_wizard_send(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None:
            return ConversationHandler.END
        if update.message.text and update.message.text.strip().startswith("/cancel"):
            return await self.cancel_admin_conv(update, context)
        await self._send_broadcast(update.message, context, source_message=update.message)
        return ConversationHandler.END

    async def _send_broadcast(
        self,
        status_target,
        context: ContextTypes.DEFAULT_TYPE,
        *,
        text: str | None = None,
        source_message=None,
    ) -> None:
        users = self.db.list_active_user_ids()
        await status_target.reply_text(f"⏳ {len(users)} ta foydalanuvchiga xabar yuborilmoqda...")
        success = 0
        failed = 0

        for user_id in users:
            delivered = False
            for attempt in range(2):
                try:
                    if source_message is not None:
                        await source_message.copy(chat_id=user_id)
                    else:
                        await context.bot.send_message(
                            chat_id=user_id,
                            text=text or "",
                            parse_mode="HTML",
                        )
                    delivered = True
                    break
                except RetryAfter as exc:
                    if attempt == 0:
                        delay = exc.retry_after.total_seconds() if hasattr(exc.retry_after, "total_seconds") else float(exc.retry_after)
                        await asyncio.sleep(max(0.0, min(delay, 30.0)))
                        continue
                except (Forbidden, TelegramError) as exc:
                    self.logger.log_warning(f"Broadcast failed for user {user_id}: {type(exc).__name__}")
                    break
            if delivered:
                success += 1
            else:
                failed += 1
            await asyncio.sleep(0.05)

        await status_target.reply_text(
            f"✅ Xabar yetkazildi: {success} ta\n❌ Muvaffaqiyatsiz: {failed} ta"
        )

    # ------------------ CALLBACKS ------------------ #
    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None or query.data is None:
            return
        sync_user(update, self.db, self.logger)
        await query.answer()
        if not self._is_admin(update):
            return

        data = query.data
        if data == "adm:home":
            await safe_edit_or_reply(
                query,
                "👑 <b>Admin Boshqaruv Paneli</b>\nKerakli bo'limni tanlang:",
                reply_markup=self._dashboard_markup(),
            )
            return

        if data == "adm:stats":
            stats = self.db.get_stats()
            markup = InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Panelga qaytish", callback_data="adm:home")]])
            await safe_edit_or_reply(query, format_stats_message(stats), reply_markup=markup)
            return

        if data == "adm:toggle_protect":
            current = self.db.get_setting("protect_content", "0")
            self.db.set_setting("protect_content", "0" if current == "1" else "1")
            await safe_edit_or_reply(
                query,
                "👑 <b>Admin Boshqaruv Paneli</b>\nKerakli bo'limni tanlang:",
                reply_markup=self._dashboard_markup(),
            )
            return

        if data.startswith("adm:movies:"):
            page = int(data.split(":")[2])
            movies, total = self.db.list_movies(limit=DEFAULT_PAGE_SIZE, offset=page * DEFAULT_PAGE_SIZE)
            markup = build_movie_list_keyboard(
                movies,
                page=page,
                total=total,
                page_size=DEFAULT_PAGE_SIZE,
                prefix="adm:movies",
                item_callback_prefix="adm:movie",
                extra_bottom_rows=[[InlineKeyboardButton("⬅️ Panelga qaytish", callback_data="adm:home")]],
            )
            text = f"🎬 <b>Kinolar boshqaruvi</b> (Jami: {total} ta)\nTahrirlash uchun kinoni tanlang:" if movies else "😔 Hali kinolar qo'shilmagan."
            await safe_edit_or_reply(query, text, reply_markup=markup)
            return

        if data.startswith("adm:movie:"):
            movie_id = int(data.split(":")[2])
            movie = self.db.get_movie_by_id(movie_id)
            if movie is None:
                await safe_edit_or_reply(query, "😔 Kino topilmadi.")
                return
            markup = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("✏️ Sarlavha", callback_data=f"adm:edit:{movie_id}:title"),
                        InlineKeyboardButton("📝 Tavsif", callback_data=f"adm:edit:{movie_id}:description"),
                    ],
                    [
                        InlineKeyboardButton("🎭 Janr", callback_data=f"adm:edit:{movie_id}:genre"),
                        InlineKeyboardButton("📅 Yil", callback_data=f"adm:edit:{movie_id}:year"),
                        InlineKeyboardButton("🔢 Kod", callback_data=f"adm:edit:{movie_id}:code"),
                    ],
                    [
                        InlineKeyboardButton("🎬 Video", callback_data=f"adm:edit:{movie_id}:video"),
                        InlineKeyboardButton("🖼️ Poster", callback_data=f"adm:edit:{movie_id}:poster"),
                        InlineKeyboardButton("🔗 Havola", callback_data=f"adm:edit:{movie_id}:link"),
                    ],
                    [InlineKeyboardButton("📺 Serial qismi qo'shish", callback_data=f"adm:ep_add:{movie_id}")],
                    [InlineKeyboardButton("🗑️ Kinoni o'chirish", callback_data=f"adm:del_confirm:{movie_id}")],
                    [InlineKeyboardButton("⬅️ Ro'yxatga qaytish", callback_data="adm:movies:0")],
                ]
            )
            video_state = "✅ Bor" if movie.get("video_file_id") else "❌ Yo'q"
            text = (
                f"🎬 <b>{escape_html(movie['title'])}</b> ({movie['year']})\n"
                f"🔢 Kod: <code>{escape_html(movie['code'])}</code>\n"
                f"🎭 Janr: {escape_html(movie['genre'])}\n"
                f"🎞️ Video: {video_state}  •  📺 Qismlar: {movie['episode_count']}\n"
                f"👁️ Ko'rishlar: {movie['views_count']}"
            )
            await safe_edit_or_reply(query, text, reply_markup=markup)
            return

        if data.startswith("adm:del_confirm:"):
            movie_id = int(data.split(":")[2])
            markup = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton("⚠️ Ha, o'chirish", callback_data=f"adm:del_yes:{movie_id}"),
                        InlineKeyboardButton("⬅️ Bekor qilish", callback_data=f"adm:movie:{movie_id}"),
                    ]
                ]
            )
            await safe_edit_or_reply(query, "❗ Ushbu kinoni bazadan butunlay o'chirishni tasdiqlaysizmi?", reply_markup=markup)
            return

        if data.startswith("adm:del_yes:"):
            movie_id = int(data.split(":")[2])
            self.db.delete_movie(movie_id)
            if update.effective_user:
                self.logger.log_activity(f"deleted movie id={movie_id}", update.effective_user.id)
            markup = InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ Ro'yxatga qaytish", callback_data="adm:movies:0")]])
            await safe_edit_or_reply(query, "🗑️ Kino o'chirildi.", reply_markup=markup)
            return

        if data == "adm:channels":
            await self._render_channels_menu(query)
            return

        if data == "adm:ch_toggle":
            cur = self.db.get_setting("force_sub_enabled", "0")
            self.db.set_setting("force_sub_enabled", "0" if cur == "1" else "1")
            await self._render_channels_menu(query)
            return

        if data.startswith("adm:ch_del:"):
            ch_id = int(data.split(":")[2])
            self.db.remove_required_channel(ch_id)
            await self._render_channels_menu(query)
            return

        if data.startswith("adm:reqs:"):
            page = int(data.split(":")[2])
            await self._render_requests(query, page)
            return

        if data.startswith("adm:req_done:") or data.startswith("adm:req_close:"):
            parts = data.split(":")
            action, req_id = parts[1], int(parts[2])
            self.db.update_request_status(req_id, "fulfilled" if action == "req_done" else "closed")
            await self._render_requests(query, 0)
            return

    async def _render_channels_menu(self, query) -> None:
        enabled = self.db.get_setting("force_sub_enabled", "0") == "1"
        channels = self.db.list_required_channels()
        toggle_label = "🟢 Majburiy obuna: YOQILGAN" if enabled else "🔴 Majburiy obuna: O'CHIRILGAN"
        rows: list[list[InlineKeyboardButton]] = [
            [InlineKeyboardButton(toggle_label, callback_data="adm:ch_toggle")],
            [InlineKeyboardButton("➕ Kanal qo'shish", callback_data="adm:ch_add")],
        ]
        lines = ["📢 <b>Majburiy obuna kanallari</b>", ""]
        if not channels:
            lines.append("Hali kanal qo'shilmagan.")
        for ch in channels:
            lines.append(f"• {escape_html(ch['title'])} (<code>{escape_html(ch['chat_id'])}</code>)")
            rows.append([InlineKeyboardButton(f"🗑️ {truncate_text(ch['title'], 25)}", callback_data=f"adm:ch_del:{ch['id']}")])
        rows.append([InlineKeyboardButton("⬅️ Panelga qaytish", callback_data="adm:home")])
        await safe_edit_or_reply(query, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))

    async def _render_requests(self, query, page: int) -> None:
        reqs, total = self.db.list_requests(status="open", limit=5, offset=page * 5)
        rows: list[list[InlineKeyboardButton]] = []
        lines = [f"📥 <b>Ochiq kino buyurtmalari ({total} ta)</b>", ""]
        if not reqs:
            lines.append("Hozircha yangi buyurtmalar yo'q.")
        for req in reqs:
            who = escape_html(req.get("full_name") or req.get("username") or req["user_id"])
            lines.append(f"#{req['id']} • {who}: <b>{escape_html(req['query_text'])}</b>")
            rows.append(
                [
                    InlineKeyboardButton(f"✅ Bajarildi #{req['id']}", callback_data=f"adm:req_done:{req['id']}"),
                    InlineKeyboardButton(f"❌ Yopish #{req['id']}", callback_data=f"adm:req_close:{req['id']}"),
                ]
            )
        rows.append([InlineKeyboardButton("⬅️ Panelga qaytish", callback_data="adm:home")])
        await safe_edit_or_reply(query, "\n".join(lines), reply_markup=InlineKeyboardMarkup(rows))

    # ------------------ ARCHIVE CHANNEL AUTO-INDEX ------------------ #
    async def handle_archive_channel_post(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if self.config.archive_channel_id is None:
            return
        post = update.channel_post
        if post is None or post.chat_id != self.config.archive_channel_id:
            return
        file_id, media_type = _extract_video_from_message(post)
        if not file_id:
            return

        caption = (getattr(post, "caption", None) or "").strip()
        lines = [ln.strip() for ln in caption.splitlines() if ln.strip()]
        raw_head = lines[0] if lines else f"Kino {datetime.now().strftime('%Y-%m-%d')}"
        year = datetime.now().year
        title = raw_head
        match = ARCHIVE_TITLE_YEAR_RE.match(raw_head)
        if match:
            title = match.group("title").strip()
            try:
                year = validate_year(match.group("year"))
            except ValueError:
                year = datetime.now().year
        description = "\n".join(lines[1:]) if len(lines) > 1 else "Arxiv kanaldan qo'shildi"
        poster_id = post.photo[-1].file_id if getattr(post, "photo", None) else None
        link = getattr(post, "link", None)

        self.db.add_movie(
            title=title,
            description=description,
            genre="Boshqa",
            year=year,
            added_by=self.config.admin_id,
            video_file_id=file_id,
            video_media_type=media_type,
            poster_file_id=poster_id,
            link=link,
        )

    async def cancel_admin_conv(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        for key in ("add_movie", "edit_movie", "add_ep", "add_ch"):
            context.user_data.pop(key, None)
        if update.message and update.effective_user:
            await update.message.reply_text(
                "🚫 Jarayon bekor qilindi.",
                reply_markup=build_main_menu(is_admin_user(update.effective_user.id, self.config)),
            )
        return ConversationHandler.END

    def build_handlers(self) -> list:
        menu_pattern = "^(" + "|".join(re.escape(btn) for btn in sorted(ALL_MENU_BUTTONS)) + ")$"
        cancel_fb = [
            CommandHandler("cancel", self.cancel_admin_conv),
            MessageHandler(filters.Regex(menu_pattern), self.cancel_admin_conv),
        ]

        add_movie_conv = ConversationHandler(
            entry_points=[
                CommandHandler("addmovie", self.add_movie_start),
                CallbackQueryHandler(self.add_movie_start, pattern=r"^adm:add_start$"),
            ],
            states={
                ADD_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.add_movie_title)],
                ADD_DESC: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.add_movie_desc)],
                ADD_GENRE: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.add_movie_genre)],
                ADD_YEAR: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.add_movie_year)],
                ADD_LANG_QUALITY: [
                    CallbackQueryHandler(self.add_movie_lang_quality, pattern=r"^skip_lang$"),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, self.add_movie_lang_quality),
                ],
                ADD_VIDEO: [
                    CallbackQueryHandler(self.add_movie_video, pattern=r"^skip_video$"),
                    MessageHandler((filters.VIDEO | filters.Document.ALL) & ~filters.COMMAND, self.add_movie_video),
                ],
                ADD_POSTER: [
                    CallbackQueryHandler(self.add_movie_poster, pattern=r"^skip_poster$"),
                    MessageHandler(filters.PHOTO & ~filters.COMMAND, self.add_movie_poster),
                ],
                ADD_LINK: [
                    CallbackQueryHandler(self.add_movie_link, pattern=r"^(skip_link|mark_series)$"),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, self.add_movie_link),
                ],
                ADD_CODE: [
                    CallbackQueryHandler(self.add_movie_code, pattern=r"^auto_code$"),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, self.add_movie_code),
                ],
            },
            fallbacks=cancel_fb,
        )

        edit_conv = ConversationHandler(
            entry_points=[CallbackQueryHandler(self.edit_field_start, pattern=r"^adm:edit:\d+:[a-z]+$")],
            states={
                EDIT_VALUE: [
                    MessageHandler((filters.TEXT | filters.VIDEO | filters.PHOTO | filters.Document.ALL) & ~filters.COMMAND, self.edit_field_save)
                ]
            },
            fallbacks=cancel_fb,
        )

        ep_conv = ConversationHandler(
            entry_points=[CallbackQueryHandler(self.episode_add_start, pattern=r"^adm:ep_add:\d+$")],
            states={
                EP_SEASON: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.episode_season)],
                EP_NUM: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.episode_num)],
                EP_TITLE: [
                    CallbackQueryHandler(self.episode_title, pattern=r"^ep_skip_title$"),
                    MessageHandler(filters.TEXT & ~filters.COMMAND, self.episode_title),
                ],
                EP_VIDEO: [
                    MessageHandler((filters.TEXT | filters.VIDEO | filters.Document.ALL) & ~filters.COMMAND, self.episode_video),
                ],
            },
            fallbacks=cancel_fb,
        )

        ch_conv = ConversationHandler(
            entry_points=[CallbackQueryHandler(self.channel_add_start, pattern=r"^adm:ch_add$")],
            states={
                CH_CHAT_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.channel_chat_id)],
                CH_TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.channel_title)],
                CH_LINK: [MessageHandler(filters.TEXT & ~filters.COMMAND, self.channel_link)],
            },
            fallbacks=cancel_fb,
        )

        bcast_conv = ConversationHandler(
            entry_points=[CallbackQueryHandler(self.broadcast_wizard_start, pattern=r"^adm:bcast_start$")],
            states={
                BCAST_MSG: [MessageHandler(filters.ALL & ~filters.COMMAND, self.broadcast_wizard_send)],
            },
            fallbacks=cancel_fb,
        )

        admin_cb_pattern = (
            r"^adm:(home|stats|toggle_protect|movies:\d+|movie:\d+|"
            r"del_confirm:\d+|del_yes:\d+|channels|ch_toggle|ch_del:\d+|"
            r"reqs:\d+|req_done:\d+|req_close:\d+)$"
        )

        handlers: list = [
            add_movie_conv,
            edit_conv,
            ep_conv,
            ch_conv,
            bcast_conv,
            CommandHandler("admin", self.admin_panel),
            CommandHandler("broadcast", self.broadcast_command),
            MessageHandler(filters.Regex(f"^{BTN_ADMIN}$"), self.admin_panel),
            CallbackQueryHandler(self.handle_callback, pattern=admin_cb_pattern),
        ]
        if self.config.archive_channel_id is not None:
            handlers.append(MessageHandler(filters.ChatType.CHANNEL, self.handle_archive_channel_post))
        return handlers
