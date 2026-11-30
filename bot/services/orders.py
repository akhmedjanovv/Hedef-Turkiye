"""Building and saving bookings and transfers from the data collected in a dialog."""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from bot.constants import AIRPORTS, DIRECTIONS, VEHICLES
from bot.db import Booking, Database, Transfer
from bot.utils import units_needed

logger = logging.getLogger(__name__)


async def stay_draft(db: Database, data: dict[str, Any], user_id: int) -> Booking | None:
    """An unsaved Booking (id=0) built from FSM data, or None if the room is no longer bookable."""
    try:
        room = await db.get_room(int(data["room_id"]))
        prop = await db.get_property(room.property_id) if room else None
        if room is None or prop is None or not room.is_active or not prop.is_active:
            return None
        check_in = date.fromisoformat(data["check_in"])
        check_out = date.fromisoformat(data["check_out"])
        guests = int(data["guests"])
        units = units_needed(guests, room.capacity)
        nights = (check_out - check_in).days
        if nights <= 0 or guests <= 0:
            return None
        return Booking(
            id=0, user_id=user_id, room_id=room.id, check_in=check_in, check_out=check_out,
            guests=guests, units=units, total_price=round(room.price * units * nights, 2),
            contact_name=data["contact_name"], phone=data["phone"], comment=data.get("comment"),
            status="pending", created_at="", property_id=prop.id, property_name=prop.name,
            property_kind=prop.kind, property_district=prop.district, property_address=prop.address,
            room_name=room.name,
        )
    except (KeyError, TypeError, ValueError):
        logger.info("Incomplete booking data: %s", data)
        return None


async def create_stay(db: Database, data: dict[str, Any], user_id: int) -> Booking | None:
    """Save the booking if the room is still free. Returns None when it's no longer available."""
    draft = await stay_draft(db, data, user_id)
    if draft is None:
        return None
    async with db.booking_lock:
        room = await db.get_room(draft.room_id)
        if room is None or await db.free_units(room, draft.check_in, draft.check_out) < draft.units:
            return None
        booking_id = await db.create_booking(
            user_id=user_id, room_id=draft.room_id, check_in=draft.check_in, check_out=draft.check_out,
            guests=draft.guests, units=draft.units, total_price=draft.total_price,
            contact_name=draft.contact_name, phone=draft.phone, comment=draft.comment,
        )
    return await db.get_booking(booking_id)


async def transfer_draft(db: Database, data: dict[str, Any], user_id: int) -> Transfer | None:
    try:
        direction, vehicle, airport = data["direction"], data["vehicle"], data.get("airport")
        if direction not in DIRECTIONS or vehicle not in VEHICLES:
            return None
        if direction != "city" and airport not in AIRPORTS:
            return None
        price = None
        if airport:
            price = (await db.get_transfer_prices()).get((vehicle, airport))
        return Transfer(
            id=0, user_id=user_id, direction=direction, airport=airport, vehicle=vehicle,
            ride_date=date.fromisoformat(data["ride_date"]), ride_time=data["ride_time"],
            flight=data.get("flight"), passengers=int(data["passengers"]), address=data["address"],
            price=price, contact_name=data["contact_name"], phone=data["phone"], comment=data.get("comment"),
            status="pending", created_at="",
        )
    except (KeyError, TypeError, ValueError):
        logger.info("Incomplete transfer data: %s", data)
        return None


async def create_transfer(db: Database, data: dict[str, Any], user_id: int) -> Transfer | None:
    draft = await transfer_draft(db, data, user_id)
    if draft is None:
        return None
    transfer_id = await db.create_transfer(
        user_id=user_id, direction=draft.direction, airport=draft.airport, vehicle=draft.vehicle,
        ride_date=draft.ride_date, ride_time=draft.ride_time, flight=draft.flight,
        passengers=draft.passengers, address=draft.address, price=draft.price,
        contact_name=draft.contact_name, phone=draft.phone, comment=draft.comment,
    )
    return await db.get_transfer(transfer_id)
