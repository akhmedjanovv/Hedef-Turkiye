"""Interface texts are written in Uzbek Cyrillic; Uzbek Latin is generated from them.

Templates call ``_("Кирим")``; people who chose Latin script see «Kirim».
Names, notes and other data people typed are never changed.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from functools import lru_cache

from bot.translit import cyr_to_lat

SCRIPTS = ("cyrl", "latn")
MONTHS = ("Январ", "Феврал", "Март", "Апрел", "Май", "Июн", "Июл", "Август", "Сентябр", "Октябр", "Ноябр",
          "Декабр")
WEEKDAYS = ("Душанба", "Сешанба", "Чоршанба", "Пайшанба", "Жума", "Шанба", "Якшанба")

Translate = Callable[..., str]


@lru_cache(maxsize=8192)
def _latin(text: str) -> str:
    return cyr_to_lat(text)


def translator(script: str) -> Translate:
    latin = script == "latn"

    def gettext(text: str, /, **values: object) -> str:
        if latin:
            text = _latin(text)
        return text.format(**values) if values else text

    return gettext


def month_label(year: int, month: int, gettext: Translate) -> str:
    return f"{gettext(MONTHS[month - 1])} {year}"


def weekday_label(day: date, gettext: Translate) -> str:
    return gettext(WEEKDAYS[day.weekday()])


def day_label(day: date, gettext: Translate) -> str:
    return f"{day:%d.%m.%Y}, {weekday_label(day, gettext)}"
