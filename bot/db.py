"""SQLite storage built on aiosqlite.

Tables: users, properties (hostels/apartments), rooms (bookable room or bed types
of a property), bookings, transfers, transfer_prices, support_links, leads
(«what place, where, for whom» requests clients send from the 🏨 section), tickets
(who of the admins took or answered a client's request), chat_moves (the admin
group's new ID after Telegram turned it into a supergroup), channel_posts (posts read from the
business's Telegram channel and the drafts made from them) and app_settings.

Hostels are rented as whole houses: such a house has one «unit» room (rooms.is_unit) that its
bookings point to, so a house is either free or taken for a night. Apartments are rented for
months: clients send a request for one (a lead with property_id) and the admins confirm it.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import aiosqlite

from bot.constants import (
    ACTIVE_STATUSES,
    AUDIENCES,
    DEFAULT_MIN_NIGHTS,
    HOUSE_AMENITIES,
    PROPERTY_KINDS,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    full_name     TEXT NOT NULL DEFAULT '',
    username      TEXT,
    lang          TEXT,
    phone         TEXT,
    contact_name  TEXT,
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS properties (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL,
    name         TEXT NOT NULL,
    district     TEXT NOT NULL DEFAULT '',
    address      TEXT NOT NULL DEFAULT '',
    description  TEXT NOT NULL DEFAULT '{}',
    photos       TEXT NOT NULL DEFAULT '[]',
    latitude     REAL,
    longitude    REAL,
    is_active    INTEGER NOT NULL DEFAULT 1,
    is_deleted   INTEGER NOT NULL DEFAULT 0,
    sort_order   INTEGER NOT NULL DEFAULT 0,
    audience     TEXT NOT NULL DEFAULT 'student,family,other',
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS rooms (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    property_id  INTEGER NOT NULL REFERENCES properties(id),
    name         TEXT NOT NULL DEFAULT '{}',
    capacity     INTEGER NOT NULL DEFAULT 1,
    quantity     INTEGER NOT NULL DEFAULT 1,
    price        REAL NOT NULL,
    is_active    INTEGER NOT NULL DEFAULT 1,
    is_deleted   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS bookings (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    room_id       INTEGER NOT NULL REFERENCES rooms(id),
    check_in      TEXT NOT NULL,
    check_out     TEXT NOT NULL,
    guests        INTEGER NOT NULL,
    units         INTEGER NOT NULL DEFAULT 1,
    total_price   REAL NOT NULL,
    contact_name  TEXT NOT NULL,
    phone         TEXT NOT NULL,
    comment       TEXT,
    status        TEXT NOT NULL DEFAULT 'pending',
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_bookings_room_dates ON bookings(room_id, check_in, check_out);
CREATE INDEX IF NOT EXISTS idx_bookings_user ON bookings(user_id);

CREATE TABLE IF NOT EXISTS transfers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    direction     TEXT NOT NULL,
    airport       TEXT,
    vehicle       TEXT NOT NULL,
    ride_date     TEXT NOT NULL,
    ride_time     TEXT NOT NULL,
    flight        TEXT,
    passengers    INTEGER NOT NULL,
    address       TEXT NOT NULL DEFAULT '',
    price         REAL,
    contact_name  TEXT NOT NULL,
    phone         TEXT NOT NULL,
    comment       TEXT,
    status        TEXT NOT NULL DEFAULT 'pending',
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_transfers_user ON transfers(user_id);
CREATE INDEX IF NOT EXISTS idx_transfers_date ON transfers(ride_date);

CREATE TABLE IF NOT EXISTS transfer_prices (
    vehicle  TEXT NOT NULL,
    airport  TEXT NOT NULL,
    price    REAL NOT NULL,
    PRIMARY KEY (vehicle, airport)
);

-- Client messages in the admin chats: an admin's «Reply» to one goes back to that client.
CREATE TABLE IF NOT EXISTS support_links (
    chat_id     INTEGER NOT NULL,
    message_id  INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    ticket_id   INTEGER,  -- the request the message belongs to
    header      TEXT,     -- the request's own message (HTML), to show who took or answered it
    PRIMARY KEY (chat_id, message_id)
);

CREATE TABLE IF NOT EXISTS leads (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    district    TEXT NOT NULL DEFAULT '',
    audience    TEXT NOT NULL,
    note        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    check_in    TEXT,  -- hostels: the days the client asked for (ISO dates)
    check_out   TEXT
);
CREATE INDEX IF NOT EXISTS idx_leads_created ON leads(created_at);

-- A client's request as the admins handle it: who took it («🙋 Мен жавоб бераман»)
-- and who answered it. One per lead, price question or new chat with a manager.
CREATE TABLE IF NOT EXISTS tickets (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL,
    lead_id        INTEGER,
    taken_by       INTEGER,
    taken_name     TEXT,
    taken_at       TEXT,
    answered_by    INTEGER,
    answered_name  TEXT,
    answered_at    TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tickets_lead ON tickets(lead_id);

-- Telegram gives a group a new ID when it becomes a supergroup.
CREATE TABLE IF NOT EXISTS chat_moves (
    old_id  INTEGER PRIMARY KEY,
    new_id  INTEGER NOT NULL
);
"""


def _json_dict(raw: str | None) -> dict[str, str]:
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in value.items() if v} if isinstance(value, dict) else {}


def _audience(raw: str | None) -> frozenset[str]:
    values = frozenset(part for part in (raw or "").split(",") if part in AUDIENCES)
    return values or frozenset(AUDIENCES)


def _json_list(raw: str | None) -> list[str]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    return [str(item) for item in value] if isinstance(value, list) else []


def _json_videos(raw: str | None) -> list[dict[str, Any]]:
    try:
        value = json.loads(raw or "[]")
    except ValueError:
        return []
    videos = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and isinstance(item.get("file"), str) and item["file"]:
            poster = str(item.get("poster") or "")
            videos.append({
                "file": item["file"], "poster": poster, "thumb": str(item.get("thumb") or poster),
                "w": int(item.get("w") or 0), "h": int(item.get("h") or 0),
                "dur": float(item.get("dur") or 0), "size": int(item.get("size") or 0),
            })
    return videos


def _amenities(raw: str | None) -> tuple[str, ...]:
    values = set((raw or "").split(","))
    return tuple(item for item in HOUSE_AMENITIES if item in values)


def _iso_date(raw: str | None) -> date | None:
    try:
        return date.fromisoformat(raw) if raw else None
    except ValueError:
        return None


def _now_sql() -> str:
    """UTC now, written the way SQLite's datetime('now') writes it."""
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _col(row: aiosqlite.Row, name: str, default: Any = None) -> Any:
    """A column that only rows of some queries have."""
    return row[name] if name in row.keys() else default  # noqa: SIM118 — «in row» would look at the values


# --------------------------------------------------------------------- models


@dataclass
class User:
    id: int
    full_name: str
    username: str | None
    lang: str | None
    phone: str | None
    contact_name: str | None
    is_active: bool

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> User:
        return cls(
            id=row["id"],
            full_name=row["full_name"],
            username=row["username"],
            lang=row["lang"],
            phone=row["phone"],
            contact_name=row["contact_name"],
            is_active=bool(row["is_active"]),
        )


