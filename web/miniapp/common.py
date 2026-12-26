"""What every Mini App API call shares: who is calling, errors, input checks and JSON shapes."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import re
import time
from collections import defaultdict, deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta
from functools import partial, wraps
from typing import Any

from aiohttp import web

from bot.config import Settings
from bot.constants import ACTIVE_STATUSES, LANGS
from bot.db import Booking, Database, Lead, Property, Transfer, User
from bot.i18n import localized, normalize_lang
from bot.services.houses import StayError, directions_url, maps_url
from bot.services.miniapp import is_open
from bot.services.render import display_status
from bot.utils import today
from web.keys import BOT, DB, SETTINGS
from web.miniapp.auth import AppUser, verify_init_data

logger = logging.getLogger(__name__)

ADMIN_VIEW = web.AppKey("miniapp_admin_view", dict)


class ApiError(Exception):
    def __init__(self, status: int, code: str, **details: Any) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.details = details


@dataclass
class Ctx:
    request: web.Request
    user: AppUser
    db_user: User | None
    lang: str
    is_admin: bool
    db: Database
    settings: Settings
    bot: Any

    @property
    def app(self) -> web.Application:
        return self.request.app


def json_response(data: Any, status: int = 200) -> web.Response:
    return web.json_response(data, status=status, dumps=partial(json.dumps, ensure_ascii=False, default=str))


def user_lang(db_user: User | None, user: AppUser, settings: Settings) -> str:
    if db_user is not None and db_user.lang in LANGS:
        return db_user.lang
    code = user.language_code
    if code.startswith("ru"):
        return "ru"
    if code.startswith("en"):
        return "en"
    return normalize_lang(settings.default_lang)


async def context(request: web.Request) -> Ctx:
    settings: Settings = request.app[SETTINGS]
    user = verify_init_data(request.headers.get("X-Init-Data", ""), settings.bot_token)
    if user is None:
        raise ApiError(401, "auth")
    db: Database = request.app[DB]
    db_user = await db.get_user(user.id)
    return Ctx(
        request=request, user=user, db_user=db_user, lang=user_lang(db_user, user, settings),
        is_admin=user.id in settings.admin_ids, db=db, settings=settings, bot=request.app[BOT],
    )


Handler = Callable[[Ctx], Awaitable[Any]]


def endpoint(*, admin: bool = False, closed_ok: bool = False) -> Callable[[Handler], Callable]:
    """An API call: checks the Telegram signature, admin rights and whether the app is open yet."""

    def decorator(handler: Handler) -> Callable[[web.Request], Awaitable[web.Response]]:
        @wraps(handler)
        async def wrapped(request: web.Request) -> web.Response:
            try:
                ctx = await context(request)
                if admin and not ctx.is_admin:
                    raise ApiError(403, "admin_only")
                if not closed_ok and not ctx.is_admin and not await is_open(ctx.db):
                    raise ApiError(403, "closed")
                return json_response(await handler(ctx))
            except ApiError as error:
                return json_response({"error": error.code, **error.details}, error.status)
            except StayError as error:
                return json_response({"error": error.code, **error.details}, 409)
            except web.HTTPException:
                raise
            except Exception:
                logger.exception("Mini App API error on %s %s", request.method, request.path)
                return json_response({"error": "server"}, 500)

        return wrapped

    return decorator


# ------------------------------------------------------------ rate limits

_hits: dict[tuple[int, str], deque[float]] = defaultdict(deque)


def limit(ctx: Ctx, action: str, *, per: int, seconds: int) -> None:
    """At most ``per`` calls of ``action`` by one person in ``seconds``."""
    if ctx.is_admin:
        return
    now = time.monotonic()
    hits = _hits[(ctx.user.id, action)]
    while hits and now - hits[0] > seconds:
        hits.popleft()
    if len(hits) >= per:
        raise ApiError(429, "slow_down")
    hits.append(now)


def reset_limits() -> None:
    _hits.clear()


# ------------------------------------------------------------ reading input


async def body(ctx: Ctx) -> dict[str, Any]:
    try:
        data = await ctx.request.json()
    except (ValueError, UnicodeDecodeError):
        raise ApiError(400, "bad_json") from None
    if not isinstance(data, dict):
        raise ApiError(400, "bad_json")
    return data


def text(value: Any, field: str, *, max_len: int, min_len: int = 0, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str | int | float) or isinstance(value, bool):
        raise ApiError(400, "bad_field", field=field)
    result = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(value)).strip()
    if (required or result) and not min_len <= len(result) <= max_len:
        raise ApiError(400, "bad_field", field=field, min=min_len, max=max_len)
    return result


def number(value: Any, field: str, *, minimum: float, maximum: float, integer: bool = True,
           default: float | None = None) -> Any:
    if value in (None, "") and default is not None:
        return default
    if isinstance(value, bool):
        raise ApiError(400, "bad_field", field=field)
    try:
        result = float(str(value).replace(",", ".").replace(" ", ""))
    except ValueError:
        raise ApiError(400, "bad_field", field=field) from None
    if math.isnan(result) or not minimum <= result <= maximum:
        raise ApiError(400, "bad_field", field=field, min=minimum, max=maximum)
    if integer:
        if not result.is_integer():
            raise ApiError(400, "bad_field", field=field)
        return int(result)
    return round(result, 2)


def day(value: Any, field: str, *, required: bool = True) -> date | None:
    if value in (None, "") and not required:
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ApiError(400, "bad_date", field=field) from None


def flag(value: Any) -> bool:
    return value is True or value in (1, "1", "true", "on")


def query_int(request: web.Request, name: str, default: int = 0) -> int:
    try:
        return int(request.query.get(name, default))
    except ValueError:
        raise ApiError(400, "bad_field", field=name) from None


# --------------------------------------------------------------- photos


def _sign(settings: Settings, payload: str) -> str:
    key = hashlib.sha256(b"miniapp-media:" + settings.bot_token.encode()).digest()
    return hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()[:20]


def media_sig(settings: Settings, prop_id: int, index: int, size: str, file_id: str) -> str:
    """Part of a photo's address: only addresses the API gave out work, and a new photo gets a new one."""
    return _sign(settings, f"{prop_id}:{index}:{size}:{file_id}")


