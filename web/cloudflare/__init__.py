"""The platform's own address on Cloudflare: https://hisob.<account>.workers.dev

With CLOUDFLARE_API_TOKEN set (Railway → Variables), the server puts a small Worker (worker.js next
to this file) on the owner's Cloudflare account each time it starts. The Worker passes every request
on to this server, so the data stays in one place next to the bot, and the address always points at
the server's current Railway address. The address is saved: the bot's sign-in links point there,
«Созламалар → Илова» shows it, and the admins get it in the bot the first time (or when it changes).
Without the variable, the platform has only its Railway address.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import secrets
import unicodedata
from pathlib import Path
from typing import Any

import aiohttp
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiohttp import web

from bot.config import Settings
from bot.i18n import t
from web.keys import BOT, DB, SETTINGS, STORE
from web.render import COMPANY_NAME
from web.store import Store, db_time, utc_now

logger = logging.getLogger(__name__)

API = "https://api.cloudflare.com/client/v4"
WORKER_JS = Path(__file__).with_name("worker.js")
SCRIPT = "hisob"
COMPATIBILITY_DATE = "2024-09-23"
URL_SETTING = "app_url"  # the Worker's address, or empty: people open the server's own address
STATUS_SETTING = "cloudflare_status"  # JSON {"at", "ok", "url", "error"} for «Созламалар → Илова»
FIRST_DELAY = 20  # seconds after start-up: the bot is answering by then
RETRY_DELAYS = (60, 300, 900)  # when Cloudflare cannot be reached
TASK = web.AppKey("cloudflare_task", asyncio.Task)
_ACCOUNT_ID = re.compile(r"[0-9a-f]{32}")
_SUBDOMAIN = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class CloudflareError(Exception):
    """Cloudflare said no (a wrong token, a missing permission...): trying again will not help."""


class CloudflareBusy(Exception):
    """Cloudflare answered with a server error or «too many requests»: worth another try later."""


def slug(text: str) -> str:
    """«Hedef Türkiye» → «hedef-turkiye»: a name allowed in an address."""
    plain = unicodedata.normalize("NFKD", text.replace("ı", "i")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:40].strip("-")


async def _call(http: aiohttp.ClientSession, method: str, url: str, **kwargs: Any) -> Any:
    """One API call: Cloudflare's «result», or an error with Cloudflare's own explanation."""
    async with http.request(method, url, **kwargs) as response:
        status = response.status
        try:
            body = await response.json(content_type=None)
        except ValueError:
            body = None
    if isinstance(body, dict) and body.get("success") is True:
        return body.get("result")
    errors = body.get("errors") if isinstance(body, dict) else None
    text = "; ".join(
        f"{error.get('code')}: {error.get('message')}" for error in errors or [] if isinstance(error, dict)
    ) or f"HTTP {status}"
    if status >= 500 or status == 429:
        raise CloudflareBusy(text)
    raise CloudflareError(text)


async def _account(http: aiohttp.ClientSession, api: str) -> str:
    result = await _call(http, "GET", f"{api}/accounts", params={"per_page": "50"})
    accounts = [item["id"] for item in result or [] if isinstance(item, dict) and isinstance(item.get("id"), str)]
    accounts = [item for item in accounts if _ACCOUNT_ID.fullmatch(item)]
    if not accounts:
        raise CloudflareError("the token does not see any Cloudflare account")
    if len(accounts) > 1:
        logger.info("The Cloudflare token sees %d accounts; using the first. Set CLOUDFLARE_ACCOUNT_ID to choose.",
                    len(accounts))
    return accounts[0]


async def _subdomain(http: aiohttp.ClientSession, api: str, account: str) -> str:
    """The account's own part of workers.dev addresses; a new account gets one named after the company."""
    url = f"{api}/accounts/{account}/workers/subdomain"
    try:
        result = await _call(http, "GET", url)
    except CloudflareError:
        result = None  # a new account has none yet
    name = result.get("subdomain") if isinstance(result, dict) else None
    if isinstance(name, str) and _SUBDOMAIN.fullmatch(name):
        return name
    base = slug(COMPANY_NAME)
    error = CloudflareError("cannot choose a workers.dev name")
    for candidate in (base, f"{base}-{secrets.randbelow(9000) + 1000}", f"{base}-{secrets.randbelow(9000) + 1000}"):
        try:
            result = await _call(http, "PUT", url, json={"subdomain": candidate})
        except CloudflareError as refused:  # taken by someone else: another name
            error = refused
            continue
        name = result.get("subdomain") if isinstance(result, dict) else None
        return name if isinstance(name, str) and _SUBDOMAIN.fullmatch(name) else candidate
    raise error


