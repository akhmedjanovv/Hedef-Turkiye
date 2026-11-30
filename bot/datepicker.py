"""Inline calendar for choosing dates."""

from __future__ import annotations

import calendar
from datetime import date

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.callbacks import NOOP, CalCB
from bot.i18n import t
from bot.keyboards import nav_row

EMPTY = " "
_MONTHS = calendar.Calendar(firstweekday=0)  # weeks start on Monday


def _shift(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _noop(text: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=NOOP)


def calendar_kb(
    lang: str,
    year: int,
    month: int,
    *,
    min_date: date,
    max_date: date,
    marked: date | None = None,
    back: bool = True,
) -> InlineKeyboardMarkup:
    """Month view. Days outside [min_date, max_date] are shown as '·' and can't be pressed."""
    if (year, month) < (min_date.year, min_date.month):
        year, month = min_date.year, min_date.month
    if (year, month) > (max_date.year, max_date.month):
        year, month = max_date.year, max_date.month

    prev_y, prev_m = _shift(year, month, -1)
    next_y, next_m = _shift(year, month, 1)
    has_prev = (prev_y, prev_m) >= (min_date.year, min_date.month)
    has_next = (next_y, next_m) <= (max_date.year, max_date.month)
    month_name = t(lang, "months").split(",")[month - 1]

    rows = [[
        InlineKeyboardButton(text="◀️", callback_data=CalCB(act="nav", y=prev_y, m=prev_m).pack())
        if has_prev else _noop(EMPTY),
        _noop(f"{month_name} {year}"),
        InlineKeyboardButton(text="▶️", callback_data=CalCB(act="nav", y=next_y, m=next_m).pack())
        if has_next else _noop(EMPTY),
    ]]
    rows.append([_noop(name) for name in t(lang, "weekdays_short").split(",")])

    for week in _MONTHS.monthdayscalendar(year, month):
        row = []
        for day in week:
            if day == 0:
                row.append(_noop(EMPTY))
                continue
            current = date(year, month, day)
            if current == marked:
                row.append(_noop(f"•{day}•"))
            elif current < min_date or current > max_date:
                row.append(_noop("·"))
            else:
                row.append(InlineKeyboardButton(
                    text=str(day), callback_data=CalCB(act="day", y=year, m=month, d=day).pack()
                ))
        rows.append(row)

    rows.append(nav_row(lang, back=back))
    return InlineKeyboardMarkup(inline_keyboard=rows)


def picked_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