def photo_urls(prop: Property, settings: Settings, *, first: int | None = None) -> list[dict[str, str]]:
    result = []
    for index, file_id in enumerate(prop.photos[:first] if first else prop.photos):
        thumb = prop.thumb(index)
        result.append({
            "t": f"/app/media/{prop.id}/{index}/t?s={media_sig(settings, prop.id, index, 't', thumb)}",
            "f": f"/app/media/{prop.id}/{index}/f?s={media_sig(settings, prop.id, index, 'f', file_id)}",
        })
    return result


def video_urls(prop: Property, settings: Settings) -> list[dict[str, Any]]:
    """Each video's addresses: the MP4 («v»), its cover («p») and a smaller cover («t»)."""
    result = []
    for index, item in enumerate(prop.videos):
        urls = {
            part: f"/app/video/{prop.id}/{index}/{part}?s={media_sig(settings, prop.id, index, 'v' + part, item[key])}"
            for part, key in (("v", "file"), ("p", "poster"), ("t", "thumb"))
        }
        result.append({**urls, "dur": item["dur"], "w": item["w"], "h": item["h"]})
    return result


# ------------------------------------------------------------ JSON shapes


def property_json(prop: Property, ctx: Ctx, *, full: bool = False, nights: int | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": prop.id, "kind": prop.kind, "name": prop.name, "district": prop.district, "price": prop.price,
        "min_nights": prop.min_nights, "max_guests": prop.max_guests, "bedrooms": prop.bedrooms, "beds": prop.beds,
        "bathrooms": prop.bathrooms, "area": prop.area, "floor": prop.floor, "layout": prop.layout,
        "amenities": list(prop.amenities), "audience": sorted(prop.audience), "deposit": prop.deposit,
        "min_months": prop.min_months, "available_from": prop.available_from, "photo_count": len(prop.photos),
        "photos": photo_urls(prop, ctx.settings, first=None if full else 4), "video_count": len(prop.videos),
        "check_in_time": prop.check_in_time, "check_out_time": prop.check_out_time,
    }
    if nights:
        data["nights"] = nights
        data["total"] = round(prop.price * nights, 2)
    if full:
        data["description"] = localized(prop.description, ctx.lang)
        data["videos"] = video_urls(prop, ctx.settings)
    return data