async def _upload(http: aiohttp.ClientSession, api: str, account: str, origin: str) -> None:
    metadata = {"main_module": "worker.js", "compatibility_date": COMPATIBILITY_DATE,
                "bindings": [{"type": "plain_text", "name": "ORIGIN", "text": origin}]}
    form = aiohttp.FormData()
    form.add_field("metadata", json.dumps(metadata), content_type="application/json")
    form.add_field("worker.js", WORKER_JS.read_bytes(), filename="worker.js",
                   content_type="application/javascript+module")
    await _call(http, "PUT", f"{api}/accounts/{account}/workers/scripts/{SCRIPT}", data=form)


async def deploy(http: aiohttp.ClientSession, settings: Settings, api: str = API) -> str:
    """Put the Worker on the account and open its workers.dev address; returns that address."""
    account = settings.cloudflare_account or await _account(http, api)
    subdomain = await _subdomain(http, api, account)
    await _upload(http, api, account, settings.web_base_url.rstrip("/"))
    await _call(http, "POST", f"{api}/accounts/{account}/workers/scripts/{SCRIPT}/subdomain",
                json={"enabled": True, "previews_enabled": False})
    return f"https://{SCRIPT}.{subdomain}.workers.dev"


# ------------------------------------------------------------------ status


async def app_url(store: Store) -> str:
    """The address people should open: the Cloudflare one once it works, else empty."""
    return await store.get_setting(URL_SETTING)


async def status(store: Store) -> dict[str, Any]:
    try:
        value = json.loads(await store.get_setting(STATUS_SETTING) or "{}")
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


async def _save_status(store: Store, *, ok: bool, url: str = "", error: str = "") -> None:
    await store.set_setting(STATUS_SETTING, json.dumps(
        {"at": db_time(utc_now()), "ok": ok, "url": url, "error": error[:300]}, ensure_ascii=False))


async def _tell_admins(app: web.Application, key: str, **values: Any) -> None:
    bot, db, settings = app[BOT], app[DB], app[SETTINGS]
    if bot is None or db is None:
        return
    from bot.services.notify import send_to_admins  # the bot's helpers, only when running with the bot

    def message(lang: str) -> tuple[str, InlineKeyboardMarkup | None]:
        url = values.get("url", "")
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_cf_open"), url=url)]]
                                      ) if url else None
        return t(lang, key, **values), markup

    try:
        await send_to_admins(bot, db, settings, message)
    except Exception:  # a message that cannot go must not stop anything
        logger.exception("Cannot tell the admins about the Cloudflare address")


async def run(app: web.Application, api: str = API) -> None:
    """At start-up: upload the Worker (or forget the address when Cloudflare is turned off)."""
    store, settings = app[STORE], app[SETTINGS]
    if not settings.cloudflare_token:
        if await app_url(store):  # turned off: the bot's links go back to the server's own address
            await store.set_setting(URL_SETTING, "")
            await store.set_setting(STATUS_SETTING, "")
        return
    if not settings.web_base_url.startswith("https://"):
        await _save_status(store, ok=False, error="no_public_address")
        return
    await asyncio.sleep(FIRST_DELAY)
    headers = {"Authorization": f"Bearer {settings.cloudflare_token}"}
    for delay in (*RETRY_DELAYS, None):
        try:
            async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=60)) as http:
                url = await deploy(http, settings, api)
        except CloudflareError as error:
            await _failed(app, str(error))
            return
        except (CloudflareBusy, aiohttp.ClientError, TimeoutError) as error:
            logger.warning("Cloudflare cannot be reached now: %s", error)
            if delay is None:
                await _failed(app, f"Cloudflare is not answering: {error}")
                return
            await asyncio.sleep(delay)
            continue
        await _ready(app, url)
        return


async def _ready(app: web.Application, url: str) -> None:
    store = app[STORE]
    before = await app_url(store)
    await store.set_setting(URL_SETTING, url)
    await _save_status(store, ok=True, url=url)
    logger.info("The platform's Cloudflare address: %s", url)
    if url != before:
        await _tell_admins(app, "cf_ready", url=url)


async def _failed(app: web.Application, error: str) -> None:
    store = app[STORE]
    before = await status(store)
    await _save_status(store, ok=False, url=await app_url(store), error=error)
    logger.warning("The platform could not be put on Cloudflare: %s", error)
    if before.get("error") != error[:300]:  # the same problem again after a restart: no new message
        await _tell_admins(app, "cf_failed", error=_escape(error))


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ------------------------------------------------------------------ set-up


def setup(app: web.Application) -> None:
    app.on_startup.append(_start)
    app.on_cleanup.append(_stop)


async def _start(app: web.Application) -> None:
    if app[BOT] is None:  # tests and a platform started without the bot
        return
    app[TASK] = asyncio.create_task(_guarded(app))


async def _guarded(app: web.Application) -> None:
    try:
        await run(app)
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Setting up the Cloudflare address failed")


async def _stop(app: web.Application) -> None:
    task = app.get(TASK)
    if task is not None and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

