"""Whole-house stays and apartment requests: the steps the bot and the Mini App share.

A house (a «hostel» property) is always rented whole, for at least its minimum number of
nights. A client's request holds the nights until an admin confirms or declines it. After
that the admins mark when the guests came («🛬 Келди») and left («🏁 Кетди»); leaving
early frees the remaining nights. Apartments are rented for months: the client sends a
request for one, the admins talk to them and confirm it.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import date, timedelta
from functools import partial
from urllib.parse import quote

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

from bot.config import Settings
from bot.constants import ACTIVE_STATUSES, BOOKING_HORIZON_DAYS, MAX_GUESTS, MAX_NIGHTS, MAX_PENDING_PER_USER
from bot.db import Booking, Database, Lead, Property, Transfer
from bot.i18n import normalize_lang, plural, t
from bot.keyboards import moderation_kb
from bot.services.notify import admin_lang, admin_targets, deliver
from bot.services.render import admin_order_text, client_line, stay_details
from bot.utils import db_time_local, esc, fmt_date, fmt_money, today

logger = logging.getLogger(__name__)

# What the admins can do with a whole-house booking: action → (new status, statuses it applies to).
STATUS_ACTIONS = {
    "confirm": ("confirmed", ("pending",)),
    "reject": ("rejected", ("pending",)),
    "cancel": ("cancelled", ACTIVE_STATUSES),
}
REQUEST_ACTIONS = {
    "confirm": ("confirmed", ("new",)),
    "reject": ("rejected", ("new",)),
}
MAX_REASON = 300


class StayError(Exception):
    """A request that cannot be done; ``code`` is shown to the person in their language."""

    def __init__(self, code: str, **details: object) -> None:
        super().__init__(code)
        self.code = code
        self.details = details


# ------------------------------------------------------------------ links


def miniapp_url(settings: Settings, route: str = "") -> str | None:
    """The Mini App's address (Telegram opens only https pages), with a screen to start on.

    The screen goes in «?r=» and not after «#»: Telegram adds its own data after «#».
    """
    base = settings.web_base_url.rstrip("/")
    if not base.startswith("https://"):
        return None
    return f"{base}/app/" + (f"?r={quote(route, safe='/=&')}" if route else "")


def maps_url(lat: float | None, lon: float | None) -> str | None:
    if lat is None or lon is None:
        return None
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"


def directions_url(lat: float | None, lon: float | None) -> str | None:
    if lat is None or lon is None:
        return None
    return f"https://www.google.com/maps/dir/?api=1&destination={lat:.6f},{lon:.6f}"


def app_button(settings: Settings, lang: str, route: str, key: str = "btn_open_app") -> InlineKeyboardButton | None:
    url = miniapp_url(settings, route)
    return InlineKeyboardButton(text=t(lang, key), web_app=WebAppInfo(url=url)) if url else None


# ------------------------------------------------------------- checking


def check_dates(prop: Property, check_in: date, check_out: date, *, admin: bool = False) -> int:
    """Nights of a stay, or StayError if the dates don't suit this house."""
    if check_out <= check_in:
        raise StayError("dates_order")
    nights = (check_out - check_in).days
    if admin:  # admins may add stays in the past (to record them) and shorter than the minimum
        if nights > BOOKING_HORIZON_DAYS:
            raise StayError("too_long", max=BOOKING_HORIZON_DAYS)
        return nights
    if check_in < today():
        raise StayError("past")
    if check_in > today() + timedelta(days=BOOKING_HORIZON_DAYS):
        raise StayError("too_far", days=BOOKING_HORIZON_DAYS)
    if nights < prop.min_nights:
        raise StayError("min_nights", min=prop.min_nights)
    if nights > MAX_NIGHTS:
        raise StayError("too_long", max=MAX_NIGHTS)
    return nights


def check_guests(prop: Property, guests: int) -> None:
    limit = prop.max_guests or MAX_GUESTS
    if not 1 <= guests <= limit:
        raise StayError("guests", max=limit)


def stay_total(prop: Property, nights: int) -> float:
    return round(prop.price * nights, 2)


# --------------------------------------------------------------- bookings