def _can_cancel_booking(booking: Booking) -> bool:
    return booking.status in ACTIVE_STATUSES and booking.check_in >= today() and not booking.arrived_at


def booking_json(booking: Booking, ctx: Ctx, prop: Property | None = None, *, admin: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "b", "id": booking.id, "code": booking.code, "status": booking.status,
        "display": display_status(booking), "house_id": booking.property_id, "house": booking.property_name,
        "district": booking.property_district, "check_in": booking.check_in, "check_out": booking.check_out,
        "nights": booking.nights, "guests": booking.guests, "total": booking.total_price,
        "name": booking.contact_name, "phone": booking.phone, "comment": booking.comment,
        "created_at": booking.created_at, "updated_at": booking.updated_at,
        "check_in_time": booking.check_in_time, "check_out_time": booking.check_out_time,
        "arrived_at": booking.arrived_at, "left_at": booking.left_at, "reason": booking.reason,
        "can_cancel": _can_cancel_booking(booking) and booking.from_client, "whole": booking.room_is_unit,
        "cover": photo_urls(prop, ctx.settings, first=1)[0]["t"] if prop and prop.photos else None,
    }
    # The exact place is shown once the stay is confirmed (and always to the admins).
    if admin or booking.status in ("confirmed", "completed"):
        data.update(
            address=booking.property_address, lat=booking.property_lat, lon=booking.property_lon,
            map=maps_url(booking.property_lat, booking.property_lon),
            route=directions_url(booking.property_lat, booking.property_lon),
        )
    if admin:
        data.update(
            user_id=booking.user_id, username=booking.username, user_name=booking.user_full_name,
            admin_note=booking.admin_note, source=booking.source, block=booking.is_block,
            can_cancel=booking.status in ACTIVE_STATUSES and not booking.arrived_at,
        )
    return data


def transfer_json(transfer: Transfer) -> dict[str, Any]:
    return {
        "kind": "t", "id": transfer.id, "code": transfer.code, "status": transfer.status,
        "display": display_status(transfer), "direction": transfer.direction, "airport": transfer.airport,
        "vehicle": transfer.vehicle, "ride_date": transfer.ride_date, "ride_time": transfer.ride_time,
        "flight": transfer.flight, "passengers": transfer.passengers, "address": transfer.address,
        "price": transfer.price, "name": transfer.contact_name, "phone": transfer.phone,
        "comment": transfer.comment, "created_at": transfer.created_at,
        "can_cancel": transfer.status in ACTIVE_STATUSES and transfer.ride_date >= today(),
    }


def request_json(lead: Lead, ctx: Ctx, prop: Property | None = None, *, admin: bool = False) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": "s", "id": lead.id, "code": lead.code, "status": lead.status, "display": lead.status,
        "apartment_id": lead.property_id,
        "apartment": lead.property_name or (prop.name if prop else ""), "district": lead.district,
        "move_in": lead.check_in, "months": lead.months, "name": lead.contact_name, "phone": lead.phone,
        "note": lead.note, "created_at": lead.created_at, "updated_at": lead.updated_at,
        "can_cancel": lead.status in ("new", "confirmed"),
        "cover": photo_urls(prop, ctx.settings, first=1)[0]["t"] if prop and prop.photos else None,
        "price": prop.price if prop else None,
    }
    if admin:
        data.update(user_id=lead.user_id, username=lead.username, user_name=lead.full_name)
    return data


def merge_ranges(bookings: list[Booking], start: date) -> list[list[date]]:
    """Taken nights as [[from, to), …], joined where they touch."""
    ranges: list[list[date]] = []
    for booking in sorted(bookings, key=lambda b: b.check_in):
        begin, end = max(booking.check_in, start), booking.check_out
        if end <= begin:
            continue
        if ranges and begin <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], end)
        else:
            ranges.append([begin, end])
    return ranges


def horizon_end() -> date:
    from bot.constants import BOOKING_HORIZON_DAYS

    return today() + timedelta(days=BOOKING_HORIZON_DAYS + 1)
