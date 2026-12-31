"""The accounting platform as an app on the phone: manifest, service worker, offline page,
signing in inside the app through the bot, and the session that never runs out while it is used."""

from __future__ import annotations

import json
import re

from tests.conftest import ADMIN
from tests.web_kit import STAFF
from web import auth, cloudflare
from web.auth import answer_app_login, describe_device, user_for_telegram

ORIGIN = "http://127.0.0.1"  # make_web's address


async def test_the_manifest_makes_the_platform_installable(web):
    response = await web.client.get("/manifest.webmanifest")  # read before anyone signs in
    assert response.status == 200
    assert response.headers["Content-Type"].startswith("application/manifest+json")
    data = json.loads(await response.text())
    assert data["display"] == "standalone" and data["start_url"] == "/" and data["scope"] == "/"
    assert data["name"] == data["short_name"] == "Hedef Global Group"
    sizes = {(icon["sizes"], icon["purpose"]) for icon in data["icons"]}
    assert sizes == {("192x192", "any"), ("512x512", "any"), ("192x192", "maskable"), ("512x512", "maskable")}
    for icon in data["icons"]:
        picture = await web.client.get(icon["src"])
        assert picture.status == 200 and picture.headers["Content-Type"] == "image/png"
        body = await picture.read()
        width, height = int.from_bytes(body[16:20], "big"), int.from_bytes(body[20:24], "big")
        assert f"{width}x{height}" == icon["sizes"]
    assert [item["url"] for item in data["shortcuts"]] == ["/tx/new?kind=in", "/tx/new?kind=out", "/reports"]

    latin = json.loads(await (await web.client.get("/manifest.webmanifest?s=latn")).text())
    assert latin["shortcuts"][0]["name"] == "Kirim" and latin["description"].startswith("Kirim-chiqim")


async def test_the_service_worker_keeps_only_the_offline_page_and_static_files(web):
    response = await web.client.get("/sw.js")
    assert response.status == 200
    assert response.headers["Content-Type"].startswith("application/javascript")
    assert response.headers["Cache-Control"] == "no-cache"  # a new version reaches phones after a deploy
    text = await response.text()
    keep = json.loads(re.search(r"const KEEP = (\[.*?\]);", text).group(1))
    assert keep[0] == "/offline" and any(path.startswith("/static/app.js?v=") for path in keep)
    for path in keep:  # everything it keeps must exist, or the phone refuses to install it
        assert (await web.client.get(path)).status == 200, path
    assert re.search(r'const VERSION = "hisob-[0-9a-f]{12}";', text)
    assert 'path === "/app" || path.startsWith("/app/")' in text  # the Telegram Mini App is left alone
    assert "{{" not in text and "{%" not in text


async def test_the_offline_page_and_the_install_banner(web):
    page = await web.get("/offline")
    assert page.status == 200 and page.has("Интернет йўқ", "data-reload", "data-back")

    sign_in = await web.get("/login")
    for part in ('rel="manifest" href="/manifest.webmanifest?s=cyrl"', 'rel="apple-touch-icon"',
                 '<b>Hedef Global Group</b>', 'name="apple-mobile-web-app-title" content="Hedef Global Group"',
                 'name="theme-color" content="#0F1B2D"', "viewport-fit=cover", "data-install hidden"):
        assert sign_in.has(part), part
    # Android: the menu items when Chrome does not offer «Install» itself, and a way out of Telegram's browser
    for part in ('data-install-for="android"', "Add to Home screen", 'data-install-for="inapp"',
                 "data-open-chrome", "Chrome&#39;да очиш", "data-copy-link", "Ҳаволани нусхалаш"):
        assert sign_in.has(part), part
    await web.login()
    home = await web.get("/")
    assert home.has("data-install hidden", "Иловани телефонга ўрнатинг", "data-open-chrome")


async def test_the_app_signs_in_through_the_bot(web):
    started = await web.post("/login/app", csrf=False)
    assert started.status == 302 and started.location == "/login/wait"
    cookie = started.headers["Set-Cookie"]
    assert cookie.startswith(f"{auth.APP_LOGIN_COOKIE}=") and "Path=/login" in cookie and "HttpOnly" in cookie

    waiting = await web.get("/login/wait")
    assert waiting.status == 200 and waiting.has("Ботда тасдиқланг")
    code = re.search(r"t\.me/test_bot\?start=in_([\w-]+)", waiting.text).group(1)
    assert f"tg://resolve?domain=test_bot&amp;start=in_{code}" in waiting.text
    assert json.loads((await web.get("/login/wait/state")).text) == {"state": "waiting"}
    assert (await web.get("/")).location == "/login"  # not in yet

    user = await user_for_telegram(web.store, web.settings.admin_ids, ADMIN, "Ali")
    assert await answer_app_login(web.store, code, user, approve=True)
    assert not await answer_app_login(web.store, code, user, approve=True)  # answered once only
    assert json.loads((await web.get("/login/wait/state")).text) == {"state": "approved"}

    signed_in = await web.get("/login/wait")
    assert signed_in.status == 302 and signed_in.location == "/"
    assert f"{auth.SESSION_COOKIE}=" in signed_in.headers["Set-Cookie"]
    assert (await web.get("/")).status == 200
    assert await web.scalar("SELECT state FROM web_app_logins") == "used"

    again = await web.get("/login/wait")  # the same confirmation never opens a second session
    assert again.status == 200 and again.has("эскирган ёки бекор қилинган")
    assert await web.scalar("SELECT COUNT(*) FROM web_sessions") == 1