async def book(
    db: Database, bot: Bot | None, settings: Settings, *, prop: Property, user_id: int, check_in: date,
    check_out: date, guests: int, name: str, phone: str, comment: str | None, source: str = "app",
) -> Booking:
    """A client asks for a whole house. The nights are held until the admins answer."""
    if prop.kind != "hostel" or not prop.is_listed:
        raise StayError("not_found")
    nights = check_dates(prop, check_in, check_out)
    check_guests(prop, guests)
    if await db.count_user_pending(user_id) >= MAX_PENDING_PER_USER:
        raise StayError("too_many_pending", max=MAX_PENDING_PER_USER)
    await db.sync_house_unit(prop)
    booking_id = await db.book_house(
        property_id=prop.id, user_id=user_id, check_in=check_in, check_out=check_out, guests=guests,
        total_price=stay_total(prop, nights), contact_name=name, phone=phone, comment=comment, source=source,
    )
    if booking_id is None:
        raise StayError("taken")
    booking = await db.get_booking(booking_id)
    assert booking is not None
    if bot is not None:
        await notify_admins_new(bot, db, settings, booking)
    return booking


async def admin_add(
    db: Database, settings: Settings, *, prop: Property, admin_id: int, check_in: date, check_out: date,
    block: bool, name: str = "", phone: str = "", guests: int = 1, total: float | None = None,
    note: str | None = None,
) -> Booking:
    """An admin adds a stay agreed by phone (confirmed at once), or closes dates («block»)."""
    if prop.kind != "hostel":
        raise StayError("not_found")
    nights = check_dates(prop, check_in, check_out, admin=True)
    await db.sync_house_unit(prop)
    booking_id = await db.book_house(
        property_id=prop.id, user_id=admin_id, check_in=check_in, check_out=check_out,
        guests=1 if block else max(guests, 1),
        total_price=0 if block else (stay_total(prop, nights) if total is None else round(total, 2)),
        contact_name=name or "—", phone=phone or "—", comment=None, status="confirmed",
        source="block" if block else "admin", admin_note=note,
    )
    if booking_id is None:
        raise StayError("taken")
    booking = await db.get_booking(booking_id)
    assert booking is not None
    return booking


async def apply_action(
    db: Database, bot: Bot | None, settings: Settings, booking: Booking, action: str, *, admin_name: str,
    reason: str | None = None, check_in: date | None = None, check_out: date | None = None,
    total: float | None = None, skip_message: tuple[int, int] | None = None,
) -> Booking:
    """Confirm, decline, cancel, «came», «left» or new dates — then tell the client and update
    the booking's message in every admin chat. Raises StayError if it can't be done now."""
    reason = (reason or "").strip()[:MAX_REASON] or None
    if action in STATUS_ACTIONS:
        status, allowed = STATUS_ACTIONS[action]
        if booking.arrived_at and action == "cancel":
            raise StayError("already_arrived")
        if not await db.set_booking_status(booking.id, status, allowed):
            raise StayError("already", status=booking.status)
        if reason:
            await db.set_booking_fields(booking.id, reason=reason)
        event = status
    elif action == "arrived":
        if booking.status != "confirmed" or booking.is_block:
            raise StayError("not_confirmed")
        if today() < booking.check_in:
            raise StayError("too_early", date=booking.check_in.isoformat())
        if not await db.mark_arrived(booking.id):
            raise StayError("already_arrived")
        event = "arrived"
    elif action == "left":
        if booking.status != "confirmed" or booking.is_block:
            raise StayError("not_confirmed")
        if today() < booking.check_in:
            raise StayError("too_early", date=booking.check_in.isoformat())
        if not await db.mark_left(booking.id, today()):
            raise StayError("already_left")
        event = "left"
    elif action == "dates":
        if check_in is None or check_out is None:
            raise StayError("dates_order")
        if booking.status not in ACTIVE_STATUSES or booking.left_at:
            raise StayError("already", status=booking.status)
        prop = await db.get_property(booking.property_id)
        if prop is None:
            raise StayError("not_found")
        nights = check_dates(prop, check_in, check_out, admin=True)
        if booking.arrived_at and check_in != booking.check_in:
            raise StayError("already_arrived")
        new_total = 0 if booking.is_block else (
            stay_total(prop, nights) if total is None else round(total, 2)
        )
        if not await db.move_booking(booking, check_in, check_out, new_total):
            raise StayError("taken")
        event = "moved"
    else:
        raise StayError("bad_action")

    updated = await db.get_booking(booking.id)
    assert updated is not None
    if bot is not None:
        await refresh_order_messages(bot, db, settings, updated, admin_name=admin_name, note_key=f"act_{event}",
                                     skip=skip_message)
        if updated.from_client and event in ("confirmed", "rejected", "cancelled", "moved", "left"):
            await notify_client(bot, db, settings, updated, event)
        logger.info("Booking %s: %s by %s", updated.code, event, admin_name)
    return updated


