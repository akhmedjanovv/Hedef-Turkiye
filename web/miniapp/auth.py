"""Who is using the Mini App: Telegram signs the «initData» it gives the app with the bot token.

Every API call sends that string in the ``X-Init-Data`` header; we check the signature and
its age, so nobody can call the API in someone else's name.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

from aiogram.utils.web_app import check_webapp_signature

# Telegram gives the app a fresh initData each time it is opened; an app left open longer
# than this has to be reopened (the API answers 401 and the app says so).
INIT_DATA_TTL = 24 * 60 * 60
# Telegram's clock and ours may differ a little.
CLOCK_SKEW = 5 * 60


@dataclass(frozen=True)
class AppUser:
    id: int
    first_name: str
    last_name: str
    username: str | None
    language_code: str
    allows_write: bool

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip() or (self.username or str(self.id))


def verify_init_data(init_data: str, bot_token: str, *, now: float | None = None,
                     ttl: int = INIT_DATA_TTL) -> AppUser | None:
    """The Telegram user who opened the app, or None if the data is forged, broken or too old."""
    if not init_data or not bot_token or len(init_data) > 8192:
        return None
    if not check_webapp_signature(bot_token, init_data):
        return None
    fields = dict(parse_qsl(init_data))
    try:
        auth_date = int(fields.get("auth_date", "0"))
        raw_user = json.loads(fields.get("user", ""))
        user_id = int(raw_user["id"])
    except (TypeError, ValueError, KeyError):
        return None
    current = time.time() if now is None else now
    if auth_date <= 0 or current - auth_date > ttl or auth_date - current > CLOCK_SKEW:
        return None
    if not isinstance(raw_user, dict) or user_id <= 0 or raw_user.get("is_bot"):
        return None
    return AppUser(
        id=user_id,
        first_name=str(raw_user.get("first_name") or "")[:64],
        last_name=str(raw_user.get("last_name") or "")[:64],
        username=(str(raw_user["username"])[:32] if raw_user.get("username") else None),
        language_code=str(raw_user.get("language_code") or "")[:8].lower(),
        allows_write=bool(raw_user.get("allows_write_to_pm")),
    )
