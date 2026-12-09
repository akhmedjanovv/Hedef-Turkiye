"""Small helpers: formatting, parsing and validation."""

from __future__ import annotations

import html
import math
import re
from datetime import UTC, date, datetime, timedelta

from bot.constants import TZ
from bot.i18n import t


def esc(value: object) -> str:
    """Escape text for Telegram HTML messages."""
    return html.escape("" if value is None else str(value), quote=False)


def now_local() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    return now_local().date()


_DB_TIME = "%Y-%m-%d %H:%M:%S"  # how SQLite's datetime('now') writes UTC time


def days_ago_utc(days: int) -> str:
    """Start of the Istanbul day ``days - 1`` days ago as a database UTC time: 1 → since midnight today."""
    start = datetime.combine(today() - timedelta(days=days - 1), datetime.min.time(), tzinfo=TZ)
    return start.astimezone(UTC).strftime(_DB_TIME)


def db_time_local(raw: str) -> datetime | None:
    """A UTC time stored by the database → Istanbul time."""
    try:
        return datetime.strptime(raw, _DB_TIME).replace(tzinfo=UTC).astimezone(TZ)
    except (TypeError, ValueError):
        return None


def fmt_date(d: date, lang: str | None, *, weekday: bool = True) -> str:
    text = d.strftime("%d.%m.%Y")
    if weekday:
        text += f" ({t(lang, 'weekdays').split(',')[d.weekday()]})"
    return text


def fmt_money(amount: float | None, currency: str) -> str:
    if amount is None:
        return "—"
    amount = round(float(amount), 2)
    number = f"{int(amount):,}" if amount.is_integer() else f"{amount:,.2f}"
    number = number.replace(",", " ")
    return f"{currency}{number}" if len(currency) == 1 else f"{number} {currency}"


def fmt_number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:.2f}"


def units_needed(guests: int, capacity: int) -> int:
    """How many rooms/beds of this type a group needs."""
    return max(1, math.ceil(guests / max(capacity, 1)))


def truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: max(limit - 1, 0)].rstrip() + "…"


def user_link(user_id: int, name: str) -> str:
    return f'<a href="tg://user?id={user_id}">{esc(name or user_id)}</a>'


_PHONE_JUNK = re.compile(r"[\s\-().]")


def normalize_phone(raw: str | None) -> str | None:
    """Return a cleaned phone number or None if it doesn't look like one."""
    if not raw:
        return None
    value = _PHONE_JUNK.sub("", raw.strip())
    if value.startswith("00"):
        value = "+" + value[2:]
    if not re.fullmatch(r"\+?\d{7,15}", value):
        return None
    if not value.startswith(("+", "0")) and len(value) >= 11:
        value = "+" + value  # Telegram contacts come without the leading "+"
    return value


_TIME_RE = re.compile(r"^\s*([01]?\d|2[0-3])\s*[:.\s-]?\s*([0-5]\d)\s*$")


def parse_time(raw: str | None) -> str | None:
    """'14:30', '14.30', '1430', '9:05' → 'HH:MM'."""
    match = _TIME_RE.match(raw or "")
    if not match:
        return None
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def parse_number(raw: str | None, *, minimum: float, maximum: float, integer: bool = True) -> float | int | None:
    value = re.sub(r"[\s$€₺£]", "", raw or "").replace(",", ".")
    try:
        number = float(value)
    except ValueError:
        return None
    if math.isnan(number) or not minimum <= number <= maximum:
        return None
    if integer:
        return int(number) if number.is_integer() else None
    return round(number, 2)


_COORDS_RE = re.compile(r"(-?\d{1,2}(?:\.\d+)?)\s*[,;\s]\s*(-?\d{1,3}(?:\.\d+)?)")


def parse_coords(raw: str | None) -> tuple[float, float] | None:
    """'41.0094, 28.9561' or a Google Maps link → (lat, lon)."""
    match = _COORDS_RE.search(raw or "")
    if not match:
        return None
    lat, lon = float(match.group(1)), float(match.group(2))
    if -90 <= lat <= 90 and -180 <= lon <= 180:
        return lat, lon
    return None


def split_text(text: str, limit: int = 4000) -> list[str]:
    """Split a long message by lines so each part fits into one Telegram message."""
    chunks: list[str] = []
    current = ""
    for line in text.split("\n"):
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit and current:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks
