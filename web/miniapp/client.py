"""Mini App API for clients: houses, apartments, transfers, their orders."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from aiohttp import web

from bot.constants import (
    ACTIVE_STATUSES,
    AIRPORTS,
    APARTMENT_LAYOUTS,
    AUDIENCES,
    BOOKING_HORIZON_DAYS,
    DEFAULT_MIN_NIGHTS,
    DIRECTIONS,
    HOUSE_AMENITIES,
    INFO_TOPICS,
    LANGS,
    LEASE_MONTHS,
    MAX_COMMENT,
    MAX_GUESTS,
    MAX_NIGHTS,
    VEHICLES,
)
from bot.db import Property
from bot.i18n import t
from bot.services import houses
from bot.services.notify import notify_client_cancelled
from bot.services.orders import create_transfer
from bot.utils import normalize_phone, parse_time, today
from web.keys import BOT_STATE
from web.miniapp.common import (
    ApiError,
    Ctx,
    body,
    booking_json,
    day,
    endpoint,
    horizon_end,
    is_open,
    limit,
    merge_ranges,
    number,
    property_json,
    request_json,
    text,
    transfer_json,
)
from web.miniapp.texts import texts_for

MAX_NAME = 60
MAX_ADDRESS = 300


def _contacts(ctx: Ctx) -> dict[str, Any]:
    s = ctx.settings
    return {
        "phone": s.contact_phone, "telegram": s.contact_telegram, "telegram_url": s.telegram_url,
        "whatsapp": s.contact_whatsapp, "whatsapp_url": s.whatsapp_url, "instagram": s.contact_instagram,
        "instagram_url": s.instagram_url, "address": s.office_address, "hours": s.working_hours,
        "office_lat": s.office_lat, "office_lon": s.office_lon,
        "office_map": houses.maps_url(s.office_lat, s.office_lon),
    }


@endpoint(closed_ok=True)
async def boot(ctx: Ctx) -> dict[str, Any]:
    """Everything the app needs to start: who you are, texts, choices, contacts."""
    await ctx.db.ensure_user(ctx.user.id, ctx.user.full_name, ctx.user.username)
    db_user = await ctx.db.get_user(ctx.user.id)
    prices = await ctx.db.get_transfer_prices()
    listed = [p for p in await ctx.db.list_houses() if p.is_listed]
    return {
        "user": {
            "id": ctx.user.id, "name": ctx.user.full_name, "lang": ctx.lang, "is_admin": ctx.is_admin,
            "contact_name": (db_user.contact_name if db_user else None) or ctx.user.full_name,
            "phone": db_user.phone if db_user else None,
            "can_message": bool(db_user and db_user.is_active) or ctx.user.allows_write,
        },
        "open": await is_open(ctx.db),
        "brand": ctx.settings.brand_name,
        "currency": ctx.settings.currency,
        "bot_username": ctx.app[BOT_STATE].username,
        "today": today(),
        "limits": {"horizon": BOOKING_HORIZON_DAYS, "max_nights": MAX_NIGHTS, "max_guests": MAX_GUESTS,
                   "comment": MAX_COMMENT,
                   "min_nights": min((p.min_nights for p in listed), default=DEFAULT_MIN_NIGHTS)},
        "districts": list(ctx.settings.districts),
        "audiences": list(AUDIENCES),
        "amenities": list(HOUSE_AMENITIES),
        "layouts": list(APARTMENT_LAYOUTS),
        "lease_months": list(LEASE_MONTHS),
        "langs": list(LANGS),
        "contacts": _contacts(ctx),
        "transfer": {
            "airports": AIRPORTS, "directions": list(DIRECTIONS),
            "vehicles": {name: info["seats"] for name, info in VEHICLES.items()},
            "prices": {f"{vehicle}:{airport}": price for (vehicle, airport), price in prices.items()},
        },
        "info": _info(ctx.lang),
        "texts": texts_for(ctx.lang),
    }


def _info(lang: str) -> list[dict[str, str]]:
    """«Useful information» — the same texts the bot shows."""
    return [{"key": topic, "title": t(lang, f"info_btn_{topic}"), "html": t(lang, f"info_{topic}")}
            for topic in INFO_TOPICS]


@endpoint(closed_ok=True)
async def set_lang(ctx: Ctx) -> dict[str, Any]:
    data = await body(ctx)
    lang = data.get("lang")
    if lang not in LANGS:
        raise ApiError(400, "bad_field", field="lang")
    await ctx.db.ensure_user(ctx.user.id, ctx.user.full_name, ctx.user.username)
    await ctx.db.set_user_lang(ctx.user.id, lang)
    return {"lang": lang, "texts": texts_for(lang), "info": _info(lang)}


# ------------------------------------------------------------------ houses


def _stay_query(ctx: Ctx) -> tuple[date | None, date | None, int, str | None, str | None]:
    query = ctx.request.query
    check_in = day(query.get("in"), "in", required=False)
    check_out = day(query.get("out"), "out", required=False)
    guests = number(query.get("g"), "g", minimum=1, maximum=MAX_GUESTS, default=1)
    district = query.get("district") or None
    audience = query.get("audience") or None
    if audience is not None and audience not in AUDIENCES:
        raise ApiError(400, "bad_field", field="audience")
    if (check_in is None) != (check_out is None):
        raise ApiError(400, "bad_date", field="out")
    if check_in and check_out:
        if check_out <= check_in:
            raise ApiError(400, "dates_order")
        if check_in < today():
            raise ApiError(400, "past")
        if check_in > today() + timedelta(days=BOOKING_HORIZON_DAYS):
            raise ApiError(400, "too_far", days=BOOKING_HORIZON_DAYS)
        if (check_out - check_in).days > MAX_NIGHTS:
            raise ApiError(400, "too_long", max=MAX_NIGHTS)
    return check_in, check_out, guests, district, audience


def _fits(prop: Property, guests: int, district: str | None, audience: str | None) -> bool:
    return (
        (not district or prop.district == district)
        and (audience is None or audience in prop.audience)
        and (prop.max_guests == 0 or prop.max_guests >= guests)
    )


@endpoint()
async def list_houses(ctx: Ctx) -> dict[str, Any]:
    """Free houses for the dates (or all houses without dates), cheapest first."""
    check_in, check_out, guests, district, audience = _stay_query(ctx)
    listed = [p for p in await ctx.db.list_houses() if p.is_listed and _fits(p, guests, district, audience)]
    if not (check_in and check_out):
        listed.sort(key=lambda p: (p.price, p.sort_order, p.id))
        return {"items": [property_json(p, ctx) for p in listed], "dated": False}
    nights = (check_out - check_in).days
    free = await ctx.db.free_houses(check_in=check_in, check_out=check_out, guests=guests, district=district,
                                    audience=audience)
    free_ids = {p.id for p in free}
    # Free on those days, but they are let for longer stays only: say how many nights they need.
    longer = []
    for prop in listed:
        if prop.id in free_ids or prop.min_nights <= nights:
            continue
        if await ctx.db.house_is_free(prop.id, check_in, check_in + timedelta(days=prop.min_nights)):
            longer.append({"id": prop.id, "name": prop.name, "min_nights": prop.min_nights})
    return {
        "items": [property_json(p, ctx, nights=nights) for p in free], "dated": True, "nights": nights,
        "longer": longer, "total_houses": len(listed),
    }


async def _listed(ctx: Ctx, kind: str) -> Property:
    try:
        prop_id = int(ctx.request.match_info["id"])
    except ValueError:
        raise ApiError(404, "not_found") from None
    prop = await ctx.db.get_property(prop_id)
    if prop is None or prop.kind != kind or not (prop.is_listed or ctx.is_admin):
        raise ApiError(404, "not_found")
    return prop


@endpoint()
async def get_house(ctx: Ctx) -> dict[str, Any]:
    prop = await _listed(ctx, "hostel")
    start = today()
    taken = await ctx.db.house_bookings(prop.id, start, horizon_end())
    data = property_json(prop, ctx, full=True)
    data["busy"] = merge_ranges(taken, start)
    return data


@endpoint()
async def create_booking(ctx: Ctx) -> dict[str, Any]:
    limit(ctx, "booking", per=6, seconds=600)
    data = await body(ctx)
    prop_id = number(data.get("house_id"), "house_id", minimum=1, maximum=10**9)
    prop = await ctx.db.get_property(prop_id)
    if prop is None or prop.kind != "hostel" or not prop.is_listed:
        raise ApiError(404, "not_found")
    check_in = day(data.get("check_in"), "check_in")
    check_out = day(data.get("check_out"), "check_out")
    guests = number(data.get("guests"), "guests", minimum=1, maximum=MAX_GUESTS)
    name, phone = _contact(data)
    comment = text(data.get("comment"), "comment", max_len=MAX_COMMENT) or None
    await ctx.db.ensure_user(ctx.user.id, ctx.user.full_name, ctx.user.username)
    booking = await houses.book(
        ctx.db, ctx.bot, ctx.settings, prop=prop, user_id=ctx.user.id, check_in=check_in, check_out=check_out,
        guests=guests, name=name, phone=phone, comment=comment, source="app",
    )
    await ctx.db.set_user_contact(ctx.user.id, name, phone)
    return booking_json(booking, ctx, prop)


def _contact(data: dict[str, Any]) -> tuple[str, str]:
    name = text(data.get("name"), "name", min_len=2, max_len=MAX_NAME, required=True)
    phone = normalize_phone(text(data.get("phone"), "phone", max_len=32, required=True, min_len=5))
    if phone is None:
        raise ApiError(400, "bad_phone")
    return name, phone


# -------------------------------------------------------------- apartments


@endpoint()
async def list_apartments(ctx: Ctx) -> dict[str, Any]:
    district = ctx.request.query.get("district") or None
    layout = ctx.request.query.get("layout") or None
    items = [
        p for p in await ctx.db.list_properties("apartment")
        if p.is_listed and (not district or p.district == district) and (not layout or p.layout == layout)
    ]
    items.sort(key=lambda p: (p.price, p.sort_order, p.id))
    return {"items": [property_json(p, ctx) for p in items]}


@endpoint()
async def get_apartment(ctx: Ctx) -> dict[str, Any]:
    prop = await _listed(ctx, "apartment")
    data = property_json(prop, ctx, full=True)
    data["requested"] = bool(await ctx.db.count_open_requests(ctx.user.id, prop.id))
    return data


@endpoint()
async def create_request(ctx: Ctx) -> dict[str, Any]:
    limit(ctx, "request", per=6, seconds=600)
    data = await body(ctx)
    prop_id = number(data.get("apartment_id"), "apartment_id", minimum=1, maximum=10**9)
    prop = await ctx.db.get_property(prop_id)
    if prop is None or prop.kind != "apartment" or not prop.is_listed:
        raise ApiError(404, "not_found")
    name, phone = _contact(data)
    move_in = day(data.get("move_in"), "move_in", required=False)
    months = number(data.get("months"), "months", minimum=1, maximum=36, default=0) or None
    if months is not None and months < prop.min_months:
        raise ApiError(400, "min_months", min=prop.min_months)
    note = text(data.get("note"), "note", max_len=MAX_COMMENT) or None
    await ctx.db.ensure_user(ctx.user.id, ctx.user.full_name, ctx.user.username)
    lead = await houses.request_apartment(
        ctx.db, ctx.bot, ctx.settings, prop=prop, user_id=ctx.user.id, name=name, phone=phone, move_in=move_in,
        months=months, note=note,
    )
    await ctx.db.set_user_contact(ctx.user.id, name, phone)
    return request_json(lead, ctx, prop)


# --------------------------------------------------------------- transfers


@endpoint()
async def create_transfer_order(ctx: Ctx) -> dict[str, Any]:
    limit(ctx, "transfer", per=6, seconds=600)
    data = await body(ctx)
    direction = data.get("direction")
    if direction not in DIRECTIONS:
        raise ApiError(400, "bad_field", field="direction")
    airport = data.get("airport") if direction != "city" else None
    if direction != "city" and airport not in AIRPORTS:
        raise ApiError(400, "bad_field", field="airport")
    vehicle = data.get("vehicle")
    if vehicle not in VEHICLES:
        raise ApiError(400, "bad_field", field="vehicle")
    ride_date = day(data.get("ride_date"), "ride_date")
    if ride_date < today() or ride_date > today() + timedelta(days=BOOKING_HORIZON_DAYS):
        raise ApiError(400, "past" if ride_date < today() else "too_far", days=BOOKING_HORIZON_DAYS)
    ride_time = parse_time(text(data.get("ride_time"), "ride_time", max_len=8, required=True, min_len=3))
    if ride_time is None:
        raise ApiError(400, "bad_field", field="ride_time")
    seats = VEHICLES[vehicle]["seats"]
    passengers = number(data.get("passengers"), "passengers", minimum=1, maximum=seats)
    address = text(data.get("address"), "address", min_len=3, max_len=MAX_ADDRESS, required=True)
    flight = text(data.get("flight"), "flight", max_len=20) or None
    comment = text(data.get("comment"), "comment", max_len=MAX_COMMENT) or None
    name, phone = _contact(data)
    await ctx.db.ensure_user(ctx.user.id, ctx.user.full_name, ctx.user.username)
    transfer = await create_transfer(ctx.db, {
        "direction": direction, "airport": airport, "vehicle": vehicle, "ride_date": ride_date.isoformat(),
        "ride_time": ride_time, "flight": flight, "passengers": passengers, "address": address,
        "contact_name": name, "phone": phone, "comment": comment,
    }, ctx.user.id)
    if transfer is None:
        raise ApiError(400, "bad_json")
    await ctx.db.set_user_contact(ctx.user.id, name, phone)
    if ctx.bot is not None:
        await houses.notify_admins_new(ctx.bot, ctx.db, ctx.settings, transfer)
    return transfer_json(transfer)


# ------------------------------------------------------------------ orders


@endpoint()
async def my_orders(ctx: Ctx) -> dict[str, Any]:
    props = {p.id: p for p in await ctx.db.list_properties(include_inactive=True)}
    bookings = [
        b for b in await ctx.db.list_bookings(user_id=ctx.user.id, limit=50) if b.from_client
    ]
    requests = await ctx.db.user_requests(ctx.user.id)
    transfers = await ctx.db.list_transfers(user_id=ctx.user.id, limit=30)
    return {
        "stays": [booking_json(b, ctx, props.get(b.property_id)) for b in bookings],
        "requests": [request_json(r, ctx, props.get(r.property_id or 0)) for r in requests],
        "transfers": [transfer_json(t) for t in transfers],
    }


async def _own_order(ctx: Ctx) -> tuple[str, Any]:
    kind = ctx.request.match_info["kind"]
    try:
        order_id = int(ctx.request.match_info["id"])
    except ValueError:
        raise ApiError(404, "not_found") from None
    if kind == "b":
        order = await ctx.db.get_booking(order_id)
        if order is not None and not order.from_client:
            order = None
    elif kind == "t":
        order = await ctx.db.get_transfer(order_id)
    elif kind == "s":
        order = await ctx.db.get_lead(order_id)
        if order is not None and order.property_id is None:
            order = None
    else:
        order = None
    if order is None or order.user_id != ctx.user.id:
        raise ApiError(404, "not_found")
    return kind, order


async def _order_view(ctx: Ctx, kind: str, order: Any) -> dict[str, Any]:
    if kind == "b":
        return booking_json(order, ctx, await ctx.db.get_property(order.property_id))
    if kind == "s":
        return request_json(order, ctx, await ctx.db.get_property(order.property_id) if order.property_id else None)
    return transfer_json(order)


@endpoint()
async def get_order(ctx: Ctx) -> dict[str, Any]:
    kind, order = await _own_order(ctx)
    return await _order_view(ctx, kind, order)


@endpoint()
async def cancel_order(ctx: Ctx) -> dict[str, Any]:
    limit(ctx, "cancel", per=10, seconds=600)
    kind, order = await _own_order(ctx)
    if kind == "b":
        order = await houses.cancel_by_client(ctx.db, ctx.bot, ctx.settings, order) if order.room_is_unit \
            else await _cancel_room_booking(ctx, order)
    elif kind == "t":
        if not (order.status in ACTIVE_STATUSES and order.ride_date >= today()):
            raise ApiError(409, "cannot_cancel")
        if not await ctx.db.set_transfer_status(order.id, "cancelled", ACTIVE_STATUSES):
            raise ApiError(409, "cannot_cancel")
        order = await ctx.db.get_transfer(order.id)
        if ctx.bot is not None:
            await notify_client_cancelled(ctx.bot, ctx.db, ctx.settings, order)
    else:
        order = await houses.apply_request_action(ctx.db, ctx.bot, ctx.settings, order, "cancel_client",
                                                  admin_name=order.contact_name or ctx.user.full_name)
    return await _order_view(ctx, kind, order)


async def _cancel_room_booking(ctx: Ctx, booking: Any) -> Any:
    """A booking of a room or bed made in the bot before houses were let whole."""
    if not (booking.status in ACTIVE_STATUSES and booking.check_in >= today()):
        raise ApiError(409, "cannot_cancel")
    if not await ctx.db.set_booking_status(booking.id, "cancelled", ACTIVE_STATUSES):
        raise ApiError(409, "cannot_cancel")
    booking = await ctx.db.get_booking(booking.id)
    if ctx.bot is not None:
        await notify_client_cancelled(ctx.bot, ctx.db, ctx.settings, booking)
    return booking


def setup(app: web.Application) -> None:
    app.router.add_get("/app/api/boot", boot)
    app.router.add_post("/app/api/lang", set_lang)
    app.router.add_get("/app/api/houses", list_houses)
    app.router.add_get("/app/api/houses/{id}", get_house)
    app.router.add_post("/app/api/bookings", create_booking)
    app.router.add_get("/app/api/apartments", list_apartments)
    app.router.add_get("/app/api/apartments/{id}", get_apartment)
    app.router.add_post("/app/api/requests", create_request)
    app.router.add_post("/app/api/transfers", create_transfer_order)
    app.router.add_get("/app/api/orders", my_orders)
    app.router.add_get("/app/api/orders/{kind}/{id}", get_order)
    app.router.add_post("/app/api/orders/{kind}/{id}/cancel", cancel_order)
