"""A browser stand-in for the web platform tests: signs in through a bot link and posts forms with CSRF."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html import unescape

import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer

from bot.config import Settings
from tests.conftest import ADMIN, make_settings
from web.app import create_app, prepare_store
from web.auth import create_login_token, user_for_telegram
from web.store import Store

STAFF = 5000


@dataclass
class Page:
    status: int
    text: str
    location: str = ""
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def plain(self) -> str:
        """The page with thin and no-break spaces (used inside amounts) as ordinary spaces."""
        return self.text.replace("\u202f", " ").replace("\u00a0", " ")

    def has(self, *parts: str) -> bool:
        return all(part in self.plain for part in parts)

    def field(self, name: str) -> str:
        """The value of an <input name=...> on the page."""
        match = re.search(rf'name="{re.escape(name)}" value="([^"]*)"', self.text)
        return unescape(match.group(1)) if match else ""

    def error_texts(self) -> list[str]:
        return [unescape(text) for text in re.findall(r'<p class="field-error">([^<]*)</p>', self.text)]


class WebClient:
    def __init__(self, client: TestClient, store: Store, settings: Settings) -> None:
        self.client = client
        self.store = store
        self.settings = settings
        self.csrf = ""

    async def login(self, telegram_id: int = ADMIN, name: str = "Ali") -> None:
        user = await user_for_telegram(self.store, self.settings.admin_ids, telegram_id, name)
        assert user is not None, "no access"
        token = await create_login_token(self.store, user)
        response = await self.client.post(f"/login/{token}", allow_redirects=False)
        assert response.status == 302, await response.text()
        self.csrf = await self.store.scalar(
            "SELECT csrf FROM web_sessions WHERE user_id = ? ORDER BY rowid DESC LIMIT 1", (user.id,)
        )

    async def add_staff(self, telegram_id: int = STAFF, name: str = "Vali") -> None:
        await self.store.execute(
            "INSERT INTO web_users (telegram_id, name, role, source) VALUES (?, ?, 'staff', 'manual')",
            (telegram_id, name),
        )

    async def get(self, path: str) -> Page:
        response = await self.client.get(path, allow_redirects=False)
        return Page(response.status, await response.text(), response.headers.get("Location", ""),
                    dict(response.headers))

    async def post(self, path: str, data: dict[str, object] | None = None, *, csrf: bool = True,
                   headers: dict[str, str] | None = None) -> Page:
        payload = {key: str(value) for key, value in (data or {}).items()}
        if csrf:
            payload.setdefault("csrf", self.csrf)
        response = await self.client.post(path, data=payload, allow_redirects=False, headers=headers)
        return Page(response.status, await response.text(), response.headers.get("Location", ""),
                    dict(response.headers))

    async def follow(self, page: Page) -> Page:
        assert page.status == 302, (page.status, page.error_texts(), page.text[:2000])
        return await self.get(page.location)

    async def one(self, sql: str, params: tuple = ()):
        return await self.store.one(sql, params)

    async def scalar(self, sql: str, params: tuple = ()):
        return await self.store.scalar(sql, params)


async def make_web(tmp_path, modules=None, **overrides) -> tuple[WebClient, TestClient, Store]:
    settings = make_settings(web_base_url="http://127.0.0.1", **overrides)
    store = Store(tmp_path / "web.db")
    await prepare_store(store, settings, modules)
    app = create_app(store, settings, bot_username="test_bot", modules=modules, strict=True)
    client = TestClient(TestServer(app))
    await client.start_server()
    return WebClient(client, store, settings), client, store


@pytest_asyncio.fixture
async def web(tmp_path):
    kit, client, store = await make_web(tmp_path)
    yield kit
    await client.close()
    await store.close()


@pytest_asyncio.fixture
async def admin(web):
    await web.login()
    return web
