"""🏨 Accommodation: hostel or apartment → district → who is it for → request to the admin.

As soon as the client says who the place is for (for a hostel, also from which day to which
day), the request («Ҳостел · Fatih · Студент · 20.12 — 25.12») goes to the admins and is saved
for «📊 Сўровлар»; the admin talks to the client about the rest. With BOOKING_ENABLED=1 the
client sees property cards instead and books in the bot (room type → dates → guests → contact details).
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto, Message
from aiogram.types import User as TgUser
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import (
    NOOP,
    AudienceCB,
    CalCB,
    CardCB,
    DistrictCB,
    FlowCB,
    KindCB,
    NumCB,
    PlaceReqCB,
    PriceCB,
    PropActCB,
    RoomCB,
    SupportCB,
)
from bot.config import Settings
from bot.constants import (
    AUDIENCES,
    BOOKING_HORIZON_DAYS,
    KIND_EMOJI,
    MAX_GUESTS,
    MAX_NIGHTS,
    MAX_OTHER_TEXT,
    PROPERTY_KINDS,
    REQUEST_MAX_NIGHTS,
)
from bot.datepicker import calendar_kb, picked_date
from bot.db import Database, Property, Room, User
from bot.handlers import checkout, support
from bot.i18n import plural, t
from bot.keyboards import cancel_kb, main_menu_kb, nav_row, numbers_kb
from bot.services.catalog import District, district_title, districts, kind_title
from bot.services.messages import edit_markup, edit_or_send, safe_delete
from bot.services.render import property_card, room_title
from bot.states import StayStates
from bot.utils import esc, fmt_date, fmt_money, today

router = Router(name="stays")
router.message.filter(F.chat.type == ChatType.PRIVATE)
logger = logging.getLogger(__name__)

CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096


async def _send(message: Message, text: str, markup: InlineKeyboardMarkup, *, edit: bool) -> None:
    if edit:
        await edit_or_send(message, text, markup)
    else:
        await message.answer(text, reply_markup=markup)


async def _find_district(
    db: Database, settings: Settings, kind: str, key: str, audience: str | None = None
) -> District | None:
    groups = await districts(
        db, kind, require_rooms=settings.booking_enabled, configured=settings.districts, audience=audience
    )
    return next((group for group in groups if group.key == key), None)


# ---------------------------------------------------- step 1: hostel or apartment


async def open_catalog(message: Message, lang: str, *, edit: bool = False) -> None:
    """Entry point of the 🏨 section."""
    builder = InlineKeyboardBuilder()
    for kind in PROPERTY_KINDS:
        builder.button(text=kind_title(kind, lang), callback_data=KindCB(kind=kind))
    builder.adjust(1)
    await _send(message, t(lang, "stays_choose_kind"), builder.as_markup(), edit=edit)


# ------------------------------------------------------- step 2: which district


async def show_districts(
    message: Message, db: Database, lang: str, settings: Settings, kind: str, *, edit: bool = True
) -> None:
    groups = await districts(db, kind, require_rooms=settings.booking_enabled, configured=settings.districts)
    builder = InlineKeyboardBuilder()
    for group in groups:
        count = f" ({len(group.properties)})" if group.properties and settings.booking_enabled else ""
        builder.button(
            text=f"📍 {district_title(group, lang)}{count}", callback_data=DistrictCB(kind=kind, d=group.key)
        )
    if groups:
        question = t(lang, "stays_choose_district")
    else:  # no districts configured and no places yet
        question = t(lang, "stays_empty")
        builder.button(text=t(lang, "btn_write_manager"), callback_data=SupportCB(act="start"))
    builder.adjust(2 if len(groups) > 6 else 1)
    builder.row(InlineKeyboardButton(
        text=t(lang, "btn_back"), callback_data=PropActCB(act="kinds", pid=0).pack()
    ))
    await _send(message, f"<b>{kind_title(kind, lang)}</b>\n\n{question}", builder.as_markup(), edit=edit)


# --------------------------------------------------- step 3: who is it for


def _place_header(kind: str, group: District, lang: str) -> str:
    return f"<b>{kind_title(kind, lang)} · 📍 {esc(district_title(group, lang))}</b>"


async def show_audiences(
    message: Message, db: Database, lang: str, settings: Settings, kind: str, key: str, *, edit: bool = True
) -> None:
    group = await _find_district(db, settings, kind, key)
    if group is None:  # the district was removed meanwhile
        await show_districts(message, db, lang, settings, kind, edit=edit)
        return
    builder = InlineKeyboardBuilder()
    for audience in AUDIENCES:
        builder.button(text=t(lang, f"aud_{audience}"), callback_data=AudienceCB(kind=kind, d=key, a=audience))
    builder.button(text=t(lang, "btn_back"), callback_data=KindCB(kind=kind))
    builder.adjust(1)
    text = f"{_place_header(kind, group, lang)}\n\n{t(lang, 'stays_choose_audience')}"
    await _send(message, text, builder.as_markup(), edit=edit)


# ------------------------- step 4: the request goes to the admins (or the cards when booking is on)


async def show_property(
    message: Message, db: Database, lang: str, settings: Settings, kind: str, key: str, audience: str, index: int,
    *, edit: bool,
) -> None:
    """Property card: photo, name, district, the admin's text and ◀️ ▶️ between the suitable places."""
    group = await _find_district(db, settings, kind, key, audience)
    if group is None:
        await show_districts(message, db, lang, settings, kind, edit=edit)
        return
    if not group.properties:
        builder = InlineKeyboardBuilder()
        builder.button(text=t(lang, "btn_request_place"), callback_data=PlaceReqCB(kind=kind, d=key, a=audience))
        builder.button(text=t(lang, "btn_back"), callback_data=DistrictCB(kind=kind, d=key))
        builder.adjust(1)
        text = f"{_place_header(kind, group, lang)}\n{t(lang, f'aud_{audience}')}\n\n{t(lang, 'stays_no_match')}"
        await _send(message, text, builder.as_markup(), edit=edit)
        return
    index %= len(group.properties)
    prop = group.properties[index]
    rooms = await db.list_rooms(prop.id) if settings.booking_enabled else []
    photo = prop.photos[0] if prop.photos else None
    text = property_card(
        prop, rooms, lang, settings.currency,
        limit=CAPTION_LIMIT if photo else TEXT_LIMIT, show_prices=settings.booking_enabled,
    )
    markup = _card_kb(lang, prop, kind, key, audience, index, len(group.properties), booking=settings.booking_enabled)
    await _show_card(message, text, markup, photo, edit=edit)


