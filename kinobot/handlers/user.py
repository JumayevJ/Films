from __future__ import annotations

from typing import Any

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InlineQueryResultArticle,
    InputTextMessageContent,
    Update,
)
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    InlineQueryHandler,
    MessageHandler,
    filters,
)

from kinobot.config import BotConfig
from kinobot.database import Database
from kinobot.formatters import (
    DEFAULT_PAGE_SIZE,
    build_episodes_keyboard,
    build_genres_keyboard,
    build_movie_card_keyboard,
    build_movie_list_keyboard,
    build_rating_keyboard,
    escape_html,
    format_movie_card,
    genre_callback_token,
    truncate_text,
)
from kinobot.handlers.common import (
    ALL_MENU_BUTTONS,
    BTN_ALL_MOVIES,
    BTN_FAVORITES,
    BTN_GENRES,
    BTN_HISTORY,
    BTN_RANDOM,
    BTN_REQUEST,
    BTN_SEARCH,
    BTN_TOP,
    build_main_menu,
    is_admin_user,
    safe_edit_or_reply,
    sync_user,
)
from kinobot.logging_utils import ActivityLogger
from kinobot.services.subscription import build_subscription_keyboard, get_missing_channels

REQUEST_MOVIE_STATE = 100


class UserHandlers:
    """User-facing browsing, search, watch delivery, favorites, ratings, requests, and inline handlers."""

    def __init__(self, config: BotConfig, db: Database, logger: ActivityLogger):
        self.config = config
        self.db = db
        self.logger = logger

    # ------------------ SHARED RENDERERS ------------------ #
    async def _require_subscription(self, update: Update, context: ContextTypes.DEFAULT_TYPE, retry_cb: str) -> bool:
        user = update.effective_user
        if user is None or is_admin_user(user.id, self.config):
            return True
        missing = await get_missing_channels(context.bot, user.id, self.db, self.logger)
        if not missing:
            return True

        text = (
            "🔒 <b>Kinoni tomosha qilish uchun quyidagi kanallarga a'zo bo'ling:</b>\n\n"
            "A'zo bo'lgach «✅ A'zo bo'ldim, tekshirish» tugmasini bosing."
        )
        markup = build_subscription_keyboard(missing, retry_callback=retry_cb)
        if update.callback_query and update.callback_query.message:
            await update.callback_query.message.reply_text(text, reply_markup=markup, parse_mode="HTML")
        elif update.message:
            await update.message.reply_text(text, reply_markup=markup, parse_mode="HTML")
        return False

    def _build_card_markup(
        self,
        movie: dict[str, Any],
        user_id: int,
        context: ContextTypes.DEFAULT_TYPE,
    ) -> tuple[InlineKeyboardMarkup, int | None]:
        movie_id = int(movie["id"])
        is_fav = self.db.is_favorite(user_id, movie_id)
        user_rating = self.db.get_user_rating(user_id, movie_id)
        episodes = self.db.list_episodes(movie_id) if (movie.get("is_series") or movie.get("episode_count")) else []
        markup = build_movie_card_keyboard(
            movie,
            is_fav=is_fav,
            user_rating=user_rating,
            episodes=episodes,
            bot_username=getattr(context.bot, "username", None),
        )
        return markup, user_rating

    async def _send_movie_card(self, target_msg, context: ContextTypes.DEFAULT_TYPE, movie: dict[str, Any], user_id: int) -> None:
        markup, user_rating = self._build_card_markup(movie, user_id, context)
        poster = movie.get("poster_file_id")
        if poster:
            caption = format_movie_card(movie, for_caption=True, user_rating=user_rating)
            await target_msg.reply_photo(photo=poster, caption=caption, reply_markup=markup, parse_mode="HTML")
            return
        text = format_movie_card(movie, for_caption=False, user_rating=user_rating)
        await target_msg.reply_text(text, reply_markup=markup, parse_mode="HTML")

    async def _deliver_media(
        self,
        target_msg,
        *,
        movie: dict[str, Any],
        user_id: int,
        episode: dict[str, Any] | None = None,
    ) -> None:
        protect = self.db.get_setting("protect_content", "0") == "1"
        source = episode if episode is not None else movie
        file_id = source.get("video_file_id")
        media_type = source.get("video_media_type") or "video"
        link = source.get("link") or movie.get("link")

        title = escape_html(movie["title"])
        code = escape_html(movie["code"])
        if episode is not None:
            caption = f"📺 <b>{title}</b> — {episode['season']}-fasl {episode['episode_number']}-qism\n🔢 Kod: <code>{code}</code>"
            if episode.get("title"):
                caption += f"\n📝 {escape_html(episode['title'])}"
        else:
            caption = (
                f"🎬 <b>{title}</b> ({movie['year']})\n"
                f"🔢 Kod: <code>{code}</code>  •  🎞️ {escape_html(movie.get('quality') or 'HD')}"
            )

        if file_id:
            if media_type == "document":
                await target_msg.reply_document(
                    document=file_id,
                    caption=truncate_text(caption, 1024),
                    parse_mode="HTML",
                    protect_content=protect,
                )
            else:
                await target_msg.reply_video(
                    video=file_id,
                    caption=truncate_text(caption, 1024),
                    parse_mode="HTML",
                    supports_streaming=True,
                    protect_content=protect,
                )
        elif link:
            markup = InlineKeyboardMarkup([[InlineKeyboardButton("🔗 Kinoni kanalda ochish", url=str(link))]])
            await target_msg.reply_text(
                f"{caption}\n\n🔗 Ushbu kino Telegram kanalda joylashgan:",
                reply_markup=markup,
                parse_mode="HTML",
            )
        else:
            await target_msg.reply_text("⚠️ Ushbu kino uchun hali video fayl biriktirilmagan.")
            return

        movie_id = int(movie["id"])
        self.db.increment_views(movie_id)
        self.db.record_watch(user_id, movie_id)
        self.logger.log_activity(f"watched movie #{movie['code']}", user_id)

    async def _send_paginated_movies(
        self,
        target,
        *,
        title: str,
        movies: list[dict[str, Any]],
        total: int,
        page: int,
        prefix: str,
        empty_text: str,
        extra_top_rows: list[list[InlineKeyboardButton]] | None = None,
        extra_bottom_rows: list[list[InlineKeyboardButton]] | None = None,
        edit: bool = False,
    ) -> None:
        if not movies and not extra_top_rows:
            if edit:
                await safe_edit_or_reply(target, empty_text)
            else:
                await target.reply_text(empty_text, parse_mode="HTML")
            return

        body = f"{title}\n\n📊 Topildi: <b>{total}</b> ta" if movies else empty_text
        markup = build_movie_list_keyboard(
            movies,
            page=page,
            total=total,
            page_size=DEFAULT_PAGE_SIZE,
            prefix=prefix,
            extra_top_rows=extra_top_rows,
            extra_bottom_rows=extra_bottom_rows,
        )
        if edit:
            await safe_edit_or_reply(target, body, reply_markup=markup)
        else:
            await target.reply_text(body, reply_markup=markup, parse_mode="HTML")

    # ------------------ COMMANDS & TEXT ------------------ #
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        user = update.effective_user
        if user is None or update.message is None:
            return

        if context.args:
            raw_arg = context.args[0].strip()
            code = raw_arg[len("movie_"):] if raw_arg.startswith("movie_") else raw_arg
            movie = self.db.get_movie_by_code(code)
            if movie is not None:
                await self._send_movie_card(update.message, context, movie, user.id)
                return

        is_admin = is_admin_user(user.id, self.config)
        text = (
            "🎬 <b>Kino Botiga Xush Kelibsiz!</b>\n\n"
            "Kinolarni topish va botning o'zida tomosha qilish uchun:\n"
            "• 🔢 To'g'ridan-to'g'ri <b>kino kodini</b> yuboring (masalan: <code>1</code>)\n"
            "• 🔍 Yoki <b>kino nomini</b> yozing\n"
            "• 📋 Pastdagi tugmalardan foydalaning\n\n"
            "ℹ️ Qo'shimcha buyruqlar: /help"
        )
        if is_admin:
            text += "\n👑 Admin paneli: /admin"
        await update.message.reply_text(text, reply_markup=build_main_menu(is_admin), parse_mode="HTML")

    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None:
            return
        user = update.effective_user
        text = (
            "📖 <b>Buyruqlar va imkoniyatlar:</b>\n\n"
            "• Shunchaki kino <b>kodi</b> yoki <b>nomini</b> yuboring\n"
            "• /start — Asosiy menyu\n"
            "• /search &lt;so'rov&gt; — Nom, tavsif, janr yoki kod bo'yicha qidirish\n"
            "• /list — Barcha kinolar (sahifalangan)\n"
            "• /random — Tasodifiy kino tavsiyasi\n"
            "• /cancel — Faol jarayonni bekor qilish\n"
            "• Chatlarda <code>@bot_nomi kino</code> deb yozib ulashing"
        )
        if is_admin_user(user.id if user else None, self.config):
            text += (
                "\n\n👑 <b>Admin buyruqlari:</b>\n"
                "• /admin — Boshqaruv paneli\n"
                "• /addmovie — Yangi kino qo'shish\n"
                "• /broadcast &lt;xabar&gt; — Hammaga xabar yuborish"
            )
        await update.message.reply_text(text, parse_mode="HTML")

    async def search_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None:
            return
        query = " ".join(context.args).strip()
        if not query:
            context.user_data["awaiting_search"] = True
            await update.message.reply_text(
                "🔍 Qidirish uchun kino <b>nomi</b>, <b>janri</b> yoki <b>kodini</b> yuboring:",
                parse_mode="HTML",
            )
            return
        await self._execute_search(update.message, context, query, user_id=update.effective_user.id)

    async def _execute_search(
        self,
        message,
        context: ContextTypes.DEFAULT_TYPE,
        query: str,
        user_id: int,
    ) -> None:
        items, total = self.db.search_movies(query, limit=DEFAULT_PAGE_SIZE, offset=0)
        self.logger.log_activity("searched", user_id)
        if not items:
            markup = InlineKeyboardMarkup(
                [[InlineKeyboardButton("📩 Ushbu kinoni buyurtma berish", callback_data="req_start")]]
            )
            await message.reply_text(
                f"😔 «<b>{escape_html(query)}</b>» bo'yicha hech nima topilmadi.\n"
                "Xohlasangiz adminga kino buyurtma yuborishingiz mumkin:",
                reply_markup=markup,
                parse_mode="HTML",
            )
            return

        if total == 1 and items[0]["code"].casefold() == query.strip().casefold():
            await self._send_movie_card(message, context, items[0], user_id)
            return

        encoded = query.replace(":", " ").encode("utf-8")[:40]
        safe_q = encoded.decode("utf-8", errors="ignore").strip() or "q"
        await self._send_paginated_movies(
            message,
            title=f"🔍 <b>«{escape_html(query)}»</b> bo'yicha natijalar:",
            movies=items,
            total=total,
            page=0,
            prefix=f"search:{safe_q}",
            empty_text="😔 Hech nima topilmadi.",
        )

    async def list_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None:
            return
        items, total = self.db.list_movies(limit=DEFAULT_PAGE_SIZE, offset=0, order_by="newest")
        await self._send_paginated_movies(
            update.message,
            title="🎬 <b>Barcha kinolar</b>",
            movies=items,
            total=total,
            page=0,
            prefix="list",
            empty_text="😔 Hali kinolar qo'shilmagan.",
        )

    async def random_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None or update.effective_user is None:
            return
        movie = self.db.get_random_movie()
        if movie is None:
            await update.message.reply_text("😔 Hali kinolar mavjud emas.")
            return
        await self._send_movie_card(update.message, context, movie, update.effective_user.id)

    async def show_genres(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None:
            return
        genres = self.db.list_genres()
        if not genres:
            await update.message.reply_text("🎭 Hali janrlar mavjud emas.")
            return
        await update.message.reply_text(
            "🎭 <b>Janrni tanlang:</b>",
            reply_markup=build_genres_keyboard(genres),
            parse_mode="HTML",
        )

    async def show_top(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None:
            return
        items, total = self.db.list_movies(limit=DEFAULT_PAGE_SIZE, offset=0, order_by="views")
        top_tabs = [
            [
                InlineKeyboardButton("👁️ Ko'p ko'rilganlar", callback_data="top:views:0"),
                InlineKeyboardButton("⭐ Yuqori baholanganlar", callback_data="top:rating:0"),
            ]
        ]
        await self._send_paginated_movies(
            update.message,
            title="🔥 <b>Top kinolar (Ko'p ko'rilganlar)</b>",
            movies=items,
            total=total,
            page=0,
            prefix="top:views",
            empty_text="😔 Hali kinolar mavjud emas.",
            extra_top_rows=top_tabs,
        )

    async def show_favorites(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None or update.effective_user is None:
            return
        items, total = self.db.list_favorites(update.effective_user.id, limit=DEFAULT_PAGE_SIZE, offset=0)
        await self._send_paginated_movies(
            update.message,
            title="⭐ <b>Saqlangan kinolaringiz</b>",
            movies=items,
            total=total,
            page=0,
            prefix="favs",
            empty_text="⭐ Saqlangan kinolar ro'yxati bo'sh. Istalgan kinoni ochib «⭐ Saqlash» tugmasini bosing.",
        )

    async def show_history(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None or update.effective_user is None:
            return
        items, total = self.db.list_history(update.effective_user.id, limit=DEFAULT_PAGE_SIZE, offset=0)
        await self._send_paginated_movies(
            update.message,
            title="🕘 <b>Oxirgi ko'rgan kinolaringiz</b>",
            movies=items,
            total=total,
            page=0,
            prefix="hist",
            empty_text="🕘 Hali birorta kino ko'rmagansiz.",
        )

    # ------------------ REQUEST MOVIE CONVERSATION ------------------ #
    async def request_movie_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        sync_user(update, self.db, self.logger)
        prompt = (
            "📩 <b>Kino buyurtma berish</b>\n\n"
            "Qaysi kino yoki serial qo'shilishini istaysiz? Nomini va iloji bo'lsa yilini yozib yuboring.\n"
            "Bekor qilish: /cancel"
        )
        if update.callback_query:
            await update.callback_query.answer()
            if update.callback_query.message:
                await update.callback_query.message.reply_text(prompt, parse_mode="HTML")
        elif update.message:
            await update.message.reply_text(prompt, parse_mode="HTML")
        return REQUEST_MOVIE_STATE

    async def request_movie_save(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message is None or update.effective_user is None:
            return ConversationHandler.END
        text = (update.message.text or "").strip()
        if text in ALL_MENU_BUTTONS:
            await update.message.reply_text("🚫 Buyurtma bekor qilindi.")
            return ConversationHandler.END
        if not text:
            await update.message.reply_text("Iltimos, kino nomini yozib yuboring yoki /cancel bosing.")
            return REQUEST_MOVIE_STATE

        req_id = self.db.create_request(update.effective_user.id, text)
        self.logger.log_activity(f"requested movie #{req_id}", update.effective_user.id)
        await update.message.reply_text(
            "✅ Buyurtmangiz adminga yuborildi! Kino qo'shilganda katalogda paydo bo'ladi.",
            reply_markup=build_main_menu(is_admin_user(update.effective_user.id, self.config)),
        )
        try:
            who = update.effective_user.full_name or str(update.effective_user.id)
            await context.bot.send_message(
                chat_id=self.config.admin_id,
                text=f"📥 <b>Yangi kino buyurtmasi (#{req_id})</b>\n👤 {escape_html(who)}\n🎬 {escape_html(text)}",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return ConversationHandler.END

    async def cancel_user_conv(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
        if update.message and update.effective_user:
            await update.message.reply_text(
                "🚫 Jarayon bekor qilindi.",
                reply_markup=build_main_menu(is_admin_user(update.effective_user.id, self.config)),
            )
        return ConversationHandler.END

    # ------------------ PLAIN TEXT ROUTER ------------------ #
    async def handle_text_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        sync_user(update, self.db, self.logger)
        if update.message is None or update.effective_user is None:
            return
        text = (update.message.text or "").strip()
        if not text:
            return

        if text == BTN_ALL_MOVIES:
            context.user_data.pop("awaiting_search", None)
            await self.list_command(update, context)
            return
        if text == BTN_SEARCH:
            context.user_data["awaiting_search"] = True
            await update.message.reply_text(
                "🔍 Qidirish uchun kino <b>nomi</b>, <b>janri</b> yoki <b>kodini</b> yuboring:",
                parse_mode="HTML",
            )
            return
        if text == BTN_GENRES:
            context.user_data.pop("awaiting_search", None)
            await self.show_genres(update, context)
            return
        if text == BTN_TOP:
            context.user_data.pop("awaiting_search", None)
            await self.show_top(update, context)
            return
        if text == BTN_RANDOM:
            context.user_data.pop("awaiting_search", None)
            await self.random_command(update, context)
            return
        if text == BTN_FAVORITES:
            context.user_data.pop("awaiting_search", None)
            await self.show_favorites(update, context)
            return
        if text == BTN_HISTORY:
            context.user_data.pop("awaiting_search", None)
            await self.show_history(update, context)
            return

        awaiting_search = bool(context.user_data.pop("awaiting_search", False))
        if not awaiting_search:
            direct_movie = self.db.get_movie_by_code(text)
            if direct_movie is not None:
                await self._send_movie_card(update.message, context, direct_movie, update.effective_user.id)
                return

        await self._execute_search(update.message, context, text, user_id=update.effective_user.id)

    # ------------------ CALLBACK QUERIES ------------------ #
    async def handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        if query is None or query.data is None:
            return
        sync_user(update, self.db, self.logger)
        user = update.effective_user
        if user is None:
            return

        data = query.data
        await query.answer()

        if data == "noop":
            return

        if data.startswith("movie:"):
            movie_id = int(data.split(":")[1])
            movie = self.db.get_movie_by_id(movie_id)
            if movie is None:
                await safe_edit_or_reply(query, "😔 Bu kino topilmadi.")
                return
            markup, user_rating = self._build_card_markup(movie, user.id, context)
            if movie.get("poster_file_id") and query.message and getattr(query.message, "photo", None):
                text = format_movie_card(movie, for_caption=True, user_rating=user_rating)
                await safe_edit_or_reply(query, text, reply_markup=markup)
            elif movie.get("poster_file_id") and query.message:
                await self._send_movie_card(query.message, context, movie, user.id)
            else:
                text = format_movie_card(movie, for_caption=False, user_rating=user_rating)
                await safe_edit_or_reply(query, text, reply_markup=markup)
            return

        if data.startswith("watch:"):
            movie_id = int(data.split(":")[1])
            movie = self.db.get_movie_by_id(movie_id)
            if movie is None:
                if query.message:
                    await query.message.reply_text("😔 Bu kino topilmadi.")
                return
            if not await self._require_subscription(update, context, retry_cb=f"watch:{movie_id}"):
                return
            if query.message:
                await self._deliver_media(query.message, movie=movie, user_id=user.id)
            return

        if data.startswith("episodes:"):
            _, movie_id_s, page_s = data.split(":")
            movie_id = int(movie_id_s)
            page = int(page_s)
            movie = self.db.get_movie_by_id(movie_id)
            if movie is None:
                await safe_edit_or_reply(query, "😔 Serial topilmadi.")
                return
            episodes = self.db.list_episodes(movie_id)
            if not episodes:
                await safe_edit_or_reply(
                    query,
                    "📺 Hali qismlar qo'shilmagan.",
                    reply_markup=InlineKeyboardMarkup(
                        [[InlineKeyboardButton("⬅️ Kinoga qaytish", callback_data=f"movie:{movie_id}")]]
                    ),
                )
                return
            kb = build_episodes_keyboard(movie_id, episodes, page=page)
            await safe_edit_or_reply(
                query,
                f"📺 <b>{escape_html(movie['title'])}</b> — qismni tanlang ({len(episodes)} ta):",
                reply_markup=kb,
            )
            return

        if data.startswith("ep_watch:"):
            ep_id = int(data.split(":")[1])
            ep = self.db.get_episode(ep_id)
            if ep is None:
                if query.message:
                    await query.message.reply_text("😔 Qism topilmadi.")
                return
            movie = self.db.get_movie_by_id(int(ep["movie_id"]))
            if movie is None:
                return
            if not await self._require_subscription(update, context, retry_cb=f"ep_watch:{ep_id}"):
                return
            if query.message:
                await self._deliver_media(query.message, movie=movie, user_id=user.id, episode=ep)
            return

        if data.startswith("fav:"):
            movie_id = int(data.split(":")[1])
            movie = self.db.get_movie_by_id(movie_id)
            if movie is None:
                return
            self.db.toggle_favorite(user.id, movie_id)
            markup, _ = self._build_card_markup(movie, user.id, context)
            if query.message:
                try:
                    await query.edit_message_reply_markup(reply_markup=markup)
                except Exception:
                    pass
            return

        if data.startswith("rate_menu:"):
            movie_id = int(data.split(":")[1])
            current = self.db.get_user_rating(user.id, movie_id)
            if query.message:
                try:
                    await query.edit_message_reply_markup(reply_markup=build_rating_keyboard(movie_id, current))
                except Exception:
                    pass
            return

        if data.startswith("rate:"):
            _, movie_id_s, score_s = data.split(":")
            movie_id = int(movie_id_s)
            score = int(score_s)
            self.db.set_rating(user.id, movie_id, score)
            movie = self.db.get_movie_by_id(movie_id)
            if movie is None:
                return
            markup, _ = self._build_card_markup(movie, user.id, context)
            for_caption = bool(query.message and getattr(query.message, "caption", None) is not None and getattr(query.message, "text", None) is None)
            await safe_edit_or_reply(
                query,
                format_movie_card(movie, for_caption=for_caption, user_rating=score),
                reply_markup=markup,
            )
            return

        if data.startswith("list:"):
            page = int(data.split(":")[1])
            items, total = self.db.list_movies(limit=DEFAULT_PAGE_SIZE, offset=page * DEFAULT_PAGE_SIZE)
            await self._send_paginated_movies(
                query,
                title="🎬 <b>Barcha kinolar</b>",
                movies=items,
                total=total,
                page=page,
                prefix="list",
                empty_text="😔 Hali kinolar qo'shilmagan.",
                edit=True,
            )
            return

        if data.startswith("search:"):
            parts = data.split(":")
            page = int(parts[-1])
            search_q = ":".join(parts[1:-1])
            items, total = self.db.search_movies(search_q, limit=DEFAULT_PAGE_SIZE, offset=page * DEFAULT_PAGE_SIZE)
            await self._send_paginated_movies(
                query,
                title=f"🔍 <b>«{escape_html(search_q)}»</b> bo'yicha natijalar:",
                movies=items,
                total=total,
                page=page,
                prefix=f"search:{search_q}",
                empty_text="😔 Hech nima topilmadi.",
                edit=True,
            )
            return

        if data.startswith("top:"):
            _, mode, page_s = data.split(":")
            page = int(page_s)
            order = "rating" if mode == "rating" else "views"
            items, total = self.db.list_movies(
                limit=DEFAULT_PAGE_SIZE,
                offset=page * DEFAULT_PAGE_SIZE,
                order_by=order,
            )
            top_tabs = [
                [
                    InlineKeyboardButton(
                        f"{'✅ ' if order == 'views' else ''}👁️ Ko'p ko'rilganlar",
                        callback_data="top:views:0",
                    ),
                    InlineKeyboardButton(
                        f"{'✅ ' if order == 'rating' else ''}⭐ Yuqori baholanganlar",
                        callback_data="top:rating:0",
                    ),
                ]
            ]
            label = "Yuqori baholanganlar" if order == "rating" else "Ko'p ko'rilganlar"
            await self._send_paginated_movies(
                query,
                title=f"🔥 <b>Top kinolar ({label})</b>",
                movies=items,
                total=total,
                page=page,
                prefix=f"top:{order}",
                empty_text="😔 Hali kinolar mavjud emas.",
                extra_top_rows=top_tabs,
                edit=True,
            )
            return

        if data.startswith("favs:"):
            page = int(data.split(":")[1])
            items, total = self.db.list_favorites(user.id, limit=DEFAULT_PAGE_SIZE, offset=page * DEFAULT_PAGE_SIZE)
            await self._send_paginated_movies(
                query,
                title="⭐ <b>Saqlangan kinolaringiz</b>",
                movies=items,
                total=total,
                page=page,
                prefix="favs",
                empty_text="⭐ Saqlangan kinolar ro'yxati bo'sh.",
                edit=True,
            )
            return

        if data.startswith("hist:"):
            page = int(data.split(":")[1])
            items, total = self.db.list_history(user.id, limit=DEFAULT_PAGE_SIZE, offset=page * DEFAULT_PAGE_SIZE)
            await self._send_paginated_movies(
                query,
                title="🕘 <b>Oxirgi ko'rgan kinolaringiz</b>",
                movies=items,
                total=total,
                page=page,
                prefix="hist",
                empty_text="🕘 Hali birorta kino ko'rmagansiz.",
                edit=True,
            )
            return

        if data == "genres_back":
            genres = self.db.list_genres()
            await safe_edit_or_reply(query, "🎭 <b>Janrni tanlang:</b>", reply_markup=build_genres_keyboard(genres))
            return

        if data.startswith("genre:"):
            _, token, page_s = data.split(":")
            page = int(page_s)
            genres = self.db.list_genres()
            matched_genre = next((name for name, _ in genres if genre_callback_token(name) == token), None)
            if matched_genre is None:
                await safe_edit_or_reply(query, "🎭 Janr topilmadi.")
                return
            items, total = self.db.list_movies(
                limit=DEFAULT_PAGE_SIZE,
                offset=page * DEFAULT_PAGE_SIZE,
                genre=matched_genre,
            )
            await self._send_paginated_movies(
                query,
                title=f"🎭 <b>{escape_html(matched_genre)}</b> janridagi kinolar:",
                movies=items,
                total=total,
                page=page,
                prefix=f"genre:{token}",
                empty_text="😔 Bu janrda kinolar topilmadi.",
                extra_bottom_rows=[[InlineKeyboardButton("⬅️ Janrlarga qaytish", callback_data="genres_back")]],
                edit=True,
            )
            return

    # ------------------ INLINE MODE ------------------ #
    async def inline_query(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        iq = update.inline_query
        if iq is None:
            return
        query_text = (iq.query or "").strip()
        if query_text:
            movies, _ = self.db.search_movies(query_text, limit=15, offset=0)
        else:
            movies, _ = self.db.list_movies(limit=15, offset=0, order_by="views")

        bot_username = getattr(context.bot, "username", None) or ""
        results: list[InlineQueryResultArticle] = []
        for movie in movies:
            text = format_movie_card(movie, for_caption=False)
            buttons = []
            if bot_username:
                buttons.append(
                    [
                        InlineKeyboardButton(
                            "▶️ Botda tomosha qilish",
                            url=f"https://t.me/{bot_username}?start=movie_{movie['code']}",
                        )
                    ]
                )
            elif movie.get("link"):
                buttons.append([InlineKeyboardButton("🔗 Ochish", url=str(movie["link"]))])
            results.append(
                InlineQueryResultArticle(
                    id=str(movie["id"]),
                    title=f"{movie['title']} ({movie['year']})",
                    description=f"Kod: #{movie['code']} • {movie.get('genre', '')} • ⭐ {movie.get('avg_rating', 0)}",
                    input_message_content=InputTextMessageContent(text, parse_mode="HTML"),
                    reply_markup=InlineKeyboardMarkup(buttons) if buttons else None,
                )
            )
        await iq.answer(results, cache_time=10, is_personal=False)

    # ------------------ HANDLER REGISTRATION ------------------ #
    def build_handlers(self) -> list:
        request_conv = ConversationHandler(
            entry_points=[
                MessageHandler(filters.Regex(f"^{BTN_REQUEST}$"), self.request_movie_start),
                CallbackQueryHandler(self.request_movie_start, pattern=r"^req_start$"),
            ],
            states={
                REQUEST_MOVIE_STATE: [
                    MessageHandler(filters.TEXT & ~filters.COMMAND, self.request_movie_save),
                ],
            },
            fallbacks=[CommandHandler("cancel", self.cancel_user_conv)],
        )

        callback_pattern = (
            r"^(noop|movie:\d+|watch:\d+|episodes:\d+:\d+|ep_watch:\d+|"
            r"fav:\d+|rate_menu:\d+|rate:\d+:[1-5]|list:\d+|search:.+:\d+|"
            r"top:(views|rating):\d+|favs:\d+|hist:\d+|genres_back|genre:[^:]+:\d+)$"
        )

        return [
            CommandHandler("start", self.start),
            CommandHandler("help", self.help_command),
            CommandHandler("search", self.search_command),
            CommandHandler("list", self.list_command),
            CommandHandler("random", self.random_command),
            request_conv,
            CallbackQueryHandler(self.handle_callback, pattern=callback_pattern),
            InlineQueryHandler(self.inline_query),
        ]

    def build_fallback_text_handler(self) -> MessageHandler:
        """Catch-all text handler registered last so active conversations take precedence."""
        return MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_text_message)
