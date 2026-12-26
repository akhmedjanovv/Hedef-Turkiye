"""House and apartment photos and videos for the Mini App.

The photos and videos live in Telegram (the admins' uploads are kept as Telegram file ids), so they
need no storage of their own. This page fetches a photo from Telegram once, keeps a copy on disk
and lets the phone cache it for a year: a new photo gets a new address. Videos are kept on this
server's own disk (video.py) and served in parts, as phones ask for them.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import logging
import os
import tempfile
from collections import OrderedDict
from pathlib import Path

from aiogram.exceptions import TelegramAPIError
from aiohttp import web

from bot.config import Settings
from web.keys import BOT, DB, SETTINGS
from web.miniapp import video
from web.miniapp.common import media_sig

logger = logging.getLogger(__name__)

CACHE_DIR = web.AppKey("miniapp_media_dir", Path)
_MEMORY: OrderedDict[str, bytes] = OrderedDict()
_MEMORY_LIMIT = 24 * 1024 * 1024
_locks: dict[str, asyncio.Lock] = {}


def cache_dir(settings: Settings) -> Path:
    """Next to the database (Railway's volume), or the temporary folder where that is read-only."""
    preferred = Path(os.environ.get("MEDIA_CACHE_DIR", "")) if os.environ.get("MEDIA_CACHE_DIR") else (
        Path(settings.db_path).parent / "media-cache"
    )
    for folder in (preferred, Path(tempfile.gettempdir()) / "hedef-media"):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".probe"
            probe.write_bytes(b"")
            probe.unlink()
            return folder
        except OSError:
            continue
    return Path(tempfile.gettempdir())


def _content_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _remember(key: str, data: bytes) -> None:
    _MEMORY[key] = data
    _MEMORY.move_to_end(key)
    while sum(len(value) for value in _MEMORY.values()) > _MEMORY_LIMIT and len(_MEMORY) > 1:
        _MEMORY.popitem(last=False)


async def _download(request: web.Request, file_id: str) -> bytes:
    bot = request.app[BOT]
    if bot is None:
        raise web.HTTPServiceUnavailable()
    telegram_file = await bot.get_file(file_id)
    if not telegram_file.file_path:
        raise web.HTTPNotFound()
    buffer = io.BytesIO()
    await bot.download_file(telegram_file.file_path, destination=buffer, timeout=30)
    return buffer.getvalue()


async def photo(request: web.Request) -> web.StreamResponse:
    try:
        prop_id = int(request.match_info["id"])
        index = int(request.match_info["index"])
    except ValueError:
        raise web.HTTPNotFound() from None
    size = request.match_info["size"]
    if size not in ("t", "f"):
        raise web.HTTPNotFound()
    prop = await request.app[DB].get_property(prop_id)
    if prop is None or not 0 <= index < len(prop.photos):
        raise web.HTTPNotFound()
    file_id = prop.thumb(index) if size == "t" else prop.photos[index]
    settings: Settings = request.app[SETTINGS]
    if not hmac.compare_digest(request.query.get("s", ""), media_sig(settings, prop_id, index, size, file_id)):
        raise web.HTTPNotFound()
    return await _image(request, file_id, f"photo {prop_id}/{index}")


async def _image(request: web.Request, file_id: str, label: str) -> web.Response:
    key = hashlib.sha256(file_id.encode()).hexdigest()[:40]
    data = _MEMORY.get(key)
    if data is None:
        path = request.app[CACHE_DIR] / f"{key}.img"
        lock = _locks.setdefault(key, asyncio.Lock())
        async with lock:
            if path.exists():
                data = path.read_bytes()
            else:
                try:
                    data = await _download(request, file_id)
                except TelegramAPIError as error:
                    logger.warning("Cannot fetch %s from Telegram: %s", label, error)
                    raise web.HTTPNotFound() from None
                try:
                    temporary = path.with_suffix(".part")
                    temporary.write_bytes(data)
                    temporary.replace(path)
                except OSError as error:
                    logger.info("Cannot keep a copy of a photo: %s", error)
        _locks.pop(key, None)
        _remember(key, data)
    return web.Response(
        body=data, content_type=_content_type(data),
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


_VIDEO_PARTS = {"v": "file", "p": "poster", "t": "thumb"}


async def video_media(request: web.Request) -> web.StreamResponse:
    """A video («v», in parts: phones ask for ranges) or its cover («p», «t»)."""
    try:
        prop_id = int(request.match_info["id"])
        index = int(request.match_info["index"])
    except ValueError:
        raise web.HTTPNotFound() from None
    part = request.match_info["part"]
    if part not in _VIDEO_PARTS:
        raise web.HTTPNotFound()
    prop = await request.app[DB].get_property(prop_id)
    if prop is None or not 0 <= index < len(prop.videos):
        raise web.HTTPNotFound()
    file_id = prop.videos[index][_VIDEO_PARTS[part]]
    settings: Settings = request.app[SETTINGS]
    if not file_id or not hmac.compare_digest(
        request.query.get("s", ""), media_sig(settings, prop_id, index, "v" + part, file_id)
    ):
        raise web.HTTPNotFound()
    if part != "v":
        return await _image(request, file_id, f"video cover {prop_id}/{index}")
    path = await video.cached_file(request.app, request.app[BOT], file_id)
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


def setup(app: web.Application, settings: Settings) -> None:
    app[CACHE_DIR] = cache_dir(settings)
    app.router.add_get("/app/media/{id}/{index}/{size}", photo)
    app.router.add_get("/app/video/{id}/{index}/{part}", video_media)