async def cancel_by_client(db: Database, bot: Bot | None, settings: Settings, booking: Booking) -> Booking:
    if booking.status not in ACTIVE_STATUSES or booking.check_in < today() or booking.arrived_at:
        raise StayError("cannot_cancel")
    if not await db.set_booking_status(booking.id, "cancelled", ACTIVE_STATUSES):
        raise StayError("cannot_cancel")
    updated = await db.get_booking(booking.id)
    assert updated is not None
    if bot is not None:
        await refresh_order_messages(bot, db, settings, updated, admin_name=updated.contact_name,
                                     note_key="act_client_cancelled")
        await _send_admins(bot, db, settings, lambda lang: (
            t(lang, "adm_user_cancelled", code=updated.code) + "\n\n" + admin_order_text(updated, lang, settings.currency),
            None,
        ))
    return updated


# ---------------------------------------------------- admin chat messages


async def _send_admins(bot: Bot, db: Database, settings: Settings, render) -> list[tuple[int, int]]:
    """Send to every admin chat; returns (chat, message) of each copy."""
    sent: list[tuple[int, int]] = []
    targets = await admin_targets(db, settings)
    if not targets:
        logger.warning("ADMIN_IDS / ADMIN_CHAT_ID are not set — nobody receives new orders!")
    for chat_id in targets:
        text, markup = render(await admin_lang(db, settings, chat_id))
        try:
            target, message = await deliver(
                bot, db, settings, chat_id, partial(bot.send_message, text=text, reply_markup=markup)
            )
        except TelegramAPIError as error:
            logger.warning("Cannot notify admin chat %s: %s", chat_id, error)
            continue
        sent.append((target, message.message_id))
    return sent


def _order_kind(order: Booking | Transfer) -> str:
    return "b" if isinstance(order, Booking) else "t"


async def notify_admins_new(bot: Bot, db: Database, settings: Settings, order: Booking | Transfer) -> None:
    """«🆕 Янги бронь» with the buttons, remembered so later changes show on every copy."""
    kind = _order_kind(order)

    def render(lang: str) -> tuple[str, InlineKeyboardMarkup | None]:
        text = admin_order_text(order, lang, settings.currency, new=True)
        return text, moderation_kb(lang, kind, order.id, order.status, order=order)

    try:
        for chat_id, message_id in await _send_admins(bot, db, settings, render):
            await db.add_order_message(kind, order.id, chat_id, message_id)
            if not isinstance(order, Booking) or order.from_client:  # «Reply» to it answers the client
                await db.add_support_link(chat_id, message_id, order.user_id)
    except Exception:  # the order is saved; a failed notice must not lose it
        logger.exception("Cannot notify admins about %s", order.code)


async def refresh_order_messages(
    bot: Bot, db: Database, settings: Settings, order: Booking | Transfer, *, admin_name: str, note_key: str,
    skip: tuple[int, int] | None = None,
) -> None:
    """Show the order's new state (and who changed it) on each of its messages in the admin chats."""
    kind = _order_kind(order)
    for chat_id, message_id in await db.order_messages(kind, order.id):
        if skip == (chat_id, message_id):
            continue
        lang = await admin_lang(db, settings, chat_id)
        text = admin_order_text(order, lang, settings.currency)
        text += "\n" + t(lang, "adm_processed", status=t(lang, note_key), admin=esc(admin_name))
        try:
            await bot.edit_message_text(
                text, chat_id=chat_id, message_id=message_id,
                reply_markup=moderation_kb(lang, kind, order.id, order.status, order=order),
            )
        except TelegramAPIError as error:  # deleted, too old, or already shows this
            logger.info("Cannot update order message %s in %s: %s", message_id, chat_id, error)


