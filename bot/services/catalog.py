"""Grouping properties by district for the client catalogue."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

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
    """Short, stable id of a district for button data ('Laleli' and 'laleli' are the same)."""
    return hashlib.sha1(normalize_district(name).casefold().encode()).hexdigest()[:8]


def district_title(district: District, lang: str) -> str:
    return district.name or t(lang, "district_other")


async def districts(db: Database, kind: str, *, require_rooms: bool) -> list[District]:
    """Visible properties of one kind, grouped by district and sorted by district name."""
    groups: dict[str, District] = {}
    for prop in await db.list_properties(kind, bookable_only=require_rooms):
        key = district_key(prop.district)
        group = groups.setdefault(key, District(key=key, name=normalize_district(prop.district)))
        group.properties.append(prop)
    return sorted(groups.values(), key=lambda group: (not group.name, group.name.casefold()))


async def known_districts(db: Database) -> list[str]:
    """District names already in use — offered as buttons so admins spell them the same way."""
    names: dict[str, str] = {}
    for prop in await db.list_properties(include_inactive=True):
        name = normalize_district(prop.district)
        if name:
            names.setdefault(name.casefold(), name)
    return sorted(names.values(), key=str.casefold)
