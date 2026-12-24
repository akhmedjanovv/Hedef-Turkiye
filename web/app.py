"""The web application: sign-in pages, the home page, security checks and the server start-up."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from urllib.parse import urlsplit

from aiohttp import web

from bot.config import Settings
from web import miniapp
from web.auth import (
    SESSION_COOKIE,
    SESSION_TTL,
    csrf_ok,
    end_session,
    load_session,
    peek_login_token,
    set_script,
    start_session,
    sync_env_admins,
)
from web.i18n import SCRIPTS
from web.keys import BOT, BOT_USERNAME, DB, JINJA, LINKS, MODULES, NAV, SESSION, SETTINGS, STORE
from web.miniapp import CSP as MINIAPP_CSP
from web.miniapp import is_miniapp_path
from web.module import Module
from web.render import WEB_DIR, current_session, current_user, local_path, make_env, render
from web.store import Store

logger = logging.getLogger(__name__)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
)
_PUBLIC_PREFIXES = ("/static/", "/login")
_ERROR_TEXTS = {
    403: ("Рухсат йўқ", "Бу саҳифа фақат админлар учун ёки сессия эскирган."),
    404: ("Саҳифа топилмади", "Ҳавола нотўғри ёки ёзув ўчирилган."),
    405: ("Саҳифа топилмади", "Ҳавола нотўғри."),
    500: ("Хатолик юз берди", "Нимадир ишламади. Саҳифани янгиланг; такрорланса, админга айтинг."),
}


# ------------------------------------------------------------- middlewares


def _secure_headers(response: web.StreamResponse, path: str = "") -> None:
    headers = response.headers
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("Referrer-Policy", "same-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if is_miniapp_path(path):  # Telegram Web shows the Mini App in a frame
        headers.setdefault("Content-Security-Policy", MINIAPP_CSP)
        return
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Content-Security-Policy", CSP)


@web.middleware
async def headers_middleware(request: web.Request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        _secure_headers(exc, request.path)
        raise
    _secure_headers(response, request.path)
    if not request.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@web.middleware
async def error_middleware(request: web.Request, handler):
    if is_miniapp_path(request.path):  # the Mini App answers with its own JSON errors
        return await handler(request)
    try:
        return await handler(request)
    except web.HTTPException as exc:
        if exc.status in _ERROR_TEXTS and request.method in ("GET", "HEAD", "POST"):
            return await _error_page(request, exc.status)
        raise
    except Exception:
        logger.exception("Error on %s %s", request.method, request.path)
        return await _error_page(request, 500)


async def _error_page(request: web.Request, status: int) -> web.Response:
    title, text = _ERROR_TEXTS[status]
    try:
        return await render(request, "error.html", {"code": status, "title": title, "text": text}, status=status)
    except Exception:  # the error page itself must never fail
        logger.exception("Cannot render the error page")
        return web.Response(text=f"{status}", status=status)


def _same_origin(request: web.Request) -> bool:
    """Forms may only be sent from the platform's own pages. The public address counts too,
    in case a hosting proxy (Railway) passes the request on with another Host header."""
    origin = request.headers.get("Origin")
    if not origin or origin == "null":
        return origin is None
    netloc = urlsplit(origin).netloc.lower()
    public = urlsplit(request.app[SETTINGS].web_base_url).netloc.lower()
    return netloc == request.host.lower() or (bool(public) and netloc == public)


@web.middleware
async def auth_middleware(request: web.Request, handler):
    # The Mini App checks Telegram's signature on each call instead of a session cookie.
    if request.path == "/health" or request.path.startswith(_PUBLIC_PREFIXES) or is_miniapp_path(request.path):
        return await handler(request)
    session = await load_session(request.app[STORE], request.cookies.get(SESSION_COOKIE))
    if session is None:
        if request.method in ("GET", "HEAD"):
            raise web.HTTPFound("/login")
        raise web.HTTPForbidden(text="no session")
    request[SESSION] = session
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        data = await request.post()
        if not _same_origin(request) or not csrf_ok(session, data.get("csrf")):
            raise web.HTTPForbidden(text="bad csrf")
    return await handler(request)


# ------------------------------------------------------------------ pages


async def health(request: web.Request) -> web.Response:
    return web.Response(text="ok")


def _cookie_secure(settings: Settings) -> bool:
    return settings.web_base_url.startswith("https://")


async def login_page(request: web.Request) -> web.Response:
    if await load_session(request.app[STORE], request.cookies.get(SESSION_COOKIE)):
        raise web.HTTPFound("/")
    return await render(request, "login.html", {"error": "", "bot_username": request.app[BOT_USERNAME]})


async def _bad_link(request: web.Request) -> web.Response:
    response = await render(
        request, "login.html",
        {"error": "Бу ҳавола эскирган ёки ишлатиб бўлинган.", "bot_username": request.app[BOT_USERNAME]},
        status=400,
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


async def login_confirm(request: web.Request) -> web.Response:
    """The link from the bot opens this page; the sign-in itself is a POST, so link previews
    and scanners that only look at the link can't use it up."""
    user = await peek_login_token(request.app[STORE], request.match_info["token"])
    if user is None:
        return await _bad_link(request)
    # «same-origin» (not «no-referrer»): with no-referrer browsers send «Origin: null» with the form,
    # and the origin check below would refuse the sign-in. The link still never leaves this site.
    return await render(request, "login_confirm.html", {"person": user})


