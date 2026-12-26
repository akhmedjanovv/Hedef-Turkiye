"""House and apartment videos for the Mini App.

An admin uploads a video from the phone. The server squeezes it into an MP4 that every phone and
computer plays (H.264 and AAC, at most 1280 px and 30 frames a second) and that stays under the
20 MB Telegram lets a bot download again, takes a cover frame, and gives both to Telegram to keep,
like the photos: the videos need no storage of their own. Squeezing runs in the background, one
video at a time and with a low priority, so the bot keeps answering; the editor shows how far it got.

The phone sends a video in parts of CHUNK bytes: proxies on the way cut very big or very long
requests, and a part lost to a weak connection is simply sent again.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import itertools
import logging
import os
import re
import secrets
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import BufferedInputFile, FSInputFile
from aiohttp import web

from bot.db import Database

logger = logging.getLogger(__name__)

MAX_VIDEOS = 3
MAX_SECONDS = 180
MAX_UPLOAD = 400 * 1024 * 1024
CHUNK = 4 * 1024 * 1024  # one part of an upload
UPLOAD_IDLE = 15 * 60  # an upload that got no part for this long was given up
TARGET_BYTES = 17 * 1024 * 1024  # what the squeezing aims at
FILE_LIMIT = 19 * 1024 * 1024  # Telegram lets a bot download files up to 20 MB
CACHE_LIMIT = int(os.environ.get("VIDEO_CACHE_MB", "600")) * 1024 * 1024
JOB_TIMEOUT = 20 * 60
FAILED_KEPT = 30 * 60  # a failed video stays on the editor this long, unless dismissed

# Audio that ffmpeg can read: a phone may add a track it can't (iPhone «spatial audio»).
_AUDIO_CODECS = {"aac", "mp3", "mp2", "opus", "vorbis", "ac3", "eac3", "alac", "flac", "amr_nb", "amr_wb"}

JOBS = web.AppKey("miniapp_video_jobs", dict)
UPLOADS = web.AppKey("miniapp_video_uploads", dict)
TASKS = web.AppKey("miniapp_video_tasks", set)
QUEUE = web.AppKey("miniapp_video_queue", asyncio.Semaphore)
WORK_DIR = web.AppKey("miniapp_video_work", Path)
CACHE_DIR = web.AppKey("miniapp_video_cache", Path)

_ids = itertools.count(1)
_locks: dict[str, asyncio.Lock] = {}


class VideoError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# ---------------------------------------------------------------- ffmpeg


@functools.cache
def ffmpeg() -> str | None:
    """The ffmpeg program: the one that comes with the imageio-ffmpeg package, else one on PATH."""
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - the package may be missing or its program unusable
        return shutil.which("ffmpeg")


def _memory_limit() -> int:
    """The container's memory limit in bytes (cgroup v2, then v1); 0 when there is none."""
    for name in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(name).read_text(encoding="ascii").strip()
        except (OSError, UnicodeDecodeError):
            continue
        if raw.isdigit():
            return int(raw)
    return 0


@functools.cache
def roomy() -> bool:
    """Enough memory for 4K videos and two threads (a 4K HDR video takes ffmpeg about 550 MB, 1080p
    about 250 MB). On a small plan the bot must not run out of memory while a video is squeezed."""
    limit = _memory_limit()
    return limit == 0 or limit >= 1536 * 1024 * 1024


def _threads() -> str:
    return "2" if roomy() else "1"


