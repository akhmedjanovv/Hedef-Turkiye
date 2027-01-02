"""The web application: sign-in pages, the home page, security checks and the server start-up."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from urllib.parse import urlsplit

from aiohttp import web

from bot.config import Settings
from web import account, cloudflare, miniapp, pwa
from web.auth import (
    APP_LOGIN_COOKIE,
    APP_LOGIN_PREFIX,
    LOGIN_TTL,
    PASSWORD_MAX,
    SESSION_COOKIE,
    SESSION_TTL,
    LoginGuard,
    app_login_of,
    app_login_state,
    create_app_login,
    csrf_ok,
    describe_device,
    end_session,
    finish_app_login,
    load_session,
    normalize_login,
    password_sign_in,
    peek_login_token,
    set_script,
    start_session,
    sync_env_admins,
)
from web.i18n import SCRIPTS
from web.keys import (
    BOT,
    BOT_STATE,
    DB,
    JINJA,
    LINKS,
    LOGIN_GUARD,
    MODULES,
    NAV,
    SESSION,
    SETTINGS,
    STORE,
    BotState,
)
from web.miniapp import CSP as MINIAPP_CSP
from web.miniapp import is_miniapp_path
from web.module import Module
from web.render import WEB_DIR, current_session, current_user, local_path, make_env, render
from web.sections import hidden_paths
from web.store import Store

logger = logging.getLogger(__name__)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
)
_PUBLIC_PREFIXES = ("/static/", "/login")
_PUBLIC_PATHS = {"/health", *pwa.PUBLIC_PATHS}  # the installed app reads these before anyone signs in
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
    if request.path in _PUBLIC_PATHS or request.path.startswith(_PUBLIC_PREFIXES) or is_miniapp_path(request.path):
        return await handler(request)
    token = request.cookies.get(SESSION_COOKIE)
    session = await load_session(request.app[STORE], token)
    if session is None:
        if request.method in ("GET", "HEAD"):
            raise web.HTTPFound("/login")
        raise web.HTTPForbidden(text="no session")
    request[SESSION] = session
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        data = await request.post()
        if not _same_origin(request) or not csrf_ok(session, data.get("csrf")):
            raise web.HTTPForbidden(text="bad csrf")
    if not session.renewed or token is None:
        return await handler(request)
    # The session was pushed forward: the cookie too, so someone who opens the app every week
    # never has to sign in again (the browser would drop a cookie 30 days after the sign-in).
    try:
        response = await handler(request)
    except web.HTTPException as exc:
        _set_session_cookie(exc, token, request.app[SETTINGS])
        raise
    _set_session_cookie(response, token, request.app[SETTINGS])
    return response


# ------------------------------------------------------------------ pages


async def health(request: web.Request) -> web.Response:
    return web.Response(text="ok")


def _cookie_secure(settings: Settings) -> bool:
    return settings.web_base_url.startswith("https://")


def _set_session_cookie(response: web.StreamResponse, token: str, settings: Settings) -> None:
    response.set_cookie(
        SESSION_COOKIE, token, max_age=int(SESSION_TTL.total_seconds()), path="/",
        httponly=True, samesite="Lax", secure=_cookie_secure(settings),
    )


async def login_page(request: web.Request) -> web.Response:
    if await load_session(request.app[STORE], request.cookies.get(SESSION_COOKIE)):
        raise web.HTTPFound("/")
    return await render(request, "login.html",
                        {"error": "", "login": "", "bot_username": request.app[BOT_STATE].username})


async def _bad_link(request: web.Request) -> web.Response:
    response = await render(
        request, "login.html",
        {"error": "Бу ҳавола эскирган ёки ишлатиб бўлинган.", "login": "",
         "bot_username": request.app[BOT_STATE].username},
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
    _set_session_cookie(response, session_token, request.app[SETTINGS])
    raise response


# ------------------------------------------- signing in inside the installed app


async def _login_error(request: web.Request, error: str, status: int = 200, *, login: str = "") -> web.Response:
    response = await render(
        request, "login.html", {"error": error, "login": login, "bot_username": request.app[BOT_STATE].username},
        status=status,
    )
    response.del_cookie(APP_LOGIN_COOKIE, path="/login")
    return response


def _client_address(request: web.Request) -> str:
    # Behind Railway (and Cloudflare) the last address the proxies added is the visitor's.
    forwarded = request.headers.get("X-Forwarded-For", "").split(",")[-1].strip()
    return forwarded or request.remote or ""


async def password_login(request: web.Request) -> web.Response:
    """Login and password from «Профил»: the platform without the bot."""
    if not _same_origin(request):
        raise web.HTTPForbidden(text="bad origin")
    data = await request.post()
    login = normalize_login(data.get("login"))[:64]
    password = str(data.get("password") or "")[:PASSWORD_MAX + 1]
    guard, address = request.app[LOGIN_GUARD], _client_address(request)
    if guard.blocked(login, address):
        return await _login_error(request, "Кўп марта нотўғри киритилди. 15 дақиқадан кейин уриниб кўринг ёки "
                                           "Telegram орқали киринг.", 429, login=login)
    result = await password_sign_in(request.app[STORE], login, password) if login and password else None
    if result is None:
        guard.failed(login, address)
        return await _login_error(request, "Логин ёки пароль нотўғри.", 401, login=login)
    guard.succeeded(login)
    response = web.HTTPFound("/")
    _set_session_cookie(response, result[1], request.app[SETTINGS])
    response.del_cookie(APP_LOGIN_COOKIE, path="/login")
    raise response


async def app_login_start(request: web.Request) -> web.Response:
    """«Telegram орқали кириш»: a sign-in that waits for the bot; the browser keeps its secret in a cookie."""
    if not _same_origin(request):
        raise web.HTTPForbidden(text="bad origin")
    if not request.app[BOT_STATE].username:
        return await _login_error(request, "Бот ҳозир ишламаяпти. Бир оздан кейин уриниб кўринг.", 503)
    created = await create_app_login(request.app[STORE], describe_device(request.headers.get("User-Agent", "")))
    if created is None:
        return await _login_error(request, "Ҳозир кириш сўровлари жуда кўп. Бир неча дақиқадан кейин уриниб кўринг.",
                                  429)
    _, secret = created
    response = web.HTTPFound("/login/wait")
    response.set_cookie(
        APP_LOGIN_COOKIE, secret, max_age=int(LOGIN_TTL.total_seconds()), path="/login",
        httponly=True, samesite="Lax", secure=_cookie_secure(request.app[SETTINGS]),
    )
    raise response


async def app_login_wait(request: web.Request) -> web.Response:
    """The page that waits for the bot. Once someone confirmed there, opening it signs this browser in."""
    store = request.app[STORE]
    secret = request.cookies.get(APP_LOGIN_COOKIE)
    login = await app_login_of(store, secret)
    state = app_login_state(login)
    if state == "approved":
        result = await finish_app_login(store, secret)
        if result is not None:
            response = web.HTTPFound("/")
            _set_session_cookie(response, result[1], request.app[SETTINGS])
            response.del_cookie(APP_LOGIN_COOKIE, path="/login")
            raise response
        state = "gone"
    bot = request.app[BOT_STATE].username
    if state == "gone" or login is None or not bot:
        return await _login_error(request, "Кириш сўрови эскирган ёки бекор қилинган. Қайтадан бошланг.")
    start = f"{APP_LOGIN_PREFIX}{login.code}"
    return await render(request, "login_wait.html", {
        "bot_link": f"https://t.me/{bot}?start={start}",
        "tg_link": f"tg://resolve?domain={bot}&start={start}",
        "minutes": int(LOGIN_TTL.total_seconds() // 60),
    })


async def app_login_poll(request: web.Request) -> web.Response:
    """The waiting page asks every few seconds: has the bot confirmed yet?"""
    login = await app_login_of(request.app[STORE], request.cookies.get(APP_LOGIN_COOKIE))
    return web.json_response({"state": app_login_state(login)})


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
    hidden = await hidden_paths(request.app[STORE])
    for module in request.app[MODULES]:
        if module.nav and all(item.path in hidden for item in module.nav):
            continue  # taken off the menu in «Созламалар → Бўлимлар»: its cards go too
        if module.dashboard is not None:
            widgets.extend(await module.dashboard(request))
    widgets.sort(key=lambda widget: widget.order)
    problem = request.app[BOT_STATE].problem if current_user(request).is_admin else ""
    return await render(request, "dashboard.html", {"widgets": widgets, "bot_problem": problem})


# ------------------------------------------------------------------ set-up


def create_app(store: Store, settings: Settings, *, bot=None, bot_username: str | BotState = "",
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
    # A BotState from bot/main.py is filled in once Telegram answers; tests pass a plain name.
    app[BOT_STATE] = bot_username if isinstance(bot_username, BotState) else BotState(username=bot_username)
    app[LOGIN_GUARD] = LoginGuard()
    app[DB] = db
    app[MODULES] = list(modules)
    app[NAV] = sorted((item for module in modules for item in module.nav), key=lambda item: item.order)
    app[LINKS] = {kind: resolver for module in modules for kind, resolver in module.links.items()}
    template_dirs = [WEB_DIR / "templates", *(module.templates for module in modules if module.templates)]
    app[JINJA] = make_env(template_dirs, strict=strict)

    app.router.add_static("/static/", WEB_DIR / "static", name="static")
    app.router.add_get("/health", health)
    app.router.add_get("/login", login_page)
    # Before /login/{token}: these fixed paths must not be read as a link's token.
    app.router.add_post("/login/app", app_login_start)
    app.router.add_get("/login/wait", app_login_wait)
    app.router.add_get("/login/wait/state", app_login_poll)
    app.router.add_post("/login/password", password_login)
    app.router.add_get("/login/{token}", login_confirm)
    app.router.add_post("/login/{token}", login_submit)
    app.router.add_post("/logout", logout)
    app.router.add_post("/prefs/script", switch_script)
    app.router.add_get("/", dashboard)
    account.setup(app)
    pwa.setup(app)
    for module in modules:
        module.setup(app)
    if db is not None:
        miniapp.setup(app, settings)
    cloudflare.setup(app)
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


async def start_web(store: Store, settings: Settings, *, bot=None, bot_username: str | BotState = "", db=None
                    ) -> web.AppRunner:
    app = create_app(store, settings, bot=bot, bot_username=bot_username, db=db)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host="0.0.0.0", port=settings.web_port)
    await site.start()
    address = settings.web_base_url or f"http://localhost:{settings.web_port}"
    logger.info("Web platform is running: %s (port %s)", address, settings.web_port)
    return runner