async def login_submit(request: web.Request) -> web.Response:
    if not _same_origin(request):
        raise web.HTTPForbidden(text="bad origin")
    result = await start_session(request.app[STORE], request.match_info["token"])
    if result is None:
        return await _bad_link(request)
    _, session_token = result
    response = web.HTTPFound("/")
    response.set_cookie(
        SESSION_COOKIE, session_token, max_age=int(SESSION_TTL.total_seconds()), path="/",
        httponly=True, samesite="Lax", secure=_cookie_secure(request.app[SETTINGS]),
    )
    raise response


async def logout(request: web.Request) -> web.Response:
    await end_session(request.app[STORE], current_session(request))
    response = web.HTTPFound("/login")
    response.del_cookie(SESSION_COOKIE, path="/")
    raise response


async def switch_script(request: web.Request) -> web.Response:
    data = await request.post()
    script = data.get("script")
    if script in SCRIPTS:
        await set_script(request.app[STORE], current_user(request), str(script))
    raise web.HTTPFound(local_path(data.get("back"), "/"))


async def dashboard(request: web.Request) -> web.Response:
    widgets = []
    for module in request.app[MODULES]:
        if module.dashboard is not None:
            widgets.extend(await module.dashboard(request))
    widgets.sort(key=lambda widget: widget.order)
    return await render(request, "dashboard.html", {"widgets": widgets})


# ------------------------------------------------------------------ set-up


def create_app(store: Store, settings: Settings, *, bot=None, bot_username: str = "",
               modules: Sequence[Module] | None = None, strict: bool = False, db=None) -> web.Application:
    if modules is None:
        from web.modules import MODULES as DEFAULT_MODULES

        modules = DEFAULT_MODULES
    app = web.Application(
        middlewares=[headers_middleware, error_middleware, auth_middleware], client_max_size=4 * 1024 * 1024
    )
    app[STORE] = store
    app[SETTINGS] = settings
    app[BOT] = bot
    app[BOT_USERNAME] = bot_username
    app[DB] = db
    app[MODULES] = list(modules)
    app[NAV] = sorted((item for module in modules for item in module.nav), key=lambda item: item.order)
    app[LINKS] = {kind: resolver for module in modules for kind, resolver in module.links.items()}
    template_dirs = [WEB_DIR / "templates", *(module.templates for module in modules if module.templates)]
    app[JINJA] = make_env(template_dirs, strict=strict)

    app.router.add_static("/static/", WEB_DIR / "static", name="static")
    app.router.add_get("/health", health)
    app.router.add_get("/login", login_page)
    app.router.add_get("/login/{token}", login_confirm)
    app.router.add_post("/login/{token}", login_submit)
    app.router.add_post("/logout", logout)
    app.router.add_post("/prefs/script", switch_script)
    app.router.add_get("/", dashboard)
    for module in modules:
        module.setup(app)
    if db is not None:
        miniapp.setup(app, settings)
    return app


async def _bot_user_names(store: Store, ids: Sequence[int]) -> dict[int, str]:
    """Names of bot admins as the bot knows them (from the bot's users table)."""
    if not ids or not await store.scalar("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'users'"):
        return {}
    marks = ",".join("?" * len(ids))
    rows = await store.all(f"SELECT id, full_name FROM users WHERE id IN ({marks})", tuple(ids))
    return {row["id"]: row["full_name"] for row in rows}


async def prepare_store(store: Store, settings: Settings, modules: Sequence[Module] | None = None) -> None:
    """Open the database for the platform: tables, starting data and bot admins."""
    if modules is None:
        from web.modules import MODULES as DEFAULT_MODULES

        modules = DEFAULT_MODULES
    await store.connect([module.schema for module in modules])
    for module in modules:
        if module.seed is not None:
            await module.seed(store)
    admin_ids = sorted(settings.admin_ids)
    await sync_env_admins(store, admin_ids, await _bot_user_names(store, admin_ids))


async def start_web(store: Store, settings: Settings, *, bot=None, bot_username: str = "", db=None
                    ) -> web.AppRunner:
    app = create_app(store, settings, bot=bot, bot_username=bot_username, db=db)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=settings.web_port)
    await site.start()
    address = settings.web_base_url or f"http://localhost:{settings.web_port}"
    logger.info("Web platform is running: %s (port %s)", address, settings.web_port)
    return runner