@dataclass
class Property:
    id: int
    kind: str
    name: str
    district: str
    address: str
    description: dict[str, str]
    photos: list[str]
    latitude: float | None
    longitude: float | None
    is_active: bool
    sort_order: int
    audience: frozenset[str] = frozenset(AUDIENCES)
    # Hostels (whole houses): price per night; apartments: price per month. 0 = not set yet.
    price: float = 0.0
    min_nights: int = DEFAULT_MIN_NIGHTS
    max_guests: int = 0
    bedrooms: int = 0
    beds: int = 0
    bathrooms: int = 0
    area: int = 0
    floor: str = ""
    layout: str = ""  # apartments: «2+1»
    amenities: tuple[str, ...] = ()
    deposit: float = 0.0
    min_months: int = 6
    available_from: date | None = None
    is_rented: bool = False
    check_in_time: str = "14:00"
    check_out_time: str = "12:00"
    thumbs: list[str] = field(default_factory=list)  # smaller copies of ``photos`` for cards, same order
    # Videos kept in Telegram: {"file", "poster", "thumb" (file ids), "w", "h", "dur", "size"}.
    videos: list[dict[str, Any]] = field(default_factory=list)
    updated_at: str | None = None
    source: str = ""  # the channel post it was made from: «Hedef_Turkiye/2778»

    @property
    def has_location(self) -> bool:
        return self.latitude is not None and self.longitude is not None

    @property
    def is_listed(self) -> bool:
        """Shown to clients in the Mini App: active, priced and (apartments) not rented out."""
        return self.is_active and self.price > 0 and not (self.kind == "apartment" and self.is_rented)

    def thumb(self, index: int) -> str:
        return self.thumbs[index] if index < len(self.thumbs) and self.thumbs[index] else self.photos[index]

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> Property:
        return cls(
            id=row["id"],
            kind=row["kind"],
            name=row["name"],
            district=row["district"],
            address=row["address"],
            description=_json_dict(row["description"]),
            photos=_json_list(row["photos"]),
            latitude=row["latitude"],
            longitude=row["longitude"],
            is_active=bool(row["is_active"]),
            sort_order=row["sort_order"],
            audience=_audience(row["audience"]),
            price=float(row["price"] or 0),
            min_nights=row["min_nights"] or DEFAULT_MIN_NIGHTS,
            max_guests=row["max_guests"] or 0,
            bedrooms=row["bedrooms"] or 0,
            beds=row["beds"] or 0,
            bathrooms=row["bathrooms"] or 0,
            area=row["area"] or 0,
            floor=row["floor"] or "",
            layout=row["layout"] or "",
            amenities=_amenities(row["amenities"]),
            deposit=float(row["deposit"] or 0),
            min_months=row["min_months"] or 6,
            available_from=_iso_date(row["available_from"]),
            is_rented=bool(row["is_rented"]),
            check_in_time=row["check_in_time"] or "14:00",
            check_out_time=row["check_out_time"] or "12:00",
            thumbs=_json_list(row["thumbs"]),
            videos=_json_videos(row["videos"]),
            updated_at=row["updated_at"],
            source=row["source"] or "",
        )


@dataclass
class Room:
    id: int
    property_id: int
    name: dict[str, str]
    capacity: int
    quantity: int
    price: float
    is_active: bool

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> Room:
        return cls(
            id=row["id"],
            property_id=row["property_id"],
            name=_json_dict(row["name"]),
            capacity=row["capacity"],
            quantity=row["quantity"],
            price=row["price"],
            is_active=bool(row["is_active"]),
        )


@dataclass
class Booking:
    id: int
    user_id: int
    room_id: int
    check_in: date
    check_out: date
    guests: int
    units: int
    total_price: float
    contact_name: str
    phone: str
    comment: str | None
    status: str
    created_at: str
    property_id: int
    property_name: str
    property_kind: str
    property_district: str
    property_address: str
    room_name: dict[str, str]
    username: str | None = None
    source: str = "bot"  # bot · app (Mini App) · admin (added by an admin) · block (dates closed by an admin)
    arrived_at: str | None = None  # UTC, when an admin marked that the guests came
    left_at: str | None = None  # UTC, when an admin marked that the guests left
    admin_note: str | None = None
    reason: str | None = None  # why it was declined or cancelled, if the admin wrote it
    room_is_unit: bool = False  # a whole-house booking
    updated_at: str | None = None
    property_lat: float | None = None
    property_lon: float | None = None
    check_in_time: str = "14:00"
    check_out_time: str = "12:00"
    user_full_name: str = ""

    @property
    def code(self) -> str:
        return f"B-{self.id}"

    @property
    def from_client(self) -> bool:
        """Sent by a client (not added or closed by an admin), so the client hears about changes."""
        return self.source in ("bot", "app")

    @property
    def is_block(self) -> bool:
        return self.source == "block"

    @property
    def nights(self) -> int:
        return (self.check_out - self.check_in).days

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> Booking:
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            room_id=row["room_id"],
            check_in=date.fromisoformat(row["check_in"]),
            check_out=date.fromisoformat(row["check_out"]),
            guests=row["guests"],
            units=row["units"],
            total_price=row["total_price"],
            contact_name=row["contact_name"],
            phone=row["phone"],
            comment=row["comment"],
            status=row["status"],
            created_at=row["created_at"],
            property_id=row["property_id"],
            property_name=row["property_name"],
            property_kind=row["property_kind"],
            property_district=row["property_district"],
            property_address=row["property_address"],
            room_name=_json_dict(row["room_name"]),
            username=row["username"],
            source=row["source"] or "bot",
            arrived_at=row["arrived_at"],
            left_at=row["left_at"],
            admin_note=row["admin_note"],
            reason=row["reason"],
            room_is_unit=bool(_col(row, "room_is_unit", 0)),
            updated_at=row["updated_at"],
            property_lat=_col(row, "property_lat"),
            property_lon=_col(row, "property_lon"),
            check_in_time=_col(row, "property_check_in_time") or "14:00",
            check_out_time=_col(row, "property_check_out_time") or "12:00",
            user_full_name=_col(row, "user_full_name") or "",
        )


@dataclass
class Transfer:
    id: int
    user_id: int
    direction: str
    airport: str | None
    vehicle: str
    ride_date: date
    ride_time: str
    flight: str | None
    passengers: int
    address: str
    price: float | None
    contact_name: str
    phone: str
    comment: str | None
    status: str
    created_at: str
    username: str | None = None

    @property
    def code(self) -> str:
        return f"T-{self.id}"

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> Transfer:
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            direction=row["direction"],
            airport=row["airport"],
            vehicle=row["vehicle"],
            ride_date=date.fromisoformat(row["ride_date"]),
            ride_time=row["ride_time"],
            flight=row["flight"],
            passengers=row["passengers"],
            address=row["address"],
            price=row["price"],
            contact_name=row["contact_name"],
            phone=row["phone"],
            comment=row["comment"],
            status=row["status"],
            created_at=row["created_at"],
            username=row["username"],
        )


@dataclass
class Ticket:
    """A client's request as the admins handle it. Times are UTC, 'YYYY-MM-DD HH:MM:SS'."""

    id: int
    user_id: int
    lead_id: int | None
    taken_by: int | None
    taken_name: str | None
    taken_at: str | None
    answered_by: int | None
    answered_name: str | None
    answered_at: str | None
    created_at: str

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> Ticket:
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            lead_id=row["lead_id"],
            taken_by=row["taken_by"],
            taken_name=row["taken_name"],
            taken_at=row["taken_at"],
            answered_by=row["answered_by"],
            answered_name=row["answered_name"],
            answered_at=row["answered_at"],
            created_at=row["created_at"],
        )


@dataclass
class Lead:
    """A client's request from the 🏨 section: kind, district, who it is for (and for hostels, the days)."""

    id: int
    user_id: int
    kind: str
    district: str
    audience: str
    note: str | None
    created_at: str  # UTC, 'YYYY-MM-DD HH:MM:SS'
    full_name: str = ""
    username: str | None = None
    check_in: date | None = None
    check_out: date | None = None
    # An apartment request from the Mini App: which apartment, who to call, for how long.
    property_id: int | None = None
    property_name: str = ""
    contact_name: str | None = None
    phone: str | None = None
    months: int | None = None
    status: str = "new"
    source: str = "bot"
    updated_at: str | None = None

    @property
    def code(self) -> str:
        return f"S-{self.id}"

    @classmethod
    def from_row(cls, row: aiosqlite.Row) -> Lead:
        return cls(
            id=row["id"],
            user_id=row["user_id"],
            kind=row["kind"],
            district=row["district"],
            audience=row["audience"],
            note=row["note"],
            created_at=row["created_at"],
            full_name=row["full_name"] or "",
            username=row["username"],
            check_in=date.fromisoformat(row["check_in"]) if row["check_in"] else None,
            check_out=date.fromisoformat(row["check_out"]) if row["check_out"] else None,
            property_id=row["property_id"],
            property_name=_col(row, "property_name") or "",
            contact_name=row["contact_name"],
            phone=row["phone"],
            months=row["months"],
            status=row["status"] or "new",
            source=row["source"] or "bot",
            updated_at=row["updated_at"],
        )


