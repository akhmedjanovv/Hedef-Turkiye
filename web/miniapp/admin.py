"""Mini App API for the admins: the day's board, bookings with check-in/out, houses, apartments,
requests and the «open the app to everyone» switch."""

from __future__ import annotations

import logging
import math
import re
from datetime import timedelta
from typing import Any
from urllib.parse import unquote, urlsplit

import aiohttp
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import BufferedInputFile
from aiohttp import web

from bot.constants import (
    ACTIVE_STATUSES,
    APARTMENT_LAYOUTS,
    AUDIENCES,
    HOUSE_AMENITIES,
    LANGS,
    MAX_COMMENT,
    MAX_GUESTS,
    MAX_MIN_NIGHTS,
    MAX_PHOTOS,
    REQUEST_STATUSES,
)
from bot.db import Booking, Property
from bot.services import houses
from bot.services.miniapp import OPEN_SETTING, apply_menu_button
from bot.services.render import display_status
from bot.utils import normalize_phone, parse_coords, parse_time, today
from web.miniapp import video
from web.miniapp.common import (
    ApiError,
    Ctx,
    body,
    booking_json,
    day,
    endpoint,
    flag,
    horizon_end,
    is_open,
    merge_ranges,
    number,
    photo_urls,
    query_int,
    request_json,
    text,
    video_urls,
)

logger = logging.getLogger(__name__)

MAX_DESCRIPTION_APP = 3000
MAX_UPLOAD = 9 * 1024 * 1024
_IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")


# ------------------------------------------------------------------ board


def _short(booking: Booking) -> dict[str, Any]:
    return {
        "id": booking.id, "code": booking.code, "house_id": booking.property_id, "house": booking.property_name,
        "check_in": booking.check_in, "check_out": booking.check_out, "nights": booking.nights,
        "guests": booking.guests, "name": booking.contact_name, "phone": booking.phone, "status": booking.status,
        "display": display_status(booking), "arrived_at": booking.arrived_at, "left_at": booking.left_at,
        "total": booking.total_price, "block": booking.is_block, "source": booking.source,
        "check_in_time": booking.check_in_time, "check_out_time": booking.check_out_time,
        "username": booking.username, "user_id": booking.user_id,
    }


@endpoint(admin=True)
async def board(ctx: Ctx) -> dict[str, Any]:
    current = today()
    plan = await houses.day_board(ctx.db, current)
    pending = await ctx.db.house_booking_list(statuses=("pending",), limit=100)
    new_requests = await ctx.db.list_requests(statuses=("new",), limit=100)
    listed = [p for p in await ctx.db.list_houses() if p.is_listed]
    busy_today = {b.property_id for b in await ctx.db.house_booking_list(
        statuses=("confirmed",), start=current, end=current + timedelta(days=1))}
    return {
        "today": current,
        **{key: [_short(b) for b in value] for key, value in plan.items()},
        "pending": [_short(b) for b in pending],
        "requests_new": len(new_requests),
        "channel_new": len(await ctx.db.channel_drafts()),
        "houses": {"listed": len(listed), "busy": len(busy_today & {p.id for p in listed})},
        "open": await is_open(ctx.db),
    }


# --------------------------------------------------------------- bookings

_TABS = ("pending", "upcoming", "current", "past", "cancelled")


@endpoint(admin=True)
async def list_bookings(ctx: Ctx) -> dict[str, Any]:
    tab = ctx.request.query.get("tab", "pending")
    if tab not in _TABS:
        raise ApiError(400, "bad_field", field="tab")
    house = query_int(ctx.request, "house") or None
    current = today()
    db = ctx.db
    if tab == "pending":
        items = await db.house_booking_list(statuses=("pending",), property_id=house, newest_first=True)
    elif tab == "upcoming":
        items = [b for b in await db.house_booking_list(statuses=("confirmed",), start=current, property_id=house,
                                                         limit=300) if b.check_in > current]
    elif tab == "current":
        items = [b for b in await db.open_house_stays(current) if house is None or b.property_id == house]
    elif tab == "past":
        items = await db.house_booking_list(statuses=("completed",), property_id=house, newest_first=True)
    else:
        items = await db.house_booking_list(statuses=("rejected", "cancelled"), property_id=house, newest_first=True)
    items = [b for b in items if not b.is_block]
    query = (ctx.request.query.get("q") or "").strip().lower()
    if query:
        items = [b for b in items if query in f"{b.code} {b.contact_name} {b.phone} {b.property_name}".lower()]
    return {"tab": tab, "items": [_short(b) for b in items]}


