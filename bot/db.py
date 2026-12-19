"""SQLite storage built on aiosqlite.

Tables: users, properties (hostels/apartments), rooms (bookable room or bed types
of a property), bookings, transfers, transfer_prices, support_links, leads
(«what place, where, for whom» requests clients send from the 🏨 section), tickets
(who of the admins took or answered a client's request) and chat_moves (the admin
group's new ID after Telegram turned it into a supergroup).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import aiosqlite

from bot.constants import ACTIVE_STATUSES, AUDIENCES, PROPERTY_KINDS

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

    @property
    def has_location(self) -> bool:
        return self.latitude is not None and self.longitude is not None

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

    @property
    def code(self) -> str:
        return f"B-{self.id}"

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
        )


_BOOKING_SELECT = """
SELECT b.*, r.name AS room_name, p.id AS property_id, p.name AS property_name,
       p.kind AS property_kind, p.district AS property_district, p.address AS property_address,
       u.username AS username
FROM bookings b
JOIN rooms r ON r.id = b.room_id
JOIN properties p ON p.id = r.property_id
LEFT JOIN users u ON u.id = b.user_id
"""

_TRANSFER_SELECT = """
SELECT tr.*, u.username AS username
FROM transfers tr
LEFT JOIN users u ON u.id = tr.user_id
"""

_PROPERTY_FIELDS = {"kind", "name", "district", "address", "description", "photos",
                    "latitude", "longitude", "is_active", "sort_order", "audience"}
_ROOM_FIELDS = {"name", "capacity", "quantity", "price", "is_active"}
_BOOKABLE = (
    "EXISTS (SELECT 1 FROM rooms r WHERE r.property_id = p.id AND r.is_active = 1 AND r.is_deleted = 0)"
)


def _encode(fields: dict[str, Any]) -> dict[str, Any]:
    encoded = {}
    for key, value in fields.items():
        if key in ("description", "name") and isinstance(value, dict):
            value = json.dumps({k: v for k, v in value.items() if v}, ensure_ascii=False)
        elif key == "photos":
            value = json.dumps(list(value), ensure_ascii=False)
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
        await self._update("properties", property_id, _encode(fields))

    async def delete_property(self, property_id: int) -> None:
        await self._write("UPDATE properties SET is_deleted = 1, is_active = 0 WHERE id = ?", (property_id,))

    # ---------------------------------------------------------------- rooms

    async def list_rooms(self, property_id: int, *, include_inactive: bool = False) -> list[Room]:
        sql = "SELECT * FROM rooms WHERE property_id = ? AND is_deleted = 0"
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

    async def list_leads(self, *, limit: int, offset: int = 0) -> list[Lead]:
        """Newest first, with the client's name and @username."""
        rows = await self._all(
            "SELECT l.*, u.full_name AS full_name, u.username AS username FROM leads l "
            "LEFT JOIN users u ON u.id = l.user_id ORDER BY l.id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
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