_BOOKING_SELECT = """
SELECT b.*, r.name AS room_name, r.is_unit AS room_is_unit, p.id AS property_id, p.name AS property_name,
       p.kind AS property_kind, p.district AS property_district, p.address AS property_address,
       p.latitude AS property_lat, p.longitude AS property_lon,
       p.check_in_time AS property_check_in_time, p.check_out_time AS property_check_out_time,
       u.username AS username, u.full_name AS user_full_name
FROM bookings b
JOIN rooms r ON r.id = b.room_id
JOIN properties p ON p.id = r.property_id
LEFT JOIN users u ON u.id = b.user_id
"""

_LEAD_SELECT = """
SELECT l.*, u.full_name AS full_name, u.username AS username, p.name AS property_name
FROM leads l
LEFT JOIN users u ON u.id = l.user_id
LEFT JOIN properties p ON p.id = l.property_id
"""

_TRANSFER_SELECT = """
SELECT tr.*, u.username AS username
FROM transfers tr
LEFT JOIN users u ON u.id = tr.user_id
"""

_PROPERTY_FIELDS = {"kind", "name", "district", "address", "description", "photos",
                    "latitude", "longitude", "is_active", "sort_order", "audience",
                    "price", "min_nights", "max_guests", "bedrooms", "beds", "bathrooms", "area", "floor",
                    "layout", "amenities", "deposit", "min_months", "available_from", "is_rented",
                    "check_in_time", "check_out_time", "thumbs", "videos", "source"}
# Columns added after the first version: (table, column, definition).
_ADDED_COLUMNS = (
    ("properties", "price", "REAL NOT NULL DEFAULT 0"),
    ("properties", "min_nights", f"INTEGER NOT NULL DEFAULT {DEFAULT_MIN_NIGHTS}"),
    ("properties", "max_guests", "INTEGER NOT NULL DEFAULT 0"),
    ("properties", "bedrooms", "INTEGER NOT NULL DEFAULT 0"),
    ("properties", "beds", "INTEGER NOT NULL DEFAULT 0"),
    ("properties", "bathrooms", "INTEGER NOT NULL DEFAULT 0"),
    ("properties", "area", "INTEGER NOT NULL DEFAULT 0"),
    ("properties", "floor", "TEXT NOT NULL DEFAULT ''"),
    ("properties", "layout", "TEXT NOT NULL DEFAULT ''"),
    ("properties", "amenities", "TEXT NOT NULL DEFAULT ''"),
    ("properties", "deposit", "REAL NOT NULL DEFAULT 0"),
    ("properties", "min_months", "INTEGER NOT NULL DEFAULT 6"),
    ("properties", "available_from", "TEXT"),
    ("properties", "is_rented", "INTEGER NOT NULL DEFAULT 0"),
    ("properties", "check_in_time", "TEXT NOT NULL DEFAULT '14:00'"),
    ("properties", "check_out_time", "TEXT NOT NULL DEFAULT '12:00'"),
    ("properties", "thumbs", "TEXT NOT NULL DEFAULT '[]'"),
    ("properties", "videos", "TEXT NOT NULL DEFAULT '[]'"),
    ("properties", "updated_at", "TEXT"),
    ("properties", "source", "TEXT NOT NULL DEFAULT ''"),
    ("properties", "shown_at", "TEXT"),
    ("rooms", "is_unit", "INTEGER NOT NULL DEFAULT 0"),
    ("bookings", "source", "TEXT NOT NULL DEFAULT 'bot'"),
    ("bookings", "arrived_at", "TEXT"),
    ("bookings", "left_at", "TEXT"),
    ("bookings", "admin_note", "TEXT"),
    ("bookings", "reason", "TEXT"),
    ("leads", "property_id", "INTEGER"),
    ("leads", "contact_name", "TEXT"),
    ("leads", "phone", "TEXT"),
    ("leads", "months", "INTEGER"),
    ("leads", "status", "TEXT NOT NULL DEFAULT 'new'"),
    ("leads", "source", "TEXT NOT NULL DEFAULT 'bot'"),
    ("leads", "updated_at", "TEXT"),
)
# An active booking of any room of the house ``p`` overlapping the nights [?, ?) (check_out, check_in order).
_HOUSE_TAKEN = (
    "SELECT 1 FROM bookings ob JOIN rooms orr ON orr.id = ob.room_id "
    f"WHERE orr.property_id = p.id AND ob.status IN {ACTIVE_STATUSES} AND ob.check_in < ? AND ob.check_out > ?"
)
_ROOM_FIELDS = {"name", "capacity", "quantity", "price", "is_active"}
_BOOKABLE = (
    "EXISTS (SELECT 1 FROM rooms r WHERE r.property_id = p.id AND r.is_active = 1 AND r.is_deleted = 0)"
)


