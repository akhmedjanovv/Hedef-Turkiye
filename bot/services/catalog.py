"""The client catalogue: kinds, districts and «who is it for» groups."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field

from bot.constants import AUDIENCES, DEFAULT_HOSTEL_CHECK_IN, DEFAULT_HOSTEL_CHECK_OUT, KIND_EMOJI
from bot.db import Database, Property
from bot.i18n import t


@dataclass
class District:
    key: str
    name: str
    properties: list[Property] = field(default_factory=list)


def normalize_district(name: str | None) -> str:
    """'  Laleli ' → 'Laleli' (extra spaces removed)."""
    return " ".join((name or "").split())


def district_key(name: str | None) -> str:
    """Short, stable id of a district for button data ('Fatih' and 'fatih' are the same)."""
    return hashlib.sha1(normalize_district(name).casefold().encode()).hexdigest()[:8]


def district_title(district: District, lang: str) -> str:
    return district.name or t(lang, "district_other")


# bot_settings keys of the hostel check-in / check-out times
HOSTEL_TIME_KEYS = {"in": "hostel_check_in", "out": "hostel_check_out"}


async def hostel_times(db: Database) -> tuple[str, str]:
    """('14:00', '12:00'): from when guests check in and until when they check out."""
    check_in = await db.get_setting(HOSTEL_TIME_KEYS["in"]) or DEFAULT_HOSTEL_CHECK_IN
    check_out = await db.get_setting(HOSTEL_TIME_KEYS["out"]) or DEFAULT_HOSTEL_CHECK_OUT
    return check_in, check_out


def kind_title(kind: str, lang: str) -> str:
    """'🛏 Ҳостел', '🏢 Квартира (6–12 ой)'."""
    return f"{KIND_EMOJI.get(kind, '🏠')} {t(lang, f'kinds_{kind}')}"


def audience_title(audience: str, lang: str) -> str:
    return t(lang, f"aud_{audience}")


def audience_list(audiences: Iterable[str], lang: str) -> str:
    chosen = set(audiences)
    return ", ".join(audience_title(audience, lang) for audience in AUDIENCES if audience in chosen)


async def districts(
    db: Database, kind: str, *, require_rooms: bool, configured: Iterable[str] = (), audience: str | None = None
) -> list[District]:
    """Districts with their visible properties of one kind.

    The configured districts always come first, in their order, even without places yet;
    any other district written on a property follows, if it has places.
    With ``audience`` only the places that suit it are counted.
    """
    groups: dict[str, District] = {}
    for name in configured:
        key = district_key(name)
        groups.setdefault(key, District(key=key, name=normalize_district(name)))
    extra: dict[str, District] = {}
    for prop in await db.list_properties(kind, bookable_only=require_rooms):
        if audience is not None and audience not in prop.audience:
            continue
        key = district_key(prop.district)
        group = groups.get(key) or extra.setdefault(key, District(key=key, name=normalize_district(prop.district)))
        group.properties.append(prop)
    return [*groups.values(), *sorted(extra.values(), key=lambda group: (not group.name, group.name.casefold()))]


async def known_districts(db: Database, configured: Iterable[str] = ()) -> list[str]:
    """District names to offer the admin: the configured ones first, then others already in use."""
    names: dict[str, str] = {}
    for name in configured:
        if normalize_district(name):
            names.setdefault(normalize_district(name).casefold(), normalize_district(name))
    used: dict[str, str] = {}
    for prop in await db.list_properties(include_inactive=True):
        name = normalize_district(prop.district)
        if name and name.casefold() not in names:
            used.setdefault(name.casefold(), name)
    return [*names.values(), *sorted(used.values(), key=str.casefold)]