def _actions(booking: Booking) -> list[str]:
    current = today()
    if booking.status == "pending":
        return ["confirm", "reject", "dates", "note"]
    if booking.status == "confirmed" and booking.is_block:
        return ["dates", "note", "unblock"]
    if booking.status == "confirmed" and not booking.arrived_at:
        actions = ["arrived"] if current >= booking.check_in else []
        return [*actions, "dates", "cancel", "note"]
    if booking.status == "confirmed":
        return ["left", "dates", "note"]
    return ["note"]


async def _booking(ctx: Ctx) -> Booking:
    try:
        booking_id = int(ctx.request.match_info["id"])
    except ValueError:
        raise ApiError(404, "not_found") from None
    booking = await ctx.db.get_booking(booking_id)
    if booking is None or not booking.room_is_unit:
        raise ApiError(404, "not_found")
    return booking


async def _booking_view(ctx: Ctx, booking: Booking) -> dict[str, Any]:
    prop = await ctx.db.get_property(booking.property_id)
    data = booking_json(booking, ctx, prop, admin=True)
    data["actions"] = _actions(booking)
    data["price"] = prop.price if prop else None
    data["early_leave"] = booking.status == "confirmed" and today() < booking.check_out
    return data


@endpoint(admin=True)
async def get_booking(ctx: Ctx) -> dict[str, Any]:
    return await _booking_view(ctx, await _booking(ctx))


@endpoint(admin=True)
async def booking_action(ctx: Ctx) -> dict[str, Any]:
    booking = await _booking(ctx)
    data = await body(ctx)
    action = data.get("action")
    admin_name = ctx.user.full_name
    if action == "note":
        note = text(data.get("note"), "note", max_len=MAX_COMMENT) or None
        await ctx.db.set_booking_fields(booking.id, admin_note=note)
    elif action == "contact":
        fields: dict[str, Any] = {}
        if "name" in data:
            fields["contact_name"] = text(data.get("name"), "name", min_len=1, max_len=60, required=True)
        if "phone" in data:
            fields["phone"] = text(data.get("phone"), "phone", min_len=1, max_len=32, required=True)
        if "guests" in data:
            fields["guests"] = number(data.get("guests"), "guests", minimum=1, maximum=MAX_GUESTS)
        if "total" in data:
            fields["total_price"] = number(data.get("total"), "total", minimum=0, maximum=10**7, integer=False)
        await ctx.db.set_booking_fields(booking.id, **fields)
    elif action == "unblock":
        if not booking.is_block:
            raise ApiError(400, "bad_action")
        await ctx.db.set_booking_status(booking.id, "cancelled", ACTIVE_STATUSES)
    elif action in ("confirm", "reject", "cancel", "arrived", "left", "dates"):
        kwargs: dict[str, Any] = {"reason": text(data.get("reason"), "reason", max_len=houses.MAX_REASON) or None}
        if action == "dates":
            kwargs["check_in"] = day(data.get("check_in"), "check_in")
            kwargs["check_out"] = day(data.get("check_out"), "check_out")
            if data.get("total") not in (None, ""):
                kwargs["total"] = number(data.get("total"), "total", minimum=0, maximum=10**7, integer=False)
        await houses.apply_action(ctx.db, ctx.bot, ctx.settings, booking, action, admin_name=admin_name, **kwargs)
    else:
        raise ApiError(400, "bad_action")
    updated = await ctx.db.get_booking(booking.id)
    assert updated is not None
    return await _booking_view(ctx, updated)


@endpoint(admin=True)
async def add_booking(ctx: Ctx) -> dict[str, Any]:
    """A stay agreed by phone, or closed dates."""
    data = await body(ctx)
    prop = await ctx.db.get_property(number(data.get("house_id"), "house_id", minimum=1, maximum=10**9))
    if prop is None or prop.kind != "hostel":
        raise ApiError(404, "not_found")
    block = flag(data.get("block"))
    phone = text(data.get("phone"), "phone", max_len=32)
    if phone and not block:
        phone = normalize_phone(phone) or phone
    total = data.get("total")
    booking = await houses.admin_add(
        ctx.db, ctx.settings, prop=prop, admin_id=ctx.user.id,
        check_in=day(data.get("check_in"), "check_in"), check_out=day(data.get("check_out"), "check_out"),
        block=block, name=text(data.get("name"), "name", max_len=60, required=not block, min_len=1),
        phone=phone, guests=number(data.get("guests"), "guests", minimum=1, maximum=MAX_GUESTS, default=1),
        total=None if total in (None, "") else number(total, "total", minimum=0, maximum=10**7, integer=False),
        note=text(data.get("note"), "note", max_len=MAX_COMMENT) or None,
    )
    return await _booking_view(ctx, booking)


