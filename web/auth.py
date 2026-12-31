"""Signing in through the bot, sessions and roles.

Someone on the team sends /panel to the bot and gets a one-time link that works for 10 minutes.
Opening it signs that browser in for 30 days. Nobody has a password to forget or leak.

The app installed on a phone keeps its own cookies (an iPhone does not share them with Safari),
so it signs in the other way round: it shows a button that opens the bot with a one-time code,
the person confirms in the bot, and the app that asked gets the session.

Bot admins (ADMIN_IDS) are always admins here; admins add the rest by Telegram ID in
«Созламалар → Фойдаланувчилар».
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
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
APP_LOGIN_COOKIE = "hisob_app_login"  # the secret of a sign-in waiting for the bot's confirmation
APP_LOGIN_PREFIX = "in_"  # the bot's deep link: t.me/<bot>?start=in_<code>
MAX_WAITING_LOGINS = 200  # more unanswered sign-ins at once look like someone filling the table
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
    renewed: bool = False  # its expiry was pushed forward on this request: the cookie gets it too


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
        session_token = await _open_session(w, user)
    return user, session_token


async def _open_session(w: Writer, user: WebUser) -> str:
    now = utc_now()
    session_token = secrets.token_urlsafe(32)
    await w.execute(
        "INSERT INTO web_sessions (token_hash, user_id, csrf, expires_at) VALUES (?, ?, ?, ?)",
        (token_hash(session_token), user.id, secrets.token_urlsafe(24), db_time(now + SESSION_TTL)),
    )
    await w.execute("UPDATE web_users SET last_login = ? WHERE id = ?", (db_time(now), user.id))
    await w.execute("DELETE FROM web_sessions WHERE expires_at < ?", (db_time(now),))
    await w.audit(user.id, "login", "user", user.id)
    return session_token


# ------------------------------------------------- signing in inside the app


@dataclass
class AppLogin:
    id: int
    code: str
    device: str
    state: str  # waiting / approved / refused / used
    created_at: str


def describe_device(user_agent: str) -> str:
    """«iPhone · Safari»: shown in the bot so the person knows which device asks to sign in."""
    ua = user_agent or ""
    systems = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
               ("Macintosh", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux"))
    system = next((name for mark, name in systems if mark in ua), "")
    browsers = (("Telegram", "Telegram"), ("YaBrowser", "Yandex"), ("SamsungBrowser", "Samsung Internet"),
                ("Edg", "Edge"), ("OPR", "Opera"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"),
                ("CriOS", "Chrome"), ("Chrome", "Chrome"), ("Safari", "Safari"))
    browser = next((name for mark, name in browsers if re.search(rf"\b{mark}\b", ua)), "")
    return " · ".join(part for part in (system, browser) if part)[:60]


async def create_app_login(store: Store, device: str) -> tuple[str, str] | None:
    """A sign-in waiting for the bot: returns (code for the bot's link, secret for the browser's cookie),
    or None when too many are waiting already."""
    now = utc_now()
    code, secret = secrets.token_urlsafe(16), secrets.token_urlsafe(32)
    async with store.write() as w:
        await w.execute("DELETE FROM web_app_logins WHERE expires_at < ? OR state IN ('used', 'refused')",
                        (db_time(now - LOGIN_TTL),))
        waiting = await w.one("SELECT COUNT(*) FROM web_app_logins WHERE state = 'waiting' AND expires_at > ?",
                              (db_time(now),))
        if waiting is not None and waiting[0] >= MAX_WAITING_LOGINS:
            return None
        await w.execute(
            "INSERT INTO web_app_logins (code, secret_hash, device, expires_at) VALUES (?, ?, ?, ?)",
            (code, token_hash(secret), device[:60], db_time(now + LOGIN_TTL)),
        )
    return code, secret


async def find_app_login(store: Store, code: str) -> AppLogin | None:
    """The sign-in the bot's link points to, while it can still be answered."""
    if not code or len(code) > 64:
        return None
    row = await store.one(
        "SELECT id, code, device, state, created_at FROM web_app_logins WHERE code = ? AND expires_at > ?",
        (code, db_time(utc_now())),
    )
    return AppLogin(row["id"], row["code"], row["device"], row["state"], row["created_at"]) if row else None


async def answer_app_login(store: Store, code: str, user: WebUser, *, approve: bool) -> bool:
    """The person in the bot confirmed (or refused) the sign-in. False if it is no longer waiting.

    The bot's buttons carry the code itself, not a row number: only someone who opened the link
    from the app can answer it."""
    if not code or len(code) > 64:
        return False
    now = utc_now()
    async with store.write() as w:
        row = await w.one("SELECT id FROM web_app_logins WHERE code = ? AND state = 'waiting' AND expires_at > ?",
                          (code, db_time(now)))
        if row is None:
            return False
        await w.execute("UPDATE web_app_logins SET state = ?, user_id = ? WHERE id = ?",
                        ("approved" if approve else "refused", user.id, row["id"]))
    return True


async def app_login_of(store: Store, secret: str | None) -> AppLogin | None:
    """The sign-in this browser started (its cookie holds the secret), while it has not expired."""
    if not secret or len(secret) > 100:
        return None
    row = await store.one(
        "SELECT id, code, device, state, created_at FROM web_app_logins WHERE secret_hash = ? AND expires_at > ?",
        (token_hash(secret), db_time(utc_now())),
    )
    return AppLogin(row["id"], row["code"], row["device"], row["state"], row["created_at"]) if row else None


def app_login_state(login: AppLogin | None) -> str:
    """What the app's sign-in page shows: «waiting», «approved» or «gone» (expired, refused, used, unknown)."""
    return login.state if login is not None and login.state in ("waiting", "approved") else "gone"


async def finish_app_login(store: Store, secret: str | None) -> tuple[WebUser, str] | None:
    """The confirmed sign-in becomes a session (once) for the browser that holds the secret."""
    if not secret or len(secret) > 100:
        return None
    now = utc_now()
    async with store.write() as w:
        row = await w.one(
            f"SELECT l.id AS login_id, {_USER_COLUMNS} FROM web_app_logins l JOIN web_users u ON u.id = l.user_id"
            " WHERE l.secret_hash = ? AND l.state = 'approved' AND l.expires_at > ? AND u.is_active = 1",
            (token_hash(secret), db_time(now)),
        )
        if row is None:
            return None
        await w.execute("UPDATE web_app_logins SET state = 'used' WHERE id = ?", (row["login_id"],))
        user = WebUser.from_row(row)
        session_token = await _open_session(w, user)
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
        session.renewed = True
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