async def test_only_the_browser_that_asked_gets_the_session(web):
    await web.post("/login/app", csrf=False)
    code = await web.scalar("SELECT code FROM web_app_logins")
    user = await user_for_telegram(web.store, web.settings.admin_ids, ADMIN, "Ali")
    await answer_app_login(web.store, code, user, approve=True)
    web.client.session.cookie_jar.clear()  # someone else, who knows the code but not the browser's secret
    page = await web.get("/login/wait")
    assert page.status == 200 and page.has("эскирган ёки бекор қилинган")
    assert await web.scalar("SELECT COUNT(*) FROM web_sessions") == 0


async def test_a_refused_sign_in_gets_nothing(web):
    await web.post("/login/app", csrf=False)
    code = await web.scalar("SELECT code FROM web_app_logins")
    user = await user_for_telegram(web.store, web.settings.admin_ids, ADMIN, "Ali")
    await answer_app_login(web.store, code, user, approve=False)
    assert json.loads((await web.get("/login/wait/state")).text) == {"state": "gone"}
    page = await web.get("/login/wait")
    assert page.has("эскирган ёки бекор қилинган") and (await web.get("/")).location == "/login"


async def test_sign_ins_from_other_sites_and_floods_are_refused(web, monkeypatch):
    foreign = await web.post("/login/app", csrf=False, headers={"Origin": "https://evil.example"})
    assert foreign.status == 403
    same = await web.post("/login/app", csrf=False, headers={"Origin": ORIGIN})
    assert same.status == 302

    monkeypatch.setattr(auth, "MAX_WAITING_LOGINS", 2)
    assert (await web.post("/login/app", csrf=False)).status == 302
    flood = await web.post("/login/app", csrf=False)
    assert flood.status == 429 and flood.has("жуда кўп")


async def test_the_session_cookie_is_pushed_forward_while_it_is_used(admin):
    fresh = await admin.get("/")
    assert "Set-Cookie" not in fresh.headers  # used a minute ago: nothing to renew
    await admin.store.execute("UPDATE web_sessions SET last_seen = datetime('now', '-2 hours')")
    renewed = await admin.get("/")
    cookie = renewed.headers["Set-Cookie"]
    assert cookie.startswith(f"{auth.SESSION_COOKIE}=") and "Max-Age=2592000" in cookie
    await admin.store.execute("UPDATE web_sessions SET last_seen = datetime('now', '-2 hours')")
    redirect = await admin.get("/settings")  # a redirect renews it too
    assert redirect.status == 302 and "Max-Age=2592000" in redirect.headers["Set-Cookie"]


def test_devices_are_named_for_the_bot_s_question():
    iphone_safari = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 "
                     "(KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1")
    iphone_app = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile"
    android = ("Mozilla/5.0 (Linux; Android 14; SM-S918B) AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/131.0.0.0 Mobile Safari/537.36")
    edge = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0")
    assert describe_device(iphone_safari) == "iPhone · Safari"
    assert describe_device(iphone_app) == "iPhone"  # the app on the home screen
    assert describe_device(android) == "Android · Chrome"
    assert describe_device(edge) == "Windows · Edge"
    assert describe_device("") == ""


async def test_the_app_settings_page(admin):
    page = await admin.get("/settings/app")
    assert page.status == 200
    assert page.has("Телефонга ўрнатиш", ORIGIN, "CLOUDFLARE_API_TOKEN", "Edit Cloudflare Workers")

    await admin.store.set_setting(cloudflare.URL_SETTING, "https://hisob.hedef-global-group.workers.dev")
    await admin.store.set_setting(cloudflare.STATUS_SETTING, json.dumps(
        {"at": "2026-12-31 10:00:00", "ok": True, "url": "https://hisob.hedef-global-group.workers.dev", "error": ""}))
    connected = await admin.get("/settings/app")
    assert connected.has("https://hisob.hedef-global-group.workers.dev", "Уланган")

    await admin.add_staff()
    await admin.login(STAFF, "Vali")
    assert (await admin.get("/settings/app")).status == 403  # settings are for admins