# ------------------------------------------------------- client messages


def _client_markup(settings: Settings, lang: str, booking: Booking, event: str) -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    if event in ("confirmed", "moved", "reminder") and booking.status == "confirmed":
        route = directions_url(booking.property_lat, booking.property_lon)
        if route:
            rows.append([InlineKeyboardButton(text=t(lang, "btn_route"), url=route)])
    button = app_button(settings, lang, f"/order/b/{booking.id}", "btn_open_order")
    if event == "rejected":
        button = app_button(
            settings, lang, f"/houses?in={booking.check_in.isoformat()}&out={booking.check_out.isoformat()}"
            f"&g={booking.guests}", "btn_other_houses",
        )
    if button is not None and event != "left":
        rows.append([button])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def client_stay_text(booking: Booking, lang: str, settings: Settings, event: str) -> str:
    details = stay_details(booking, lang, settings.currency)
    reason = f"\n\n{t(lang, 'lbl_reason')}: {esc(booking.reason)}" if booking.reason else ""
    if event == "confirmed":
        return t(lang, "house_confirmed", code=booking.code, details=details, address=_address(booking, lang),
                 time=booking.check_in_time)
    if event == "rejected":
        return t(lang, "house_rejected", code=booking.code, reason=reason)
    if event == "cancelled":
        return t(lang, "house_cancelled", code=booking.code, reason=reason)
    if event == "moved":
        return t(lang, "house_moved", code=booking.code, details=details)
    if event == "left":
        return t(lang, "house_left", brand=esc(settings.brand_name))
    if event == "reminder":
        return t(lang, "house_reminder", name=esc(booking.property_name), date=fmt_date(booking.check_in, lang),
                 time=booking.check_in_time, address=_address(booking, lang))
    raise ValueError(event)


def _address(booking: Booking, lang: str) -> str:
    return esc(booking.property_address or booking.property_district or t(lang, "address_by_admin"))


async def notify_client(bot: Bot, db: Database, settings: Settings, booking: Booking, event: str) -> bool:
    user = await db.get_user(booking.user_id)
    lang = normalize_lang(user.lang if user else None)
    try:
        await bot.send_message(
            booking.user_id, client_stay_text(booking, lang, settings, event),
            reply_markup=_client_markup(settings, lang, booking, event),
        )
        return True
    except TelegramForbiddenError:
        await db.set_user_active(booking.user_id, False)
    except TelegramAPIError as error:
        logger.warning("Cannot notify user %s about %s: %s", booking.user_id, booking.code, error)
    return False


# ------------------------------------------------------ apartment requests


def request_text(lead: Lead, prop: Property | None, lang: str, settings: Settings, *, new: bool = False) -> str:
    """The admins' message about a request for an apartment."""
    title = t(lang, "adm_request_new" if new else "adm_request_title", code=lead.code)
    lines = [title, ""]
    if prop is not None:
        head = f"🏢 <b>{esc(prop.name)}</b>"
        if prop.layout:
            head += f" · {esc(prop.layout)}"
        lines.append(head)
        if prop.district:
            lines.append(f"📍 {esc(prop.district)}")
        if prop.price:
            lines.append(t(lang, "req_price_line", price=fmt_money(prop.price, settings.currency)))
    else:
        lines.append(f"🏢 <b>{esc(lead.property_name or '—')}</b>")
    if lead.check_in:
        lines.append(t(lang, "req_move_in", date=fmt_date(lead.check_in, lang)))
    if lead.months:
        lines.append(t(lang, "req_months", months=plural(lang, lead.months, "pl_months")))
    lines.append(f"{t(lang, 'lbl_name')}: {esc(lead.contact_name or lead.full_name)}")
    if lead.phone:
        lines.append(f"{t(lang, 'lbl_phone')}: {esc(lead.phone)}")
    if lead.note:
        lines.append(f"{t(lang, 'lbl_comment')}: {esc(lead.note)}")
    lines += ["", client_line(lead.user_id, lead.contact_name or lead.full_name, lead.username, lang)]
    lines.append(f"{t(lang, 'lbl_status')}: <b>{t(lang, f'rq_{lead.status}')}</b>")
    return "\n".join(lines)


