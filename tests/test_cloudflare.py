"""The platform's own Cloudflare address: the server uploads the Worker by itself (against a stand-in
for Cloudflare's API here), and the Worker passes requests on (run with Node when it is installed)."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestServer

from bot.i18n import t
from tests.conftest import ADMIN, make_settings
from web import cloudflare
from web.app import prepare_store
from web.keys import BOT, DB, SETTINGS, STORE
from web.store import Store

ACCOUNT = "0123456789abcdef0123456789abcdef"
TOKEN = "cf-test-token"
SERVER = "https://hedef-production.up.railway.app"
UZ = "uz_cyrl"


@dataclass
class FakeCloudflare:
    """Answers like api.cloudflare.com/client/v4 for the calls the server makes."""

    subdomain: str | None = None
    taken: set[str] = field(default_factory=set)
    busy: int = 0  # this many answers are «503» first
    calls: list[str] = field(default_factory=list)
    script: dict = field(default_factory=dict)
    enabled: dict | None = None

    @staticmethod
    def _error(code: int, message: str, status: int) -> web.Response:
        return web.json_response({"success": False, "errors": [{"code": code, "message": message}], "result": None},
                                 status=status)

    @staticmethod
    def _ok(result) -> web.Response:
        return web.json_response({"success": True, "errors": [], "messages": [], "result": result})

    @web.middleware
    async def check(self, request: web.Request, handler):
        self.calls.append(f"{request.method} {request.path.removeprefix('/client/v4')}")
        if self.busy:
            self.busy -= 1
            return self._error(10013, "Service unavailable", 503)
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._error(10000, "Authentication error", 403)
        return await handler(request)

    async def accounts(self, request: web.Request) -> web.Response:
        return self._ok([{"id": ACCOUNT, "name": "Hedef"}])

    async def get_subdomain(self, request: web.Request) -> web.Response:
        if self.subdomain is None:
            return self._error(10007, "workers.api.error.not_found", 404)
        return self._ok({"subdomain": self.subdomain})

    async def put_subdomain(self, request: web.Request) -> web.Response:
        name = (await request.json())["subdomain"]
        if name in self.taken:
            return self._error(10032, "This subdomain is unavailable", 409)
        self.subdomain = name
        return self._ok({"subdomain": name})

    async def upload(self, request: web.Request) -> web.Response:
        reader = await request.multipart()
        while (part := await reader.next()) is not None:
            self.script[part.name] = {"type": part.headers.get("Content-Type"), "filename": part.filename,
                                      "data": await part.read()}
        return self._ok({"id": request.match_info["name"]})

    async def enable(self, request: web.Request) -> web.Response:
        self.enabled = await request.json()
        return self._ok({"enabled": True, "previews_enabled": False})

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self.check])
        base = "/client/v4/accounts"
        app.router.add_get(base, self.accounts)
        app.router.add_get(base + "/{account}/workers/subdomain", self.get_subdomain)
        app.router.add_put(base + "/{account}/workers/subdomain", self.put_subdomain)
        app.router.add_put(base + "/{account}/workers/scripts/{name}", self.upload)
        app.router.add_post(base + "/{account}/workers/scripts/{name}/subdomain", self.enable)
        return app


@pytest_asyncio.fixture
async def stand_in(monkeypatch):
    monkeypatch.setattr(cloudflare, "FIRST_DELAY", 0)
    monkeypatch.setattr(cloudflare, "RETRY_DELAYS", (0, 0, 0))
    fake = FakeCloudflare()
    server = TestServer(fake.app())
    await server.start_server()
    fake.api = str(server.make_url("/client/v4"))
    yield fake
    await server.close()


@pytest_asyncio.fixture
async def platform(tg, seeded_db, tmp_path):
    """What cloudflare.run reads from the web app: the store, settings, the bot and its database."""
    store = Store(tmp_path / "web.db")
    settings = make_settings(web_base_url=SERVER, cloudflare_token=TOKEN)
    await prepare_store(store, settings)
    app = web.Application()
    app[STORE], app[SETTINGS], app[BOT], app[DB] = store, settings, tg.bot, seeded_db
    yield app, tg
    await store.close()


def _with(app: web.Application, **changes) -> None:
    app._frozen = False  # a test-only change of settings between runs
    values = {"web_base_url": SERVER, "cloudflare_token": TOKEN, **changes}
    app[SETTINGS] = make_settings(**values)


async def test_the_server_puts_the_platform_on_cloudflare(platform, stand_in):
    app, tg = platform
    await cloudflare.run(app, stand_in.api)

    url = "https://hisob.hedef-global-group.workers.dev"  # a new account gets a name after the company
    assert await cloudflare.app_url(app[STORE]) == url
    status = await cloudflare.status(app[STORE])
    assert status["ok"] is True and status["url"] == url and status["error"] == ""
    assert stand_in.calls == [
        "GET /accounts", f"GET /accounts/{ACCOUNT}/workers/subdomain", f"PUT /accounts/{ACCOUNT}/workers/subdomain",
        f"PUT /accounts/{ACCOUNT}/workers/scripts/hisob",
        f"POST /accounts/{ACCOUNT}/workers/scripts/hisob/subdomain",
    ]
    metadata = json.loads(stand_in.script["metadata"]["data"])
    assert stand_in.script["metadata"]["type"] == "application/json"
    assert metadata["main_module"] == "worker.js" and metadata["compatibility_date"]
    assert metadata["bindings"] == [{"type": "plain_text", "name": "ORIGIN", "text": SERVER}]
    module = stand_in.script["worker.js"]
    assert module["type"] == "application/javascript+module" and module["filename"] == "worker.js"
    assert module["data"] == cloudflare.WORKER_JS.read_bytes()
    assert stand_in.enabled == {"enabled": True, "previews_enabled": False}

    message = tg.session.last(ADMIN)  # the admins get the address once
    assert message.text == t(UZ, "cf_ready", url=url)
    assert [(button.text, button.url) for button in message.buttons()] == [(t(UZ, "btn_cf_open"), url)]
    sent = len(tg.session.chat(ADMIN))
    stand_in.calls.clear()
    await cloudflare.run(app, stand_in.api)  # every start-up uploads it again (the server address may move)
    assert f"PUT /accounts/{ACCOUNT}/workers/subdomain" not in stand_in.calls
    assert f"PUT /accounts/{ACCOUNT}/workers/scripts/hisob" in stand_in.calls
    assert len(tg.session.chat(ADMIN)) == sent  # same address: no new message


async def test_an_account_s_own_or_a_free_workers_dev_name_is_used(platform, stand_in):
    app, _ = platform
    stand_in.subdomain = "acme"
    await cloudflare.run(app, stand_in.api)
    assert await cloudflare.app_url(app[STORE]) == "https://hisob.acme.workers.dev"

    stand_in.subdomain, stand_in.taken = None, {"hedef-global-group"}
    await cloudflare.run(app, stand_in.api)
    url = await cloudflare.app_url(app[STORE])
    assert url.startswith("https://hisob.hedef-global-group-") and url.endswith(".workers.dev")


async def test_a_wrong_token_is_reported_once(platform, stand_in):
    app, tg = platform
    _with(app, cloudflare_token="wrong")
    await cloudflare.run(app, stand_in.api)
    status = await cloudflare.status(app[STORE])
    assert status["ok"] is False and status["error"] == "10000: Authentication error"
    assert await cloudflare.app_url(app[STORE]) == ""
    assert tg.session.last(ADMIN).text == t(UZ, "cf_failed", error="10000: Authentication error")
    sent = len(tg.session.chat(ADMIN))
    await cloudflare.run(app, stand_in.api)  # the same problem after a restart: no second message
    assert len(tg.session.chat(ADMIN)) == sent


async def test_a_busy_cloudflare_is_tried_again(platform, stand_in):
    app, _ = platform
    stand_in.busy = 2
    await cloudflare.run(app, stand_in.api)
    assert await cloudflare.app_url(app[STORE]) == "https://hisob.hedef-global-group.workers.dev"


async def test_without_a_token_or_an_address_nothing_is_uploaded(platform, stand_in):
    app, _ = platform
    store = app[STORE]
    await store.set_setting(cloudflare.URL_SETTING, "https://hisob.old.workers.dev")
    _with(app, cloudflare_token="")
    await cloudflare.run(app, stand_in.api)  # turned off: the bot's links go back to the server's own address
    assert await cloudflare.app_url(store) == "" and stand_in.calls == []

    _with(app, web_base_url="")
    await cloudflare.run(app, stand_in.api)
    assert (await cloudflare.status(store))["error"] == "no_public_address" and stand_in.calls == []


def test_names_for_addresses():
    assert cloudflare.slug("Hedef Global Group") == "hedef-global-group"
    assert cloudflare.slug("Hedef Türkiye") == "hedef-turkiye"
    assert cloudflare.slug("Işık Ev  2") == "isik-ev-2"
    assert cloudflare.slug("!!!") == ""


WORKER_TEST = r"""
import http from "node:http";
import worker from "./worker.mjs";

