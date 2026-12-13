"""Signing in through the bot, sessions and roles.

Someone on the team sends /panel to the bot and gets a one-time link that works for 10 minutes.
Opening it signs that browser in for 30 days. Nobody has a password to forget or leak.
Bot admins (ADMIN_IDS) are always admins here; admins add the rest by Telegram ID in
«Созламалар → Фойдаланувчилар».
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from web.store import Store, Writer, db_time, utc_now

ROLES = {"admin": "Админ", "staff": "Ходим"}
LOGIN_TTL = timedelta(minutes=10)
SESSION_TTL = timedelta(days=30)
SESSION_COOKIE = "hisob_session"
_TOUCH_EVERY = timedelta(hours=1)  # how often a session's expiry is pushed forward
_USER_COLUMNS = "u.id, u.telegram_id, u.name, u.role, u.source, u.script, u.is_active, u.last_login"


def token_hash(token: str) -> str:
    """Tokens are stored hashed: a copy of the database can't be used to sign in."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class WebUser:
    id: int
    telegram_id: int
    name: str
    role: str
    source: str  # 'env': from ADMIN_IDS, 'manual': added on the platform
    script: str
    is_active: bool
    last_login: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def display_name(self) -> str:
        return self.name or f"ID {self.telegram_id}"

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> WebUser:
        return cls(
            id=row["id"], telegram_id=row["telegram_id"], name=row["name"], role=row["role"],
            source=row["source"], script=row["script"], is_active=bool(row["is_active"]),
            last_login=row["last_login"],
        )


@dataclass
class Session:
    token_hash: str
    user: WebUser
    csrf: str
    flash: list[dict[str, str]] = field(default_factory=list)


async def sync_env_admins(store: Store, admin_ids: Collection[int], names: Mapping[int, str]) -> None:
    """Bot admins (ADMIN_IDS) are platform admins; people removed from ADMIN_IDS lose access."""
    async with store.write() as w:
        for telegram_id in sorted(admin_ids):
            await _ensure_env_admin(w, telegram_id, names.get(telegram_id, ""))
        if admin_ids:
            marks = ",".join("?" * len(admin_ids))
            await w.execute(
                f"UPDATE web_users SET is_active = 0 WHERE source = 'env' AND telegram_id NOT IN ({marks})",
                tuple(admin_ids),
            )
        else:
            await w.execute("UPDATE web_users SET is_active = 0 WHERE source = 'env'")


async def _ensure_env_admin(w: Writer, telegram_id: int, name: str) -> None:
    row = await w.one("SELECT id FROM web_users WHERE telegram_id = ?", (telegram_id,))
    if row is None:
        await w.execute(
            "INSERT INTO web_users (telegram_id, name, role, source) VALUES (?, ?, 'admin', 'env')",
            (telegram_id, name),
        )
    else:
        await w.execute(
            "UPDATE web_users SET role = 'admin', source = 'env', is_active = 1,"
            " name = CASE WHEN name = '' THEN ? ELSE name END WHERE id = ?",
            (name, row["id"]),
        )


async def user_for_telegram(store: Store, admin_ids: Collection[int], telegram_id: int,
                            name: str = "") -> WebUser | None:
    """The platform account of a Telegram user, or None if they have no access."""
    if telegram_id in admin_ids:
        async with store.write() as w:
            await _ensure_env_admin(w, telegram_id, name)
    elif name:
        await store.execute(
            "UPDATE web_users SET name = ? WHERE telegram_id = ? AND name = ''", (name, telegram_id)
        )
    row = await store.one(
        f"SELECT {_USER_COLUMNS} FROM web_users u WHERE u.telegram_id = ? AND u.is_active = 1", (telegram_id,)
    )
    return WebUser.from_row(row) if row else None


async def create_login_token(store: Store, user: WebUser) -> str:
    token = secrets.token_urlsafe(32)
    now = utc_now()
    async with store.write() as w:
        await w.execute(
            "DELETE FROM web_login_tokens WHERE expires_at < ? OR used_at IS NOT NULL", (db_time(now),)
        )
        await w.execute(
            "INSERT INTO web_login_tokens (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (token_hash(token), user.id, db_time(now + LOGIN_TTL)),
        )
    return token