def request_kb(lang: str, lead: Lead) -> InlineKeyboardMarkup | None:
    from bot.callbacks import ReqCB  # here, so the callbacks module stays free of services

    if lead.status != "new":
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t(lang, "adm_btn_confirm"), callback_data=ReqCB(id=lead.id, act="ok").pack()),
        InlineKeyboardButton(text=t(lang, "adm_btn_reject"), callback_data=ReqCB(id=lead.id, act="no").pack()),
    ]])


async def request_apartment(
    db: Database, bot: Bot | None, settings: Settings, *, prop: Property, user_id: int, name: str, phone: str,
    move_in: date | None, months: int | None, note: str | None,
) -> Lead:
    if prop.kind != "apartment" or not prop.is_listed:
        raise StayError("not_found")
    if move_in is not None and (move_in < today() or move_in > today() + timedelta(days=BOOKING_HORIZON_DAYS)):
        raise StayError("past" if move_in < today() else "too_far", days=BOOKING_HORIZON_DAYS)
    if await db.count_open_requests(user_id, prop.id):
        raise StayError("already_requested")
    lead_id = await db.create_apartment_request(
        user_id=user_id, prop=prop, contact_name=name, phone=phone, move_in=move_in, months=months, note=note,
    )
    lead = await db.get_lead(lead_id)
    assert lead is not None
    if bot is not None:
        try:
            sent = await _send_admins(bot, db, settings, lambda lang: (
                request_text(lead, prop, lang, settings, new=True), request_kb(lang, lead),
            ))
            for chat_id, message_id in sent:
                await db.add_order_message("s", lead.id, chat_id, message_id)
                await db.add_support_link(chat_id, message_id, user_id, None,
                                          header=request_text(lead, prop, await admin_lang(db, settings, chat_id),
                                                              settings, new=True))
        except Exception:
            logger.exception("Cannot notify admins about %s", lead.code)
    return lead


async def apply_request_action(
    db: Database, bot: Bot | None, settings: Settings, lead: Lead, action: str, *, admin_name: str,
    reason: str | None = None, skip_message: tuple[int, int] | None = None,
) -> Lead:
    if action == "cancel_client":
        status, allowed = "cancelled", ("new", "confirmed")
    elif action in REQUEST_ACTIONS:
        status, allowed = REQUEST_ACTIONS[action]
    else:
        raise StayError("bad_action")
    if not await db.set_lead_status(lead.id, status, allowed):
        raise StayError("already", status=lead.status)
    updated = await db.get_lead(lead.id)
    assert updated is not None
    if bot is None:
        return updated
    prop = await db.get_property(updated.property_id) if updated.property_id else None
    note_key = "act_client_cancelled" if action == "cancel_client" else f"act_{status}"
    for chat_id, message_id in await db.order_messages("s", updated.id):
        if skip_message == (chat_id, message_id):
            continue
        lang = await admin_lang(db, settings, chat_id)
        text = request_text(updated, prop, lang, settings)
        text += "\n" + t(lang, "adm_processed", status=t(lang, note_key), admin=esc(admin_name))
        try:
            await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id,
                                        reply_markup=request_kb(lang, updated))
        except TelegramAPIError as error:
            logger.info("Cannot update request message %s in %s: %s", message_id, chat_id, error)
    if action == "cancel_client":
        await _send_admins(bot, db, settings, lambda lang: (
            t(lang, "adm_request_cancelled", code=updated.code, name=esc(updated.property_name)), None,
        ))
        return updated
    user = await db.get_user(updated.user_id)
    lang = normalize_lang(user.lang if user else None)
    reason_text = f"\n\n{t(lang, 'lbl_reason')}: {esc(reason.strip()[:MAX_REASON])}" if reason and reason.strip() else ""
    key = "req_confirmed" if status == "confirmed" else "req_rejected"
    button = app_button(settings, lang, "/apartments" if status == "rejected" else "/orders",
                        "btn_other_apartments" if status == "rejected" else "btn_open_orders")
    try:
        await bot.send_message(
            updated.user_id, t(lang, key, code=updated.code, name=esc(updated.property_name), reason=reason_text),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]) if button else None,
        )
    except TelegramForbiddenError:
        await db.set_user_active(updated.user_id, False)
    except TelegramAPIError as error:
        logger.warning("Cannot notify user %s about %s: %s", updated.user_id, updated.code, error)
    return updated