def problem(info: Probe | None) -> tuple[str, dict[str, Any]] | None:
    """Why an uploaded file can't become a video of a house, if it can't."""
    if info is None or 0 < info.duration < 0.5:
        return "bad_video", {}
    if info.duration > MAX_SECONDS + 1:
        return "video_too_long", {"max": MAX_SECONDS // 60}
    if not roomy() and max(info.width, info.height) > 2560:
        return "video_4k", {}
    return None


@functools.cache
def _nice() -> list[str]:
    program = shutil.which("nice")
    return [program, "-n", "10"] if program else []


@dataclass
class Probe:
    duration: float  # 0: unknown
    width: int
    height: int
    fps: float
    hdr: bool
    audio: str | None  # the audio stream to keep («0:1»), if there is one ffmpeg can read


_DURATION = re.compile(r"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)")
_STREAM = re.compile(r"Stream #(\d+:\d+)[^:]*: (Video|Audio): (\w+)(.*)")
_SIZE = re.compile(r", (\d{2,5})x(\d{2,5})[ ,]")
_FPS = re.compile(r"([\d.]+) (?:fps|tbr)")
_ROTATION = re.compile(r"rotation of (-?[\d.]+) degrees")


def parse_probe(text: str) -> Probe | None:
    """What «ffmpeg -i file» said about a file, or None when it holds no video."""
    video: tuple[int, int, float, bool] | None = None
    audio: list[tuple[str, str]] = []
    rotation = 0.0
    in_video = False
    for line in text.splitlines():
        stream = _STREAM.search(line)
        if stream:
            index, kind, codec, rest = stream.groups()
            in_video = False
            if kind == "Audio":
                audio.append((index, codec))
            elif video is None and "(attached pic)" not in rest:
                size = _SIZE.search(rest + " ")
                if size:
                    fps = _FPS.search(rest)
                    hdr = "arib-std-b67" in rest or "smpte2084" in rest
                    video = (int(size.group(1)), int(size.group(2)), float(fps.group(1)) if fps else 30.0, hdr)
                    in_video = True
            continue
        turned = _ROTATION.search(line)
        if turned and in_video:
            rotation = float(turned.group(1))
    if video is None:
        return None
    width, height, fps, hdr = video
    if round(abs(rotation)) % 180 == 90:  # a phone held upright: the picture is turned when shown
        width, height = height, width
    found = _DURATION.search(text)
    duration = int(found.group(1)) * 3600 + int(found.group(2)) * 60 + float(found.group(3)) if found else 0.0
    readable = [index for index, codec in audio if codec in _AUDIO_CODECS or codec.startswith("pcm_")]
    return Probe(duration=duration, width=width, height=height, fps=fps, hdr=hdr,
                 audio=readable[0] if readable else None)


async def probe(path: Path) -> Probe | None:
    program = ffmpeg()
    if program is None:
        return None
    process = await asyncio.create_subprocess_exec(
        program, "-hide_banner", "-nostdin", "-i", str(path),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(process.communicate(), 60)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        return None
    return parse_probe(err.decode("utf-8", "replace"))


def plan(duration: float, audio: bool) -> tuple[int, int, int]:
    """Video bitrate, audio bitrate (kbit/s) and the longest side, so the file stays under TARGET_BYTES."""
    seconds = min(duration, MAX_SECONDS) if duration > 0 else MAX_SECONDS
    audio_rate = 96 if audio else 0
    total = TARGET_BYTES * 8 / 1000 / max(seconds, 1.0) * 0.96  # a little for the MP4 itself
    video_rate = max(250, int(min(3000, total - audio_rate)))
    side = 1280 if video_rate >= 1500 else 960 if video_rate >= 850 else 720
    return video_rate, audio_rate, side


def _filters(side: int, info: Probe, tonemap: bool) -> str:
    scale = (f"scale='if(gte(iw,ih),trunc(min(iw,{side})/2)*2,-2)'"
             f":'if(gte(iw,ih),-2,trunc(min(ih,{side})/2)*2)'")
    parts = [scale]
    if tonemap:  # HDR from a newer phone: bring it to ordinary colours, or it looks washed out
        parts += ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
                  "tonemap=tonemap=hable:desat=0", "zscale=t=bt709:m=bt709:r=tv"]
    if info.fps > 31:
        parts.append("fps=30")
    parts += ["setsar=1", "format=yuv420p"]
    return ",".join(parts)


async def _run_ffmpeg(args: list[str], duration: float, progress: Callable[[float], None] | None) -> bool:
    process = await asyncio.create_subprocess_exec(
        *_nice(), *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    errors: list[str] = []

    async def read_errors() -> None:
        assert process.stderr is not None
        async for line in process.stderr:
            errors.append(line.decode("utf-8", "replace").rstrip())
            del errors[:-20]

    async def read_progress() -> None:
        assert process.stdout is not None
        async for line in process.stdout:
            key, _, value = line.decode("ascii", "replace").strip().partition("=")
            if key == "out_time_us" and progress and duration > 0 and value.isdigit():
                progress(min(1.0, int(value) / 1_000_000 / duration))

    try:
        await asyncio.wait_for(asyncio.gather(read_errors(), read_progress(), process.wait()), JOB_TIMEOUT)
    except (TimeoutError, asyncio.CancelledError):
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
        raise
    if process.returncode != 0:
        logger.info("ffmpeg stopped with %s: %s", process.returncode, " | ".join(errors[-5:]))
    return process.returncode == 0


async def squeeze(source: Path, target: Path, info: Probe, progress: Callable[[float], None] | None = None) -> None:
    """Make the MP4 for phones; tries plainer settings when the first ones fail (HDR, odd audio)."""
    program = ffmpeg()
    if program is None:
        raise VideoError("no_video_tool")
    duration = min(info.duration, MAX_SECONDS) if info.duration > 0 else MAX_SECONDS
    attempts = [(info.hdr, info.audio), (False, info.audio), (False, None)]
    tried = set()
    shrink = 1.0
    for tonemap, audio in attempts:
        if (tonemap, audio) in tried:
            continue
        tried.add((tonemap, audio))
        video_rate, audio_rate, side = plan(duration, audio is not None)
        for _ in range(2):  # the second time with a lower bitrate, when the file came out too big
            rate = int(video_rate * shrink)
            args = [program, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-threads", _threads(),
                    "-i", str(source), "-map", "0:V:0"]
            args += ["-map", audio, "-c:a", "aac", "-b:a", f"{audio_rate}k", "-ac", "2", "-ar", "48000"] if audio else ["-an"]
            args += ["-t", str(MAX_SECONDS), "-vf", _filters(side, info, tonemap), "-filter_threads", _threads(),
                     "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level:v", "4.1",
                     "-pix_fmt", "yuv420p", "-b:v", f"{rate}k", "-maxrate", f"{int(rate * 1.5)}k",
                     "-bufsize", f"{rate * 2}k", "-g", "60", "-threads", _threads(),
                     "-movflags", "+faststart", "-map_metadata", "-1", "-map_chapters", "-1", "-sn", "-dn",
                     "-progress", "pipe:1", "-nostats", str(target)]
            if not await _run_ffmpeg(args, duration, progress):
                break
            if target.stat().st_size <= FILE_LIMIT:
                return
            shrink *= 0.7
        else:
            raise VideoError("video_failed")
    raise VideoError("video_failed")


async def cover(source: Path, target: Path, duration: float) -> None:
    """A frame from the start (not the very first one, which is often dark) for the gallery."""
    program = ffmpeg()
    assert program is not None
    for moment in (min(1.0, duration / 3), 0.0):
        args = [program, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{moment:.2f}",
                "-i", str(source), "-frames:v", "1", "-q:v", "3", str(target)]
        if await _run_ffmpeg(args, 0, None) and target.exists() and target.stat().st_size > 0:
            return
    raise VideoError("video_failed")


# -------------------------------------------------------------- Telegram


async def keep_in_telegram(bot: Any, chat_id: int, video: Path, picture: Path, info: Probe) -> dict[str, Any]:
    """Telegram keeps the video and its cover: send them to the admin's own chat, keep the file ids,
    delete the messages."""
    if bot is None:
        raise VideoError("no_bot")
    sent = []
    try:
        message = await bot.send_photo(chat_id, BufferedInputFile(picture.read_bytes(), filename="cover.jpg"),
                                       disable_notification=True)
        sent.append(message.message_id)
        sizes = sorted(message.photo or [], key=lambda size: size.width * size.height)
        if not sizes:
            raise VideoError("video_failed")
        poster = sizes[-1].file_id
        thumb = next((size.file_id for size in sizes if max(size.width, size.height) >= 600), poster)
        message = await bot.send_document(chat_id, FSInputFile(video, filename="video.mp4"),
                                          disable_content_type_detection=True, disable_notification=True,
                                          request_timeout=300)
        sent.append(message.message_id)
        document = message.document or message.video or message.animation
        if document is None:
            raise VideoError("video_failed")
    except TelegramForbiddenError:
        raise VideoError("start_bot") from None
    except TelegramAPIError as error:
        logger.warning("Cannot upload a video through Telegram: %s", error)
        raise VideoError("video_failed") from None
    finally:
        for message_id in sent:
            with contextlib.suppress(TelegramAPIError):
                await bot.delete_message(chat_id, message_id)
    return {"file": document.file_id, "poster": poster, "thumb": thumb, "w": info.width, "h": info.height,
            "dur": round(info.duration, 1), "size": video.stat().st_size}


# ------------------------------------------------------------------ jobs


@dataclass
class Job:
    id: int
    prop_id: int
    user_id: int
    state: str = "queued"  # queued → working; failed (with an error code) when it didn't work out
    progress: float = 0.0
    error: str = ""
    ended: float = 0.0
    files: list[Path] = field(default_factory=list)

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "state": self.state, "progress": round(self.progress, 3), "error": self.error}


@dataclass
class Upload:
    """A video on its way from the phone, part by part."""

    id: str
    prop_id: int
    user_id: int
    path: Path
    size: int
    received: int = 0
    touched: float = field(default_factory=time.monotonic)
    done: bool = False  # all here and handed to a job (kept a while to answer a part sent twice)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _forget_old(app: web.Application) -> None:
    now = time.monotonic()
    jobs: dict[int, Job] = app[JOBS]
    for job_id in [j.id for j in jobs.values() if j.state == "failed" and now - j.ended > FAILED_KEPT]:
        jobs.pop(job_id, None)
    uploads: dict[str, Upload] = app[UPLOADS]
    for upload in [u for u in uploads.values() if now - u.touched > UPLOAD_IDLE and not u.lock.locked()]:
        drop_upload(app, upload)


def jobs_of(app: web.Application, prop_id: int) -> list[Job]:
    _forget_old(app)
    return [job for job in app[JOBS].values() if job.prop_id == prop_id]


def busy_count(app: web.Application, prop_id: int, skip: Upload | None = None) -> int:
    """Videos of a property on their way: uploading or being prepared."""
    jobs = sum(1 for job in jobs_of(app, prop_id) if job.state != "failed")
    return jobs + sum(1 for u in app[UPLOADS].values() if u.prop_id == prop_id and not u.done and u is not skip)


def open_upload(app: web.Application, prop_id: int, user_id: int, size: int) -> Upload:
    _forget_old(app)
    path = new_upload_path(app)
    path.write_bytes(b"")
    upload = Upload(id=secrets.token_urlsafe(12), prop_id=prop_id, user_id=user_id, path=path, size=size)
    app[UPLOADS][upload.id] = upload
    return upload


def find_upload(app: web.Application, upload_id: str, prop_id: int, user_id: int) -> Upload | None:
    _forget_old(app)
    upload = app[UPLOADS].get(upload_id)
    if upload is None or upload.prop_id != prop_id or upload.user_id != user_id:
        return None
    return upload


def drop_upload(app: web.Application, upload: Upload) -> None:
    app[UPLOADS].pop(upload.id, None)
    if not upload.done:  # a finished one's file belongs to its job now
        with contextlib.suppress(OSError):
            upload.path.unlink(missing_ok=True)


async def take_part(upload: Upload, part: Any) -> bool:
    """Adds the next part to the file. False when it is bigger than a part may be; a part that was
    cut short or refused leaves the file as it was, so the phone can send it again."""
    written = 0
    with upload.path.open("r+b") as handle:
        handle.seek(upload.received)
        try:
            while chunk := await part.read_chunk(256 * 1024):
                written += len(chunk)
                if written > CHUNK or upload.received + written > upload.size:
                    handle.truncate(upload.received)
                    return False
                handle.write(chunk)
        except BaseException:
            handle.truncate(upload.received)
            raise
    upload.received += written
    upload.touched = time.monotonic()
    return True


def dismiss(app: web.Application, prop_id: int, job_id: int) -> None:
    job = app[JOBS].get(job_id)
    if job is not None and job.prop_id == prop_id and job.state == "failed":
        app[JOBS].pop(job_id, None)


def new_upload_path(app: web.Application) -> Path:
    return app[WORK_DIR] / f"{os.getpid()}-{next(_ids)}-{int(time.time())}.src"


def start(app: web.Application, *, db: Database, bot: Any, prop_id: int, user_id: int, source: Path,
          info: Probe) -> Job:
    job = Job(id=next(_ids), prop_id=prop_id, user_id=user_id)
    job.files = [source, source.with_suffix(".mp4"), source.with_suffix(".jpg")]
    app[JOBS][job.id] = job
    task = asyncio.create_task(_work(app, job, db, bot, info))
    app[TASKS].add(task)
    task.add_done_callback(app[TASKS].discard)
    return job


async def _work(app: web.Application, job: Job, db: Database, bot: Any, info: Probe) -> None:
    source, video, picture = job.files
    try:
        async with app[QUEUE]:
            job.state = "working"
            await squeeze(source, video, info, progress=lambda share: setattr(job, "progress", share))
            source.unlink(missing_ok=True)
            done = await probe(video)
            if done is None:
                raise VideoError("video_failed")
            done.duration = done.duration or info.duration
            await cover(video, picture, done.duration)
        job.progress = 1.0
        stored = await keep_in_telegram(bot, job.user_id, video, picture, done)
        prop = await db.get_property(job.prop_id)
        if prop is None:
            app[JOBS].pop(job.id, None)
            return
        if len(prop.videos) >= MAX_VIDEOS:
            raise VideoError("too_many_videos")
        await db.update_property(prop.id, videos=[*prop.videos, stored])
        app[JOBS].pop(job.id, None)
    except VideoError as error:
        job.state, job.error, job.ended = "failed", error.code, time.monotonic()
    except asyncio.CancelledError:
        app[JOBS].pop(job.id, None)
        raise
    except Exception:
        logger.exception("Cannot prepare a video for property %s", job.prop_id)
        job.state, job.error, job.ended = "failed", "video_failed", time.monotonic()
    finally:
        for path in job.files:
            with contextlib.suppress(OSError):
                path.unlink(missing_ok=True)


# --------------------------------------------------------------- serving


def _trim_cache(folder: Path, keep: Path) -> None:
    try:
        files = sorted((p.stat().st_mtime, p.stat().st_size, p) for p in folder.glob("*.mp4"))
    except OSError:
        return
    total = sum(size for _, size, _ in files)
    for _, size, path in files:
        if total <= CACHE_LIMIT:
            break
        if path != keep:
            with contextlib.suppress(OSError):
                path.unlink()
                total -= size


async def cached_file(app: web.Application, bot: Any, file_id: str) -> Path:
    """The video on this server's own disk (not the database volume): fetched from Telegram once."""
    folder: Path = app[CACHE_DIR]
    key = hashlib.sha256(file_id.encode()).hexdigest()[:40]
    path = folder / f"{key}.mp4"
    lock = _locks.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            if path.exists():
                with contextlib.suppress(OSError):
                    os.utime(path)
                return path
            if bot is None:
                raise web.HTTPServiceUnavailable()
            temporary = folder / f"{key}.{os.getpid()}-{next(_ids)}.part"
            try:
                telegram_file = await bot.get_file(file_id)
                if not telegram_file.file_path:
                    raise web.HTTPNotFound()
                with temporary.open("wb") as handle:
                    await bot.download_file(telegram_file.file_path, destination=handle, timeout=120)
                temporary.replace(path)
            except TelegramAPIError as error:
                logger.warning("Cannot fetch a video from Telegram: %s", error)
                raise web.HTTPNotFound() from None
            finally:
                with contextlib.suppress(OSError):
                    temporary.unlink(missing_ok=True)
    finally:
        _locks.pop(key, None)
    _trim_cache(folder, path)
    return path


def _folder(name: str) -> Path:
    folder = Path(tempfile.gettempdir()) / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


async def _stop(app: web.Application) -> None:
    for task in list(app[TASKS]):
        task.cancel()
    if app[TASKS]:
        await asyncio.gather(*app[TASKS], return_exceptions=True)


def setup(app: web.Application) -> None:
    app[JOBS] = {}
    app[UPLOADS] = {}
    app[TASKS] = set()
    app[QUEUE] = asyncio.Semaphore(1)
    app[WORK_DIR] = _folder("hedef-video-work")
    app[CACHE_DIR] = _folder("hedef-video-cache")
    # leftovers of a squeeze that a restart cut short
    for leftover in app[WORK_DIR].iterdir():
        with contextlib.suppress(OSError):
            leftover.unlink()
    for leftover in app[CACHE_DIR].glob("*.part"):
        with contextlib.suppress(OSError):
            leftover.unlink()
    app.on_cleanup.append(_stop)
    ffmpeg()  # look for the program once, at start