def _card_kb(
    lang: str, prop: Property, kind: str, key: str, audience: str, index: int, total: int, *, booking: bool
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if total > 1:
        rows.append([
            InlineKeyboardButton(
                text="◀️", callback_data=CardCB(kind=kind, d=key, a=audience, i=(index - 1) % total).pack()
            ),
            InlineKeyboardButton(text=f"{index + 1} / {total}", callback_data=NOOP),
            InlineKeyboardButton(
                text="▶️", callback_data=CardCB(kind=kind, d=key, a=audience, i=(index + 1) % total).pack()
            ),
        ])
    if booking:
        main = InlineKeyboardButton(text=t(lang, "btn_book"), callback_data=PropActCB(act="book", pid=prop.id).pack())
    else:
        main = InlineKeyboardButton(text=t(lang, "btn_price"), callback_data=PriceCB(pid=prop.id, a=audience).pack())
    rows.append([main])
    extra = []
    if len(prop.photos) > 1:
        extra.append(InlineKeyboardButton(
            text=t(lang, "btn_photos", n=len(prop.photos)), callback_data=PropActCB(act="photos", pid=prop.id).pack()
        ))
    if prop.has_location:
        extra.append(InlineKeyboardButton(
            text=t(lang, "btn_map"), callback_data=PropActCB(act="map", pid=prop.id).pack()
        ))
    if extra:
        rows.append(extra)
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=DistrictCB(kind=kind, d=key).pack())])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_card(
    message: Message, text: str, markup: InlineKeyboardMarkup, photo: str | None, *, edit: bool
) -> None:
    if edit:
        try:
            if photo and message.photo:
                await message.edit_media(InputMediaPhoto(media=photo, caption=text), reply_markup=markup)
                return
            if not photo and message.text is not None:
                await message.edit_text(text, reply_markup=markup)
                return
        except TelegramBadRequest as error:
            if "message is not modified" in str(error).lower():
                return
            logger.info("Cannot edit property card, re-sending: %s", error)
        await safe_delete(message)
    if photo:
        try:
            await message.answer_photo(photo, caption=text, reply_markup=markup)
            return
        except TelegramBadRequest as error:
            logger.warning("Cannot send property photo: %s", error)
    await message.answer(text, reply_markup=markup)


