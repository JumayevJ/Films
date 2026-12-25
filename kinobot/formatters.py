from __future__ import annotations

import hashlib
import html
from math import ceil
from typing import Any

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

MAX_CAPTION_LENGTH = 1024
MAX_TEXT_LENGTH = 4096
DEFAULT_PAGE_SIZE = 6


def escape_html(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def truncate_text(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[:limit]
    return text[: limit - 1].rstrip() + "…"


def genre_callback_token(genre_name: str) -> str:
    return hashlib.sha1(genre_name.strip().casefold().encode("utf-8")).hexdigest()[:10]


def format_movie_card(
    movie: dict[str, Any],
    *,
    for_caption: bool = False,
    user_rating: int | None = None,
) -> str:
    """Format a movie catalog entry as safe Telegram HTML."""
    limit = MAX_CAPTION_LENGTH if for_caption else MAX_TEXT_LENGTH
    title = escape_html(movie.get("title", "Nomsiz"))
    year = escape_html(movie.get("year", ""))
    code = escape_html(movie.get("code", ""))
    genre = escape_html(movie.get("genre") or "Ko'rsatilmagan")
    language = escape_html(movie.get("language") or "O'zbekcha")
    quality = escape_html(movie.get("quality") or "HD")
    duration = escape_html(movie.get("duration") or "")
    views = int(movie.get("views_count") or 0)
    avg_rating = float(movie.get("avg_rating") or 0.0)
    rating_count = int(movie.get("rating_count") or 0)
    episode_count = int(movie.get("episode_count") or 0)

    lines = [
        f"🎬 <b>{title}</b> ({year})",
        f"🔢 Kod: <code>{code}</code>",
        f"🎭 Janr: {genre}",
        f"🌐 Til: {language}  •  🎞️ Sifat: {quality}",
    ]
    if duration:
        lines.append(f"⏱️ Davomiyligi: {duration}")
    if episode_count > 0 or movie.get("is_series"):
        lines.append(f"📺 Serial: {episode_count} ta qism")

    rating_str = f"⭐ {avg_rating:.1f}/5 ({rating_count} ovoz)" if rating_count else "⭐ Baholanmagan"
    if user_rating is not None:
        rating_str += f"  •  Sizning bahoingiz: {user_rating}⭐"
    lines.append(f"{rating_str}  •  👁️ {views}")

    header = "\n".join(lines)
    raw_desc = escape_html((movie.get("description") or "").strip())
    if not raw_desc:
        return truncate_text(header, limit)

    prefix = f"{header}\n\n📝 "
    remaining = limit - len(prefix)
    if remaining <= 12:
        return truncate_text(header, limit)
    return prefix + truncate_text(raw_desc, remaining)


def build_movie_card_keyboard(
    movie: dict[str, Any],
    *,
    is_fav: bool = False,
    user_rating: int | None = None,
    episodes: list[dict[str, Any]] | None = None,
    bot_username: str | None = None,
) -> InlineKeyboardMarkup:
    movie_id = int(movie["id"])
    rows: list[list[InlineKeyboardButton]] = []

    primary_row: list[InlineKeyboardButton] = []
    if movie.get("video_file_id"):
        primary_row.append(InlineKeyboardButton("▶️ Kinoni ko'rish", callback_data=f"watch:{movie_id}"))
    ep_count = len(episodes) if episodes is not None else int(movie.get("episode_count") or 0)
    if ep_count > 0 or movie.get("is_series"):
        label = f"📺 Qismlar ({ep_count} ta)" if ep_count > 0 else "📺 Qismlar"
        primary_row.append(InlineKeyboardButton(label, callback_data=f"episodes:{movie_id}:0"))
    if primary_row:
        rows.append(primary_row)

    links_row: list[InlineKeyboardButton] = []
    if movie.get("link"):
        links_row.append(InlineKeyboardButton("🔗 Kanalda ochish", url=str(movie["link"])))
    if movie.get("trailer_url"):
        links_row.append(InlineKeyboardButton("🎞️ Treyler", url=str(movie["trailer_url"])))
    if links_row:
        rows.append(links_row)

    fav_label = "✅ Saqlangan" if is_fav else "⭐ Saqlash"
    rate_label = f"🌟 Baholangan ({user_rating}⭐)" if user_rating else "🌟 Baholash"
    rows.append(
        [
            InlineKeyboardButton(fav_label, callback_data=f"fav:{movie_id}"),
            InlineKeyboardButton(rate_label, callback_data=f"rate_menu:{movie_id}"),
        ]
    )

    code = str(movie.get("code") or "")
    share_row: list[InlineKeyboardButton] = [
        InlineKeyboardButton("📤 Do'stlarga ulashish", switch_inline_query=code),
    ]
    if bot_username:
        share_row.append(
            InlineKeyboardButton(
                "🔗 Bot havolasi",
                url=f"https://t.me/{bot_username}?start=movie_{code}",
            )
        )
    rows.append(share_row)
    return InlineKeyboardMarkup(rows)


def build_rating_keyboard(movie_id: int, current_score: int | None = None) -> InlineKeyboardMarkup:
    star_row = [
        InlineKeyboardButton(
            f"{'✅ ' if current_score == score else ''}{score}⭐",
            callback_data=f"rate:{movie_id}:{score}",
        )
        for score in range(1, 6)
    ]
    return InlineKeyboardMarkup(
        [
            star_row,
            [InlineKeyboardButton("⬅️ Kinoga qaytish", callback_data=f"movie:{movie_id}")],
        ]
    )


def build_movie_list_keyboard(
    movies: list[dict[str, Any]],
    *,
    page: int,
    total: int,
    page_size: int = DEFAULT_PAGE_SIZE,
    prefix: str,
    item_callback_prefix: str = "movie",
    extra_top_rows: list[list[InlineKeyboardButton]] | None = None,
    extra_bottom_rows: list[list[InlineKeyboardButton]] | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = list(extra_top_rows or [])
    for movie in movies:
        title = truncate_text(str(movie.get("title") or "Nomsiz"), 34)
        year = movie.get("year", "")
        code = movie.get("code", "")
        ep_count = int(movie.get("episode_count") or 0)
        icon = "📺" if (ep_count > 0 or movie.get("is_series")) else "🎬"
        rows.append(
            [
                InlineKeyboardButton(
                    f"{icon} {title} ({year}) • #{code}",
                    callback_data=f"{item_callback_prefix}:{movie['id']}",
                )
            ]
        )

    total_pages = max(1, ceil(total / max(1, page_size)))
    if total_pages > 1:
        nav_row: list[InlineKeyboardButton] = []
        if page > 0:
            nav_row.append(InlineKeyboardButton("⬅️ Oldingi", callback_data=f"{prefix}:{page - 1}"))
        nav_row.append(InlineKeyboardButton(f"{page + 1}/{total_pages}", callback_data="noop"))
        if page + 1 < total_pages:
            nav_row.append(InlineKeyboardButton("Keyingi ➡️", callback_data=f"{prefix}:{page + 1}"))
        rows.append(nav_row)

    if extra_bottom_rows:
        rows.extend(extra_bottom_rows)
    return InlineKeyboardMarkup(rows)


def build_genres_keyboard(genres: list[tuple[str, int]]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for name, count in genres:
        short_name = truncate_text(name, 20)
        token = genre_callback_token(name)
        pair.append(InlineKeyboardButton(f"🎭 {short_name} ({count})", callback_data=f"genre:{token}:0"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    return InlineKeyboardMarkup(rows)


def build_episodes_keyboard(
    movie_id: int,
    episodes: list[dict[str, Any]],
    *,
    page: int = 0,
    page_size: int = 8,
) -> InlineKeyboardMarkup:
    total = len(episodes)
    total_pages = max(1, ceil(total / max(1, page_size)))
    safe_page = max(0, min(page, total_pages - 1))
    chunk = episodes[safe_page * page_size : (safe_page + 1) * page_size]

    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for ep in chunk:
        season = ep["season"]
        num = ep["episode_number"]
        label = f"📺 {season}-fasl • {num}-qism"
        if ep.get("title"):
            label = f"📺 {season}x{num:02d} {truncate_text(str(ep['title']), 18)}"
        pair.append(InlineKeyboardButton(label, callback_data=f"ep_watch:{ep['id']}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)

    if total_pages > 1:
        nav_row: list[InlineKeyboardButton] = []
        if safe_page > 0:
            nav_row.append(InlineKeyboardButton("⬅️ Oldingi", callback_data=f"episodes:{movie_id}:{safe_page - 1}"))
        nav_row.append(InlineKeyboardButton(f"{safe_page + 1}/{total_pages}", callback_data="noop"))
        if safe_page + 1 < total_pages:
            nav_row.append(InlineKeyboardButton("Keyingi ➡️", callback_data=f"episodes:{movie_id}:{safe_page + 1}"))
        rows.append(nav_row)

    rows.append([InlineKeyboardButton("⬅️ Kinoga qaytish", callback_data=f"movie:{movie_id}")])
    return InlineKeyboardMarkup(rows)


def format_stats_message(stats: dict[str, Any]) -> str:
    lines = [
        "📊 <b>Bot statistikasi</b>",
        "",
        f"👥 Jami foydalanuvchilar: <b>{stats['total_users']}</b>",
        f"🟢 Oxirgi 7 kunda faol: <b>{stats['active_7d']}</b>",
        f"🎬 Jami kinolar: <b>{stats['total_movies']}</b>",
        f"📺 Jami serial qismlari: <b>{stats['total_episodes']}</b>",
        f"👁️ Umumiy ko'rishlar: <b>{stats['total_views']}</b>",
        f"📥 Ochiq buyurtmalar: <b>{stats['open_requests']}</b>",
    ]
    top_movies = stats.get("top_movies") or []
    if top_movies:
        lines.append("")
        lines.append("🔥 <b>Eng ko'p ko'rilganlar:</b>")
        for idx, movie in enumerate(top_movies, start=1):
            lines.append(
                f"{idx}. {escape_html(movie['title'])} (#<code>{escape_html(movie['code'])}</code>) — {movie['views_count']} marta"
            )
    return "\n".join(lines)