def _encode(fields: dict[str, Any]) -> dict[str, Any]:
    encoded = {}
    for key, value in fields.items():
        if key in ("description", "name") and isinstance(value, dict):
            value = json.dumps({k: v for k, v in value.items() if v}, ensure_ascii=False)
        elif key in ("photos", "thumbs", "videos"):
            value = json.dumps(list(value), ensure_ascii=False)
        elif key == "amenities":
            value = ",".join(item for item in HOUSE_AMENITIES if item in set(value))
        elif isinstance(value, date):
            value = value.isoformat()
        elif key == "audience":
            value = ",".join(item for item in AUDIENCES if item in value)
        elif isinstance(value, bool):
            value = int(value)
        encoded[key] = value
    return encoded


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn: aiosqlite.Connection | None = None
        # Serialises "check availability → create booking" so two guests can't
        # take the last bed at the same moment.
        self.booking_lock = asyncio.Lock()

    # ----------------------------------------------------------- connection

    async def connect(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            await self._conn.execute("PRAGMA journal_mode = WAL")
        await self._conn.executescript(SCHEMA)
        await self._conn.commit()
        await self.migrate()

    async def migrate(self) -> None:
        """Bring data written by older versions of the bot up to date."""
        columns = {row["name"] for row in await self._all("PRAGMA table_info(properties)")}
        if "audience" not in columns:  # added in the version with «who is it for»
            await self._write(
                "ALTER TABLE properties ADD COLUMN audience TEXT NOT NULL DEFAULT 'student,family,other'"
            )
        # The separate «house» type was merged into apartments.
        await self._write(f"UPDATE properties SET kind = 'apartment' WHERE kind NOT IN {PROPERTY_KINDS}")
        # Requests show who took and who answered them (added with the tickets table).
        link_columns = {row["name"] for row in await self._all("PRAGMA table_info(support_links)")}
        for column, definition in (("ticket_id", "INTEGER"), ("header", "TEXT")):
            if column not in link_columns:
                await self._write(f"ALTER TABLE support_links ADD COLUMN {column} {definition}")
        await self._write("CREATE INDEX IF NOT EXISTS idx_support_ticket ON support_links(ticket_id)")
        # Hostel requests carry the check-in and check-out days.
        lead_columns = {row["name"] for row in await self._all("PRAGMA table_info(leads)")}
        for column in ("check_in", "check_out"):
            if column not in lead_columns:
                await self._write(f"ALTER TABLE leads ADD COLUMN {column} TEXT")
        # Whole-house stays, apartment listings and the Mini App.
        existing: dict[str, set[str]] = {}
        for table, column, definition in _ADDED_COLUMNS:
            if table not in existing:
                existing[table] = {row["name"] for row in await self._all(f"PRAGMA table_info({table})")}
            if column not in existing[table]:
                await self._write(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                existing[table].add(column)
        await self._write("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        # Copies of an order's message in the admin chats, so a change made anywhere shows on all of them.
        await self._write(
            "CREATE TABLE IF NOT EXISTS order_messages (kind TEXT NOT NULL, order_id INTEGER NOT NULL, "
            "chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, PRIMARY KEY (kind, order_id, chat_id, message_id))"
        )
        # Posts read from the business's Telegram channel; «place» is the same for one place posted again.
        await self._write(
            "CREATE TABLE IF NOT EXISTS channel_posts (channel TEXT NOT NULL, post_id INTEGER NOT NULL, "
            "posted_at TEXT, place TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL DEFAULT '', state TEXT NOT NULL, "
            "property_id INTEGER, price REAL NOT NULL DEFAULT 0, digest TEXT NOT NULL DEFAULT '', "
            "note TEXT NOT NULL DEFAULT '', seen_at TEXT NOT NULL DEFAULT (datetime('now')), "
            "PRIMARY KEY (channel, post_id))"
        )
        await self._write("CREATE INDEX IF NOT EXISTS idx_channel_place ON channel_posts(channel, place)")
        await self._write("CREATE INDEX IF NOT EXISTS idx_channel_property ON channel_posts(property_id)")
        await self._write("CREATE INDEX IF NOT EXISTS idx_bookings_dates ON bookings(check_in, check_out)")
        await self._write("CREATE INDEX IF NOT EXISTS idx_leads_user ON leads(user_id)")

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected")
        return self._conn

    async def _one(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Row | None:
        async with self.conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def _all(self, sql: str, params: Sequence[Any] = ()) -> list[aiosqlite.Row]:
        async with self.conn.execute(sql, params) as cursor:
            return list(await cursor.fetchall())

    async def _write(self, sql: str, params: Sequence[Any] = ()) -> tuple[int, int]:
        """Execute a statement and commit. Returns (lastrowid, rowcount)."""
        async with self.conn.execute(sql, params) as cursor:
            result = (cursor.lastrowid or 0, cursor.rowcount)
        await self.conn.commit()
        return result

    async def _update(self, table: str, row_id: int, fields: dict[str, Any]) -> None:
        if not fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in fields)
        await self._write(f"UPDATE {table} SET {assignments} WHERE id = ?", (*fields.values(), row_id))

    # ---------------------------------------------------------------- users

    async def upsert_user(self, user_id: int, full_name: str, username: str | None) -> User:
        await self._write(
            """
            INSERT INTO users (id, full_name, username) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET full_name = excluded.full_name, username = excluded.username,
                                          is_active = 1, last_seen = datetime('now')
            """,
            (user_id, full_name or "", username),
        )
        user = await self.get_user(user_id)
        assert user is not None
        return user

    async def ensure_user(self, user_id: int, full_name: str, username: str | None) -> None:
        """The Mini App's user: keep the name fresh, but don't touch «blocked the bot» (is_active)."""
        await self._write(
            """
            INSERT INTO users (id, full_name, username) VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET full_name = excluded.full_name, username = excluded.username,
                                          last_seen = datetime('now')
            """,
            (user_id, full_name or "", username),
        )

    async def get_user(self, user_id: int) -> User | None:
        row = await self._one("SELECT * FROM users WHERE id = ?", (user_id,))
        return User.from_row(row) if row else None

    async def set_user_lang(self, user_id: int, lang: str) -> None:
        await self._write(
            "INSERT INTO users (id, lang) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET lang = excluded.lang",
            (user_id, lang),
        )

    async def set_user_contact(self, user_id: int, contact_name: str | None, phone: str | None) -> None:
        await self._write(
            "UPDATE users SET contact_name = COALESCE(?, contact_name), phone = COALESCE(?, phone) WHERE id = ?",
            (contact_name, phone, user_id),
        )

    async def set_user_active(self, user_id: int, active: bool) -> None:
        await self._write("UPDATE users SET is_active = ? WHERE id = ?", (int(active), user_id))

    async def count_users(self, since_utc: str | None = None) -> int:
        if since_utc:
            row = await self._one("SELECT COUNT(*) FROM users WHERE created_at >= ?", (since_utc,))
        else:
            row = await self._one("SELECT COUNT(*) FROM users")
        return row[0] if row else 0

    async def active_user_ids(self) -> list[int]:
        rows = await self._all("SELECT id FROM users WHERE is_active = 1 ORDER BY id")
        return [row["id"] for row in rows]

    # ----------------------------------------------------------- properties

    async def list_properties(
        self, kind: str | None = None, *, bookable_only: bool = False, include_inactive: bool = False
    ) -> list[Property]:
        sql = "SELECT * FROM properties p WHERE p.is_deleted = 0"
        params: list[Any] = []
        if not include_inactive:
            sql += " AND p.is_active = 1"
        if kind:
            sql += " AND p.kind = ?"
            params.append(kind)
        if bookable_only:
            sql += f" AND {_BOOKABLE}"
        sql += " ORDER BY p.sort_order, p.id"
        return [Property.from_row(row) for row in await self._all(sql, params)]

    async def bookable_kind_counts(self) -> dict[str, int]:
        """{kind: number of active properties with at least one active room}, in display order."""
        rows = await self._all(
            f"SELECT p.kind, COUNT(*) AS n FROM properties p "
            f"WHERE p.is_deleted = 0 AND p.is_active = 1 AND {_BOOKABLE} GROUP BY p.kind"
        )
        counts = {row["kind"]: row["n"] for row in rows}
        return {kind: counts[kind] for kind in PROPERTY_KINDS if kind in counts}

    async def has_any_property(self) -> bool:
        """True if a property was ever created (deleted ones included)."""
        return await self._one("SELECT 1 FROM properties LIMIT 1") is not None

    async def get_property(self, property_id: int) -> Property | None:
        row = await self._one("SELECT * FROM properties WHERE id = ? AND is_deleted = 0", (property_id,))
        return Property.from_row(row) if row else None

    async def create_property(
        self,
        *,
        kind: str,
        name: str,
        district: str = "",
        address: str = "",
        description: dict[str, str] | None = None,
        photos: Iterable[str] = (),
        latitude: float | None = None,
        longitude: float | None = None,
        is_active: bool = True,
        sort_order: int = 0,
    ) -> int:
        fields = _encode({
            "kind": kind, "name": name, "district": district, "address": address,
            "description": description or {}, "photos": list(photos), "latitude": latitude,
            "longitude": longitude, "is_active": is_active, "sort_order": sort_order,
        })
        columns = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        row_id, _ = await self._write(f"INSERT INTO properties ({columns}) VALUES ({marks})", tuple(fields.values()))
        return row_id

    async def update_property(self, property_id: int, **fields: Any) -> None:
        unknown = set(fields) - _PROPERTY_FIELDS
        if unknown:
            raise ValueError(f"Unknown property fields: {unknown}")
        encoded = _encode(fields)
        if encoded:
            encoded["updated_at"] = _now_sql()
        await self._update("properties", property_id, encoded)
        if encoded.get("is_active"):  # the first time clients could see it
            await self._write("UPDATE properties SET shown_at = COALESCE(shown_at, ?) WHERE id = ?",
                              (_now_sql(), property_id))

    async def delete_property(self, property_id: int) -> None:
        await self._write("UPDATE properties SET is_deleted = 1, is_active = 0 WHERE id = ?", (property_id,))

    # ---------------------------------------------------------------- rooms

    async def list_rooms(self, property_id: int, *, include_inactive: bool = False) -> list[Room]:
        """Room and bed types of a property (not the «unit» of a whole house)."""
        sql = "SELECT * FROM rooms WHERE property_id = ? AND is_deleted = 0 AND is_unit = 0"
        if not include_inactive:
            sql += " AND is_active = 1"
        sql += " ORDER BY price, id"
        return [Room.from_row(row) for row in await self._all(sql, (property_id,))]

    async def get_room(self, room_id: int) -> Room | None:
        row = await self._one(
            "SELECT r.* FROM rooms r JOIN properties p ON p.id = r.property_id "
            "WHERE r.id = ? AND r.is_deleted = 0 AND p.is_deleted = 0",
            (room_id,),
        )
        return Room.from_row(row) if row else None

    async def create_room(
        self, *, property_id: int, name: dict[str, str], capacity: int, quantity: int, price: float,
        is_active: bool = True,
    ) -> int:
        fields = _encode({
            "property_id": property_id, "name": name, "capacity": capacity,
            "quantity": quantity, "price": price, "is_active": is_active,
        })
        columns = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        row_id, _ = await self._write(f"INSERT INTO rooms ({columns}) VALUES ({marks})", tuple(fields.values()))
        return row_id

    async def update_room(self, room_id: int, **fields: Any) -> None:
        unknown = set(fields) - _ROOM_FIELDS
        if unknown:
            raise ValueError(f"Unknown room fields: {unknown}")
        await self._update("rooms", room_id, _encode(fields))

    async def delete_room(self, room_id: int) -> None:
        await self._write("UPDATE rooms SET is_deleted = 1, is_active = 0 WHERE id = ?", (room_id,))

    # ------------------------------------------------------------- bookings

    async def booked_units_per_night(self, room_id: int, start: date, end: date) -> dict[date, int]:
        """How many units of a room are taken on each night in [start, end)."""
        rows = await self._all(
            "SELECT check_in, check_out, units FROM bookings "
            f"WHERE room_id = ? AND status IN {ACTIVE_STATUSES} AND check_in < ? AND check_out > ?",
            (room_id, end.isoformat(), start.isoformat()),
        )
        per_night: dict[date, int] = {}
        for row in rows:
            night = max(date.fromisoformat(row["check_in"]), start)
            last = min(date.fromisoformat(row["check_out"]), end)
            while night < last:
                per_night[night] = per_night.get(night, 0) + row["units"]
                night += timedelta(days=1)
        return per_night

    async def free_units(self, room: Room, start: date, end: date) -> int:
        busiest = max((await self.booked_units_per_night(room.id, start, end)).values(), default=0)
        return max(room.quantity - busiest, 0)

    async def create_booking(
        self, *, user_id: int, room_id: int, check_in: date, check_out: date, guests: int, units: int,
        total_price: float, contact_name: str, phone: str, comment: str | None,
    ) -> int:
        row_id, _ = await self._write(
            """
            INSERT INTO bookings (user_id, room_id, check_in, check_out, guests, units, total_price,
                                  contact_name, phone, comment)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, room_id, check_in.isoformat(), check_out.isoformat(), guests, units, total_price,
             contact_name, phone, comment),
        )
        return row_id

    async def get_booking(self, booking_id: int) -> Booking | None:
        row = await self._one(_BOOKING_SELECT + " WHERE b.id = ?", (booking_id,))
        return Booking.from_row(row) if row else None

    async def list_bookings(
        self, *, user_id: int | None = None, status: str | None = None, limit: int = 20
    ) -> list[Booking]:
        conditions, params = [], []
        if user_id is not None:
            conditions.append("b.user_id = ?")
            params.append(user_id)
        if status is not None:
            conditions.append("b.status = ?")
            params.append(status)
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = await self._all(_BOOKING_SELECT + where + " ORDER BY b.id DESC LIMIT ?", (*params, limit))
        return [Booking.from_row(row) for row in rows]

    async def bookings_between(self, start: date, end: date) -> list[Booking]:
        """Active bookings that check in or check out between start and end (inclusive)."""
        rows = await self._all(
            _BOOKING_SELECT
            + f" WHERE b.status IN {ACTIVE_STATUSES} AND ((b.check_in BETWEEN ? AND ?) OR (b.check_out BETWEEN ? AND ?))"
            " ORDER BY b.check_in, b.id",
            (start.isoformat(), end.isoformat(), start.isoformat(), end.isoformat()),
        )
        return [Booking.from_row(row) for row in rows]

    async def upcoming_stays(self, user_id: int, today: date, limit: int = 3) -> list[Booking]:
        rows = await self._all(
            _BOOKING_SELECT + f" WHERE b.user_id = ? AND b.status IN {ACTIVE_STATUSES} AND b.check_out >= ?"
            " ORDER BY b.check_in LIMIT ?",
            (user_id, today.isoformat(), limit),
        )
        return [Booking.from_row(row) for row in rows]

    async def set_booking_status(self, booking_id: int, status: str, allowed_from: Sequence[str]) -> bool:
        """Change the status only if the current one is in ``allowed_from``. Returns True if changed."""
        marks = ", ".join("?" for _ in allowed_from)
        _, changed = await self._write(
            f"UPDATE bookings SET status = ?, updated_at = datetime('now') WHERE id = ? AND status IN ({marks})",
            (status, booking_id, *allowed_from),
        )
        return changed > 0

    # ------------------------------------------------------- whole houses (hostels)

    async def house_unit(self, property_id: int) -> int | None:
        """The room that bookings of a whole house point to."""
        row = await self._one(
            "SELECT id FROM rooms WHERE property_id = ? AND is_unit = 1 AND is_deleted = 0 ORDER BY id LIMIT 1",
            (property_id,),
        )
        return row["id"] if row else None

    async def sync_house_unit(self, prop: Property) -> int:
        """Create or update the unit room of a house from the house's price and capacity."""
        fields = {"capacity": max(prop.max_guests, 1), "quantity": 1, "price": prop.price, "is_active": 1}
        unit = await self.house_unit(prop.id)
        if unit is not None:
            await self._update("rooms", unit, fields)
            return unit
        unit, _ = await self._write(
            "INSERT INTO rooms (property_id, name, capacity, quantity, price, is_active, is_unit) "
            "VALUES (?, '{}', ?, 1, ?, 1, 1)",
            (prop.id, fields["capacity"], prop.price),
        )
        return unit

    async def list_houses(self, *, include_inactive: bool = False) -> list[Property]:
        return await self.list_properties("hostel", include_inactive=include_inactive)

    async def free_houses(
        self, *, check_in: date, check_out: date, guests: int, district: str | None = None,
        audience: str | None = None,
    ) -> list[Property]:
        """Listed houses that are free on every night of [check_in, check_out) and fit the request."""
        nights = (check_out - check_in).days
        sql = (
            "SELECT p.* FROM properties p WHERE p.is_deleted = 0 AND p.is_active = 1 AND p.kind = 'hostel' "
            "AND p.price > 0 AND p.min_nights <= ? AND (p.max_guests = 0 OR p.max_guests >= ?) "
            f"AND NOT EXISTS ({_HOUSE_TAKEN})"
        )
        params: list[Any] = [nights, guests, check_out.isoformat(), check_in.isoformat()]
        if district:
            sql += " AND p.district = ?"
            params.append(district)
        sql += " ORDER BY p.price, p.sort_order, p.id"
        houses = [Property.from_row(row) for row in await self._all(sql, params)]
        return [house for house in houses if audience is None or audience in house.audience]

    async def house_bookings(self, property_id: int, start: date, end: date) -> list[Booking]:
        """Active bookings (blocks included) of a house that overlap [start, end), by check-in."""
        rows = await self._all(
            _BOOKING_SELECT + f" WHERE p.id = ? AND b.status IN {ACTIVE_STATUSES} AND b.check_in < ? "
            "AND b.check_out > ? ORDER BY b.check_in, b.id",
            (property_id, end.isoformat(), start.isoformat()),
        )
        return [Booking.from_row(row) for row in rows]

    async def house_is_free(self, property_id: int, check_in: date, check_out: date,
                            *, except_booking: int | None = None) -> bool:
        sql = (
            "SELECT 1 FROM bookings b JOIN rooms r ON r.id = b.room_id "
            f"WHERE r.property_id = ? AND b.status IN {ACTIVE_STATUSES} AND b.check_in < ? AND b.check_out > ?"
        )
        params: list[Any] = [property_id, check_out.isoformat(), check_in.isoformat()]
        if except_booking is not None:
            sql += " AND b.id != ?"
            params.append(except_booking)
        return await self._one(sql + " LIMIT 1", params) is None

    async def book_house(
        self, *, property_id: int, user_id: int, check_in: date, check_out: date, guests: int,
        total_price: float, contact_name: str, phone: str, comment: str | None, status: str = "pending",
        source: str = "app", admin_note: str | None = None,
    ) -> int | None:
        """Book a whole house if it is free on all those nights. One statement, so two clients
        (or two servers) can never take the same nights. Returns the booking id, or None if taken."""
        unit = await self.house_unit(property_id)
        if unit is None:
            return None
        booking_id, inserted = await self._write(
            "INSERT INTO bookings (user_id, room_id, check_in, check_out, guests, units, total_price, "
            "contact_name, phone, comment, status, source, admin_note) "
            "SELECT ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ? WHERE NOT EXISTS ("
            "SELECT 1 FROM bookings b JOIN rooms r ON r.id = b.room_id "
            f"WHERE r.property_id = ? AND b.status IN {ACTIVE_STATUSES} AND b.check_in < ? AND b.check_out > ?)",
            (user_id, unit, check_in.isoformat(), check_out.isoformat(), guests, total_price, contact_name,
             phone, comment, status, source, admin_note, property_id, check_out.isoformat(), check_in.isoformat()),
        )
        return booking_id if inserted else None

    async def move_booking(self, booking: Booking, check_in: date, check_out: date, total_price: float) -> bool:
        """New dates for an active booking, if the house is free then (the booking's own nights don't count)."""
        _, changed = await self._write(
            "UPDATE bookings SET check_in = ?, check_out = ?, total_price = ?, updated_at = datetime('now') "
            f"WHERE id = ? AND status IN {ACTIVE_STATUSES} AND NOT EXISTS ("
            "SELECT 1 FROM bookings b JOIN rooms r ON r.id = b.room_id "
            f"WHERE r.property_id = ? AND b.id != ? AND b.status IN {ACTIVE_STATUSES} "
            "AND b.check_in < ? AND b.check_out > ?)",
            (check_in.isoformat(), check_out.isoformat(), total_price, booking.id, booking.property_id, booking.id,
             check_out.isoformat(), check_in.isoformat()),
        )
        return changed > 0

    async def mark_arrived(self, booking_id: int) -> bool:
        """The guests came: only a confirmed booking, once."""
        _, changed = await self._write(
            "UPDATE bookings SET arrived_at = datetime('now'), updated_at = datetime('now') "
            "WHERE id = ? AND status = 'confirmed' AND arrived_at IS NULL AND source != 'block'",
            (booking_id,),
        )
        return changed > 0

    async def mark_left(self, booking_id: int, day: date) -> bool:
        """The guests left on ``day``: the booking is completed, and if they left early the house is free
        again from that day (the last night is moved back, keeping at least one night)."""
        booking = await self.get_booking(booking_id)
        if booking is None or booking.status != "confirmed" or booking.left_at or booking.is_block:
            return False
        check_out = booking.check_out
        if day < check_out:
            check_out = max(day, booking.check_in + timedelta(days=1))
        _, changed = await self._write(
            "UPDATE bookings SET status = 'completed', left_at = datetime('now'), check_out = ?, "
            "arrived_at = COALESCE(arrived_at, datetime('now')), updated_at = datetime('now') "
            "WHERE id = ? AND status = 'confirmed' AND left_at IS NULL",
            (check_out.isoformat(), booking_id),
        )
        return changed > 0

    async def set_booking_fields(self, booking_id: int, **fields: Any) -> None:
        allowed = {"admin_note", "reason", "contact_name", "phone", "guests", "total_price", "comment"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Unknown booking fields: {unknown}")
        if fields:
            fields["updated_at"] = _now_sql()
            await self._update("bookings", booking_id, fields)

    async def stays_between(self, start: date, end: date, *, property_id: int | None = None) -> list[Booking]:
        """Active and completed whole-house bookings that touch [start, end] (blocks included)."""
        sql = (
            _BOOKING_SELECT + " WHERE r.is_unit = 1 AND b.status IN ('pending', 'confirmed', 'completed') "
            "AND b.check_in <= ? AND b.check_out >= ?"
        )
        params: list[Any] = [end.isoformat(), start.isoformat()]
        if property_id is not None:
            sql += " AND p.id = ?"
            params.append(property_id)
        rows = await self._all(sql + " ORDER BY b.check_in, b.id", params)
        return [Booking.from_row(row) for row in rows]

    async def house_booking_list(
        self, *, statuses: Sequence[str], start: date | None = None, end: date | None = None,
        property_id: int | None = None, limit: int = 100, newest_first: bool = False,
    ) -> list[Booking]:
        """Whole-house bookings by status, optionally those that overlap [start, end)."""
        marks = ", ".join("?" for _ in statuses)
        sql = _BOOKING_SELECT + f" WHERE r.is_unit = 1 AND b.status IN ({marks})"
        params: list[Any] = list(statuses)
        if start is not None:
            sql += " AND b.check_out > ?"
            params.append(start.isoformat())
        if end is not None:
            sql += " AND b.check_in < ?"
            params.append(end.isoformat())
        if property_id is not None:
            sql += " AND p.id = ?"
            params.append(property_id)
        order = "b.id DESC" if newest_first else "b.check_in, b.id"
        rows = await self._all(sql + f" ORDER BY {order} LIMIT ?", (*params, limit))
        return [Booking.from_row(row) for row in rows]

    async def count_user_pending(self, user_id: int) -> int:
        row = await self._one(
            "SELECT COUNT(*) FROM bookings WHERE user_id = ? AND status = 'pending' AND source = 'app'", (user_id,)
        )
        return row[0] if row else 0

    async def property_has_future_stays(self, property_id: int, day: date) -> bool:
        row = await self._one(
            "SELECT 1 FROM bookings b JOIN rooms r ON r.id = b.room_id WHERE r.property_id = ? "
            f"AND b.status IN {ACTIVE_STATUSES} AND b.check_out > ? AND b.source != 'block' LIMIT 1",
            (property_id, day.isoformat()),
        )
        return row is not None

    # ------------------------------------------------------------ transfers

    async def create_transfer(
        self, *, user_id: int, direction: str, airport: str | None, vehicle: str, ride_date: date,
        ride_time: str, flight: str | None, passengers: int, address: str, price: float | None,
        contact_name: str, phone: str, comment: str | None,
    ) -> int:
        row_id, _ = await self._write(
            """
            INSERT INTO transfers (user_id, direction, airport, vehicle, ride_date, ride_time, flight,
                                   passengers, address, price, contact_name, phone, comment)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, direction, airport, vehicle, ride_date.isoformat(), ride_time, flight, passengers,
             address, price, contact_name, phone, comment),
        )
        return row_id

    async def get_transfer(self, transfer_id: int) -> Transfer | None:
        row = await self._one(_TRANSFER_SELECT + " WHERE tr.id = ?", (transfer_id,))
        return Transfer.from_row(row) if row else None

    async def list_transfers(
        self, *, user_id: int | None = None, status: str | None = None, limit: int = 20
    ) -> list[Transfer]:
        conditions, params = [], []
        if user_id is not None:
            conditions.append("tr.user_id = ?")
            params.append(user_id)
        if status is not None:
            conditions.append("tr.status = ?")
            params.append(status)
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = await self._all(_TRANSFER_SELECT + where + " ORDER BY tr.id DESC LIMIT ?", (*params, limit))
        return [Transfer.from_row(row) for row in rows]

    async def transfers_between(self, start: date, end: date) -> list[Transfer]:
        rows = await self._all(
            _TRANSFER_SELECT + f" WHERE tr.status IN {ACTIVE_STATUSES} AND tr.ride_date BETWEEN ? AND ?"
            " ORDER BY tr.ride_date, tr.ride_time",
            (start.isoformat(), end.isoformat()),
        )
        return [Transfer.from_row(row) for row in rows]

    async def set_transfer_status(self, transfer_id: int, status: str, allowed_from: Sequence[str]) -> bool:
        marks = ", ".join("?" for _ in allowed_from)
        _, changed = await self._write(
            f"UPDATE transfers SET status = ?, updated_at = datetime('now') WHERE id = ? AND status IN ({marks})",
            (status, transfer_id, *allowed_from),
        )
        return changed > 0

    async def get_transfer_prices(self) -> dict[tuple[str, str], float]:
        rows = await self._all("SELECT vehicle, airport, price FROM transfer_prices")
        return {(row["vehicle"], row["airport"]): row["price"] for row in rows}

    async def set_transfer_price(self, vehicle: str, airport: str, price: float) -> None:
        await self._write(
            "INSERT INTO transfer_prices (vehicle, airport, price) VALUES (?, ?, ?) "
            "ON CONFLICT(vehicle, airport) DO UPDATE SET price = excluded.price",
            (vehicle, airport, price),
        )

    async def ensure_transfer_prices(self, defaults: dict[tuple[str, str], float]) -> None:
        """Insert default prices for vehicle/airport pairs that have no price yet."""
        for (vehicle, airport), price in defaults.items():
            await self._write(
                "INSERT OR IGNORE INTO transfer_prices (vehicle, airport, price) VALUES (?, ?, ?)",
                (vehicle, airport, price),
            )

    # -------------------------------------------------------------- support

    async def add_support_link(
        self, chat_id: int, message_id: int, user_id: int, ticket_id: int | None = None, header: str | None = None
    ) -> None:
        """Remember whose message this is in an admin chat. ``header``: the text of the request itself."""
        await self._write(
            "INSERT OR REPLACE INTO support_links (chat_id, message_id, user_id, ticket_id, header) "
            "VALUES (?, ?, ?, ?, ?)",
            (chat_id, message_id, user_id, ticket_id, header),
        )

    async def get_support_link(self, chat_id: int, message_id: int) -> tuple[int, int | None] | None:
        """(client id, request id) of a message in an admin chat."""
        row = await self._one(
            "SELECT user_id, ticket_id FROM support_links WHERE chat_id = ? AND message_id = ?", (chat_id, message_id)
        )
        return (row["user_id"], row["ticket_id"]) if row else None

    async def get_support_user(self, chat_id: int, message_id: int) -> int | None:
        link = await self.get_support_link(chat_id, message_id)
        return link[0] if link else None

    # -------------------------------------------------------------- tickets

    async def create_ticket(self, user_id: int, lead_id: int | None = None) -> int:
        ticket_id, _ = await self._write("INSERT INTO tickets (user_id, lead_id) VALUES (?, ?)", (user_id, lead_id))
        return ticket_id

    async def get_ticket(self, ticket_id: int) -> Ticket | None:
        row = await self._one("SELECT * FROM tickets WHERE id = ?", (ticket_id,))
        return Ticket.from_row(row) if row else None

    async def lead_tickets(self, lead_ids: Iterable[int]) -> dict[int, Ticket]:
        """lead id → its ticket, for leads sent after tickets were added."""
        ids = list(lead_ids)
        if not ids:
            return {}
        marks = ", ".join("?" * len(ids))
        rows = await self._all(f"SELECT * FROM tickets WHERE lead_id IN ({marks}) ORDER BY id", ids)
        return {row["lead_id"]: Ticket.from_row(row) for row in rows}

    async def take_ticket(self, ticket_id: int, admin_id: int, admin_name: str) -> bool:
        """«🙋 Мен жавоб бераман». False if another admin was first or it is already answered."""
        _, changed = await self._write(
            "UPDATE tickets SET taken_by = ?, taken_name = ?, taken_at = datetime('now') "
            "WHERE id = ? AND taken_by IS NULL AND answered_by IS NULL",
            (admin_id, admin_name, ticket_id),
        )
        return changed > 0

    async def answer_ticket(self, ticket_id: int, admin_id: int, admin_name: str) -> bool:
        """The first answer to the client through the bot. False if the request was already answered."""
        _, changed = await self._write(
            "UPDATE tickets SET answered_by = ?, answered_name = ?, answered_at = datetime('now') "
            "WHERE id = ? AND answered_by IS NULL",
            (admin_id, admin_name, ticket_id),
        )
        return changed > 0

    async def ticket_headers(self, ticket_id: int) -> list[tuple[int, int, str]]:
        """(chat id, message id, text) of the request's message in every admin chat."""
        rows = await self._all(
            "SELECT chat_id, message_id, header FROM support_links WHERE ticket_id = ? AND header IS NOT NULL "
            "ORDER BY chat_id, message_id",
            (ticket_id,),
        )
        return [(row["chat_id"], row["message_id"], row["header"]) for row in rows]

    # ------------------------------------------------------------ chat moves

    async def save_chat_move(self, old_id: int, new_id: int) -> bool:
        """The group ``old_id`` is now ``new_id``. False if this was already known."""
        _, changed = await self._write(
            "INSERT OR IGNORE INTO chat_moves (old_id, new_id) VALUES (?, ?)", (old_id, new_id)
        )
        return changed > 0

    async def current_chat_id(self, chat_id: int) -> int:
        """The chat's ID now: a group that became a supergroup has a new one."""
        for _ in range(3):  # a group moves only once; the limit just guards against loops
            row = await self._one("SELECT new_id FROM chat_moves WHERE old_id = ?", (chat_id,))
            if row is None:
                break
            chat_id = row["new_id"]
        return chat_id

    # ---------------------------------------------------------------- leads

    async def create_lead(
        self, user_id: int, kind: str, district: str, audience: str, note: str | None = None,
        check_in: date | None = None, check_out: date | None = None,
    ) -> int:
        lead_id, _ = await self._write(
            "INSERT INTO leads (user_id, kind, district, audience, note, check_in, check_out) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, kind, district, audience, note,
             check_in.isoformat() if check_in else None, check_out.isoformat() if check_out else None),
        )
        return lead_id

    async def create_apartment_request(
        self, *, user_id: int, prop: Property, contact_name: str, phone: str, move_in: date | None,
        months: int | None, note: str | None, audience: str = "other",
    ) -> int:
        """A client asks for a particular apartment (Mini App). The admins talk to them and confirm."""
        lead_id, _ = await self._write(
            "INSERT INTO leads (user_id, kind, district, audience, note, check_in, property_id, contact_name, "
            "phone, months, status, source) VALUES (?, 'apartment', ?, ?, ?, ?, ?, ?, ?, ?, 'new', 'app')",
            (user_id, prop.district, audience, note, move_in.isoformat() if move_in else None, prop.id,
             contact_name, phone, months),
        )
        return lead_id

    async def get_lead(self, lead_id: int) -> Lead | None:
        row = await self._one(_LEAD_SELECT + " WHERE l.id = ?", (lead_id,))
        return Lead.from_row(row) if row else None

    async def user_requests(self, user_id: int, limit: int = 30) -> list[Lead]:
        """The client's apartment requests, newest first."""
        rows = await self._all(
            _LEAD_SELECT + " WHERE l.user_id = ? AND l.property_id IS NOT NULL ORDER BY l.id DESC LIMIT ?",
            (user_id, limit),
        )
        return [Lead.from_row(row) for row in rows]

    async def list_requests(self, *, statuses: Sequence[str] | None = None, limit: int = 100) -> list[Lead]:
        """Apartment requests for the admins, newest first."""
        sql = _LEAD_SELECT + " WHERE l.property_id IS NOT NULL"
        params: list[Any] = []
        if statuses:
            sql += f" AND l.status IN ({', '.join('?' for _ in statuses)})"
            params.extend(statuses)
        rows = await self._all(sql + " ORDER BY l.id DESC LIMIT ?", (*params, limit))
        return [Lead.from_row(row) for row in rows]

    async def set_lead_status(self, lead_id: int, status: str, allowed_from: Sequence[str]) -> bool:
        marks = ", ".join("?" for _ in allowed_from)
        _, changed = await self._write(
            f"UPDATE leads SET status = ?, updated_at = datetime('now') WHERE id = ? AND status IN ({marks})",
            (status, lead_id, *allowed_from),
        )
        return changed > 0

    async def count_open_requests(self, user_id: int, property_id: int) -> int:
        row = await self._one(
            "SELECT COUNT(*) FROM leads WHERE user_id = ? AND property_id = ? AND status = 'new'",
            (user_id, property_id),
        )
        return row[0] if row else 0

    async def add_order_message(self, kind: str, order_id: int, chat_id: int, message_id: int) -> None:
        await self._write(
            "INSERT OR IGNORE INTO order_messages (kind, order_id, chat_id, message_id) VALUES (?, ?, ?, ?)",
            (kind, order_id, chat_id, message_id),
        )

    async def order_messages(self, kind: str, order_id: int) -> list[tuple[int, int]]:
        rows = await self._all(
            "SELECT chat_id, message_id FROM order_messages WHERE kind = ? AND order_id = ? ORDER BY message_id",
            (kind, order_id),
        )
        return [(row["chat_id"], row["message_id"]) for row in rows]

    async def open_house_stays(self, until: date) -> list[Booking]:
        """Confirmed whole-house bookings not marked as left yet, starting by ``until`` (blocks excluded)."""
        rows = await self._all(
            _BOOKING_SELECT + " WHERE r.is_unit = 1 AND b.status = 'confirmed' AND b.left_at IS NULL "
            "AND b.source != 'block' AND b.check_in <= ? ORDER BY b.check_in, b.id",
            (until.isoformat(),),
        )
        return [Booking.from_row(row) for row in rows]

    async def left_between(self, start_utc: str, end_utc: str) -> list[Booking]:
        rows = await self._all(
            _BOOKING_SELECT + " WHERE r.is_unit = 1 AND b.left_at >= ? AND b.left_at < ? ORDER BY b.left_at",
            (start_utc, end_utc),
        )
        return [Booking.from_row(row) for row in rows]

    # ------------------------------------------------------ the Telegram channel

    async def channel_post(self, channel: str, post_id: int) -> dict[str, Any] | None:
        row = await self._one("SELECT * FROM channel_posts WHERE channel = ? AND post_id = ?",
                              (channel.lower(), post_id))
        return dict(row) if row else None

    async def save_channel_post(
        self, channel: str, post_id: int, *, state: str, posted_at: str | None = None, place: str = "",
        kind: str = "", property_id: int | None = None, price: float = 0, digest: str = "", note: str = "",
    ) -> None:
        """Remember a post: «new» (a draft was made), «updated», «changed» (the admins had edited the place),
        «same», «older» (a newer post of the place came at once), «deleted» (the admins deleted the place),
        «failed» (it could not be taken) or «skipped» (it offers nothing)."""
        await self._write(
            "INSERT INTO channel_posts (channel, post_id, posted_at, place, kind, state, property_id, price, digest, "
            "note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(channel, post_id) DO UPDATE SET "
            "posted_at = excluded.posted_at, place = excluded.place, kind = excluded.kind, state = excluded.state, "
            "property_id = excluded.property_id, price = excluded.price, digest = excluded.digest, "
            "note = excluded.note, seen_at = datetime('now')",
            (channel.lower(), post_id, posted_at, place, kind, state, property_id, price, digest, note),
        )

    async def channel_place(self, channel: str, place: str) -> dict[str, Any] | None:
        """The newest post of this place that made or updated a property, and whether that one is deleted."""
        row = await self._one(
            "SELECT c.*, COALESCE(p.is_deleted, 1) AS deleted FROM channel_posts c "
            "LEFT JOIN properties p ON p.id = c.property_id "
            "WHERE c.channel = ? AND c.place = ? AND c.property_id IS NOT NULL ORDER BY c.post_id DESC LIMIT 1",
            (channel.lower(), place),
        )
        return dict(row) if row else None

    async def channel_last_post(self, channel: str) -> int:
        """The newest post of the channel read already (0: none yet)."""
        row = await self._one("SELECT MAX(post_id) FROM channel_posts WHERE channel = ?", (channel.lower(),))
        return int(row[0] or 0) if row else 0

    async def channel_drafts(self) -> list[Property]:
        """Places made from channel posts that the admins have not shown to clients yet, newest first
        (one shown once and hidden later is not new any more)."""
        rows = await self._all(
            "SELECT * FROM properties WHERE is_deleted = 0 AND is_active = 0 AND source != '' AND shown_at IS NULL "
            "ORDER BY id DESC"
        )
        return [Property.from_row(row) for row in rows]

    # ------------------------------------------------------------- settings

    async def get_app_setting(self, key: str, default: str = "") -> str:
        row = await self._one("SELECT value FROM app_settings WHERE key = ?", (key,))
        return row["value"] if row else default

    async def set_app_setting(self, key: str, value: str) -> None:
        await self._write(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    async def list_leads(self, *, limit: int, offset: int = 0) -> list[Lead]:
        """Newest first, with the client's name and @username."""
        rows = await self._all(_LEAD_SELECT + " ORDER BY l.id DESC LIMIT ? OFFSET ?", (limit, offset))
        return [Lead.from_row(row) for row in rows]

    async def count_leads(self, since_utc: str | None = None) -> int:
        if since_utc:
            row = await self._one("SELECT COUNT(*) FROM leads WHERE created_at >= ?", (since_utc,))
        else:
            row = await self._one("SELECT COUNT(*) FROM leads")
        return row[0] if row else 0

    async def lead_counts(self, since_utc: str | None = None) -> list[tuple[str, str, str, int]]:
        """(district, kind, audience, number of requests) for requests made since ``since_utc``."""
        where, params = ("WHERE created_at >= ?", (since_utc,)) if since_utc else ("", ())
        rows = await self._all(
            f"SELECT district, kind, audience, COUNT(*) AS n FROM leads {where} "
            "GROUP BY district, kind, audience",
            params,
        )
        return [(row["district"], row["kind"], row["audience"], row["n"]) for row in rows]

    # ---------------------------------------------------------------- stats

    async def status_counts(self, table: str) -> dict[str, int]:
        if table not in ("bookings", "transfers"):
            raise ValueError(table)
        rows = await self._all(f"SELECT status, COUNT(*) AS n FROM {table} GROUP BY status")
        return {row["status"]: row["n"] for row in rows}

    async def count_pending(self) -> int:
        row = await self._one(
            "SELECT (SELECT COUNT(*) FROM bookings WHERE status = 'pending')"
            " + (SELECT COUNT(*) FROM transfers WHERE status = 'pending')"
        )
        return row[0] if row else 0

    async def revenue_between(self, start: date, end: date) -> float:
        """Confirmed bookings (by check-in date) and transfers (by ride date) in [start, end)."""
        row = await self._one(
            """
            SELECT
              (SELECT COALESCE(SUM(total_price), 0) FROM bookings
                 WHERE status = 'confirmed' AND check_in >= ? AND check_in < ?)
            + (SELECT COALESCE(SUM(price), 0) FROM transfers
                 WHERE status = 'confirmed' AND price IS NOT NULL AND ride_date >= ? AND ride_date < ?)
            """,
            (start.isoformat(), end.isoformat(), start.isoformat(), end.isoformat()),
        )
        return float(row[0]) if row else 0.0