# ------------------------------------------------------------------ handlers


@router.callback_query(KindCB.filter())
async def on_kind(cb: CallbackQuery, callback_data: KindCB, db: Database, lang: str, settings: Settings) -> None:
    await cb.answer()
    if callback_data.kind not in PROPERTY_KINDS:  # a button from an older version of the menu
        await open_catalog(cb.message, lang, edit=True)
        return
    await show_districts(cb.message, db, lang, settings, callback_data.kind)


@router.callback_query(DistrictCB.filter())
async def on_district(
    cb: CallbackQuery, callback_data: DistrictCB, db: Database, lang: str, settings: Settings
) -> None:
    await cb.answer()
    if callback_data.kind not in PROPERTY_KINDS:
        await open_catalog(cb.message, lang, edit=True)
        return
    await show_audiences(cb.message, db, lang, settings, callback_data.kind, callback_data.d)


async def _choose(
    message: Message, state: FSMContext, db: Database, lang: str, settings: Settings, bot: Bot, client: TgUser,
    kind: str, key: str, audience: str, note: str | None, *, edit: bool,
) -> None:
    """Kind, district and «who is it for» are known: the request goes to the admins (or the cards open)."""
    if settings.booking_enabled:
        await show_property(message, db, lang, settings, kind, key, audience, 0, edit=edit)
        return
    group = await _find_district(db, settings, kind, key)
    if group is None:  # the district was removed meanwhile
        await show_districts(message, db, lang, settings, kind, edit=edit)
        return
    if kind == "hostel":  # first from which day to which day, then the request goes out
        await state.update_data(
            req_kind=kind, req_district=key, req_district_name=group.name, req_audience=audience, req_note=note
        )
        await _ask_request_check_in(message, state, lang, edit=edit)
        return
    await support.send_lead(
        message, state, lang, db, settings, bot, client, kind, group.name, audience, note, edit=edit
    )


# --------------------------- hostel request (booking off): from which day to which day


def _request_summary(lang: str, data: dict[str, Any], *extra: str) -> str:
    """«🛏 Ҳостел · 📍 Fatih», who it is for and the check-in day once chosen, then any extra paragraphs."""
    district = data.get("req_district_name") or t(lang, "district_other")
    head = f"<b>{kind_title(data['req_kind'], lang)} · 📍 {esc(district)}</b>\n"
    head += support.audience_line(data.get("req_audience"), lang, data.get("req_note"))
    parts = [head.rstrip()]
    if data.get("check_in"):
        parts.append(t(lang, "line_check_in", date=fmt_date(date.fromisoformat(data["check_in"]), lang)))
    parts.extend(extra)
    return "\n\n".join(parts)


def _request_check_out_bounds(check_in: date) -> tuple[date, date]:
    return check_in + timedelta(days=1), check_in + timedelta(days=REQUEST_MAX_NIGHTS)


async def _ask_request_check_in(message: Message, state: FSMContext, lang: str, *, edit: bool = True) -> None:
    await state.set_state(StayStates.request_check_in)
    await state.update_data(check_in=None)
    data = await state.get_data()
    first, last = _check_in_bounds()
    markup = calendar_kb(lang, first.year, first.month, min_date=first, max_date=last)
    await _send(message, _request_summary(lang, data, t(lang, "ask_check_in")), markup, edit=edit)