@endpoint(admin=True)
async def calendar(ctx: Ctx) -> dict[str, Any]:
    """Houses and their stays from ``start`` for ``days`` days (one house with ``house``)."""
    start = day(ctx.request.query.get("start"), "start", required=False) or today() - timedelta(days=2)
    days = query_int(ctx.request, "days", 21)
    if not 1 <= days <= 62:
        raise ApiError(400, "bad_field", field="days")
    house = query_int(ctx.request, "house") or None
    end = start + timedelta(days=days)
    props = [p for p in await ctx.db.list_houses(include_inactive=True) if house is None or p.id == house]
    stays = await ctx.db.stays_between(start, end, property_id=house)
    return {
        "start": start, "days": days, "today": today(),
        "houses": [{"id": p.id, "name": p.name, "district": p.district, "listed": p.is_listed,
                    "price": p.price, "min_nights": p.min_nights} for p in props],
        "stays": [_short(b) for b in stays if b.check_out > start and b.check_in < end],
    }


@endpoint(admin=True)
async def house_busy(ctx: Ctx) -> dict[str, Any]:
    """Taken nights of a house from two months back, without the stay being moved (``except``)."""
    prop = await _property(ctx)
    if prop.kind != "hostel":
        raise ApiError(404, "not_found")
    skip = query_int(ctx.request, "except") or None
    start = today() - timedelta(days=62)
    taken = [b for b in await ctx.db.house_bookings(prop.id, start, horizon_end()) if b.id != skip]
    return {"busy": merge_ranges(taken, start)}


# ------------------------------------------------------------- properties


def admin_property(prop: Property, ctx: Ctx) -> dict[str, Any]:
    warnings = []
    if prop.price <= 0:
        warnings.append("no_price")
    if not prop.photos:
        warnings.append("no_photos")
    if not prop.has_location:
        warnings.append("no_location")
    if prop.kind == "hostel" and prop.max_guests <= 0:
        warnings.append("no_guests")
    return {
        "id": prop.id, "kind": prop.kind, "name": prop.name, "district": prop.district, "address": prop.address,
        "description": {lang: prop.description.get(lang, "") for lang in LANGS},
        "lat": prop.latitude, "lon": prop.longitude, "map": houses.maps_url(prop.latitude, prop.longitude),
        "is_active": prop.is_active, "listed": prop.is_listed, "sort_order": prop.sort_order,
        "audience": sorted(prop.audience), "price": prop.price, "min_nights": prop.min_nights,
        "max_guests": prop.max_guests, "bedrooms": prop.bedrooms, "beds": prop.beds, "bathrooms": prop.bathrooms,
        "area": prop.area, "floor": prop.floor, "layout": prop.layout, "amenities": list(prop.amenities),
        "deposit": prop.deposit, "min_months": prop.min_months, "available_from": prop.available_from,
        "is_rented": prop.is_rented, "check_in_time": prop.check_in_time, "check_out_time": prop.check_out_time,
        "photos": photo_urls(prop, ctx.settings), "max_photos": MAX_PHOTOS, "warnings": warnings,
        "videos": video_urls(prop, ctx.settings),
        "video_jobs": [job.view() for job in video.jobs_of(ctx.app, prop.id)],
        "max_videos": video.MAX_VIDEOS, "max_video_seconds": video.MAX_SECONDS,
        "max_video_mb": video.MAX_UPLOAD // (1024 * 1024), "video_ok": video.ffmpeg() is not None,
        "updated_at": prop.updated_at, "source": _source(prop.source),
    }


def _source(value: str) -> dict[str, Any] | None:
    """The channel post the place was made from: «Hedef_Turkiye/2778» → its link."""
    channel, _, post = value.partition("/")
    if not channel or not post.isdigit():
        return None
    return {"channel": channel, "post": int(post), "url": f"https://t.me/{channel}/{post}"}


@endpoint(admin=True)
async def list_properties(ctx: Ctx) -> dict[str, Any]:
    kind = ctx.request.query.get("kind", "hostel")
    if kind not in ("hostel", "apartment"):
        raise ApiError(400, "bad_field", field="kind")
    props = await ctx.db.list_properties(kind, include_inactive=True)
    return {"items": [admin_property(p, ctx) for p in props]}


