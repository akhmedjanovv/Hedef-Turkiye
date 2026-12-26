"""The Mini App's API as Telegram's app would call it: initData signed with the bot token."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import pytest_asyncio
from aiohttp import FormData
from aiohttp.test_utils import TestClient, TestServer

from bot.config import Settings
from bot.db import Database
from bot.i18n import set_default_lang
from tests.conftest import ADMIN, make_settings
from tests.telegram_mock import MockSession, make_bot
from web.app import create_app, prepare_store
from web.miniapp.common import reset_limits
from web.store import Store


def sign_init_data(token: str, user_id: int, *, first_name: str = "Ali", language_code: str = "uz",
                   auth_date: float | None = None, is_bot: bool = False, **extra: Any) -> str:
    """What Telegram puts in ``Telegram.WebApp.initData`` for this person."""
    user = {"id": user_id, "first_name": first_name, "username": f"user{user_id}", "language_code": language_code,
            "allows_write_to_pm": True}
    if is_bot:
        user["is_bot"] = True
    fields = {
        "auth_date": str(int(time.time() if auth_date is None else auth_date)),
        "query_id": "AAHtest",
        "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False),
        **{key: str(value) for key, value in extra.items()},
    }
    check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


@dataclass
class Reply:
    status: int
    data: Any

    @property
    def error(self) -> str | None:
        return self.data.get("error") if isinstance(self.data, dict) else None


class AppApi:
    def __init__(self, client: TestClient, settings: Settings, db: Database, session: MockSession) -> None:
        self.client = client
        self.settings = settings
        self.db = db
        self.session = session

    def headers(self, user_id: int, **kwargs: Any) -> dict[str, str]:
        return {"X-Init-Data": sign_init_data(self.settings.bot_token, user_id, **kwargs)}

    async def get(self, user_id: int, path: str) -> Reply:
        response = await self.client.get(f"/app/api/{path}", headers=self.headers(user_id))
        return Reply(response.status, await response.json())

    async def post(self, user_id: int, path: str, body: Any = None) -> Reply:
        response = await self.client.post(f"/app/api/{path}", json=body or {}, headers=self.headers(user_id))
        return Reply(response.status, await response.json())

    async def upload(self, user_id: int, path: str, data: bytes, *, field: str = "photo",
                     filename: str = "photo.jpg", content_type: str = "image/jpeg") -> Reply:
        form = FormData()
        form.add_field(field, data, filename=filename, content_type=content_type)
        response = await self.client.post(f"/app/api/{path}", data=form, headers=self.headers(user_id))
        return Reply(response.status, await response.json())

    async def send_video(self, user_id: int, prop_id: int, data: bytes) -> Reply:
        """A video the way the editor sends it: started, then part by part."""
        base = f"admin/properties/{prop_id}/videos"
        start = await self.post(user_id, f"{base}/start", {"size": len(data)})
        if start.status != 200:
            return start
        upload, step, offset = start.data["upload"], start.data["chunk"], 0
        while True:
            reply = await self.part(user_id, f"{base}/part?upload={upload}&offset={offset}", data[offset:offset + step])
            if reply.status != 200 or reply.data.get("done"):
                return reply
            offset = reply.data["received"]

    async def part(self, user_id: int, path: str, data: bytes) -> Reply:
        return await self.upload(user_id, path, data, field="chunk", filename="part.bin",
                                 content_type="application/octet-stream")

    async def ok(self, user_id: int, path: str, body: Any = None) -> Any:
        reply = await (self.post(user_id, path, body) if body is not None else self.get(user_id, path))
        assert reply.status == 200, reply
        return reply.data

    async def open_app(self) -> None:
        await self.db.set_app_setting("miniapp_open", "1")

    async def add_house(self, **fields: Any) -> dict[str, Any]:
        data = {"kind": "hostel", "name": "Fatih uyi", "district": "Fatih", "address": "Aksaray 12",
                "price": 80, "min_nights": 3, "max_guests": 6, "lat": 41.0094, "lon": 28.9561, "is_active": True,
                "audience": ["student", "family", "other"], **fields}
        return await self.ok(ADMIN, "admin/properties", data)

    async def add_apartment(self, **fields: Any) -> dict[str, Any]:
        data = {"kind": "apartment", "name": "Esenyurt 2+1", "district": "Fatih", "price": 450, "deposit": 450,
                "min_months": 6, "layout": "2+1", "is_active": True, "audience": ["student", "family", "other"],
                **fields}
        return await self.ok(ADMIN, "admin/properties", data)


@pytest_asyncio.fixture
async def app_api(db, tmp_path):
    settings = make_settings(web_base_url="https://hedef.example", db_path=tmp_path / "bot.db")
    set_default_lang(settings.default_lang)
    reset_limits()
    store = Store(tmp_path / "web.db")
    await prepare_store(store, settings)
    session = MockSession()
    bot = make_bot(session)
    app = create_app(store, settings, bot=bot, bot_username="test_bot", db=db, strict=True)
    client = TestClient(TestServer(app))
    await client.start_server()
    try:
        yield AppApi(client, settings, db, session)
    finally:
        await client.close()
        await store.close()