# ------------------------------------------------------------ the day's plan


def _short_stay(booking: Booking, lang: str) -> str:
    who = esc(booking.contact_name)
    return t(lang, "digest_line", house=esc(booking.property_name), name=who, phone=esc(booking.phone),
             guests=booking.guests)


async def day_board(db: Database, day: date) -> dict[str, list[Booking]]:
    """Who comes, leaves and stays on ``day``, and what the admins forgot to mark."""
    board: dict[str, list[Booking]] = {
        "arrivals": [], "departures": [], "staying": [], "late_arrivals": [], "late_departures": [], "upcoming": [],
    }
    for booking in await db.open_house_stays(day + timedelta(days=7)):
        if booking.check_in > day:
            board["upcoming"].append(booking)
        elif not booking.arrived_at:
            if booking.check_in == day:
                board["arrivals"].append(booking)
            elif booking.check_out > day:
                board["late_arrivals"].append(booking)
            else:
                board["late_departures"].append(booking)
        elif booking.check_out == day:
            board["departures"].append(booking)
        elif booking.check_out < day:
            board["late_departures"].append(booking)
        else:
            board["staying"].append(booking)
    return board


def _section(lang: str, key: str, items: Sequence[Booking]) -> list[str]:
    if not items:
        return []
    return ["", t(lang, key, n=len(items)), *(_short_stay(item, lang) for item in items[:15])]


async def digest_text(db: Database, settings: Settings, lang: str, day: date) -> str | None:
    """The admins' morning message, or None on a day with nothing to do."""
    board = await day_board(db, day)
    pending = await db.house_booking_list(statuses=("pending",), limit=200)
    requests = await db.list_requests(statuses=("new",), limit=200)
    if not any(board[key] for key in ("arrivals", "departures", "staying", "late_arrivals", "late_departures")) \
            and not pending and not requests:
        return None
    lines = [t(lang, "digest_title", date=fmt_date(day, lang))]
    lines += _section(lang, "digest_arrivals", board["arrivals"])
    lines += _section(lang, "digest_departures", board["departures"])
    if board["staying"]:
        lines += ["", t(lang, "digest_staying", n=len(board["staying"]))]
    lines += _section(lang, "digest_late_arrivals", board["late_arrivals"])
    lines += _section(lang, "digest_late_departures", board["late_departures"])
    if pending or requests:
        lines.append("")
    if pending:
        lines.append(t(lang, "digest_pending", n=len(pending)))
    if requests:
        lines.append(t(lang, "digest_requests", n=len(requests)))
    return "\n".join(lines)


async def send_digest(bot: Bot, db: Database, settings: Settings, day: date) -> int:
    sent = 0
    for chat_id in await admin_targets(db, settings):
        lang = await admin_lang(db, settings, chat_id)
        text = await digest_text(db, settings, lang, day)
        if text is None:
            return 0
        markup = None
        if chat_id > 0:  # Mini App buttons work only in private chats
            button = app_button(settings, lang, "/admin", "btn_open_admin")
            markup = InlineKeyboardMarkup(inline_keyboard=[[button]]) if button else None
        try:
            await deliver(bot, db, settings, chat_id, partial(bot.send_message, text=text, reply_markup=markup))
            sent += 1
        except TelegramAPIError as error:
            logger.warning("Cannot send the day's plan to %s: %s", chat_id, error)
    return sent


async def send_reminders(bot: Bot, db: Database, settings: Settings, day: date) -> int:
    """The evening before: «tomorrow you check in», with the address and the way there."""
    sent = 0
    tomorrow = day + timedelta(days=1)
    for booking in await db.open_house_stays(tomorrow):
        if booking.check_in == tomorrow and booking.from_client and not booking.arrived_at:
            sent += await notify_client(bot, db, settings, booking, "reminder")
    return sent


def stamp(raw: str | None) -> str:
    """'24.12 15:10' in Istanbul time, for «came» / «left» marks."""
    moment = db_time_local(raw or "")
    return f"{moment:%d.%m %H:%M}" if moment else ""
