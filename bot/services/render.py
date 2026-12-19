"""Texts describing properties and orders, shared by client and admin screens."""

from __future__ import annotations

from datetime import date

from bot.constants import AIRPORTS, KIND_EMOJI, VEHICLES
from bot.db import Booking, Property, Room, Transfer
from bot.i18n import localized, plural, t
from bot.utils import esc, fmt_date, fmt_money, today, truncate, user_link

MAX_CARD_ROOMS = 12

Order = Booking | Transfer


def room_title(room: Room, lang: str) -> str:
    return localized(room.name, lang) or f"#{room.id}"


def order_end(order: Order) -> date:
    return order.check_out if isinstance(order, Booking) else order.ride_date


def display_status(order: Order) -> str:
    """'completed' for confirmed orders whose date has passed."""
    if order.status == "confirmed" and order_end(order) < today():
        return "completed"
    return order.status


def stay_dates(check_in: date | None, check_out: date | None, lang: str) -> str:
    """'📅 20.12.2026 (шн) — 25.12.2026 (пш) · 5 кеча' for a hostel request, or '' without dates."""
    if not (check_in and check_out):
        return ""
    nights = plural(lang, (check_out - check_in).days, "pl_nights")
    return t(lang, "lead_dates", check_in=fmt_date(check_in, lang), check_out=fmt_date(check_out, lang), nights=nights)


def status_label(order: Order, lang: str) -> str:
    return t(lang, f"st_{display_status(order)}")


def property_card(
    prop: Property, rooms: list[Room], lang: str, currency: str, *, limit: int, show_prices: bool = True
) -> str:
    """Client-facing card: name, district, the admin's text and (in booking mode) prices.

    ``limit`` is 1024 for photo captions and 4096 for text messages.
    """
    head = f"{KIND_EMOJI.get(prop.kind, '🏠')} <b>{esc(prop.name)}</b>"
    if prop.district:
        head += f"\n📍 {esc(prop.district)}"
    prices = ""
    if show_prices and rooms:
        price_lines = [t(lang, "card_prices")]
        for room in rooms[:MAX_CARD_ROOMS]:
            price_lines.append(t(
                lang, "card_room_line",
                name=esc(room_title(room, lang)), price=fmt_money(room.price, currency), capacity=room.capacity,
            ))
        prices = "\n".join(price_lines)
    parts = [head]
    description = localized(prop.description, lang)
    budget = limit - len(head) - len(prices) - 8
    if description and budget > 40:
        parts.append(esc(truncate(description, budget)))
    if prices:
        parts.append(prices)
    return "\n\n".join(parts)


def stay_details(booking: Booking, lang: str, currency: str) -> str:
    guests = plural(lang, booking.guests, "pl_people")
    if booking.units > 1:
        guests += f" · {t(lang, 'units_note', n=booking.units)}"
    lines = [
        f"🏨 <b>{esc(booking.property_name)}</b>",
        f"🛏 {esc(localized(booking.room_name, lang))}",
    ]
    if booking.property_address or booking.property_district:
        lines.append(f"📍 {esc(booking.property_address or booking.property_district)}")
    lines += [
        f"{t(lang, 'lbl_check_in')}: <b>{fmt_date(booking.check_in, lang)}</b>",
        f"{t(lang, 'lbl_check_out')}: <b>{fmt_date(booking.check_out, lang)}</b> "
        f"({plural(lang, booking.nights, 'pl_nights')})",
        f"{t(lang, 'lbl_guests')}: <b>{guests}</b>",
        f"{t(lang, 'lbl_total')}: <b>{fmt_money(booking.total_price, currency)}</b>",
        f"{t(lang, 'lbl_name')}: {esc(booking.contact_name)}",
        f"{t(lang, 'lbl_phone')}: {esc(booking.phone)}",
    ]
    if booking.comment:
        lines.append(f"{t(lang, 'lbl_comment')}: {esc(booking.comment)}")
    return "\n".join(lines)


def transfer_route(direction: str, airport: str | None, lang: str) -> str:
    text = t(lang, f"dir_{direction}")
    if airport:
        text += f" · ✈️ {AIRPORTS.get(airport, airport)}"
    return text


def vehicle_label(vehicle: str, lang: str) -> str:
    emoji = VEHICLES.get(vehicle, {}).get("emoji", "🚘")
    return f"{emoji} {t(lang, f'veh_{vehicle}')}"


def transfer_details(transfer: Transfer, lang: str, currency: str) -> str:
    price = (
        fmt_money(transfer.price, currency) if transfer.price is not None else t(lang, "price_by_agreement")
    )
    lines = [
        transfer_route(transfer.direction, transfer.airport, lang),
        f"{t(lang, 'lbl_date')}: <b>{fmt_date(transfer.ride_date, lang)}</b>",
        f"{t(lang, 'lbl_time')}: <b>{transfer.ride_time}</b>",
    ]
    if transfer.flight:
        lines.append(f"{t(lang, 'lbl_flight')}: {esc(transfer.flight)}")
    address_label = t(lang, "lbl_route" if transfer.direction == "city" else "lbl_address")
    lines += [
        f"{t(lang, 'lbl_vehicle')}: {vehicle_label(transfer.vehicle, lang)}",
        f"{t(lang, 'lbl_passengers')}: {plural(lang, transfer.passengers, 'pl_people')}",
        f"{address_label}: {esc(transfer.address)}",
        f"{t(lang, 'lbl_price')}: <b>{price}</b>",
        f"{t(lang, 'lbl_name')}: {esc(transfer.contact_name)}",
        f"{t(lang, 'lbl_phone')}: {esc(transfer.phone)}",
    ]
    if transfer.comment:
        lines.append(f"{t(lang, 'lbl_comment')}: {esc(transfer.comment)}")
    return "\n".join(lines)


def order_details(order: Order, lang: str, currency: str) -> str:
    if isinstance(order, Booking):
        return stay_details(order, lang, currency)
    return transfer_details(order, lang, currency)


def client_line(user_id: int, name: str, username: str | None, lang: str) -> str:
    return t(
        lang, "adm_client",
        link=user_link(user_id, name), username=f" @{esc(username)}" if username else "", id=user_id,
    )


def admin_order_text(order: Order, lang: str, currency: str, *, new: bool = False) -> str:
    if isinstance(order, Booking):
        title = t(lang, "adm_new_booking" if new else "adm_booking_title", code=order.code)
    else:
        title = t(lang, "adm_new_transfer" if new else "adm_transfer_title", code=order.code)
    footer = (
        client_line(order.user_id, order.contact_name, order.username, lang)
        + f"\n{t(lang, 'lbl_status')}: <b>{status_label(order, lang)}</b>"
    )
    return "\n\n".join([title, order_details(order, lang, currency), footer])