const results = [];
function check(name, ok, detail) { results.push({ name, ok, detail }); }

const server = http.createServer((req, res) => {
  let body = "";
  req.on("data", (chunk) => { body += chunk; });
  req.on("end", () => {
    if (req.url === "/moved") { res.writeHead(302, { Location: `http://127.0.0.1:${server.address().port}/login` }); res.end(); return; }
    if (req.url === "/away") { res.writeHead(302, { Location: "https://t.me/hedefturkiye_bot" }); res.end(); return; }
    res.writeHead(200, { "Content-Type": "application/json", "Set-Cookie": "hisob_session=abc; HttpOnly; Path=/" });
    res.end(JSON.stringify({ method: req.method, url: req.url, origin: req.headers["origin"] || null,
      host: req.headers["host"], forwardedHost: req.headers["x-forwarded-host"],
      forwardedProto: req.headers["x-forwarded-proto"], body }));
  });
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const env = { ORIGIN: `http://127.0.0.1:${server.address().port}` };
const here = "https://hedef-hisob.example.workers.dev";

const own = await worker.fetch(new Request(`${here}/tx/new?kind=in`, { method: "POST",
  headers: { Origin: here, "Content-Type": "application/x-www-form-urlencoded" }, body: "amount=5&csrf=x" }), env);
const seen = await own.json();
check("passes the path, method and form", seen.method === "POST" && seen.url === "/tx/new?kind=in" && seen.body === "amount=5&csrf=x", seen);
check("vouches for its own forms", seen.origin === env.ORIGIN, seen.origin);
check("tells the server its address", seen.forwardedHost === "hedef-hisob.example.workers.dev" && seen.forwardedProto === "https", seen);
check("talks to the server by the server's name", seen.host === new URL(env.ORIGIN).host, seen.host);
check("passes cookies back", (own.headers.get("set-cookie") || "").startsWith("hisob_session=abc"), own.headers.get("set-cookie"));

const foreign = await (await worker.fetch(new Request(`${here}/logout`, { method: "POST",
  headers: { Origin: "https://evil.example" }, body: "csrf=x" }), env)).json();
check("leaves other sites' forms foreign", foreign.origin === "https://evil.example", foreign.origin);

const moved = await worker.fetch(new Request(`${here}/moved`), env);
check("keeps redirects on its own address", moved.status === 302 && moved.headers.get("location") === `${here}/login`, moved.headers.get("location"));
const away = await worker.fetch(new Request(`${here}/away`), env);
check("leaves redirects to other sites alone", away.headers.get("location") === "https://t.me/hedefturkiye_bot", away.headers.get("location"));

const down = await worker.fetch(new Request(`${here}/`), { ORIGIN: "http://127.0.0.1:1" });
check("says so when the server is down", down.status === 502, down.status);

server.close();
console.log(JSON.stringify(results));
console.log(results.every((item) => item.ok) ? "ALL OK" : "FAILED");
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_the_worker_passes_requests_on_and_vouches_only_for_its_own_forms(tmp_path):
    (tmp_path / "worker.mjs").write_bytes(cloudflare.WORKER_JS.read_bytes())
    (tmp_path / "test.mjs").write_text(WORKER_TEST, encoding="utf-8")
    done = subprocess.run(["node", "test.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False)
    failed = [item for item in json.loads(done.stdout.splitlines()[0]) if not item["ok"]] if done.stdout else []
    assert done.returncode == 0 and "ALL OK" in done.stdout, (failed, done.stderr[-2000:])