async def _ask_request_check_out(message: Message, state: FSMContext, lang: str) -> None:
    await state.set_state(StayStates.request_check_out)
    data = await state.get_data()
    check_in = date.fromisoformat(data["check_in"])
    first, last = _request_check_out_bounds(check_in)
    markup = calendar_kb(lang, first.year, first.month, min_date=first, max_date=last, marked=check_in)
    await edit_or_send(message, _request_summary(lang, data, t(lang, "ask_check_out")), markup)


@router.callback_query(StayStates.request_check_in, CalCB.filter(F.act == "day"))
async def request_check_in_day(cb: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str) -> None:
    first, last = _check_in_bounds()
    picked = picked_date(callback_data.y, callback_data.m, callback_data.d)
    if picked is None or not first <= picked <= last:
        await cb.answer(t(lang, "date_unavailable"), show_alert=True)
        return
    await cb.answer()
    await state.update_data(check_in=picked.isoformat())
    await _ask_request_check_out(cb.message, state, lang)


@router.callback_query(StayStates.request_check_out, CalCB.filter(F.act == "nav"))
async def request_check_out_nav(cb: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str) -> None:
    check_in = date.fromisoformat((await state.get_data())["check_in"])
    first, last = _request_check_out_bounds(check_in)
    await cb.answer()
    await edit_markup(cb.message, calendar_kb(
        lang, callback_data.y, callback_data.m, min_date=first, max_date=last, marked=check_in
    ))


@router.callback_query(StayStates.request_check_out, CalCB.filter(F.act == "day"))
async def request_check_out_day(
    cb: CallbackQuery, callback_data: CalCB, state: FSMContext, db: Database, lang: str, settings: Settings,
    bot: Bot,
) -> None:
    """The last step: the request with both days goes to the admins."""
    data = await state.get_data()
    check_in = date.fromisoformat(data["check_in"])
    first, last = _request_check_out_bounds(check_in)
    picked = picked_date(callback_data.y, callback_data.m, callback_data.d)
    if picked is None or not first <= picked <= last:
        await cb.answer(t(lang, "date_unavailable"), show_alert=True)
        return
    await cb.answer()
    kind = data["req_kind"]
    group = await _find_district(db, settings, kind, data["req_district"])
    if group is None:  # the district was removed meanwhile
        await state.clear()
        await show_districts(cb.message, db, lang, settings, kind)
        return
    await support.send_lead(
        cb.message, state, lang, db, settings, bot, cb.from_user, kind, group.name, data["req_audience"],
        data.get("req_note"), check_in=check_in, check_out=picked, edit=True,
    )