_VALID_TOKEN_SQL = (
    f"SELECT {_USER_COLUMNS} FROM web_login_tokens t JOIN web_users u ON u.id = t.user_id"
    " WHERE t.token_hash = ? AND t.used_at IS NULL AND t.expires_at > ? AND u.is_active = 1"
)


async def peek_login_token(store: Store, token: str) -> WebUser | None:
    """Whose login link this is, without using it up (for the «Кириш» page)."""
    if not token or len(token) > 100:
        return None
    row = await store.one(_VALID_TOKEN_SQL, (token_hash(token), db_time(utc_now())))
    return WebUser.from_row(row) if row else None


async def start_session(store: Store, token: str) -> tuple[WebUser, str] | None:
    """Use a login link (once) and open a session. Returns the user and the session token."""
    if not token or len(token) > 100:
        return None
    now = utc_now()
    async with store.write() as w:
        row = await w.one(_VALID_TOKEN_SQL, (token_hash(token), db_time(now)))
        if row is None:
            return None
        user = WebUser.from_row(row)
        await w.execute("UPDATE web_login_tokens SET used_at = ? WHERE token_hash = ?",
                        (db_time(now), token_hash(token)))
        session_token = secrets.token_urlsafe(32)
        await w.execute(
            "INSERT INTO web_sessions (token_hash, user_id, csrf, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash(session_token), user.id, secrets.token_urlsafe(24), db_time(now + SESSION_TTL)),
        )
        await w.execute("UPDATE web_users SET last_login = ? WHERE id = ?", (db_time(now), user.id))
        await w.execute("DELETE FROM web_sessions WHERE expires_at < ?", (db_time(now),))
        await w.audit(user.id, "login", "user", user.id)
    return user, session_token


async def load_session(store: Store, token: str | None) -> Session | None:
    if not token or len(token) > 100:
        return None
    now = utc_now()
    row = await store.one(
        f"SELECT s.token_hash, s.csrf, s.flash, s.last_seen, {_USER_COLUMNS} FROM web_sessions s"
        " JOIN web_users u ON u.id = s.user_id"
        " WHERE s.token_hash = ? AND s.expires_at > ? AND u.is_active = 1",
        (token_hash(token), db_time(now)),
    )
    if row is None:
        return None
    try:
        flash = [item for item in json.loads(row["flash"] or "[]") if isinstance(item, dict)]
    except ValueError:
        flash = []
    session = Session(token_hash=row["token_hash"], user=WebUser.from_row(row), csrf=row["csrf"], flash=flash)
    if row["last_seen"] < db_time(now - _TOUCH_EVERY):
        await store.execute(
            "UPDATE web_sessions SET last_seen = ?, expires_at = ? WHERE token_hash = ?",
            (db_time(now), db_time(now + SESSION_TTL), session.token_hash),
        )
    return session


async def end_session(store: Store, session: Session) -> None:
    await store.execute("DELETE FROM web_sessions WHERE token_hash = ?", (session.token_hash,))


async def push_flash(store: Store, session: Session, text: str, kind: str = "ok") -> None:
    """A message for the next page (after a redirect): «Сақланди» and the like."""
    session.flash.append({"kind": kind, "text": text})
    await store.execute(
        "UPDATE web_sessions SET flash = ? WHERE token_hash = ?",
        (json.dumps(session.flash, ensure_ascii=False), session.token_hash),
    )


async def take_flash(store: Store, session: Session) -> list[dict[str, str]]:
    if not session.flash:
        return []
    messages, session.flash = session.flash, []
    await store.execute("UPDATE web_sessions SET flash = '[]' WHERE token_hash = ?", (session.token_hash,))
    return messages


def csrf_ok(session: Session, value: object) -> bool:
    return isinstance(value, str) and bool(value) and hmac.compare_digest(session.csrf, value)


async def set_script(store: Store, user: WebUser, script: str) -> None:
    await store.execute("UPDATE web_users SET script = ? WHERE id = ?", (script, user.id))