async def _property(ctx: Ctx) -> Property:
    try:
        prop_id = int(ctx.request.match_info["id"])
    except ValueError:
        raise ApiError(404, "not_found") from None
    prop = await ctx.db.get_property(prop_id)
    if prop is None:
        raise ApiError(404, "not_found")
    return prop


@endpoint(admin=True)
async def get_property(ctx: Ctx) -> dict[str, Any]:
    return admin_property(await _property(ctx), ctx)


def _coord(value: Any, field: str, limit: float) -> float:
    try:
        result = float(str(value).replace(",", "."))
    except ValueError:
        raise ApiError(400, "bad_field", field=field) from None
    if math.isnan(result) or not -limit <= result <= limit:
        raise ApiError(400, "bad_field", field=field)
    return round(result, 6)


def _time(value: Any, field: str) -> str:
    result = parse_time(text(value, field, max_len=8))
    if result is None:
        raise ApiError(400, "bad_field", field=field)
    return result


def _fields(data: dict[str, Any], kind: str) -> dict[str, Any]:
    """The editor's form → columns. Only the fields that came are changed."""
    fields: dict[str, Any] = {}
    if "name" in data:
        fields["name"] = text(data["name"], "name", min_len=2, max_len=80, required=True)
    if "district" in data:
        fields["district"] = text(data["district"], "district", max_len=40)
    if "address" in data:
        fields["address"] = text(data["address"], "address", max_len=200)
    if "description" in data:
        raw = data["description"]
        if not isinstance(raw, dict):
            raise ApiError(400, "bad_field", field="description")
        fields["description"] = {
            lang: value for lang in LANGS
            if (value := text(raw.get(lang), f"description.{lang}", max_len=MAX_DESCRIPTION_APP))
        }
    if "lat" in data or "lon" in data:
        if data.get("lat") in (None, "") and data.get("lon") in (None, ""):
            fields["latitude"] = fields["longitude"] = None
        else:
            fields["latitude"] = _coord(data.get("lat"), "lat", 90)
            fields["longitude"] = _coord(data.get("lon"), "lon", 180)
    if "is_active" in data:
        fields["is_active"] = flag(data["is_active"])
    if "sort_order" in data:
        fields["sort_order"] = number(data["sort_order"], "sort_order", minimum=-1000, maximum=1000, default=0)
    if "audience" in data:
        values = data["audience"] if isinstance(data["audience"], list) else []
        chosen = [value for value in AUDIENCES if value in values]
        if not chosen:
            raise ApiError(400, "bad_field", field="audience")
        fields["audience"] = chosen
    if "amenities" in data:
        values = data["amenities"] if isinstance(data["amenities"], list) else []
        fields["amenities"] = [value for value in HOUSE_AMENITIES if value in values]
    if "price" in data:
        fields["price"] = number(data["price"], "price", minimum=0, maximum=10**6, integer=False, default=0)
    for name, maximum in (("bedrooms", 30), ("beds", 60), ("bathrooms", 20), ("area", 5000)):
        if name in data:
            fields[name] = number(data[name], name, minimum=0, maximum=maximum, default=0)
    if "floor" in data:
        fields["floor"] = text(data["floor"], "floor", max_len=20)
    if kind == "hostel":
        if "min_nights" in data:
            fields["min_nights"] = number(data["min_nights"], "min_nights", minimum=1, maximum=MAX_MIN_NIGHTS)
        if "max_guests" in data:
            fields["max_guests"] = number(data["max_guests"], "max_guests", minimum=0, maximum=MAX_GUESTS, default=0)
        if "check_in_time" in data:
            fields["check_in_time"] = _time(data["check_in_time"], "check_in_time")
        if "check_out_time" in data:
            fields["check_out_time"] = _time(data["check_out_time"], "check_out_time")
    else:
        if "layout" in data:
            layout = text(data["layout"], "layout", max_len=10)
            if layout and layout not in APARTMENT_LAYOUTS and not re.fullmatch(r"\d\+\d", layout):
                raise ApiError(400, "bad_field", field="layout")
            fields["layout"] = layout
        if "deposit" in data:
            fields["deposit"] = number(data["deposit"], "deposit", minimum=0, maximum=10**6, integer=False, default=0)
        if "min_months" in data:
            fields["min_months"] = number(data["min_months"], "min_months", minimum=1, maximum=36, default=6)
        if "available_from" in data:
            fields["available_from"] = day(data["available_from"], "available_from", required=False)
        if "is_rented" in data:
            fields["is_rented"] = flag(data["is_rented"])
        if "max_guests" in data:
            fields["max_guests"] = number(data["max_guests"], "max_guests", minimum=0, maximum=MAX_GUESTS, default=0)
    return fields