@router.callback_query(StayStates.request_check_in, FlowCB.filter(F.act == "back"))
async def back_from_request_check_in(
    cb: CallbackQuery, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    """Back to «who is it for»."""
    data = await state.get_data()
    await state.set_state(None)
    await cb.answer()
    await show_audiences(cb.message, db, lang, settings, data.get("req_kind", "hostel"), data.get("req_district", ""))


@router.callback_query(StayStates.request_check_out, FlowCB.filter(F.act == "back"))
async def back_from_request_check_out(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await _ask_request_check_in(cb.message, state, lang)


@router.callback_query(AudienceCB.filter())
async def on_audience(
    cb: CallbackQuery, callback_data: AudienceCB, state: FSMContext, db: Database, lang: str, settings: Settings,
    bot: Bot,
) -> None:
    await cb.answer()
    if callback_data.kind not in PROPERTY_KINDS or callback_data.a not in AUDIENCES:
        await open_catalog(cb.message, lang, edit=True)
        return
    if callback_data.a == "other":  # the client writes who the place is for
        await state.set_state(StayStates.other_text)
        await state.update_data(other_kind=callback_data.kind, other_district=callback_data.d)
        await cb.message.answer(t(lang, "ask_other_text"), reply_markup=cancel_kb(lang))
        return
    await _choose(
        cb.message, state, db, lang, settings, bot, cb.from_user, callback_data.kind, callback_data.d,
        callback_data.a, None, edit=True,
    )


@router.message(StayStates.other_text, F.text)
async def on_other_text(
    message: Message, state: FSMContext, db: Database, lang: str, settings: Settings, bot: Bot, is_admin: bool
) -> None:
    text = " ".join(message.text.split())
    if not 2 <= len(text) <= MAX_OTHER_TEXT:
        await message.answer(t(lang, "bad_other_text"))
        return
    data = await state.get_data()
    kind, key = data.get("other_kind"), data.get("other_district")
    await state.set_state(None)
    await state.update_data(other_text=text)  # booking mode: goes with a later «📩 Сўров юбориш»
    await message.answer(t(lang, "other_text_saved", text=esc(text)), reply_markup=main_menu_kb(lang, is_admin))
    if kind not in PROPERTY_KINDS or not key:
        await open_catalog(message, lang)
        return
    await _choose(message, state, db, lang, settings, bot, message.from_user, kind, key, "other", text, edit=False)


@router.message(StayStates.other_text)
async def on_other_not_text(message: Message, lang: str) -> None:
    await message.answer(t(lang, "send_text_please"))


@router.callback_query(CardCB.filter())
async def on_navigate(cb: CallbackQuery, callback_data: CardCB, db: Database, lang: str, settings: Settings) -> None:
    await cb.answer()
    if callback_data.kind not in PROPERTY_KINDS or callback_data.a not in AUDIENCES:
        await open_catalog(cb.message, lang, edit=True)
        return
    await show_property(
        cb.message, db, lang, settings, callback_data.kind, callback_data.d, callback_data.a, callback_data.i,
        edit=True,
    )


@router.callback_query(PropActCB.filter(F.act == "kinds"))
async def on_back_to_kinds(cb: CallbackQuery, lang: str) -> None:
    await cb.answer()
    await open_catalog(cb.message, lang, edit=True)


@router.callback_query(PropActCB.filter(F.act == "districts"))
async def on_back_to_districts(
    cb: CallbackQuery, callback_data: PropActCB, db: Database, lang: str, settings: Settings
) -> None:
    """A «back» button from the previous version of the cards."""
    await cb.answer()
    prop = await db.get_property(callback_data.pid)
    if prop is None or prop.kind not in PROPERTY_KINDS:
        await open_catalog(cb.message, lang, edit=True)
        return
    await show_districts(cb.message, db, lang, settings, prop.kind)


@router.callback_query(PriceCB.filter())
async def on_price(
    cb: CallbackQuery, callback_data: PriceCB, state: FSMContext, db: Database, lang: str, settings: Settings,
    bot: Bot,
) -> None:
    await _ask_price(cb, callback_data.pid, callback_data.a, state, db, lang, settings, bot)


@router.callback_query(PropActCB.filter(F.act == "price"))
async def on_price_old_button(
    cb: CallbackQuery, callback_data: PropActCB, state: FSMContext, db: Database, lang: str, settings: Settings,
    bot: Bot,
) -> None:
    """The price button from the previous version of the cards (without «who is it for»)."""
    await _ask_price(cb, callback_data.pid, None, state, db, lang, settings, bot)


async def _ask_price(
    cb: CallbackQuery, prop_id: int, audience: str | None, state: FSMContext, db: Database, lang: str,
    settings: Settings, bot: Bot,
) -> None:
    prop = await db.get_property(prop_id)
    if prop is None or not prop.is_active:
        await cb.answer(t(lang, "not_available"), show_alert=True)
        return
    await cb.answer()
    if audience not in AUDIENCES:
        audience = None
    note = (await state.get_data()).get("other_text") if audience == "other" else None
    await support.request_price(cb.message, state, lang, db, settings, bot, prop, cb.from_user, audience, note)


@router.callback_query(PlaceReqCB.filter())
async def on_place_request(
    cb: CallbackQuery, callback_data: PlaceReqCB, state: FSMContext, db: Database, lang: str, settings: Settings,
    bot: Bot,
) -> None:
    """«📩 Сўров юбориш» under «no suitable place in this district» (booking mode)."""
    group = await _find_district(db, settings, callback_data.kind, callback_data.d)
    if group is None or callback_data.a not in AUDIENCES:
        await cb.answer(t(lang, "expired"), show_alert=True)
        return
    await cb.answer()
    note = (await state.get_data()).get("other_text") if callback_data.a == "other" else None
    await support.send_lead(
        cb.message, state, lang, db, settings, bot, cb.from_user, callback_data.kind, group.name, callback_data.a,
        note, edit=True,
    )


@router.callback_query(PropActCB.filter(F.act == "photos"))
async def on_photos(cb: CallbackQuery, callback_data: PropActCB, db: Database, lang: str) -> None:
    prop = await db.get_property(callback_data.pid)
    if prop is None or not prop.photos:
        await cb.answer(t(lang, "no_photos"), show_alert=True)
        return
    await cb.answer()
    caption = f"{KIND_EMOJI.get(prop.kind, '🏠')} <b>{esc(prop.name)}</b>"
    if len(prop.photos) == 1:
        await cb.message.answer_photo(prop.photos[0], caption=caption)
        return
    media = [InputMediaPhoto(media=prop.photos[0], caption=caption)]
    media += [InputMediaPhoto(media=file_id) for file_id in prop.photos[1:10]]
    await cb.message.answer_media_group(media)


@router.callback_query(PropActCB.filter(F.act == "map"))
async def on_map(cb: CallbackQuery, callback_data: PropActCB, db: Database, lang: str) -> None:
    prop = await db.get_property(callback_data.pid)
    if prop is None or not prop.has_location:
        await cb.answer(t(lang, "no_location"), show_alert=True)
        return
    await cb.answer()
    await cb.message.answer_venue(
        latitude=prop.latitude, longitude=prop.longitude, title=prop.name,
        address=prop.address or prop.district or prop.name,
    )


# ----------------------------------------------------------- booking: room type


def _rooms_kb(lang: str, rooms: list[Room], currency: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for room in rooms:
        builder.button(
            text=t(lang, "room_btn", name=room_title(room, lang), price=fmt_money(room.price, currency)),
            callback_data=RoomCB(rid=room.id),
        )
    builder.adjust(1)
    builder.row(*nav_row(lang, back=False))
    return builder.as_markup()


@router.callback_query(PropActCB.filter(F.act == "book"))
async def on_book(
    cb: CallbackQuery, callback_data: PropActCB, db: Database, lang: str, state: FSMContext, settings: Settings
) -> None:
    if not settings.booking_enabled:
        await cb.answer(t(lang, "booking_off"), show_alert=True)
        return
    prop = await db.get_property(callback_data.pid)
    rooms = await db.list_rooms(prop.id) if prop and prop.is_active else []
    if not rooms:
        await cb.answer(t(lang, "not_available"), show_alert=True)
        return
    await cb.answer()
    await state.clear()
    if len(rooms) == 1:
        await _ask_check_in(cb.message, state, lang, prop, rooms[0], new_message=True)
        return
    await cb.message.answer(
        t(lang, "choose_room", name=esc(prop.name)), reply_markup=_rooms_kb(lang, rooms, settings.currency)
    )


@router.callback_query(RoomCB.filter())
async def on_room(
    cb: CallbackQuery, callback_data: RoomCB, db: Database, lang: str, state: FSMContext, settings: Settings
) -> None:
    if not settings.booking_enabled:
        await cb.answer(t(lang, "booking_off"), show_alert=True)
        return
    room = await db.get_room(callback_data.rid)
    prop = await db.get_property(room.property_id) if room else None
    if room is None or prop is None or not room.is_active or not prop.is_active:
        await cb.answer(t(lang, "not_available"), show_alert=True)
        return
    await cb.answer()
    await _ask_check_in(cb.message, state, lang, prop, room, new_message=False)


# --------------------------------------------------------------- booking: dates


def _summary(lang: str, data: dict[str, Any], *extra: str) -> str:
    """Property/room header, the values chosen so far, then any extra paragraphs."""
    parts = [t(lang, "stay_header", prop=esc(data["prop_name"]), room=esc(data["room_name"]))]
    lines = []
    if data.get("check_in"):
        check_in = date.fromisoformat(data["check_in"])
        lines.append(t(lang, "line_check_in", date=fmt_date(check_in, lang)))
        if data.get("check_out"):
            check_out = date.fromisoformat(data["check_out"])
            nights = plural(lang, (check_out - check_in).days, "pl_nights")
            lines.append(t(lang, "line_check_out", date=fmt_date(check_out, lang), nights=nights))
    if data.get("guests"):
        lines.append(t(lang, "line_guests", guests=plural(lang, data["guests"], "pl_people")))
    if lines:
        parts.append("\n".join(lines))
    parts.extend(extra)
    return "\n\n".join(parts)


def _check_in_bounds() -> tuple[date, date]:
    first = today()
    return first, first + timedelta(days=BOOKING_HORIZON_DAYS)


def _check_out_bounds(check_in: date) -> tuple[date, date]:
    return check_in + timedelta(days=1), check_in + timedelta(days=MAX_NIGHTS)


async def _ask_check_in(
    message: Message, state: FSMContext, lang: str, prop: Property, room: Room, *,
    new_message: bool, notice: str | None = None,
) -> None:
    await state.set_state(StayStates.check_in)
    await state.update_data(
        flow="stay", prop_id=prop.id, room_id=room.id, prop_name=prop.name, room_name=room_title(room, lang),
        check_in=None, check_out=None, guests=None,
    )
    data = await state.get_data()
    first, last = _check_in_bounds()
    markup = calendar_kb(lang, first.year, first.month, min_date=first, max_date=last)
    paragraphs = ([notice] if notice else []) + [t(lang, "ask_check_in")]
    text = _summary(lang, data, *paragraphs)
    if new_message:
        await message.answer(text, reply_markup=markup)
    else:
        await edit_or_send(message, text, markup)


async def _ask_check_out(message: Message, state: FSMContext, lang: str) -> None:
    await state.set_state(StayStates.check_out)
    await state.update_data(check_out=None, guests=None)
    data = await state.get_data()
    check_in = date.fromisoformat(data["check_in"])
    first, last = _check_out_bounds(check_in)
    markup = calendar_kb(lang, first.year, first.month, min_date=first, max_date=last, marked=check_in)
    await edit_or_send(message, _summary(lang, data, t(lang, "ask_check_out")), markup)


@router.callback_query(StateFilter(StayStates.check_in, StayStates.request_check_in), CalCB.filter(F.act == "nav"))
async def check_in_nav(cb: CallbackQuery, callback_data: CalCB, lang: str) -> None:
    first, last = _check_in_bounds()
    await cb.answer()
    await edit_markup(cb.message, calendar_kb(lang, callback_data.y, callback_data.m, min_date=first, max_date=last))


@router.callback_query(StayStates.check_in, CalCB.filter(F.act == "day"))
async def check_in_day(cb: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str) -> None:
    first, last = _check_in_bounds()
    picked = picked_date(callback_data.y, callback_data.m, callback_data.d)
    if picked is None or not first <= picked <= last:
        await cb.answer(t(lang, "date_unavailable"), show_alert=True)
        return
    await cb.answer()
    await state.update_data(check_in=picked.isoformat())
    await _ask_check_out(cb.message, state, lang)


@router.callback_query(StayStates.check_out, CalCB.filter(F.act == "nav"))
async def check_out_nav(cb: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str) -> None:
    check_in = date.fromisoformat((await state.get_data())["check_in"])
    first, last = _check_out_bounds(check_in)
    await cb.answer()
    await edit_markup(cb.message, calendar_kb(
        lang, callback_data.y, callback_data.m, min_date=first, max_date=last, marked=check_in
    ))


@router.callback_query(StayStates.check_out, CalCB.filter(F.act == "day"))
async def check_out_day(
    cb: CallbackQuery, callback_data: CalCB, state: FSMContext, lang: str, db: Database, user: User | None
) -> None:
    data = await state.get_data()
    check_in = date.fromisoformat(data["check_in"])
    first, last = _check_out_bounds(check_in)
    picked = picked_date(callback_data.y, callback_data.m, callback_data.d)
    if picked is None or not first <= picked <= last:
        await cb.answer(t(lang, "date_unavailable"), show_alert=True)
        return
    room = await db.get_room(data["room_id"])
    prop = await db.get_property(data["prop_id"])
    if room is None or prop is None or not room.is_active or not prop.is_active:
        await state.clear()
        await cb.answer(t(lang, "not_available"), show_alert=True)
        return

    free = await db.free_units(room, check_in, picked)
    if free <= 0:
        await cb.answer(t(lang, "no_availability_alert"), show_alert=True)
        notice = t(
            lang, "no_availability",
            check_in=fmt_date(check_in, lang, weekday=False), check_out=fmt_date(picked, lang, weekday=False),
        )
        await _ask_check_in(cb.message, state, lang, prop, room, new_message=False, notice=notice)
        return

    await cb.answer()
    max_guests = min(free * room.capacity, MAX_GUESTS)
    await state.update_data(check_out=picked.isoformat(), max_guests=max_guests)
    if max_guests == 1:
        await state.update_data(guests=1)
        await _finish(cb.message, state, lang, user)
        return
    await state.set_state(StayStates.guests)
    data = await state.get_data()
    await edit_or_send(cb.message, _summary(lang, data, t(lang, "ask_guests")), numbers_kb(lang, max_guests))


@router.callback_query(StayStates.guests, NumCB.filter())
async def guests_chosen(
    cb: CallbackQuery, callback_data: NumCB, state: FSMContext, lang: str, user: User | None
) -> None:
    if not 1 <= callback_data.n <= (await state.get_data()).get("max_guests", 1):
        await cb.answer(t(lang, "expired"), show_alert=True)
        return
    await cb.answer()
    await state.update_data(guests=callback_data.n)
    await _finish(cb.message, state, lang, user)


async def _finish(message: Message, state: FSMContext, lang: str, user: User | None) -> None:
    """Freeze the selection message (no buttons) and continue with contact details."""
    await edit_or_send(message, _summary(lang, await state.get_data()))
    await checkout.ask_name(message, state, lang, user)


# ---------------------------------------------------------------- back buttons


@router.callback_query(StayStates.check_in, FlowCB.filter(F.act == "back"))
async def back_from_check_in(cb: CallbackQuery, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    prop_id = (await state.get_data()).get("prop_id", 0)
    await state.clear()
    await cb.answer()
    prop = await db.get_property(prop_id)
    rooms = await db.list_rooms(prop_id)
    if prop and len(rooms) > 1:
        await edit_or_send(
            cb.message, t(lang, "choose_room", name=esc(prop.name)), _rooms_kb(lang, rooms, settings.currency)
        )
    else:
        await safe_delete(cb.message)


@router.callback_query(StayStates.check_out, FlowCB.filter(F.act == "back"))
async def back_from_check_out(cb: CallbackQuery, state: FSMContext, db: Database, lang: str) -> None:
    data = await state.get_data()
    room = await db.get_room(data.get("room_id", 0))
    prop = await db.get_property(data.get("prop_id", 0))
    if room is None or prop is None:
        await state.clear()
        await cb.answer(t(lang, "not_available"), show_alert=True)
        return
    await cb.answer()
    await _ask_check_in(cb.message, state, lang, prop, room, new_message=False)


@router.callback_query(StayStates.guests, FlowCB.filter(F.act == "back"))
async def back_from_guests(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await _ask_check_out(cb.message, state, lang)
