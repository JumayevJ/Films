from __future__ import annotations

import json
import os
import sqlite3
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from kinobot.validators import normalize_link, parse_genres, validate_code, validate_year

UPDATABLE_MOVIE_FIELDS = {
    "code",
    "title",
    "description",
    "genre",
    "year",
    "language",
    "quality",
    "duration",
    "video_file_id",
    "video_media_type",
    "poster_file_id",
    "trailer_url",
    "link",
    "is_series",
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    """SQLite persistence layer for movies, episodes, users, engagement, channels, and settings."""

    def __init__(self, db_path: str | Path = "data/films.db"):
        self.db_path = Path(db_path)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        if str(self.db_path) != ":memory:":
            parent = self.db_path.parent
            if str(parent) and str(parent) != ".":
                os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            if str(self.db_path) != ":memory:":
                conn.execute("PRAGMA journal_mode = WAL")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS movies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    genre TEXT NOT NULL DEFAULT '',
                    year INTEGER NOT NULL,
                    language TEXT NOT NULL DEFAULT 'O''zbekcha',
                    quality TEXT NOT NULL DEFAULT 'HD',
                    duration TEXT NOT NULL DEFAULT '',
                    video_file_id TEXT DEFAULT NULL,
                    video_media_type TEXT NOT NULL DEFAULT 'video',
                    poster_file_id TEXT DEFAULT NULL,
                    trailer_url TEXT DEFAULT NULL,
                    link TEXT DEFAULT NULL,
                    is_series INTEGER NOT NULL DEFAULT 0,
                    views_count INTEGER NOT NULL DEFAULT 0,
                    added_by INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_movies_title ON movies(title);
                CREATE INDEX IF NOT EXISTS idx_movies_views ON movies(views_count DESC);

                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
                    season INTEGER NOT NULL DEFAULT 1,
                    episode_number INTEGER NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    video_file_id TEXT DEFAULT NULL,
                    video_media_type TEXT NOT NULL DEFAULT 'video',
                    link TEXT DEFAULT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(movie_id, season, episode_number)
                );

                CREATE TABLE IF NOT EXISTS users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL DEFAULT '',
                    full_name TEXT NOT NULL DEFAULT '',
                    joined_at TEXT NOT NULL,
                    last_active_at TEXT NOT NULL,
                    is_banned INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS favorites (
                    user_id INTEGER NOT NULL,
                    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, movie_id)
                );

                CREATE TABLE IF NOT EXISTS watch_history (
                    user_id INTEGER NOT NULL,
                    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
                    watched_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, movie_id)
                );

                CREATE TABLE IF NOT EXISTS ratings (
                    user_id INTEGER NOT NULL,
                    movie_id INTEGER NOT NULL REFERENCES movies(id) ON DELETE CASCADE,
                    score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5),
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, movie_id)
                );

                CREATE TABLE IF NOT EXISTS movie_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    query_text TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS required_channels (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    invite_link TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def _next_numeric_code(self, conn: sqlite3.Connection) -> str:
        rows = conn.execute("SELECT code FROM movies").fetchall()
        max_num = 0
        existing = {row["code"].casefold() for row in rows}
        for row in rows:
            if row["code"].isdigit():
                max_num = max(max_num, int(row["code"]))
        candidate = max_num + 1
        while str(candidate).casefold() in existing:
            candidate += 1
        return str(candidate)

    @staticmethod
    def _movie_select_sql(where_clause: str = "", order_clause: str = "m.id DESC") -> str:
        where_sql = f"WHERE {where_clause}" if where_clause else ""
        return f"""
            SELECT
                m.*,
                COALESCE(r.avg_rating, 0.0) AS avg_rating,
                COALESCE(r.rating_count, 0) AS rating_count,
                COALESCE(e.episode_count, 0) AS episode_count
            FROM movies m
            LEFT JOIN (
                SELECT movie_id, ROUND(AVG(score), 2) AS avg_rating, COUNT(*) AS rating_count
                FROM ratings
                GROUP BY movie_id
            ) r ON r.movie_id = m.id
            LEFT JOIN (
                SELECT movie_id, COUNT(*) AS episode_count
                FROM episodes
                GROUP BY movie_id
            ) e ON e.movie_id = m.id
            {where_sql}
            ORDER BY {order_clause}
        """

    @staticmethod
    def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def add_movie(
        self,
        *,
        title: str,
        description: str,
        genre: str,
        year: int | str,
        added_by: int,
        code: str | None = None,
        language: str = "O'zbekcha",
        quality: str = "HD",
        duration: str = "",
        video_file_id: str | None = None,
        video_media_type: str = "video",
        poster_file_id: str | None = None,
        trailer_url: str | None = None,
        link: str | None = None,
        is_series: bool = False,
    ) -> int:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Kino sarlavhasi bo'sh bo'lishi mumkin emas.")
        valid_year = validate_year(year)
        clean_link = normalize_link(link) if link else None
        clean_trailer = normalize_link(trailer_url) if trailer_url else None
        clean_video = video_file_id.strip() if video_file_id else None
        if not clean_video and not clean_link and not is_series:
            raise ValueError("Kino uchun video fayl, havola yoki serial belgisi ko'rsatilishi shart.")

        now = _utc_now_iso()
        with self._connect() as conn:
            resolved_code = validate_code(code) if code is not None else self._next_numeric_code(conn)
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO movies (
                        code, title, description, genre, year, language, quality, duration,
                        video_file_id, video_media_type, poster_file_id, trailer_url, link,
                        is_series, views_count, added_by, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        resolved_code,
                        clean_title,
                        description.strip(),
                        genre.strip(),
                        valid_year,
                        language.strip() or "O'zbekcha",
                        quality.strip() or "HD",
                        duration.strip(),
                        clean_video,
                        video_media_type if video_media_type in {"video", "document"} else "video",
                        poster_file_id.strip() if poster_file_id else None,
                        clean_trailer,
                        clean_link,
                        1 if is_series else 0,
                        added_by,
                        now,
                        now,
                    ),
                )
            except sqlite3.IntegrityError:
                raise ValueError(f"'{resolved_code}' kodi allaqachon mavjud.") from None
            return int(cursor.lastrowid)

    def get_movie_by_id(self, movie_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(self._movie_select_sql("m.id = ?"), (movie_id,)).fetchone()
            return self._row_to_dict(row)

    def get_movie_by_code(self, code: str) -> dict[str, Any] | None:
        cleaned = code.strip()
        if not cleaned:
            return None
        with self._connect() as conn:
            row = conn.execute(self._movie_select_sql("LOWER(m.code) = LOWER(?)"), (cleaned,)).fetchone()
            return self._row_to_dict(row)

    def update_movie(self, movie_id: int, **fields: Any) -> bool:
        updates: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in UPDATABLE_MOVIE_FIELDS:
                raise ValueError(f"Yangilab bo'lmaydigan maydon: {key}")
            if key == "year":
                updates[key] = validate_year(value)
            elif key == "code":
                updates[key] = validate_code(str(value))
            elif key in {"link", "trailer_url"}:
                updates[key] = normalize_link(str(value)) if value else None
            elif key == "is_series":
                updates[key] = 1 if value else 0
            elif isinstance(value, str):
                updates[key] = value.strip()
            else:
                updates[key] = value
        if not updates:
            return False

        updates["updated_at"] = _utc_now_iso()
        assignments = ", ".join(f"{col} = ?" for col in updates)
        params = [*updates.values(), movie_id]
        with self._connect() as conn:
            try:
                cursor = conn.execute(f"UPDATE movies SET {assignments} WHERE id = ?", params)
            except sqlite3.IntegrityError:
                raise ValueError("Kiritilgan kino kodi band.") from None
            return cursor.rowcount > 0

    def delete_movie(self, movie_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM movies WHERE id = ?", (movie_id,))
            return cursor.rowcount > 0

    def increment_views(self, movie_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE movies SET views_count = views_count + 1 WHERE id = ?", (movie_id,))

    def search_movies(self, query: str, limit: int = 8, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        cleaned = query.strip()
        if not cleaned:
            return ([], 0)
        like = f"%{cleaned.casefold()}%"
        where = (
            "(LOWER(m.code) = LOWER(?) OR LOWER(m.title) LIKE ? OR "
            "LOWER(m.description) LIKE ? OR LOWER(m.genre) LIKE ? OR CAST(m.year AS TEXT) LIKE ?)"
        )
        params = (cleaned, like, like, like, like)
        order = (
            "CASE WHEN LOWER(m.code) = LOWER(?) THEN 0 "
            "WHEN LOWER(m.title) LIKE ? THEN 1 ELSE 2 END, m.views_count DESC, m.id DESC"
        )
        with self._connect() as conn:
            total = int(
                conn.execute(f"SELECT COUNT(*) FROM movies m WHERE {where}", params).fetchone()[0]
            )
            rows = conn.execute(
                f"{self._movie_select_sql(where, order)} LIMIT ? OFFSET ?",
                (*params, cleaned, f"{cleaned.casefold()}%", limit, offset),
            ).fetchall()
            return ([dict(row) for row in rows], total)

    def list_movies(
        self,
        *,
        limit: int = 8,
        offset: int = 0,
        genre: str | None = None,
        order_by: str = "newest",
    ) -> tuple[list[dict[str, Any]], int]:
        order_map = {
            "newest": "m.id DESC",
            "views": "m.views_count DESC, m.id DESC",
            "rating": "avg_rating DESC, rating_count DESC, m.views_count DESC",
            "code": "CAST(m.code AS INTEGER) ASC, m.code ASC",
        }
        order_sql = order_map.get(order_by, "m.id DESC")
        where_sql = ""
        params: list[Any] = []
        if genre:
            where_sql = "LOWER(m.genre) LIKE ?"
            params.append(f"%{genre.strip().casefold()}%")

        with self._connect() as conn:
            if genre:
                # Filter exactly by parsed genre tags in Python when multiple genres exist
                rows = conn.execute(self._movie_select_sql(where_sql, order_sql), params).fetchall()
                target = genre.strip().casefold()
                filtered = [
                    dict(row)
                    for row in rows
                    if any(tag.casefold() == target for tag in parse_genres(row["genre"]))
                ]
                return (filtered[offset : offset + limit], len(filtered))

            total = int(conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0])
            rows = conn.execute(
                f"{self._movie_select_sql('', order_sql)} LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            return ([dict(row) for row in rows], total)

    def get_random_movie(self, genre: str | None = None) -> dict[str, Any] | None:
        if genre:
            items, _ = self.list_movies(limit=500, offset=0, genre=genre)
            if not items:
                return None
            with self._connect() as conn:
                ids = [item["id"] for item in items]
                placeholders = ",".join("?" for _ in ids)
                row = conn.execute(
                    f"{self._movie_select_sql(f'm.id IN ({placeholders})', 'RANDOM()')} LIMIT 1",
                    ids,
                ).fetchone()
                return self._row_to_dict(row)

        with self._connect() as conn:
            row = conn.execute(f"{self._movie_select_sql('', 'RANDOM()')} LIMIT 1").fetchone()
            return self._row_to_dict(row)

    def list_genres(self) -> list[tuple[str, int]]:
        counts: Counter[str] = Counter()
        display_names: dict[str, str] = {}
        with self._connect() as conn:
            rows = conn.execute("SELECT genre FROM movies").fetchall()
        for row in rows:
            for tag in parse_genres(row["genre"]):
                key = tag.casefold()
                display_names.setdefault(key, tag)
                counts[key] += 1
        return sorted(
            ((display_names[key], count) for key, count in counts.items()),
            key=lambda item: (-item[1], item[0].casefold()),
        )

    # ------------------ EPISODES ------------------ #
    def add_episode(
        self,
        movie_id: int,
        season: int,
        episode_number: int,
        title: str = "",
        video_file_id: str | None = None,
        video_media_type: str = "video",
        link: str | None = None,
    ) -> int:
        if season < 1 or episode_number < 1:
            raise ValueError("Fasl va qism raqami musbat bo'lishi kerak.")
        clean_link = normalize_link(link) if link else None
        clean_video = video_file_id.strip() if video_file_id else None
        if not clean_video and not clean_link:
            raise ValueError("Qism uchun video fayl yoki havola yuborilishi kerak.")

        with self._connect() as conn:
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO episodes (
                        movie_id, season, episode_number, title, video_file_id,
                        video_media_type, link, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        movie_id,
                        season,
                        episode_number,
                        title.strip(),
                        clean_video,
                        video_media_type if video_media_type in {"video", "document"} else "video",
                        clean_link,
                        _utc_now_iso(),
                    ),
                )
            except sqlite3.IntegrityError:
                raise ValueError(f"{season}-fasl {episode_number}-qism allaqachon mavjud.") from None
            conn.execute("UPDATE movies SET is_series = 1, updated_at = ? WHERE id = ?", (_utc_now_iso(), movie_id))
            return int(cursor.lastrowid)

    def list_episodes(self, movie_id: int, season: int | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if season is not None:
                rows = conn.execute(
                    "SELECT * FROM episodes WHERE movie_id = ? AND season = ? ORDER BY episode_number ASC",
                    (movie_id, season),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM episodes WHERE movie_id = ? ORDER BY season ASC, episode_number ASC",
                    (movie_id,),
                ).fetchall()
            return [dict(row) for row in rows]

    def get_episode(self, episode_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM episodes WHERE id = ?", (episode_id,)).fetchone()
            return self._row_to_dict(row)

    def delete_episode(self, episode_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM episodes WHERE id = ?", (episode_id,))
            return cursor.rowcount > 0

    # ------------------ USERS & ENGAGEMENT ------------------ #
    def upsert_user(self, user_id: int, username: str = "", full_name: str = "") -> bool:
        now = _utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,)).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO users (user_id, username, full_name, joined_at, last_active_at, is_banned)
                    VALUES (?, ?, ?, ?, ?, 0)
                    """,
                    (user_id, username.strip(), full_name.strip(), now, now),
                )
                return True
            conn.execute(
                "UPDATE users SET username = ?, full_name = ?, last_active_at = ? WHERE user_id = ?",
                (username.strip(), full_name.strip(), now, user_id),
            )
            return False

    def list_active_user_ids(self) -> list[int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT user_id FROM users WHERE is_banned = 0 ORDER BY joined_at ASC").fetchall()
            return [int(row["user_id"]) for row in rows]

    def toggle_favorite(self, user_id: int, movie_id: int) -> bool:
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT 1 FROM favorites WHERE user_id = ? AND movie_id = ?",
                (user_id, movie_id),
            ).fetchone()
            if existing is not None:
                conn.execute("DELETE FROM favorites WHERE user_id = ? AND movie_id = ?", (user_id, movie_id))
                return False
            conn.execute(
                "INSERT INTO favorites (user_id, movie_id, created_at) VALUES (?, ?, ?)",
                (user_id, movie_id, _utc_now_iso()),
            )
            return True

    def is_favorite(self, user_id: int, movie_id: int) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM favorites WHERE user_id = ? AND movie_id = ?",
                (user_id, movie_id),
            ).fetchone()
            return row is not None

    def list_favorites(self, user_id: int, limit: int = 8, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        with self._connect() as conn:
            total = int(
                conn.execute("SELECT COUNT(*) FROM favorites WHERE user_id = ?", (user_id,)).fetchone()[0]
            )
            rows = conn.execute(
                """
                SELECT m.*, COALESCE(r.avg_rating, 0.0) AS avg_rating,
                       COALESCE(r.rating_count, 0) AS rating_count,
                       COALESCE(e.episode_count, 0) AS episode_count
                FROM favorites f
                JOIN movies m ON m.id = f.movie_id
                LEFT JOIN (
                    SELECT movie_id, ROUND(AVG(score), 2) AS avg_rating, COUNT(*) AS rating_count
                    FROM ratings GROUP BY movie_id
                ) r ON r.movie_id = m.id
                LEFT JOIN (
                    SELECT movie_id, COUNT(*) AS episode_count
                    FROM episodes GROUP BY movie_id
                ) e ON e.movie_id = m.id
                WHERE f.user_id = ?
                ORDER BY f.created_at DESC
                LIMIT ? OFFSET ?
                """,
                (user_id, limit, offset),
            ).fetchall()
            return ([dict(row) for row in rows], total)

    def record_watch(self, user_id: int, movie_id: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO watch_history (user_id, movie_id, watched_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, movie_id) DO UPDATE SET watched_at = excluded.watched_at
                """,
                (user_id, movie_id, _utc_now_iso()),
            )

    def list_history(self, user_id: int, limit: int = 8, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        with self._connect() as conn:
            total = int(
                conn.execute("SELECT COUNT(*) FROM watch_history WHERE user_id = ?", (user_id,)).fetchone()[0]
            )
            rows = conn.execute(
                """
                SELECT m.*, h.watched_at, COALESCE(r.avg_rating, 0.0) AS avg_rating,
                       COALESCE(r.rating_count, 0) AS rating_count,
                       COALESCE(e.episode_count, 0) AS episode_count
                FROM watch_history h
                JOIN movies m ON m.id = h.movie_id
                LEFT JOIN (
                    SELECT movie_id, ROUND(AVG(score), 2) AS avg_rating, COUNT(*) AS rating_count
                    FROM ratings GROUP BY movie_id
                ) r ON r.movie_id = m.id
                LEFT JOIN (
                    SELECT movie_id, COUNT(*) AS episode_count
                    FROM episodes GROUP BY movie_id
                ) e ON e.movie_id = m.id
                WHERE h.user_id = ?
                ORDER BY h.watched_at DESC
                LIMIT ? OFFSET ?
                """,
                (user_id, limit, offset),
            ).fetchall()
            return ([dict(row) for row in rows], total)

    def set_rating(self, user_id: int, movie_id: int, score: int) -> tuple[float, int]:
        if score < 1 or score > 5:
            raise ValueError("Baho 1 dan 5 gacha bo'lishi kerak.")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO ratings (user_id, movie_id, score, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id, movie_id) DO UPDATE SET
                    score = excluded.score,
                    updated_at = excluded.updated_at
                """,
                (user_id, movie_id, score, _utc_now_iso()),
            )
            row = conn.execute(
                "SELECT ROUND(AVG(score), 2) AS avg_rating, COUNT(*) AS cnt FROM ratings WHERE movie_id = ?",
                (movie_id,),
            ).fetchone()
            return (float(row["avg_rating"] or 0.0), int(row["cnt"] or 0))

    def get_user_rating(self, user_id: int, movie_id: int) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT score FROM ratings WHERE user_id = ? AND movie_id = ?",
                (user_id, movie_id),
            ).fetchone()
            return int(row["score"]) if row is not None else None

    # ------------------ REQUESTS, CHANNELS, SETTINGS, STATS ------------------ #
    def create_request(self, user_id: int, query_text: str) -> int:
        cleaned = query_text.strip()
        if not cleaned:
            raise ValueError("So'rov matni bo'sh bo'lishi mumkin emas.")
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO movie_requests (user_id, query_text, status, created_at) VALUES (?, ?, 'open', ?)",
                (user_id, cleaned[:300], _utc_now_iso()),
            )
            return int(cursor.lastrowid)

    def list_requests(self, status: str = "open", limit: int = 10, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
        with self._connect() as conn:
            total = int(
                conn.execute("SELECT COUNT(*) FROM movie_requests WHERE status = ?", (status,)).fetchone()[0]
            )
            rows = conn.execute(
                """
                SELECT r.*, u.username, u.full_name
                FROM movie_requests r
                LEFT JOIN users u ON u.user_id = r.user_id
                WHERE r.status = ?
                ORDER BY r.id DESC
                LIMIT ? OFFSET ?
                """,
                (status, limit, offset),
            ).fetchall()
            return ([dict(row) for row in rows], total)

    def update_request_status(self, request_id: int, status: str) -> bool:
        if status not in {"open", "fulfilled", "closed"}:
            raise ValueError("Noto'g'ri so'rov holati.")
        with self._connect() as conn:
            cursor = conn.execute("UPDATE movie_requests SET status = ? WHERE id = ?", (status, request_id))
            return cursor.rowcount > 0

    def add_required_channel(self, chat_id: str, title: str, invite_link: str) -> int:
        clean_chat = chat_id.strip()
        if not clean_chat:
            raise ValueError("Kanal ID yoki @username bo'sh bo'lmasligi kerak.")
        clean_link = normalize_link(invite_link)
        clean_title = title.strip() or clean_chat
        with self._connect() as conn:
            try:
                cursor = conn.execute(
                    "INSERT INTO required_channels (chat_id, title, invite_link, created_at) VALUES (?, ?, ?, ?)",
                    (clean_chat, clean_title, clean_link, _utc_now_iso()),
                )
            except sqlite3.IntegrityError:
                raise ValueError("Bu kanal allaqachon ro'yxatda mavjud.") from None
            return int(cursor.lastrowid)

    def remove_required_channel(self, channel_id: int) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM required_channels WHERE id = ?", (channel_id,))
            return cursor.rowcount > 0

    def list_required_channels(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM required_channels ORDER BY id ASC").fetchall()
            return [dict(row) for row in rows]

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row is not None else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def get_stats(self) -> dict[str, Any]:
        cutoff_7d = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(timespec="seconds")
        with self._connect() as conn:
            total_users = int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
            active_7d = int(
                conn.execute("SELECT COUNT(*) FROM users WHERE last_active_at >= ?", (cutoff_7d,)).fetchone()[0]
            )
            total_movies = int(conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0])
            total_episodes = int(conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0])
            total_views = int(conn.execute("SELECT COALESCE(SUM(views_count), 0) FROM movies").fetchone()[0])
            open_requests = int(
                conn.execute("SELECT COUNT(*) FROM movie_requests WHERE status = 'open'").fetchone()[0]
            )
            top_rows = conn.execute(
                "SELECT id, code, title, views_count FROM movies ORDER BY views_count DESC, id DESC LIMIT 5"
            ).fetchall()
        return {
            "total_users": total_users,
            "active_7d": active_7d,
            "total_movies": total_movies,
            "total_episodes": total_episodes,
            "total_views": total_views,
            "open_requests": open_requests,
            "top_movies": [dict(row) for row in top_rows],
        }

    # ------------------ LEGACY JSON MIGRATION ------------------ #
    def migrate_legacy_json(self, movies_json: Path, users_json: Path) -> tuple[int, int]:
        imported_movies = 0
        imported_users = 0

        if movies_json.exists():
            try:
                raw_movies = json.loads(movies_json.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw_movies = []
            if isinstance(raw_movies, list):
                with self._connect() as conn:
                    existing_count = int(conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0])
                if existing_count == 0:
                    for item in raw_movies:
                        if not isinstance(item, dict):
                            continue
                        title = str(item.get("title") or "").strip()
                        if not title:
                            continue
                        raw_link = str(item.get("link") or "").strip()
                        try:
                            normalized_link = normalize_link(raw_link) if raw_link else None
                        except ValueError:
                            normalized_link = None
                        if not normalized_link:
                            continue
                        try:
                            year = validate_year(item.get("year") or 2000)
                        except ValueError:
                            year = 2000
                        raw_code = str(item.get("id") or "").strip()
                        try:
                            code = validate_code(raw_code) if raw_code else None
                        except ValueError:
                            code = None
                        try:
                            self.add_movie(
                                title=title,
                                description=str(item.get("description") or ""),
                                genre=str(item.get("genre") or "Boshqa"),
                                year=year,
                                added_by=int(item.get("added_by") or 0),
                                code=code,
                                link=normalized_link,
                            )
                            imported_movies += 1
                        except (ValueError, TypeError):
                            continue

        if users_json.exists():
            try:
                raw_users = json.loads(users_json.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw_users = []
            if isinstance(raw_users, list):
                now = _utc_now_iso()
                with self._connect() as conn:
                    for uid in raw_users:
                        if isinstance(uid, bool):
                            continue
                        try:
                            parsed_id = int(uid)
                        except (ValueError, TypeError):
                            continue
                        if parsed_id <= 0:
                            continue
                        cursor = conn.execute(
                            """
                            INSERT OR IGNORE INTO users (user_id, username, full_name, joined_at, last_active_at, is_banned)
                            VALUES (?, '', '', ?, ?, 0)
                            """,
                            (parsed_id, now, now),
                        )
                        imported_users += cursor.rowcount

        return (imported_movies, imported_users)