async def _save(ctx: Ctx, prop: Property, data: dict[str, Any]) -> Property:
    fields = _fields(data, prop.kind)
    if fields:
        await ctx.db.update_property(prop.id, **fields)
    updated = await ctx.db.get_property(prop.id)
    assert updated is not None
    if updated.kind == "hostel":
        await ctx.db.sync_house_unit(updated)
    return updated


@endpoint(admin=True)
async def create_property(ctx: Ctx) -> dict[str, Any]:
    data = await body(ctx)
    kind = data.get("kind")
    if kind not in ("hostel", "apartment"):
        raise ApiError(400, "bad_field", field="kind")
    name = text(data.get("name"), "name", min_len=2, max_len=80, required=True)
    prop_id = await ctx.db.create_property(kind=kind, name=name, is_active=False)
    prop = await ctx.db.get_property(prop_id)
    assert prop is not None
    data.setdefault("min_nights", 3)
    return admin_property(await _save(ctx, prop, data), ctx)


@endpoint(admin=True)
async def update_property(ctx: Ctx) -> dict[str, Any]:
    prop = await _property(ctx)
    return admin_property(await _save(ctx, prop, await body(ctx)), ctx)


@endpoint(admin=True)
async def delete_property(ctx: Ctx) -> dict[str, Any]:
    prop = await _property(ctx)
    data = await body(ctx)
    if prop.kind == "hostel" and await ctx.db.property_has_future_stays(prop.id, today()) and not flag(data.get("force")):
        raise ApiError(409, "has_stays")
    await ctx.db.delete_property(prop.id)
    return {"deleted": prop.id}


# ----------------------------------------------------------------- photos


def _aligned_thumbs(prop: Property) -> list[str]:
    return [prop.thumbs[i] if i < len(prop.thumbs) else "" for i in range(len(prop.photos))]


async def _store_photo(ctx: Ctx, data: bytes) -> tuple[str, str]:
    """Telegram keeps the photo: send it to the admin's own chat, keep its file ids, delete the message."""
    if ctx.bot is None:
        raise ApiError(503, "no_bot")
    upload = BufferedInputFile(data, filename="photo.jpg")
    try:
        message = await ctx.bot.send_photo(ctx.user.id, upload, disable_notification=True)
    except TelegramForbiddenError:
        raise ApiError(409, "start_bot") from None
    except TelegramAPIError as error:
        logger.warning("Cannot upload a photo through Telegram: %s", error)
        raise ApiError(400, "bad_photo") from None
    sizes = sorted(message.photo or [], key=lambda size: size.width * size.height)
    if not sizes:
        raise ApiError(400, "bad_photo")
    full = sizes[-1].file_id
    thumb = next((size.file_id for size in sizes if max(size.width, size.height) >= 600), full)
    try:
        await ctx.bot.delete_message(ctx.user.id, message.message_id)
    except TelegramAPIError:
        pass
    return full, thumb


