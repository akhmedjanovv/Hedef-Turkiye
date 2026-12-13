"""Dates: months, report periods and the period filter used on list pages."""

from __future__ import annotations

import calendar
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta

PRESETS = {"today": "Бугун", "month": "Бу ой", "prev": "Ўтган ой", "year": "Бу йил", "all": "Ҳаммаси"}


def add_months(day: date, months: int) -> date:
    """31 January + 1 month → 28 (29) February: the day is kept when the month has it."""
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def month_start(day: date) -> date:
    return day.replace(day=1)


def month_end(day: date) -> date:
    return add_months(month_start(day), 1) - timedelta(days=1)


def parse_month(raw: str | None, default: date) -> date:
    """'2026-12' → 1 December 2026; anything else → the month of ``default``."""
    try:
        year, month = (int(part) for part in (raw or "").split("-"))
        return date(year, month, 1)
    except ValueError:
        return month_start(default)


@dataclass(frozen=True)
class Period:
    start: date | None
    end: date | None
    preset: str  # one of PRESETS, or 'custom'


def period_from_query(query: Mapping[str, str], today: date, default: str = "month") -> Period:
    """?period=prev, or ?from=2026-01-01&to=2026-03-31 for any dates."""
    raw_from, raw_to = query.get("from", ""), query.get("to", "")
    if raw_from or raw_to:
        start = _parse(raw_from)
        end = _parse(raw_to)
        if start and end and start > end:
            start, end = end, start
        return Period(start, end, "custom")
    preset = query.get("period", default)
    if preset not in PRESETS:
        preset = default
    if preset == "today":
        return Period(today, today, preset)
    if preset == "month":
        return Period(month_start(today), month_end(today), preset)
    if preset == "prev":
        previous = add_months(month_start(today), -1)
        return Period(previous, month_end(previous), preset)
    if preset == "year":
        return Period(date(today.year, 1, 1), date(today.year, 12, 31), preset)
    return Period(None, None, "all")


def _parse(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None
