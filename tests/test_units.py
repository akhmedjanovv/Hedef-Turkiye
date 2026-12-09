"""Unit tests: transliteration, translations, parsing helpers, calendar and availability."""

from __future__ import annotations

import re
import string
from datetime import date, timedelta
from pathlib import Path

import pytest

from bot.callbacks import CalCB
from bot.constants import LANGS
from bot.datepicker import calendar_kb
from bot.i18n import localized, plural, t, table
from bot.translit import cyr_to_lat
from bot.utils import fmt_money, normalize_phone, parse_coords, parse_number, parse_time, split_text, units_needed
from tests.telegram_mock import check_html

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    ("cyrillic", "latin"),
    [
        ("Ўзбекча", "Oʻzbekcha"),
        ("Ассалому алайкум", "Assalomu alaykum"),
        ("Ер юзи", "Yer yuzi"),
        ("Маълумот", "Maʼlumot"),
        ("Ҳостел", "Hostel"),
        ("ШАҲАР", "SHAHAR"),
        ("Ғалаба", "Gʻalaba"),
        ("Тайёр", "Tayyor"),
        ("Сентябр", "Sentyabr"),
        ("Локация", "Lokatsiya"),
        ("Цирк", "Sirk"),
        ("Бронь қилиш", "Bron qilish"),
        ("<b>{name}</b>га", "<b>{name}</b>ga"),
    ],
)
def test_transliteration(cyrillic, latin):
    assert cyr_to_lat(cyrillic) == latin


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_all_languages_have_the_same_keys_and_placeholders():
    base = table("uz_cyrl")
    for lang in LANGS:
        current = table(lang)
        assert set(current) == set(base), f"{lang}: missing {set(base) - set(current)}, extra {set(current) - set(base)}"
        for key, text in base.items():
            assert _placeholders(current[key]) == _placeholders(text), f"{lang}:{key}"


def test_all_translations_are_valid_telegram_html():
    for lang in LANGS:
        for key, text in table(lang).items():
            filled = text.format(**{name: "1" for name in _placeholders(text)})
            check_html(filled)


def test_list_like_translations_have_the_right_length():
    for lang in LANGS:
        assert len(t(lang, "months").split(",")) == 12
        assert len(t(lang, "weekdays").split(",")) == 7
        assert len(t(lang, "weekdays_short").split(",")) == 7


def test_every_translation_key_used_in_code_exists():
    used: set[str] = set()
    pattern = re.compile(r"""\bt\(\s*[^,()]+,\s*["']([a-z0-9_]+)["']""")
    for path in (ROOT / "bot").rglob("*.py"):
        used |= set(pattern.findall(path.read_text(encoding="utf-8")))
    assert used, "the pattern found nothing"
    missing = used - set(table("uz_cyrl"))
    assert not missing, f"keys used in code but missing in locales: {missing}"


def test_plural_forms():
    assert plural("ru", 1, "pl_nights") == "1 ночь"
    assert plural("ru", 3, "pl_nights") == "3 ночи"
    assert plural("ru", 5, "pl_nights") == "5 ночей"
    assert plural("ru", 11, "pl_nights") == "11 ночей"
    assert plural("ru", 22, "pl_nights") == "22 ночи"
    assert plural("en", 1, "pl_people") == "1 person"
    assert plural("en", 2, "pl_people") == "2 people"
    assert plural("uz_cyrl", 4, "pl_nights") == "4 кеча"
    assert plural("uz_latn", 4, "pl_nights") == "4 kecha"


def test_localized_content_falls_back_sensibly():
    values = {"uz_cyrl": "Шинам хона", "ru": "Уютный номер"}
    assert localized(values, "ru") == "Уютный номер"
    assert localized(values, "uz_latn") == "Shinam xona"  # auto-transliterated
    assert localized(values, "en") == "Шинам хона"  # default language
    assert localized({}, "en") == ""


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+998 90 123-45-67", "+998901234567"),
        ("998901234567", "+998901234567"),  # Telegram contacts come without "+"
        ("0090 555 123 45 67", "+905551234567"),
        ("0555 123 45 67", "05551234567"),
        ("(+90) 555.123.45.67", "+905551234567"),
        ("12345", None),
        ("hello", None),
        ("", None),
    ],
)
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("14:30", "14:30"), ("9.05", "09:05"), ("1430", "14:30"), ("930", "09:30"), ("23 59", "23:59"),
     ("24:00", None), ("12:60", None), ("abc", None)],
)
def test_parse_time(raw, expected):
    assert parse_time(raw) == expected


