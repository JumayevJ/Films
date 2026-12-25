from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import urlparse

CODE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
MIN_MOVIE_YEAR = 1888


def validate_year(raw: str | int) -> int:
    """Validate release year within cinema history bounds (1888 .. current year + 2)."""
    max_year = datetime.now().year + 2
    if isinstance(raw, bool):
        raise ValueError(f"Yil {MIN_MOVIE_YEAR} dan {max_year} gacha butun son bo'lishi kerak.")
    text = str(raw).strip()
    if not text.isdigit():
        raise ValueError(f"Yil {MIN_MOVIE_YEAR} dan {max_year} gacha butun son bo'lishi kerak.")
    year = int(text)
    if year < MIN_MOVIE_YEAR or year > max_year:
        raise ValueError(f"Yil {MIN_MOVIE_YEAR} dan {max_year} gacha bo'lishi kerak.")
    return year


def normalize_link(raw: str) -> str:
    """Validate and normalize a Telegram or HTTP(S) movie link."""
    text = raw.strip()
    if not text or any(ch.isspace() for ch in text):
        raise ValueError("Havola bo'sh bo'lmasligi va bo'sh joylarsiz bo'lishi kerak.")

    lowered = text.lower()
    if lowered.startswith("t.me/"):
        text = "https://" + text
    elif lowered.startswith("http://t.me/"):
        text = "https://" + text[len("http://"):]

    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Faqat https://t.me/... yoki http(s):// havolalari qo'llab-quvvatlanadi.")
    if not parsed.netloc or "." not in parsed.netloc:
        raise ValueError("Havolada to'g'ri domen ko'rsatilmagan.")
    if parsed.netloc.lower() in {"t.me", "telegram.me"} and not parsed.path.strip("/"):
        raise ValueError("Telegram kanal yoki post havolasi to'liq ko'rsatilishi kerak.")
    return text


def validate_code(raw: str) -> str:
    """Validate a short movie lookup code (1-20 alphanumeric, underscore, or dash)."""
    code = raw.strip()
    if not CODE_PATTERN.match(code):
        raise ValueError("Kod 1-20 ta harf, raqam, '_' yoki '-' belgilaridan iborat bo'lishi kerak.")
    return code


def validate_non_empty_text(raw: str, field_name: str, max_length: int = 1000) -> str:
    """Validate required text input length and non-emptiness."""
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError(f"{field_name} bo'sh bo'lishi mumkin emas.")
    if len(cleaned) > max_length:
        raise ValueError(f"{field_name} {max_length} belgidan oshmasligi kerak.")
    return cleaned


def parse_genres(raw: str) -> list[str]:
    """Split a genre string on commas/slashes and deduplicate case-insensitively."""
    parts = re.split(r"[,/;|]+", raw)
    seen: set[str] = set()
    genres: list[str] = []
    for part in parts:
        cleaned = part.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key not in seen:
            seen.add(key)
            genres.append(cleaned)
    return genres