@endpoint(admin=True)
async def upload_photo(ctx: Ctx) -> dict[str, Any]:
    prop = await _property(ctx)
    if len(prop.photos) >= MAX_PHOTOS:
        raise ApiError(409, "too_many_photos", max=MAX_PHOTOS)
    try:
        reader = await ctx.request.multipart()
        part = await reader.next()
    except (ValueError, AssertionError, aiohttp.ClientError):
        raise ApiError(400, "bad_photo") from None
    if part is None or getattr(part, "name", None) != "photo":
        raise ApiError(400, "bad_photo")
    chunks, size = [], 0
    while chunk := await part.read_chunk(256 * 1024):
        size += len(chunk)
        if size > MAX_UPLOAD:
            raise ApiError(413, "photo_too_big")
        chunks.append(chunk)
    data = b"".join(chunks)
    if not (data.startswith(_IMAGE_MAGIC) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
        raise ApiError(400, "bad_photo")
    full, thumb = await _store_photo(ctx, data)
    prop = await ctx.db.get_property(prop.id)  # it may have changed while the photo was uploading
    assert prop is not None
    if len(prop.photos) >= MAX_PHOTOS:
        raise ApiError(409, "too_many_photos", max=MAX_PHOTOS)
    await ctx.db.update_property(prop.id, photos=[*prop.photos, full], thumbs=[*_aligned_thumbs(prop), thumb])
    updated = await ctx.db.get_property(prop.id)
    assert updated is not None
    return admin_property(updated, ctx)


@endpoint(admin=True)
async def order_photos(ctx: Ctx) -> dict[str, Any]:
    prop = await _property(ctx)
    data = await body(ctx)
    order = data.get("order")
    if not isinstance(order, list) or sorted(order) != list(range(len(prop.photos))):
        raise ApiError(400, "bad_field", field="order")
    thumbs = _aligned_thumbs(prop)
    await ctx.db.update_property(prop.id, photos=[prop.photos[i] for i in order], thumbs=[thumbs[i] for i in order])
    updated = await ctx.db.get_property(prop.id)
    assert updated is not None
    return admin_property(updated, ctx)


@endpoint(admin=True)
async def delete_photo(ctx: Ctx) -> dict[str, Any]:
    prop = await _property(ctx)
    data = await body(ctx)
    index = number(data.get("index"), "index", minimum=0, maximum=max(len(prop.photos) - 1, 0))
    if index >= len(prop.photos):
        raise ApiError(400, "bad_field", field="index")
    thumbs = _aligned_thumbs(prop)
    await ctx.db.update_property(
        prop.id, photos=[p for i, p in enumerate(prop.photos) if i != index],
        thumbs=[p for i, p in enumerate(thumbs) if i != index],
    )
    updated = await ctx.db.get_property(prop.id)
    assert updated is not None
    return admin_property(updated, ctx)


# -------------------------------------------------------------- map links

_PATTERNS = (
    re.compile(r"@(-?\d{1,2}\.\d+),(-?\d{1,3}\.\d+)"),
    re.compile(r"!3d(-?\d{1,2}\.\d+)!4d(-?\d{1,3}\.\d+)"),
    re.compile(r"[?&](?:q|query|ll|destination|center|daddr|sll)=(-?\d{1,2}\.\d+)\s*,\s*(-?\d{1,3}\.\d+)"),
)
_SHORT_HOSTS = ("maps.app.goo.gl", "goo.gl", "g.co", "share.google")


def coords_from_link(raw: str) -> tuple[float, float] | None:
    """Coordinates from a Google or Yandex Maps link, or from «41.0094, 28.9561»."""
    value = unquote(raw.strip())
    if not value.lower().startswith(("http://", "https://")):
        return parse_coords(value)
    parts = urlsplit(value)
    host = parts.netloc.lower()
    if "yandex" in host:  # Yandex writes longitude first: ll=28.97,41.00 · pt=28.97,41.00
        match = re.search(r"[?&](?:pt|ll|whatshere%5Bpoint%5D|whatshere\[point\])=(-?\d+\.\d+),(-?\d+\.\d+)", value)
        if match:
            lon, lat = float(match.group(1)), float(match.group(2))
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon
        return None
    for pattern in _PATTERNS:
        match = pattern.search(value)
        if match:
            lat, lon = float(match.group(1)), float(match.group(2))
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                return lat, lon
    return None


async def expand_link(url: str) -> str | None:
    """Where a short maps.app.goo.gl link points (two steps at most, Google hosts only)."""
    timeout = aiohttp.ClientTimeout(total=6)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for _ in range(2):
            host = urlsplit(url).netloc.lower()
            if not (host in _SHORT_HOSTS or host.endswith(".google.com") or host == "google.com"):
                return None
            async with session.get(url, allow_redirects=False) as response:
                location = response.headers.get("Location")
            if not location:
                return None
            if coords_from_link(location):
                return location
            url = location
    return None


@endpoint(admin=True)
async def map_link(ctx: Ctx) -> dict[str, Any]:
    data = await body(ctx)
    raw = text(data.get("text"), "text", max_len=2000, required=True, min_len=3)
    found = coords_from_link(raw)
    if found is None and urlsplit(raw).netloc.lower() in _SHORT_HOSTS:
        try:
            expanded = await expand_link(raw)
        except (aiohttp.ClientError, TimeoutError):
            expanded = None
        found = coords_from_link(expanded) if expanded else None
    if found is None:
        raise ApiError(400, "no_coords")
    lat, lon = found
    return {"lat": round(lat, 6), "lon": round(lon, 6), "map": houses.maps_url(lat, lon)}


# --------------------------------------------------------------- requests


@endpoint(admin=True)
async def list_requests(ctx: Ctx) -> dict[str, Any]:
    status = ctx.request.query.get("status", "new")
    if status not in (*REQUEST_STATUSES, "all"):
        raise ApiError(400, "bad_field", field="status")
    leads = await ctx.db.list_requests(statuses=None if status == "all" else (status,), limit=200)
    props = {p.id: p for p in await ctx.db.list_properties("apartment", include_inactive=True)}
    return {"status": status, "items": [request_json(lead, ctx, props.get(lead.property_id or 0), admin=True)
                                         for lead in leads]}


@endpoint(admin=True)
async def request_action(ctx: Ctx) -> dict[str, Any]:
    try:
        lead_id = int(ctx.request.match_info["id"])
    except ValueError:
        raise ApiError(404, "not_found") from None
    lead = await ctx.db.get_lead(lead_id)
    if lead is None or lead.property_id is None:
        raise ApiError(404, "not_found")
    data = await body(ctx)
    action = data.get("action")
    if action not in ("confirm", "reject"):
        raise ApiError(400, "bad_action")
    lead = await houses.apply_request_action(
        ctx.db, ctx.bot, ctx.settings, lead, action, admin_name=ctx.user.full_name,
        reason=text(data.get("reason"), "reason", max_len=houses.MAX_REASON) or None,
    )
    if action == "confirm" and flag(data.get("mark_rented")) and lead.property_id:
        await ctx.db.update_property(lead.property_id, is_rented=True)
    prop = await ctx.db.get_property(lead.property_id) if lead.property_id else None
    return request_json(lead, ctx, prop, admin=True)


# ----------------------------------------------------------------- videos


@endpoint(admin=True)
async def start_video(ctx: Ctx) -> dict[str, Any]:
    """An admin's video goes up in parts (video.CHUNK bytes each), then is prepared in the background."""
    prop = await _property(ctx)
    if video.ffmpeg() is None:
        raise ApiError(503, "no_video_tool")
    data = await body(ctx)
    size = number(data.get("size"), "size", minimum=1, maximum=10**12)
    if size > video.MAX_UPLOAD:
        raise ApiError(413, "video_too_big", max=video.MAX_UPLOAD // (1024 * 1024))
    if len(prop.videos) + video.busy_count(ctx.app, prop.id) >= video.MAX_VIDEOS:
        raise ApiError(409, "too_many_videos", max=video.MAX_VIDEOS)
    upload = video.open_upload(ctx.app, prop.id, ctx.user.id, size)
    return {"upload": upload.id, "chunk": video.CHUNK}


@endpoint(admin=True)
async def video_part(ctx: Ctx) -> dict[str, Any]:
    """The next part of an upload (?upload=…&offset=…). Answers how much has arrived; after the last
    part, the property with the video being prepared («done»)."""
    prop = await _property(ctx)
    upload = video.find_upload(ctx.app, ctx.request.query.get("upload", ""), prop.id, ctx.user.id)
    if upload is None:
        raise ApiError(404, "upload_gone")
    offset = number(ctx.request.query.get("offset"), "offset", minimum=0, maximum=upload.size)
    async with upload.lock:
        if upload.done:  # the answer to the last part was lost on the way and it came again
            fresh = await ctx.db.get_property(prop.id)
            if fresh is None:
                raise ApiError(404, "not_found")
            return {**admin_property(fresh, ctx), "done": True}
        if offset != upload.received:  # a part was sent twice or lost: carry on from what is here
            raise ApiError(409, "upload_offset", received=upload.received)
        try:
            reader = await ctx.request.multipart()
            part = await reader.next()
        except (ValueError, AssertionError, aiohttp.ClientError):
            raise ApiError(400, "bad_video") from None
        if part is None or getattr(part, "name", None) != "chunk" or not await video.take_part(upload, part):
            raise ApiError(400, "bad_video")
        if upload.received < upload.size:
            return {"received": upload.received}
        try:  # the whole video is here
            info = await video.probe(upload.path)
            found = video.problem(info)
            if found:
                raise ApiError(400, found[0], **found[1])
            assert info is not None
            prop = await ctx.db.get_property(prop.id)  # it may have changed while the video was uploading
            if prop is None:
                raise ApiError(404, "not_found")
            if len(prop.videos) + video.busy_count(ctx.app, prop.id, skip=upload) >= video.MAX_VIDEOS:
                raise ApiError(409, "too_many_videos", max=video.MAX_VIDEOS)
        except BaseException:
            video.drop_upload(ctx.app, upload)
            raise
        upload.done = True
        video.start(ctx.app, db=ctx.db, bot=ctx.bot, prop_id=prop.id, user_id=ctx.user.id, source=upload.path,
                    info=info)
        return {**admin_property(prop, ctx), "done": True}


@endpoint(admin=True)
async def order_videos(ctx: Ctx) -> dict[str, Any]:
    prop = await _property(ctx)
    data = await body(ctx)
    order = data.get("order")
    if not isinstance(order, list) or sorted(order) != list(range(len(prop.videos))):
        raise ApiError(400, "bad_field", field="order")
    await ctx.db.update_property(prop.id, videos=[prop.videos[i] for i in order])
    updated = await ctx.db.get_property(prop.id)
    assert updated is not None
    return admin_property(updated, ctx)


@endpoint(admin=True)
async def delete_video(ctx: Ctx) -> dict[str, Any]:
    prop = await _property(ctx)
    data = await body(ctx)
    index = number(data.get("index"), "index", minimum=0, maximum=max(len(prop.videos) - 1, 0))
    if index >= len(prop.videos):
        raise ApiError(400, "bad_field", field="index")
    await ctx.db.update_property(prop.id, videos=[v for i, v in enumerate(prop.videos) if i != index])
    updated = await ctx.db.get_property(prop.id)
    assert updated is not None
    return admin_property(updated, ctx)


@endpoint(admin=True)
async def dismiss_video(ctx: Ctx) -> dict[str, Any]:
    """Takes a video that couldn't be prepared off the editor."""
    prop = await _property(ctx)
    data = await body(ctx)
    video.dismiss(ctx.app, prop.id, number(data.get("job"), "job", minimum=0, maximum=10**9))
    return admin_property(prop, ctx)


# --------------------------------------------------------------- settings


async def _settings_view(ctx: Ctx) -> dict[str, Any]:
    return {"open": await is_open(ctx.db), "base_url": ctx.settings.web_base_url,
            "group": bool(ctx.settings.admin_chat_id), "admins": len(ctx.settings.admin_ids)}


@endpoint(admin=True)
async def get_settings(ctx: Ctx) -> dict[str, Any]:
    return await _settings_view(ctx)


@endpoint(admin=True)
async def save_settings(ctx: Ctx) -> dict[str, Any]:
    data = await body(ctx)
    if "open" in data:
        await ctx.db.set_app_setting(OPEN_SETTING, "1" if flag(data["open"]) else "0")
        if ctx.bot is not None:
            await apply_menu_button(ctx.bot, ctx.db, ctx.settings)
    return await _settings_view(ctx)


def setup(app: web.Application) -> None:
    app.router.add_get("/app/api/admin/board", board)
    app.router.add_get("/app/api/admin/bookings", list_bookings)
    app.router.add_post("/app/api/admin/bookings", add_booking)
    app.router.add_get("/app/api/admin/bookings/{id}", get_booking)
    app.router.add_post("/app/api/admin/bookings/{id}", booking_action)
    app.router.add_get("/app/api/admin/calendar", calendar)
    app.router.add_get("/app/api/admin/houses/{id}/busy", house_busy)
    app.router.add_get("/app/api/admin/properties", list_properties)
    app.router.add_post("/app/api/admin/properties", create_property)
    app.router.add_get("/app/api/admin/properties/{id}", get_property)
    app.router.add_post("/app/api/admin/properties/{id}", update_property)
    app.router.add_post("/app/api/admin/properties/{id}/delete", delete_property)
    app.router.add_post("/app/api/admin/properties/{id}/photos", upload_photo)
    app.router.add_post("/app/api/admin/properties/{id}/photos/order", order_photos)
    app.router.add_post("/app/api/admin/properties/{id}/photos/delete", delete_photo)
    app.router.add_post("/app/api/admin/properties/{id}/videos/start", start_video)
    app.router.add_post("/app/api/admin/properties/{id}/videos/part", video_part)
    app.router.add_post("/app/api/admin/properties/{id}/videos/order", order_videos)
    app.router.add_post("/app/api/admin/properties/{id}/videos/delete", delete_video)
    app.router.add_post("/app/api/admin/properties/{id}/videos/dismiss", dismiss_video)
    app.router.add_post("/app/api/admin/map-link", map_link)
    app.router.add_get("/app/api/admin/requests", list_requests)
    app.router.add_post("/app/api/admin/requests/{id}", request_action)
    app.router.add_get("/app/api/admin/settings", get_settings)
    app.router.add_post("/app/api/admin/settings", save_settings)