def test_parse_number_and_coords():
    assert parse_number("25", minimum=1, maximum=100) == 25
    assert parse_number("$ 25,5", minimum=1, maximum=100, integer=False) == 25.5
    assert parse_number("2.5", minimum=1, maximum=100) is None  # must be an integer
    assert parse_number("0", minimum=1, maximum=100) is None
    assert parse_number("nan", minimum=0, maximum=100, integer=False) is None
    assert parse_coords("41.0094, 28.9561") == (41.0094, 28.9561)
    assert parse_coords("https://www.google.com/maps/@41.0094,28.9561,17z") == (41.0094, 28.9561)
    assert parse_coords("hello") is None
    assert parse_coords("95, 28") is None


def test_money_units_and_split():
    assert fmt_money(1200, "$") == "$1 200"
    assert fmt_money(12.5, "$") == "$12.50"
    assert fmt_money(150, "TRY") == "150 TRY"
    assert units_needed(3, 2) == 2
    assert units_needed(1, 4) == 1
    chunks = split_text("\n".join(["x" * 100] * 100), limit=1000)
    assert all(len(chunk) <= 1000 for chunk in chunks) and len(chunks) > 1


def test_calendar_only_allows_days_inside_the_range():
    start = date(2026, 3, 10)
    markup = calendar_kb("en", 2026, 3, min_date=start, max_date=start + timedelta(days=30))
    days = [
        CalCB.unpack(button.callback_data).d
        for row in markup.inline_keyboard for button in row
        if button.callback_data and button.callback_data.startswith("cal:day")
    ]
    assert days == list(range(10, 32))
    navs = [b.callback_data for row in markup.inline_keyboard for b in row if (b.callback_data or "").startswith("cal:nav")]
    assert navs == [CalCB(act="nav", y=2026, m=4).pack()]  # no way back into the past


async def test_free_units_are_counted_per_night(db):
    prop = await db.create_property(kind="hostel", name="H")
    room_id = await db.create_room(property_id=prop, name={"en": "Bed"}, capacity=1, quantity=2, price=10)
    room = await db.get_room(room_id)
    d = date(2030, 1, 1)
    common = dict(user_id=1, room_id=room_id, guests=1, units=1, total_price=10, contact_name="A", phone="+1")
    await db.create_booking(check_in=d, check_out=d + timedelta(days=2), comment=None, **common)
    await db.create_booking(check_in=d + timedelta(days=2), check_out=d + timedelta(days=4), comment=None, **common)
    # The two bookings never overlap each other, so one bed is free on every night.
    assert await db.free_units(room, d, d + timedelta(days=4)) == 1
    third = await db.create_booking(check_in=d + timedelta(days=1), check_out=d + timedelta(days=3), comment=None, **common)
    assert await db.free_units(room, d, d + timedelta(days=4)) == 0
    assert await db.free_units(room, d + timedelta(days=4), d + timedelta(days=6)) == 2
    # Cancelled bookings free the bed again.
    assert await db.set_booking_status(third, "cancelled", ("pending", "confirmed"))
    assert await db.free_units(room, d, d + timedelta(days=4)) == 1
    assert not await db.set_booking_status(third, "confirmed", ("pending",))


def test_district_key_ignores_case_and_extra_spaces():
    from bot.services.catalog import district_key, normalize_district

    assert district_key(" Laleli ") == district_key("laleli") != district_key("Aksaray")
    assert normalize_district("  Fatih ,   Laleli ") == "Fatih , Laleli"
    assert len(district_key("Очень длинное название района на кириллице")) == 8


async def test_old_house_type_becomes_apartment(db):
    prop_id = await db.create_property(kind="house", name="Old house")
    await db.migrate()
    assert (await db.get_property(prop_id)).kind == "apartment"
