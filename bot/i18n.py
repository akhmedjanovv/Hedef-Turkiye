"""Dictionary-based translations.

Every language lives in ``bot/locales/<code>.py`` as a ``STRINGS`` dict.
Uzbek Latin is generated from Uzbek Cyrillic automatically (see translit.py),
with manual corrections in ``locales/uz_latn.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from bot.constants import LANGS
from bot.locales import en, ru, uz_cyrl, uz_latn
from bot.translit import cyr_to_lat

logger = logging.getLogger(__name__)

# Shown before the user has chosen a language, so it is written in all of them.
CHOOSE_LANG_TEXT = "🇺🇿 Тилни танланг\n🇺🇿 Tilni tanlang\n🇷🇺 Выберите язык\n🇬🇧 Choose a language"

_TABLES: dict[str, dict[str, str]] = {
    "uz_cyrl": dict(uz_cyrl.STRINGS),
    "uz_latn": {**{key: cyr_to_lat(text) for key, text in uz_cyrl.STRINGS.items()}, **uz_latn.OVERRIDES},
    "ru": dict(ru.STRINGS),
    "en": dict(en.STRINGS),
}
assert set(_TABLES) == set(LANGS)

_settings = {"default": "uz_cyrl"}


def set_default_lang(lang: str) -> None:
    if lang in _TABLES:
        _settings["default"] = lang


def default_lang() -> str:
    return _settings["default"]


def normalize_lang(lang: str | None) -> str:
    return lang if lang in _TABLES else _settings["default"]


def table(lang: str) -> Mapping[str, str]:
    return _TABLES[lang]


def t(lang: str | None, key: str, /, **kwargs: object) -> str:
    """Translated text for ``key`` with ``{placeholders}`` filled from kwargs."""
    text = _TABLES[normalize_lang(lang)].get(key)
    if text is None:
        text = _TABLES[_settings["default"]].get(key) or _TABLES["uz_cyrl"].get(key)
        if text is None:
            logger.warning("Missing translation key: %s", key)
            return key
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            logger.exception("Bad placeholders in translation %r", key)
    return text


def texts_of(*keys: str) -> frozenset[str]:
    """All translations of the given keys — used to match reply-keyboard buttons."""
    return frozenset(tbl[key] for tbl in _TABLES.values() for key in keys if key in tbl)


def plural(lang: str | None, n: int, key: str) -> str:
    """'3 nights' / '3 ночи' / '3 кеча' — forms are separated by '|' in the locale files."""
    lang = normalize_lang(lang)
    forms = t(lang, key).split("|")
    if lang == "ru":
        if n % 10 == 1 and n % 100 != 11:
            index = 0
        elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            index = 1
        else:
            index = 2
    elif lang == "en":
        index = 0 if n == 1 else 1
    else:
        index = 0
    return f"{n} {forms[min(index, len(forms) - 1)]}"


def localized(values: Mapping[str, str] | None, lang: str | None) -> str:
    """Pick the best translation of admin-written content ({lang: text})."""
    if not values:
        return ""
    lang = normalize_lang(lang)
    if values.get(lang):
        return values[lang]
    if lang == "uz_latn" and values.get("uz_cyrl"):
        return cyr_to_lat(values["uz_cyrl"])
    if lang == "uz_cyrl" and values.get("uz_latn"):
        return values["uz_latn"]
    for code in (_settings["default"], "uz_cyrl", "ru", "en", "uz_latn"):
        if values.get(code):
            return cyr_to_lat(values[code]) if (lang == "uz_latn" and code == "uz_cyrl") else values[code]
    return next((value for value in values.values() if value), "")
