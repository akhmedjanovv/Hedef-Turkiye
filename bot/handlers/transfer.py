"""Transfer order: direction → airport → vehicle → date → time → flight → passengers → address."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import NOOP, CalCB, FlowCB, NumCB, TrCB
from bot.config import Settings
from bot.constants import AIRPORTS, BOOKING_HORIZON_DAYS, DIRECTIONS, TZ, VEHICLES
from bot.datepicker import calendar_kb, picked_date
from bot.db import Database, User
from bot.handlers import checkout
from bot.i18n import plural, t, texts_of
from bot.keyboards import address_kb, cancel_kb, nav_row, numbers_kb, skip_cancel_kb
from bot.services.messages import edit_markup, edit_or_send
from bot.services.render import vehicle_label
from bot.states import TransferStates
from bot.utils import esc, fmt_date, fmt_money, now_local, parse_number, parse_time, today

router = Router(name="transfer")
router.message.filter(F.chat.type == ChatType.PRIVATE)

MINUTES = (0, 10, 20, 30, 40, 50)


def _date_bounds() -> tuple[date, date]:
    now = now_local()
    first = now.date() if (now.hour, now.minute) < (23, 50) else now.date() + timedelta(days=1)
    return first, now.date() + timedelta(days=BOOKING_HORIZON_DAYS)


def _is_past(ride_date: date, hour: int, minute: int) -> bool:
    return datetime(ride_date.year, ride_date.month, ride_date.day, hour, minute, tzinfo=TZ) <= now_local()


def _summary(lang: str, data: dict[str, Any], *extra: str) -> str:
    lines = [t(lang, "tr_title")]
    if data.get("direction"):
        lines.append(t(lang, f"dir_{data['direction']}"))
    if data.get("airport"):
        lines.append(f"✈️ {AIRPORTS[data['airport']]}")
    if data.get("vehicle"):
        lines.append(vehicle_label(data["vehicle"], lang))
    if data.get("ride_date"):
        lines.append(f"{t(lang, 'lbl_date')}: <b>{fmt_date(date.fromisoformat(data['ride_date']), lang)}</b>")
    if data.get("ride_time"):
        lines.append(f"{t(lang, 'lbl_time')}: <b>{data['ride_time']}</b>")
    return "\n\n".join(["\n".join(lines), *extra])


def _directions_kb(lang: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for direction in DIRECTIONS:
        builder.button(text=t(lang, f"dir_{direction}"), callback_data=TrCB(step="dir", val=direction))
    builder.adjust(1)
    builder.row(*nav_row(lang, back=False))
    return builder.as_markup()


async def start_transfer(message: Message, state: FSMContext, lang: str) -> None:
    """Entry point of the 🚖 section."""
    await state.clear()
    await state.set_state(TransferStates.direction)
    await state.update_data(flow="transfer")
    await message.answer(t(lang, "tr_intro"), reply_markup=_directions_kb(lang))


# ----------------------------------------------------- direction / airport / car


@router.callback_query(TransferStates.direction, TrCB.filter(F.step == "dir"))
async def on_direction(
    cb: CallbackQuery, callback_data: TrCB, state: FSMContext, lang: str, db: Database, settings: Settings
) -> None:
    if callback_data.val not in DIRECTIONS:
        await cb.answer(t(lang, "expired"))
        return
    await cb.answer()
    await state.update_data(direction=callback_data.val, airport=None)
    if callback_data.val == "city":
        await _ask_vehicle(cb.message, state, lang, db, settings)
    else:
        await _ask_airport(cb.message, state, lang)


async def _ask_airport(message: Message, state: FSMContext, lang: str) -> None:
    await state.set_state(TransferStates.airport)
    builder = InlineKeyboardBuilder()
    for code, title in AIRPORTS.items():
        builder.button(text=f"✈️ {title}", callback_data=TrCB(step="apt", val=code))
    builder.adjust(1)
    builder.row(*nav_row(lang))
    data = await state.get_data()
    await edit_or_send(message, _summary(lang, data, t(lang, "tr_ask_airport")), builder.as_markup())


@router.callback_query(TransferStates.airport, TrCB.filter(F.step == "apt"))
async def on_airport(
    cb: CallbackQuery, callback_data: TrCB, state: FSMContext, lang: str, db: Database, settings: Settings
) -> None:
    if callback_data.val not in AIRPORTS:
        await cb.answer(t(lang, "expired"))
        return
    await cb.answer()
    await state.update_data(airport=callback_data.val)
    await _ask_vehicle(cb.message, state, lang, db, settings)


async def _ask_vehicle(message: Message, state: FSMContext, lang: str, db: Database, settings: Settings) -> None:
    await state.set_state(TransferStates.vehicle)
    await state.update_data(vehicle=None)
    data = await state.get_data()
    prices = await db.get_transfer_prices()
    builder = InlineKeyboardBuilder()
    for key, info in VEHICLES.items():
        price = prices.get((key, data["airport"])) if data.get("airport") else None
        price_text = fmt_money(price, settings.currency) if price is not None else t(lang, "price_by_agreement")
        builder.button(
            text=t(lang, "veh_btn", emoji=info["emoji"], name=t(lang, f"veh_{key}"), seats=info["seats"],
                   price=price_text),
            callback_data=TrCB(step="veh", val=key),
        )
    builder.adjust(1)
    builder.row(*nav_row(lang))
    await edit_or_send(message, _summary(lang, data, t(lang, "tr_ask_vehicle")), builder.as_markup())


@router.callback_query(TransferStates.vehicle, TrCB.filter(F.step == "veh"))
async def on_vehicle(cb: CallbackQuery, callback_data: TrCB, state: FSMContext, lang: str) -> None:
    if callback_data.val not in VEHICLES:
        await cb.answer(t(lang, "expired"))
        return
    await cb.answer()
    await state.update_data(vehicle=callback_data.val)
    await _ask_date(cb.message, state, lang)


# ------------------------------------------------------------------ date & time


async def _ask_date(message: Message, state: FSMContext, lang: str) -> None:
    await state.set_state(TransferStates.date)
    await state.update_data(ride_date=None, ride_time=None, hour=None)
    data = await state.get_data()
    first, last = _date_bounds()
    markup = calendar_kb(lang, first.year, first.month, min_date=first, max_date=last)
    await edit_or_send(message, _summary(lang, data, t(lang, f"tr_ask_date_{data['direction']}")), markup)


@router.callback_query(TransferStates.date, CalCB.filter(F.act == "nav"))
async def date_nav(cb: CallbackQuery, callback_data: CalCB, lang: str) -> None:
    first, last = _date_bounds()
    await cb.answer()
    await edit_markup(cb.message, calendar_kb(lang, callback_data.y, callback_data.m, min_date=first, max_date=last))


@router.callback_query(TransferStates.date, CalCB.filter(F.act == "day"))
async def date_day(cb: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str) -> None:
    first, last = _date_bounds()
    picked = picked_date(callback_data.y, callback_data.m, callback_data.d)
    if picked is None or not first <= picked <= last:
        await cb.answer(t(lang, "date_unavailable"), show_alert=True)
        return
    await cb.answer()
    await state.update_data(ride_date=picked.isoformat())
    await _ask_hour(cb.message, state, lang)


async def _ask_hour(message: Message, state: FSMContext, lang: str) -> None:
    await state.set_state(TransferStates.hour)
    await state.update_data(ride_time=None, hour=None)
    data = await state.get_data()
    ride_date = date.fromisoformat(data["ride_date"])
    builder = InlineKeyboardBuilder()
    for hour in range(24):
        if _is_past(ride_date, hour, 59):
            builder.button(text="·", callback_data=NOOP)
        else:
            builder.button(text=f"{hour:02d}", callback_data=TrCB(step="h", val=str(hour)))
    builder.adjust(6)
    builder.row(*nav_row(lang))
    question = t(lang, f"tr_ask_time_{data['direction']}")
    await edit_or_send(message, _summary(lang, data, question), builder.as_markup())


@router.callback_query(TransferStates.hour, TrCB.filter(F.step == "h"))
async def on_hour(cb: CallbackQuery, callback_data: TrCB, state: FSMContext, lang: str) -> None:
    data = await state.get_data()
    ride_date = date.fromisoformat(data["ride_date"])
    hour = int(callback_data.val) if callback_data.val.isdigit() else -1
    if not 0 <= hour <= 23 or _is_past(ride_date, hour, 59):
        await cb.answer(t(lang, "time_in_past"), show_alert=True)
        return
    await cb.answer()
    await state.update_data(hour=hour)
    await state.set_state(TransferStates.minute)
    builder = InlineKeyboardBuilder()
    for minute in MINUTES:
        if _is_past(ride_date, hour, minute):
            builder.button(text="·", callback_data=NOOP)
        else:
            builder.button(text=f"{hour:02d}:{minute:02d}", callback_data=TrCB(step="m", val=str(minute)))
    builder.adjust(3)
    builder.row(*nav_row(lang))
    await edit_or_send(cb.message, _summary(lang, data, t(lang, "tr_ask_minute")), builder.as_markup())


@router.callback_query(TransferStates.minute, TrCB.filter(F.step == "m"))
async def on_minute(
    cb: CallbackQuery, callback_data: TrCB, state: FSMContext, lang: str, user: User | None
) -> None:
    data = await state.get_data()
    hour = data.get("hour")
    minute = int(callback_data.val) if callback_data.val.isdigit() else -1
    if hour is None or minute not in MINUTES or _is_past(date.fromisoformat(data["ride_date"]), hour, minute):
        await cb.answer(t(lang, "time_in_past"), show_alert=True)
        return
    await cb.answer()
    await state.update_data(ride_time=f"{hour:02d}:{minute:02d}")
    await _after_time(cb.message, state, lang, edit=True)


@router.message(TransferStates.hour, F.text)
@router.message(TransferStates.minute, F.text)
async def typed_time(message: Message, state: FSMContext, lang: str) -> None:
    value = parse_time(message.text)
    if value is None:
        await message.answer(t(lang, "bad_time"))
        return
    data = await state.get_data()
    hour, minute = (int(part) for part in value.split(":"))
    if _is_past(date.fromisoformat(data["ride_date"]), hour, minute):
        await message.answer(t(lang, "time_in_past"))
        return
    await state.update_data(ride_time=value, hour=hour)
    await _after_time(message, state, lang, edit=False)


async def _after_time(message: Message, state: FSMContext, lang: str, *, edit: bool) -> None:
    data = await state.get_data()
    if edit:
        await edit_or_send(message, _summary(lang, data))
    else:
        await message.answer(_summary(lang, data))
    if data["direction"] in ("arrival", "departure"):
        await state.set_state(TransferStates.flight)
        await message.answer(t(lang, "tr_ask_flight"), reply_markup=skip_cancel_kb(lang))
    else:
        await _ask_passengers(message, state, lang)


# --------------------------------------------------- flight / passengers / address


@router.message(TransferStates.flight, F.text)
async def got_flight(message: Message, state: FSMContext, lang: str) -> None:
    raw = " ".join(message.text.split())
    if raw in texts_of("btn_skip"):
        await state.update_data(flight=None)
        await message.answer(t(lang, "tr_flight_skipped"), reply_markup=cancel_kb(lang))
    else:
        flight = raw[:20].upper()
        await state.update_data(flight=flight)
        await message.answer(t(lang, "tr_flight_saved", flight=esc(flight)), reply_markup=cancel_kb(lang))
    await _ask_passengers(message, state, lang)


async def _ask_passengers(message: Message, state: FSMContext, lang: str) -> None:
    seats = VEHICLES[(await state.get_data())["vehicle"]]["seats"]
    await state.set_state(TransferStates.passengers)
    await message.answer(t(lang, "tr_ask_passengers", seats=seats), reply_markup=numbers_kb(lang, seats, back=False))


@router.callback_query(TransferStates.passengers, NumCB.filter())
async def on_passengers(
    cb: CallbackQuery, callback_data: NumCB, state: FSMContext, lang: str, db: Database
) -> None:
    seats = VEHICLES[(await state.get_data())["vehicle"]]["seats"]
    if not 1 <= callback_data.n <= seats:
        await cb.answer(t(lang, "tr_bad_passengers", seats=seats), show_alert=True)
        return
    await cb.answer()
    await state.update_data(passengers=callback_data.n)
    await edit_or_send(cb.message, t(lang, "line_passengers", n=plural(lang, callback_data.n, "pl_people")))
    await _ask_address(cb.message, state, lang, db, cb.from_user.id)


@router.message(TransferStates.passengers, F.text)
async def typed_passengers(message: Message, state: FSMContext, lang: str, db: Database) -> None:
    seats = VEHICLES[(await state.get_data())["vehicle"]]["seats"]
    count = parse_number(message.text, minimum=1, maximum=seats)
    if count is None:
        await message.answer(t(lang, "tr_bad_passengers", seats=seats))
        return
    await state.update_data(passengers=count)
    await _ask_address(message, state, lang, db, message.from_user.id)


async def _ask_address(message: Message, state: FSMContext, lang: str, db: Database, user_id: int) -> None:
    await state.set_state(TransferStates.address)
    # Offer the client's own upcoming stays as one-tap addresses.
    suggestions: dict[str, str] = {}
    for booking in await db.upcoming_stays(user_id, today()):
        address = ", ".join(part for part in (booking.property_name, booking.property_address) if part)
        suggestions.setdefault(f"🏨 {booking.property_name}", address)
    await state.update_data(address_suggestions=suggestions)
    direction = (await state.get_data())["direction"]
    await message.answer(t(lang, f"tr_ask_address_{direction}"), reply_markup=address_kb(lang, list(suggestions)))


@router.message(TransferStates.address, F.location)
async def got_location(message: Message, state: FSMContext, lang: str, user: User | None) -> None:
    location = message.location
    await state.update_data(address=f"https://maps.google.com/?q={location.latitude:.6f},{location.longitude:.6f}")
    await checkout.ask_name(message, state, lang, user)


@router.message(TransferStates.address, F.text)
async def got_address(message: Message, state: FSMContext, lang: str, user: User | None) -> None:
    raw = message.text.strip()
    address = (await state.get_data()).get("address_suggestions", {}).get(raw, raw)
    if len(address) < 3:
        await message.answer(t(lang, "bad_address"))
        return
    await state.update_data(address=address[:300])
    await checkout.ask_name(message, state, lang, user)


@router.message(TransferStates.address)
async def address_not_text(message: Message, lang: str) -> None:
    await message.answer(t(lang, "bad_address"))


# ---------------------------------------------------------------- back buttons


@router.callback_query(TransferStates.airport, FlowCB.filter(F.act == "back"))
async def back_to_direction(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await state.set_state(TransferStates.direction)
    await state.update_data(direction=None, airport=None)
    await edit_or_send(cb.message, t(lang, "tr_intro"), _directions_kb(lang))


@router.callback_query(TransferStates.vehicle, FlowCB.filter(F.act == "back"))
async def back_from_vehicle(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    if (await state.get_data()).get("direction") == "city":
        await back_to_direction(cb, state, lang)
        return
    await cb.answer()
    await state.update_data(airport=None)
    await _ask_airport(cb.message, state, lang)


@router.callback_query(TransferStates.date, FlowCB.filter(F.act == "back"))
async def back_from_date(cb: CallbackQuery, state: FSMContext, lang: str, db: Database, settings: Settings) -> None:
    await cb.answer()
    await _ask_vehicle(cb.message, state, lang, db, settings)


@router.callback_query(TransferStates.hour, FlowCB.filter(F.act == "back"))
async def back_from_hour(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await _ask_date(cb.message, state, lang)


@router.callback_query(TransferStates.minute, FlowCB.filter(F.act == "back"))
async def back_from_minute(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await _ask_hour(cb.message, state, lang)
