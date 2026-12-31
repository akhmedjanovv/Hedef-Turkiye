"""SQLite access for the web platform.

The platform opens its own connections to the bot's database file, so its transactions never
mix with the bot's. One connection only reads and always sees committed data; the other one
writes, one transaction at a time (``async with store.write() as w: ...``).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

DB_TIME = "%Y-%m-%d %H:%M:%S"  # how SQLite's datetime('now') writes UTC time

CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS web_users (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id  INTEGER NOT NULL UNIQUE,
    name         TEXT NOT NULL DEFAULT '',
    role         TEXT NOT NULL DEFAULT 'staff',
    source       TEXT NOT NULL DEFAULT 'manual',
    script       TEXT NOT NULL DEFAULT 'cyrl',
    is_active    INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    last_login   TEXT
);

-- A login and password, for people who want to open the platform without the bot (set in «Профил»).
-- The password is stored as a slow salted hash (scrypt), never as it was typed.
CREATE TABLE IF NOT EXISTS web_passwords (
    user_id        INTEGER PRIMARY KEY REFERENCES web_users(id),
    login          TEXT NOT NULL UNIQUE,
    password_hash  TEXT NOT NULL,
    set_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS web_login_tokens (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES web_users(id),
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES web_users(id),
    csrf        TEXT NOT NULL,
    flash       TEXT NOT NULL DEFAULT '[]',
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at  TEXT NOT NULL,
    last_seen   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Signing in inside the installed app: the app shows a «confirm in the bot» button with ``code``;
-- the browser that asked keeps ``secret`` (hashed here) in a cookie and gets the session once
-- someone with access confirms in the bot.
CREATE TABLE IF NOT EXISTS web_app_logins (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    code         TEXT NOT NULL UNIQUE,
    secret_hash  TEXT NOT NULL UNIQUE,
    device       TEXT NOT NULL DEFAULT '',
    user_id      INTEGER REFERENCES web_users(id),
    state        TEXT NOT NULL DEFAULT 'waiting',
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS web_audit (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER REFERENCES web_users(id),
    action      TEXT NOT NULL,
    entity      TEXT NOT NULL,
    entity_id   INTEGER,
    summary     TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_web_audit_created ON web_audit(created_at);

CREATE TABLE IF NOT EXISTS web_settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);
"""


def utc_now() -> datetime:
    return datetime.now(UTC)


def db_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(DB_TIME)


class Writer:
    """Statements of one write transaction."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        self._conn = conn

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run a statement; returns the id of the inserted row (0 for other statements)."""
        async with self._conn.execute(sql, params) as cursor:
            return cursor.lastrowid or 0

    async def one(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Row | None:
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[aiosqlite.Row]:
        async with self._conn.execute(sql, params) as cursor:
            return list(await cursor.fetchall())

    async def audit(self, user_id: int | None, action: str, entity: str, entity_id: int | None,
                    summary: str = "") -> None:
        """Remember who did what: shown in «Созламалар → Журнал»."""
        await self.execute(
            "INSERT INTO web_audit (user_id, action, entity, entity_id, summary) VALUES (?, ?, ?, ?, ?)",
            (user_id, action, entity, entity_id, summary[:500]),
        )


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._reader: aiosqlite.Connection | None = None
        self._writer: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()

    async def connect(self, schemas: Iterable[str] = ()) -> None:
        if self.path == ":memory:":
            raise ValueError("The web platform needs a database file, not :memory:")
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._writer = await self._open()
        await self._writer.execute("PRAGMA journal_mode = WAL")
        for schema in (CORE_SCHEMA, *schemas):
            if schema:
                await self._writer.executescript(schema)
        self._reader = await self._open()

    async def _open(self) -> aiosqlite.Connection:
        conn = await aiosqlite.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    async def close(self) -> None:
        for conn in (self._reader, self._writer):
            if conn is not None:
                await conn.close()
        self._reader = self._writer = None

    @property
    def _read(self) -> aiosqlite.Connection:
        if self._reader is None:
            raise RuntimeError("Store is not connected")
        return self._reader

    async def one(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Row | None:
        async with self._read.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def all(self, sql: str, params: Sequence[Any] = ()) -> list[aiosqlite.Row]:
        async with self._read.execute(sql, params) as cursor:
            return list(await cursor.fetchall())

    async def scalar(self, sql: str, params: Sequence[Any] = (), default: Any = None) -> Any:
        row = await self.one(sql, params)
        return default if row is None or row[0] is None else row[0]

    @asynccontextmanager
    async def write(self) -> AsyncIterator[Writer]:
        """One write transaction: everything inside is saved together, or nothing on an error."""
        if self._writer is None:
            raise RuntimeError("Store is not connected")
        async with self._lock:
            conn = self._writer
            await conn.execute("BEGIN IMMEDIATE")
            try:
                yield Writer(conn)
                await conn.execute("COMMIT")
            except BaseException:
                await conn.execute("ROLLBACK")
                raise

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        async with self.write() as w:
            return await w.execute(sql, params)

    async def get_setting(self, key: str, default: str = "") -> str:
        return await self.scalar("SELECT value FROM web_settings WHERE key = ?", (key,), default)

    async def set_setting(self, key: str, value: str) -> None:
        await self.execute(
            "INSERT INTO web_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    async def backup_to(self, target: Path) -> None:
        """A consistent copy of the whole database file (for «Захира нусха»)."""
        await self._read.execute("VACUUM INTO ?", (str(target),))
