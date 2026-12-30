"""The Telegram Mini App: one page (/app/) with its JSON API (/app/api/...), photos (/app/media/...)
and videos (/app/video/...).

Clients look for free houses by dates, see apartments, book, send requests, order transfers and
follow their orders. Admins get their own section in the same app (the day's check-ins and
check-outs, bookings, the calendar, editing houses and apartments, the drafts made from the
business's Telegram channel). Until the admins open the app to everyone (its «Settings»), only
they can use it.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from aiohttp import web

from bot.config import Settings
from web.miniapp import admin, channel, client, media, video

STATIC_DIR = Path(__file__).resolve().parent / "static"
PAGE = web.AppKey("miniapp_page", bytes)

# Telegram Web shows Mini Apps in a frame; the phone apps open them directly.
CSP = (
    "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self'; "
    "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; font-src 'self'; form-action 'none'; "
    "base-uri 'none'; "
    "object-src 'none'; frame-ancestors https://web.telegram.org https://webk.telegram.org https://webz.telegram.org"
)


def is_miniapp_path(path: str) -> bool:
    return path == "/app" or path.startswith("/app/")


def _version() -> str:
    digest = hashlib.sha256()
    for path in sorted(STATIC_DIR.rglob("*")):
        if path.is_file() and path.name != "index.html":
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


async def page(request: web.Request) -> web.Response:
    return web.Response(body=request.app[PAGE], content_type="text/html", charset="utf-8",
                        headers={"Cache-Control": "no-store"})


async def to_page(request: web.Request) -> web.Response:
    raise web.HTTPFound("/app/")


async def static_file(request: web.Request) -> web.StreamResponse:
    name = request.match_info["name"]
    path = (STATIC_DIR / name).resolve()
    if STATIC_DIR not in path.parents or not path.is_file() or path.name == "index.html":
        raise web.HTTPNotFound()
    response = web.FileResponse(path)
    # Addresses carry the files' version (?v=…), so a phone may keep them.
    response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    return response


def setup(app: web.Application, settings: Settings) -> None:
    version = _version()
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8").replace("{{v}}", version)
    app[PAGE] = html.encode()
    app.router.add_get("/app", to_page)
    app.router.add_get("/app/", page)
    app.router.add_get("/app/static/{name:[A-Za-z0-9_.-]+}", static_file)
    client.setup(app)
    admin.setup(app)
    media.setup(app, settings)
    video.setup(app)
    channel.setup(app)
