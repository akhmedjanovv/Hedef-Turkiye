"""HTML pages: templates, the menu, flash messages, form parsing and formatting helpers."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlencode

import jinja2
from aiohttp import web
from markupsafe import Markup

from bot.constants import TZ
from web import money
from web.auth import Session, WebUser, push_flash, take_flash
from web.i18n import Translate, day_label, month_label, translator, weekday_label
from web.keys import JINJA, NAV, SESSION, STORE
from web.module import NavItem
from web.sections import hidden_paths
from web.store import DB_TIME

WEB_DIR = Path(__file__).resolve().parent
# The company behind the bot (the bot itself is BRAND_NAME): the platform and its phone app carry this name.
COMPANY_NAME = "Hedef Global Group"
HOME = NavItem("/", "Бош саҳифа", "home", order=0)

# Simple stroke icons (24×24), drawn with currentColor.
ICONS = {
    "home": "M3 11 12 3l9 8M5 9.5V21h5v-6h4v6h5V9.5",
    "list": "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
    "wallet": "M3 7.5A2.5 2.5 0 0 1 5.5 5H18v3M3 7.5V18a2 2 0 0 0 2 2h16V9H5.5A2.5 2.5 0 0 1 3 6.5M16.5 14.5h1",
    "building": "M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M16 9h3a1 1 0 0 1 1 1v11M8 7h4M8 11h4M8 15h4M2 21h20",
    "car": "M3 17v-5l2.2-5h13.6L21 12v5M3 12h18M6.5 17.5a1.5 1.5 0 1 0 0 .01M17.5 17.5a1.5 1.5 0 1 0 0 .01"
           "M3 17h2M8 17h8M19 17h2",
    "user": "M19 20v-1.5a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4V20M12 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7",
    "users": "M16 20v-1.5a3.5 3.5 0 0 0-3.5-3.5h-5A3.5 3.5 0 0 0 4 18.5V20M10 11.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7"
             "M20 20v-1.5a3.5 3.5 0 0 0-2.6-3.4M15.5 4.6a3.5 3.5 0 0 1 0 6.8",
    "chart": "M4 20V11M10 20V5M16 20v-6M2 20h20",
    "sliders": "M4 6h9M17 6h3M15 4v4M4 12h3M11 12h9M9 10v4M4 18h11M19 18h1M17 16v4",
    "logout": "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9",
    "plus": "M12 5v14M5 12h14",
    "minus": "M5 12h14",
    "swap": "M4 8h14l-3-3M20 16H6l3 3",
    "edit": "M4 20h4L19 9l-4-4L4 16v4M13.5 6.5l4 4",
    "trash": "M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3",
    "download": "M12 4v11M7 10l5 5 5-5M5 20h14",
    "alert": "M12 9v4M12 17h.01M10.3 3.9 2.4 18a2 2 0 0 0 1.7 3h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0",
    "check": "M5 12.5 10 17l9-10",
    "clock": "M12 7v5l3 2M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18",
    "back": "M15 18l-6-6 6-6",
    "search": "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14M20 20l-4-4",
    "share": "M12 3v12M8 7l4-4 4 4M7 10H6a1 1 0 0 0-1 1v9a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-9a1 1 0 0 0-1-1h-1",
    "send": "M21 3 10.5 13.5M21 3l-6.5 18-4-7.5L3 9.5 21 3",
    "close": "M6 6l12 12M18 6 6 18",
    "phone": "M8 2.5h8a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2M11 18.5h2",
    "wifi-off": "M3 3l18 18M8.6 16.4a5 5 0 0 1 6.8 0M5.2 12.9a10 10 0 0 1 4.3-2.4M18.8 12.9a10 10 0 0 0-2.3-1.6"
                "M2 9.4a15 15 0 0 1 4.6-2.8M22 9.4A15 15 0 0 0 11 5.1M12 20h.01",
}


def icon(name: str, cls: str = "icon") -> Markup:
    path = ICONS.get(name, ICONS["list"])
    return Markup(
        f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="{path}"/></svg>'
    )


def _static_version() -> str:
    digest = hashlib.sha256()
    for name in ("app.css", "app.js"):
        path = WEB_DIR / "static" / name
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def make_env(template_dirs: Iterable[Path], *, strict: bool = False) -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader([str(path) for path in template_dirs]),
        autoescape=jinja2.select_autoescape(["html"], default_for_string=True),
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=jinja2.StrictUndefined if strict else jinja2.Undefined,
    )
    env.globals.update(
        icon=icon, money=money.fmt_amount, symbol=money.symbol, amount_input=money.amount_input,
        rate_input=money.rate_input, static_version=_static_version(), url=url,
    )
    env.filters.update(day=fmt_day, dt=fmt_dt)
    return env


# --------------------------------------------------------------- formatting


def fmt_day(value: date | str | None) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    return value.strftime("%d.%m.%Y")


def fmt_dt(raw: str | None) -> str:
    """A UTC time from the database → Istanbul time."""
    try:
        moment = datetime.strptime(raw or "", DB_TIME).replace(tzinfo=UTC)
    except ValueError:
        return raw or ""
    return moment.astimezone(TZ).strftime("%d.%m.%Y %H:%M")


def url(path: str, **params: object) -> str:
    """'/tx', page=2, q='' → '/tx?page=2' (empty values are left out)."""
    query = {key: value for key, value in params.items() if value not in (None, "", False)}
    return f"{path}?{urlencode(query)}" if query else path


# ------------------------------------------------------------ request state


def current_session(request: web.Request) -> Session:
    session = request.get(SESSION)
    if session is None:
        raise web.HTTPFound("/login")
    return session


def current_user(request: web.Request) -> WebUser:
    return current_session(request).user


def require_admin(request: web.Request) -> WebUser:
    user = current_user(request)
    if not user.is_admin:
        raise web.HTTPForbidden(text="admin only")
    return user


def gettext_for(request: web.Request) -> Translate:
    session = request.get(SESSION)
    return translator(session.user.script if session else "cyrl")


async def flash(request: web.Request, text: str, kind: str = "ok") -> None:
    await push_flash(request.app[STORE], current_session(request), text, kind)


def redirect(path: str) -> NoReturn:
    raise web.HTTPFound(path)


def local_path(value: object, default: str) -> str:
    """Only paths on this site may be used to come back to (no open redirects)."""
    text = str(value or "")
    if re.fullmatch(r"/(?![/\\])[\w\-./?=&%:+,~]*", text):
        return text
    return default


def nav_items(request: web.Request, user: WebUser | None, hidden: frozenset[str] = frozenset()
              ) -> list[dict[str, Any]]:
    if user is None:
        return []
    items = [HOME, *request.app[NAV]]
    visible = [item for item in items if (user.is_admin or not item.admin_only) and item.path not in hidden]
    path = request.path
    active = max(
        (item for item in visible if path == item.path or (item.path != "/" and path.startswith(item.path))),
        key=lambda item: len(item.path),
        default=None,
    )
    return [{"item": item, "active": item is active} for item in visible]


async def render(request: web.Request, template: str, context: Mapping[str, Any] | None = None, *,
                 status: int = 200) -> web.Response:
    session = request.get(SESSION)
    user = session.user if session else None
    gettext = gettext_for(request)
    flashes = await take_flash(request.app[STORE], session) if session else []
    values: dict[str, Any] = {
        "request": request,
        "user": user,
        "csrf": session.csrf if session else "",
        "_": gettext,
        "nav": nav_items(request, user, await hidden_paths(request.app[STORE]) if user else frozenset()),
        "flashes": flashes,
        "brand": COMPANY_NAME,
        "path": request.path,
        "month_label": lambda year, month: month_label(year, month, gettext),
        "day_label": lambda day: day_label(day, gettext),
        "weekday": lambda day: weekday_label(day, gettext),
        "here": lambda **changes: url(request.path, **{**request.query, **changes}),
    }
    values.update(context or {})
    html = request.app[JINJA].get_template(template).render(values)
    return web.Response(text=html, content_type="text/html", status=status)


# -------------------------------------------------------------------- forms


def parse_day(raw: object) -> date | None:
    try:
        return date.fromisoformat(str(raw or "").strip())
    except ValueError:
        return None


def parse_int(raw: object) -> int | None:
    text = str(raw or "").strip()
    return int(text) if re.fullmatch(r"\d{1,12}", text) else None


class Form:
    """Reads and checks submitted fields; error texts are Uzbek Cyrillic (shown through ``_``)."""

    def __init__(self, data: Mapping[str, Any]) -> None:
        self.data = {key: str(value) for key, value in data.items() if isinstance(value, str)}
        self.errors: dict[str, str] = {}

    @property
    def ok(self) -> bool:
        return not self.errors

    def error(self, name: str, message: str) -> None:
        self.errors.setdefault(name, message)

    def raw(self, name: str) -> str:
        return self.data.get(name, "").strip()

    def text(self, name: str, *, required: bool = False, max_len: int = 200) -> str:
        value = " ".join(self.raw(name).split()) if max_len <= 200 else self.raw(name)
        if required and not value:
            self.error(name, "Тўлдиринг")
        if len(value) > max_len:
            self.error(name, f"Жуда узун (энг кўпи {max_len} белги)")
        return value[:max_len]

    def amount(self, name: str, *, required: bool = True) -> int | None:
        raw = self.raw(name)
        if not raw:
            if required:
                self.error(name, "Суммани ёзинг")
            return None
        value = money.parse_amount(raw)
        if value is None:
            self.error(name, "Сумма нотўғри: масалан 1500 ёки 1 250,50")
        return value

    def amount_or_zero(self, name: str) -> int:
        if re.fullmatch(r"[0\s.,]*", self.raw(name)):
            return 0
        return self.amount(name, required=False) or 0

    def checked(self, name: str) -> bool:
        return self.raw(name) == "1"

    def day(self, name: str, *, required: bool = True) -> date | None:
        raw = self.raw(name)
        if not raw:
            if required:
                self.error(name, "Санани танланг")
            return None
        value = parse_day(raw)
        if value is None or not date(2000, 1, 1) <= value <= date(2100, 12, 31):
            self.error(name, "Сана нотўғри")
            return None
        return value

    def integer(self, name: str, *, required: bool = False, minimum: int = 0, maximum: int = 10**9) -> int | None:
        raw = self.raw(name)
        if not raw:
            if required:
                self.error(name, "Тўлдиринг")
            return None
        value = parse_int(raw)
        if value is None or not minimum <= value <= maximum:
            self.error(name, f"{minimum} дан {maximum} гача бутун сон ёзинг")
            return None
        return value

    def choice(self, name: str, options: Iterable[str], *, required: bool = True) -> str | None:
        value = self.raw(name)
        if value in set(options):
            return value
        if value or required:
            self.error(name, "Рўйхатдан танланг")
        return None

    def ident(self, name: str) -> int | None:
        """An optional id from a <select>."""
        return parse_int(self.raw(name))
