"""Admin: properties (hostels and long-term apartments) and their room or bed types."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import AdmCB
from bot.config import Settings
from bot.constants import (
    AUDIENCES,
    KIND_EMOJI,
    LANG_SHORT,
    LANG_TITLES,
    LANGS,
    MAX_DESCRIPTION,
    MAX_PHOTOS,
    PROPERTY_KINDS,
)
from bot.db import Database
from bot.i18n import t
from bot.keyboards import cancel_kb, main_menu_kb
from bot.middlewares import IsAdmin
from bot.services.catalog import audience_list, known_districts, normalize_district
from bot.services.messages import edit_markup, edit_or_send
from bot.services.render import property_card, room_title
from bot.states import AdminStates, NewPropertyStates, NewRoomStates
from bot.utils import esc, fmt_money, fmt_number, parse_coords, parse_number

router = Router(name="admin_catalog")
router.message.filter(F.chat.type == ChatType.PRIVATE, IsAdmin())
router.callback_query.filter(IsAdmin())

TEXT_LIMITS = {"name": 100, "district": 100, "address": 200}
ROOM_NAME_LIMIT = 80
# field → (minimum, maximum, integer?)
NUMBER_LIMITS = {"price": (0.01, 100_000, False), "capacity": (1, 50, True), "quantity": (1, 500, True)}

View = tuple[str, InlineKeyboardMarkup]


def _lang_status(values: dict[str, str]) -> str:
    """'Ўз ✅ · Oʻz 🔁 · Ру ✅ · En ➖' — 🔁 means generated from Cyrillic automatically."""
    parts = []
    for code in LANGS:
        if values.get(code):
            mark = "✅"
        elif code == "uz_latn" and values.get("uz_cyrl"):
            mark = "🔁"
        else:
            mark = "➖"
        parts.append(f"{LANG_SHORT[code]} {mark}")
    return " · ".join(parts)


def _lang_pick_kb(lang: str, act: str, obj_id: int, back: AdmCB) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in LANGS:
        builder.button(text=LANG_TITLES[code], callback_data=AdmCB(act=act, id=obj_id, val=code))
    builder.adjust(2)
    builder.row(InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=back.pack()))
    return builder.as_markup()


def _kinds_kb(lang: str, act: str, obj_id: int, back: AdmCB) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for kind in PROPERTY_KINDS:
        builder.button(text=f"{KIND_EMOJI[kind]} {t(lang, f'kind_{kind}')}", callback_data=AdmCB(act=act, id=obj_id, val=kind))
    builder.adjust(1)
    builder.row(InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=back.pack()))
    return builder.as_markup()


async def _district_kb(db: Database, lang: str, settings: Settings) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=name)] for name in (await known_districts(db, settings.districts))[:20]]
    rows.append([KeyboardButton(text=t(lang, "btn_cancel"))])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


async def _saved(message: Message, state: FSMContext, lang: str, key: str = "adm_saved") -> None:
    await state.clear()
    await message.answer(t(lang, key), reply_markup=main_menu_kb(lang, True))


async def _missing(cb: CallbackQuery, lang: str) -> None:
    await cb.answer(t(lang, "adm_missing"), show_alert=True)


# ------------------------------------------------------------- property list


async def _props_view(db: Database, lang: str) -> View:
    properties = await db.list_properties(include_inactive=True)
    builder = InlineKeyboardBuilder()
    for prop in properties:
        builder.button(
            text=f"{'🟢' if prop.is_active else '🔴'} {KIND_EMOJI.get(prop.kind, '🏠')} {prop.name}",
            callback_data=AdmCB(act="prop", id=prop.id),
        )
    builder.button(text=t(lang, "adm_btn_new_prop"), callback_data=AdmCB(act="prop_new"))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="menu"))
    builder.adjust(1)
    return t(lang, "adm_props_title" if properties else "adm_props_empty"), builder.as_markup()


@router.callback_query(AdmCB.filter(F.act == "props"))
async def on_props(cb: CallbackQuery, state: FSMContext, db: Database, lang: str) -> None:
    await state.clear()
    await cb.answer()
    await edit_or_send(cb.message, *(await _props_view(db, lang)))


# ------------------------------------------------------------- property card


async def _prop_view(db: Database, lang: str, prop_id: int, *, booking: bool) -> View | None:
    prop = await db.get_property(prop_id)
    if prop is None:
        return None
    rooms = await db.list_rooms(prop.id, include_inactive=True)
    text = t(
        lang, "adm_prop_card",
        emoji=KIND_EMOJI.get(prop.kind, "🏠"), name=esc(prop.name), id=prop.id,
        status=t(lang, "adm_active" if prop.is_active else "adm_inactive"),
        kind=t(lang, f"kind_{prop.kind}"), district=esc(prop.district) or "—", address=esc(prop.address) or "—",
        location="✅" if prop.has_location else "—", photos=len(prop.photos),
        desc_langs=_lang_status(prop.description), audience=audience_list(prop.audience, lang),
    )
    if booking:
        text += "\n" + t(lang, "adm_prop_rooms", n=len(rooms))
        if not any(room.is_active for room in rooms):
            text += "\n\n" + t(lang, "adm_prop_no_rooms")
    builder = InlineKeyboardBuilder()
    for field in ("name", "kind", "district", "aud", "address", "desc", "photos", "loc"):
        builder.button(text=t(lang, f"adm_btn_edit_{field}"), callback_data=AdmCB(act="pe", id=prop.id, val=field))
    if booking:
        builder.button(text=t(lang, "adm_btn_rooms", n=len(rooms)), callback_data=AdmCB(act="rooms", id=prop.id))
    builder.button(text=t(lang, "adm_btn_preview"), callback_data=AdmCB(act="ppreview", id=prop.id))
    builder.button(
        text=t(lang, "adm_btn_disable" if prop.is_active else "adm_btn_enable"),
        callback_data=AdmCB(act="ptoggle", id=prop.id),
    )
    builder.button(text=t(lang, "adm_btn_delete"), callback_data=AdmCB(act="pdel", id=prop.id))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="props"))
    builder.adjust(2)
    return text, builder.as_markup()


async def send_prop_view(message: Message, db: Database, lang: str, prop_id: int, *, booking: bool) -> None:
    view = await _prop_view(db, lang, prop_id, booking=booking)
    if view is None:
        await message.answer(t(lang, "adm_missing"))
        return
    await message.answer(view[0], reply_markup=view[1])


@router.callback_query(AdmCB.filter(F.act == "prop"))
async def on_prop(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    await state.clear()
    view = await _prop_view(db, lang, callback_data.id, booking=settings.booking_enabled)
    if view is None:
        await _missing(cb, lang)
        return
    await cb.answer()
    await edit_or_send(cb.message, *view)


@router.callback_query(AdmCB.filter(F.act == "ppreview"))
async def on_preview(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str, settings: Settings) -> None:
    prop = await db.get_property(callback_data.id)
    if prop is None:
        await _missing(cb, lang)
        return
    booking = settings.booking_enabled
    rooms = await db.list_rooms(prop.id) if booking else []
    await cb.answer()
    if prop.photos:
        try:
            caption = property_card(prop, rooms, lang, settings.currency, limit=1024, show_prices=booking)
            await cb.message.answer_photo(prop.photos[0], caption=caption)
            return
        except TelegramBadRequest:
            pass
    await cb.message.answer(property_card(prop, rooms, lang, settings.currency, limit=4096, show_prices=booking))


@router.callback_query(AdmCB.filter(F.act == "ptoggle"))
async def on_prop_toggle(
    cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str, settings: Settings
) -> None:
    prop = await db.get_property(callback_data.id)
    if prop is None:
        await _missing(cb, lang)
        return
    await db.update_property(prop.id, is_active=not prop.is_active)
    await cb.answer(t(lang, "adm_saved"))
    await edit_or_send(cb.message, *(await _prop_view(db, lang, prop.id, booking=settings.booking_enabled)))


@router.callback_query(AdmCB.filter(F.act == "pdel"))
async def on_prop_delete(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str) -> None:
    prop = await db.get_property(callback_data.id)
    if prop is None:
        await _missing(cb, lang)
        return
    await cb.answer()
    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "adm_btn_yes_delete"), callback_data=AdmCB(act="pdel_yes", id=prop.id))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="prop", id=prop.id))
    builder.adjust(1)
    await edit_or_send(cb.message, t(lang, "adm_confirm_delete_prop", name=esc(prop.name)), builder.as_markup())


@router.callback_query(AdmCB.filter(F.act == "pdel_yes"))
async def on_prop_delete_yes(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str) -> None:
    await db.delete_property(callback_data.id)
    await cb.answer(t(lang, "adm_deleted"))
    await edit_or_send(cb.message, *(await _props_view(db, lang)))


# --------------------------------------------------------- property: editing


@router.callback_query(AdmCB.filter(F.act == "pe"))
async def on_prop_edit(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    prop = await db.get_property(callback_data.id)
    if prop is None:
        await _missing(cb, lang)
        return
    field = callback_data.val
    back = AdmCB(act="prop", id=prop.id)
    await cb.answer()
    if field in TEXT_LIMITS:
        await state.set_state(AdminStates.edit_value)
        await state.update_data(obj="prop", id=prop.id, field=field)
        markup = await _district_kb(db, lang, settings) if field == "district" else cancel_kb(lang)
        await cb.message.answer(
            t(lang, "adm_ask_value", current=esc(getattr(prop, field)) or "—"), reply_markup=markup
        )
    elif field == "kind":
        await edit_or_send(cb.message, t(lang, "adm_choose_kind"), _kinds_kb(lang, "pkind", prop.id, back))
    elif field == "desc":
        await edit_or_send(cb.message, t(lang, "adm_choose_lang"), _lang_pick_kb(lang, "pdesc", prop.id, back))
    elif field == "photos":
        await _ask_photos(cb.message, state, lang, prop.id, wizard=False)
    elif field == "loc":
        await _ask_location(cb.message, state, lang, prop.id, wizard=False)
    elif field == "aud":
        await edit_or_send(cb.message, t(lang, "adm_choose_audience"), _audience_kb(lang, prop))


def _audience_kb(lang: str, prop) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for audience in AUDIENCES:
        mark = "✅" if audience in prop.audience else "⬜"
        builder.button(
            text=f"{mark} {t(lang, f'aud_{audience}')}", callback_data=AdmCB(act="paud", id=prop.id, val=audience)
        )
    builder.button(text=t(lang, "btn_done"), callback_data=AdmCB(act="prop", id=prop.id))
    builder.adjust(1)
    return builder.as_markup()


@router.callback_query(AdmCB.filter(F.act == "paud"))
async def on_prop_audience(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str) -> None:
    """Tick or untick one «who is it for» group of a property."""
    prop = await db.get_property(callback_data.id)
    if prop is None or callback_data.val not in AUDIENCES:
        await _missing(cb, lang)
        return
    chosen = set(prop.audience) ^ {callback_data.val}
    if not chosen:  # a place nobody can find would be lost
        await cb.answer(t(lang, "adm_audience_min"), show_alert=True)
        return
    await db.update_property(prop.id, audience=chosen)
    await cb.answer(t(lang, "adm_saved"))
    await edit_or_send(cb.message, t(lang, "adm_choose_audience"), _audience_kb(lang, await db.get_property(prop.id)))


@router.callback_query(AdmCB.filter(F.act == "pkind"))
async def on_prop_kind(
    cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str, settings: Settings
) -> None:
    if callback_data.val not in PROPERTY_KINDS or await db.get_property(callback_data.id) is None:
        await _missing(cb, lang)
        return
    await db.update_property(callback_data.id, kind=callback_data.val)
    await cb.answer(t(lang, "adm_saved"))
    await edit_or_send(cb.message, *(await _prop_view(db, lang, callback_data.id, booking=settings.booking_enabled)))


@router.callback_query(AdmCB.filter(F.act == "pdesc"))
async def on_prop_description(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str
) -> None:
    prop = await db.get_property(callback_data.id)
    code = callback_data.val
    if prop is None or code not in LANGS:
        await _missing(cb, lang)
        return
    await cb.answer()
    await state.set_state(AdminStates.edit_value)
    await state.update_data(obj="prop", id=prop.id, field="description", lang=code)
    await cb.message.answer(
        t(lang, "adm_ask_text_lang", lang=LANG_TITLES[code], max=MAX_DESCRIPTION,
          current=esc(prop.description.get(code) or "—")),
        reply_markup=cancel_kb(lang),
    )


@router.message(AdminStates.edit_value, F.text)
async def on_value(message: Message, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    """Saves the value typed for whatever field was chosen with an ✏️ button."""
    data = await state.get_data()
    obj, obj_id, field, code = data.get("obj"), data.get("id"), data.get("field"), data.get("lang")
    text = message.text.strip()

    if obj == "prop":
        prop = await db.get_property(obj_id)
        if prop is None:
            await _saved(message, state, lang, "adm_missing")
            return
        if field in TEXT_LIMITS:
            if field == "district":
                text = normalize_district(text)
            if not 1 <= len(text) <= TEXT_LIMITS[field]:
                await message.answer(t(lang, "adm_too_long", len=len(text), max=TEXT_LIMITS[field]))
                return
            await db.update_property(prop.id, **{field: text})
        elif field == "description" and code in LANGS:
            if len(text) > MAX_DESCRIPTION:
                await message.answer(t(lang, "adm_too_long", len=len(text), max=MAX_DESCRIPTION))
                return
            description = dict(prop.description)
            if text == "-":
                description.pop(code, None)
            else:
                description[code] = text
            await db.update_property(prop.id, description=description)
        await _saved(message, state, lang)
        await send_prop_view(message, db, lang, prop.id, booking=settings.booking_enabled)
        return

    if obj == "room":
        room = await db.get_room(obj_id)
        if room is None:
            await _saved(message, state, lang, "adm_missing")
            return
        if field == "name" and code in LANGS:
            if len(text) > ROOM_NAME_LIMIT:
                await message.answer(t(lang, "adm_too_long", len=len(text), max=ROOM_NAME_LIMIT))
                return
            names = dict(room.name)
            if text == "-":
                names.pop(code, None)
            else:
                names[code] = text
            if not names:  # a room must keep at least one name
                await message.answer(t(lang, "adm_bad_value"))
                return
            await db.update_room(room.id, name=names)
        elif field in NUMBER_LIMITS:
            minimum, maximum, integer = NUMBER_LIMITS[field]
            value = parse_number(text, minimum=minimum, maximum=maximum, integer=integer)
            if value is None:
                await message.answer(t(lang, "adm_bad_value"))
                return
            await db.update_room(room.id, **{field: value})
        await _saved(message, state, lang)
        await send_room_view(message, db, lang, settings, room.id)
        return

    await state.clear()


# --------------------------------------------------------- property: photos


async def _ask_photos(message: Message, state: FSMContext, lang: str, prop_id: int, *, wizard: bool) -> None:
    await state.set_state(AdminStates.photos)
    await state.update_data(id=prop_id, wizard=wizard, photos=[], group=None, warned=False)
    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "btn_done"), callback_data=AdmCB(act="photos_done", id=prop_id))
    if not wizard:
        builder.button(text=t(lang, "adm_btn_clear_photos"), callback_data=AdmCB(act="photos_clear", id=prop_id))
        builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="prop", id=prop_id))
    builder.adjust(1)
    await message.answer(t(lang, "adm_ask_photos", max=MAX_PHOTOS), reply_markup=builder.as_markup())


@router.message(AdminStates.photos, F.photo)
async def on_photo(message: Message, state: FSMContext, lang: str) -> None:
    # Read-modify-write without awaits in between, so photos of an album don't overwrite each other.
    data = await state.get_data()
    photos = list(data.get("photos", []))
    if len(photos) >= MAX_PHOTOS:
        if not data.get("warned"):
            await state.update_data(warned=True)
            await message.answer(t(lang, "adm_photos_limit", max=MAX_PHOTOS))
        return
    photos.append(message.photo[-1].file_id)
    album = message.media_group_id
    first_of_album = album is not None and album != data.get("group")
    await state.update_data(photos=photos, group=album or data.get("group"))
    if album is None:
        await message.answer(t(lang, "adm_photo_added", n=len(photos), max=MAX_PHOTOS))
    elif first_of_album:
        await message.answer(t(lang, "adm_photos_receiving"))


@router.message(AdminStates.photos)
async def on_not_photo(message: Message, lang: str) -> None:
    await message.answer(t(lang, "adm_send_photo"))


@router.callback_query(AdmCB.filter(F.act == "photos_done"))
async def on_photos_done(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    prop_id = callback_data.id
    if await db.get_property(prop_id) is None:
        await state.clear()
        await _missing(cb, lang)
        return
    data = await state.get_data()
    same_property = data.get("id") == prop_id
    photos = data.get("photos", []) if same_property else []
    wizard = bool(data.get("wizard")) and same_property
    if photos:
        await db.update_property(prop_id, photos=photos)
        await cb.answer(t(lang, "adm_photos_saved", n=len(photos)))
    else:
        await cb.answer(t(lang, "adm_photos_unchanged"))
    await state.clear()
    await edit_markup(cb.message, None)
    if wizard:
        await _ask_location(cb.message, state, lang, prop_id, wizard=True)
    else:
        await send_prop_view(cb.message, db, lang, prop_id, booking=settings.booking_enabled)


@router.callback_query(AdmCB.filter(F.act == "photos_clear"))
async def on_photos_clear(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    if await db.get_property(callback_data.id) is None:
        await _missing(cb, lang)
        return
    await db.update_property(callback_data.id, photos=[])
    await state.clear()
    await cb.answer(t(lang, "adm_photos_cleared"))
    await edit_markup(cb.message, None)
    await send_prop_view(cb.message, db, lang, callback_data.id, booking=settings.booking_enabled)


# ------------------------------------------------------- property: location


async def _ask_location(message: Message, state: FSMContext, lang: str, prop_id: int, *, wizard: bool) -> None:
    await state.set_state(AdminStates.location)
    await state.update_data(id=prop_id, wizard=wizard)
    builder = InlineKeyboardBuilder()
    if wizard:
        builder.button(text=t(lang, "adm_btn_skip"), callback_data=AdmCB(act="loc_skip", id=prop_id))
    else:
        builder.button(text=t(lang, "adm_btn_clear_location"), callback_data=AdmCB(act="loc_clear", id=prop_id))
        builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="prop", id=prop_id))
    builder.adjust(1)
    await message.answer(t(lang, "adm_ask_location"), reply_markup=builder.as_markup())


async def _finish_location(
    message: Message, state: FSMContext, db: Database, lang: str, prop_id: int, *, wizard: bool, notice: str,
    booking: bool,
) -> None:
    await state.clear()
    await message.answer(notice, reply_markup=main_menu_kb(lang, True))
    await send_prop_view(message, db, lang, prop_id, booking=booking)
    if wizard and not booking:
        await message.answer(t(lang, "adm_prop_created_visible"))
    elif wizard:
        builder = InlineKeyboardBuilder()
        builder.button(text=t(lang, "adm_btn_add_room"), callback_data=AdmCB(act="room_new", id=prop_id))
        await message.answer(t(lang, "adm_prop_created"), reply_markup=builder.as_markup())


async def _save_location(
    message: Message, state: FSMContext, db: Database, lang: str, settings: Settings, lat: float, lon: float
) -> None:
    data = await state.get_data()
    prop_id = data.get("id")
    if prop_id is None or await db.get_property(prop_id) is None:
        await _saved(message, state, lang, "adm_missing")
        return
    await db.update_property(prop_id, latitude=lat, longitude=lon)
    await _finish_location(
        message, state, db, lang, prop_id, wizard=bool(data.get("wizard")), notice=t(lang, "adm_location_saved"),
        booking=settings.booking_enabled,
    )


@router.message(AdminStates.location, F.location)
async def on_location(message: Message, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    await _save_location(message, state, db, lang, settings, message.location.latitude, message.location.longitude)


@router.message(AdminStates.location, F.text)
async def on_location_text(message: Message, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    coords = parse_coords(message.text)
    if coords is None:
        await message.answer(t(lang, "adm_bad_location"))
        return
    await _save_location(message, state, db, lang, settings, *coords)


@router.message(AdminStates.location)
async def on_location_other(message: Message, lang: str) -> None:
    await message.answer(t(lang, "adm_bad_location"))


@router.callback_query(AdmCB.filter(F.act == "loc_skip"))
async def on_location_skip(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    await cb.answer()
    await edit_markup(cb.message, None)
    await _finish_location(
        cb.message, state, db, lang, callback_data.id, wizard=True, notice=t(lang, "adm_location_skipped"),
        booking=settings.booking_enabled,
    )


@router.callback_query(AdmCB.filter(F.act == "loc_clear"))
async def on_location_clear(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    if await db.get_property(callback_data.id) is None:
        await _missing(cb, lang)
        return
    await db.update_property(callback_data.id, latitude=None, longitude=None)
    await cb.answer()
    await edit_markup(cb.message, None)
    await _finish_location(
        cb.message, state, db, lang, callback_data.id, wizard=False, notice=t(lang, "adm_location_cleared"),
        booking=settings.booking_enabled,
    )


# ------------------------------------------------------ new property wizard


@router.callback_query(AdmCB.filter(F.act == "prop_new"))
async def on_new_property(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await state.clear()
    await cb.answer()
    await edit_or_send(cb.message, t(lang, "adm_choose_kind"), _kinds_kb(lang, "pnew", 0, AdmCB(act="props")))


@router.callback_query(AdmCB.filter(F.act == "pnew"))
async def on_new_property_kind(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, lang: str) -> None:
    kind = callback_data.val
    if kind not in PROPERTY_KINDS:
        await _missing(cb, lang)
        return
    await cb.answer()
    await state.set_state(NewPropertyStates.name)
    await state.update_data(kind=kind)
    await edit_or_send(cb.message, f"{KIND_EMOJI[kind]} <b>{t(lang, f'kind_{kind}')}</b>")
    await cb.message.answer(t(lang, "adm_new_prop_name"), reply_markup=cancel_kb(lang))


async def _take_text(
    message: Message, state: FSMContext, lang: str, key: str, limit: int, minimum: int = 1,
    *, one_line: bool = False,
) -> bool:
    text = normalize_district(message.text) if one_line else message.text.strip()
    if not minimum <= len(text) <= limit:
        await message.answer(t(lang, "adm_too_long", len=len(text), max=limit))
        return False
    await state.update_data(**{key: text})
    return True


@router.message(NewPropertyStates.name, F.text)
async def new_prop_name(message: Message, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    if await _take_text(message, state, lang, "name", TEXT_LIMITS["name"], minimum=2):
        await state.set_state(NewPropertyStates.district)
        await message.answer(t(lang, "adm_new_prop_district"), reply_markup=await _district_kb(db, lang, settings))


@router.message(NewPropertyStates.district, F.text)
async def new_prop_district(message: Message, state: FSMContext, lang: str) -> None:
    if await _take_text(message, state, lang, "district", TEXT_LIMITS["district"], one_line=True):
        await state.set_state(NewPropertyStates.address)
        await message.answer(t(lang, "adm_new_prop_address"), reply_markup=cancel_kb(lang))


@router.message(NewPropertyStates.address, F.text)
async def new_prop_address(message: Message, state: FSMContext, lang: str) -> None:
    if await _take_text(message, state, lang, "address", TEXT_LIMITS["address"]):
        await state.set_state(NewPropertyStates.description)
        await message.answer(t(lang, "adm_new_prop_desc", max=MAX_DESCRIPTION))


@router.message(NewPropertyStates.description, F.text)
async def new_prop_description(message: Message, state: FSMContext, db: Database, lang: str) -> None:
    if not await _take_text(message, state, lang, "description", MAX_DESCRIPTION):
        return
    data = await state.get_data()
    prop_id = await db.create_property(
        kind=data["kind"], name=data["name"], district=data["district"], address=data["address"],
        description={lang: data["description"]},
    )
    await state.clear()
    await _ask_photos(message, state, lang, prop_id, wizard=True)


# -------------------------------------------------------------------- rooms


async def _rooms_view(db: Database, lang: str, currency: str, prop_id: int) -> View | None:
    prop = await db.get_property(prop_id)
    if prop is None:
        return None
    rooms = await db.list_rooms(prop_id, include_inactive=True)
    builder = InlineKeyboardBuilder()
    for room in rooms:
        builder.button(
            text=f"{'🟢' if room.is_active else '🔴'} {room_title(room, lang)} · {fmt_money(room.price, currency)}"
                 f" · 👤{room.capacity} · ×{room.quantity}",
            callback_data=AdmCB(act="room", id=room.id),
        )
    builder.button(text=t(lang, "adm_btn_add_room"), callback_data=AdmCB(act="room_new", id=prop_id))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="prop", id=prop_id))
    builder.adjust(1)
    text = t(lang, "adm_rooms_title", name=esc(prop.name))
    if not rooms:
        text += "\n\n" + t(lang, "adm_rooms_empty")
    return text, builder.as_markup()


async def _room_view(db: Database, lang: str, currency: str, room_id: int) -> View | None:
    room = await db.get_room(room_id)
    if room is None:
        return None
    text = t(
        lang, "adm_room_card",
        name=esc(room_title(room, lang)), id=room.id, status=t(lang, "adm_active" if room.is_active else "adm_inactive"),
        price=fmt_money(room.price, currency), capacity=room.capacity, quantity=room.quantity,
        name_langs=_lang_status(room.name),
    )
    builder = InlineKeyboardBuilder()
    for field in ("name", "price", "capacity", "quantity"):
        builder.button(text=t(lang, f"adm_btn_edit_{field}"), callback_data=AdmCB(act="re", id=room.id, val=field))
    builder.button(
        text=t(lang, "adm_btn_disable" if room.is_active else "adm_btn_enable"),
        callback_data=AdmCB(act="rtoggle", id=room.id),
    )
    builder.button(text=t(lang, "adm_btn_delete"), callback_data=AdmCB(act="rdel", id=room.id))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="rooms", id=room.property_id))
    builder.adjust(2)
    return text, builder.as_markup()


async def send_room_view(message: Message, db: Database, lang: str, settings: Settings, room_id: int) -> None:
    view = await _room_view(db, lang, settings.currency, room_id)
    if view is None:
        await message.answer(t(lang, "adm_missing"))
        return
    await message.answer(view[0], reply_markup=view[1])


@router.callback_query(AdmCB.filter(F.act == "rooms"))
async def on_rooms(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    await state.clear()
    view = await _rooms_view(db, lang, settings.currency, callback_data.id)
    if view is None:
        await _missing(cb, lang)
        return
    await cb.answer()
    await edit_or_send(cb.message, *view)


@router.callback_query(AdmCB.filter(F.act == "room"))
async def on_room(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    await state.clear()
    view = await _room_view(db, lang, settings.currency, callback_data.id)
    if view is None:
        await _missing(cb, lang)
        return
    await cb.answer()
    await edit_or_send(cb.message, *view)


@router.callback_query(AdmCB.filter(F.act == "re"))
async def on_room_edit(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str) -> None:
    room = await db.get_room(callback_data.id)
    if room is None:
        await _missing(cb, lang)
        return
    field = callback_data.val
    await cb.answer()
    if field == "name":
        back = AdmCB(act="room", id=room.id)
        await edit_or_send(cb.message, t(lang, "adm_choose_lang"), _lang_pick_kb(lang, "rname", room.id, back))
    elif field in NUMBER_LIMITS:
        await state.set_state(AdminStates.edit_value)
        await state.update_data(obj="room", id=room.id, field=field)
        await cb.message.answer(
            t(lang, "adm_ask_number", current=fmt_number(getattr(room, field))), reply_markup=cancel_kb(lang)
        )


@router.callback_query(AdmCB.filter(F.act == "rname"))
async def on_room_name(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str) -> None:
    room = await db.get_room(callback_data.id)
    code = callback_data.val
    if room is None or code not in LANGS:
        await _missing(cb, lang)
        return
    await cb.answer()
    await state.set_state(AdminStates.edit_value)
    await state.update_data(obj="room", id=room.id, field="name", lang=code)
    await cb.message.answer(
        t(lang, "adm_ask_text_lang", lang=LANG_TITLES[code], max=ROOM_NAME_LIMIT,
          current=esc(room.name.get(code) or "—")),
        reply_markup=cancel_kb(lang),
    )


@router.callback_query(AdmCB.filter(F.act == "rtoggle"))
async def on_room_toggle(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str, settings: Settings) -> None:
    room = await db.get_room(callback_data.id)
    if room is None:
        await _missing(cb, lang)
        return
    await db.update_room(room.id, is_active=not room.is_active)
    await cb.answer(t(lang, "adm_saved"))
    await edit_or_send(cb.message, *(await _room_view(db, lang, settings.currency, room.id)))


@router.callback_query(AdmCB.filter(F.act == "rdel"))
async def on_room_delete(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str) -> None:
    room = await db.get_room(callback_data.id)
    if room is None:
        await _missing(cb, lang)
        return
    await cb.answer()
    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "adm_btn_yes_delete"), callback_data=AdmCB(act="rdel_yes", id=room.id))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="room", id=room.id))
    builder.adjust(1)
    await edit_or_send(
        cb.message, t(lang, "adm_confirm_delete_room", name=esc(room_title(room, lang))), builder.as_markup()
    )


@router.callback_query(AdmCB.filter(F.act == "rdel_yes"))
async def on_room_delete_yes(
    cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str, settings: Settings
) -> None:
    room = await db.get_room(callback_data.id)
    if room is None:
        await _missing(cb, lang)
        return
    await db.delete_room(room.id)
    await cb.answer(t(lang, "adm_deleted"))
    await edit_or_send(cb.message, *(await _rooms_view(db, lang, settings.currency, room.property_id)))


# ---------------------------------------------------------- new room wizard


@router.callback_query(AdmCB.filter(F.act == "room_new"))
async def on_new_room(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str) -> None:
    if await db.get_property(callback_data.id) is None:
        await _missing(cb, lang)
        return
    await cb.answer()
    await state.set_state(NewRoomStates.name)
    await state.update_data(prop_id=callback_data.id)
    await cb.message.answer(t(lang, "adm_new_room_name"), reply_markup=cancel_kb(lang))


@router.message(NewRoomStates.name, F.text)
async def new_room_name(message: Message, state: FSMContext, lang: str) -> None:
    if await _take_text(message, state, lang, "name", ROOM_NAME_LIMIT, minimum=2):
        await state.set_state(NewRoomStates.capacity)
        await message.answer(t(lang, "adm_new_room_capacity"))


@router.message(NewRoomStates.capacity, F.text)
async def new_room_capacity(message: Message, state: FSMContext, lang: str, settings: Settings) -> None:
    value = parse_number(message.text, minimum=1, maximum=50)
    if value is None:
        await message.answer(t(lang, "adm_bad_value"))
        return
    await state.update_data(capacity=value)
    await state.set_state(NewRoomStates.price)
    await message.answer(t(lang, "adm_new_room_price", currency=esc(settings.currency)))


@router.message(NewRoomStates.price, F.text)
async def new_room_price(message: Message, state: FSMContext, lang: str) -> None:
    value = parse_number(message.text, minimum=0.01, maximum=100_000, integer=False)
    if value is None:
        await message.answer(t(lang, "adm_bad_value"))
        return
    await state.update_data(price=value)
    await state.set_state(NewRoomStates.quantity)
    await message.answer(t(lang, "adm_new_room_quantity"))


@router.message(NewRoomStates.quantity, F.text)
async def new_room_quantity(message: Message, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    value = parse_number(message.text, minimum=1, maximum=500)
    if value is None:
        await message.answer(t(lang, "adm_bad_value"))
        return
    data = await state.get_data()
    if await db.get_property(data["prop_id"]) is None:
        await _saved(message, state, lang, "adm_missing")
        return
    await db.create_room(
        property_id=data["prop_id"], name={lang: data["name"]}, capacity=data["capacity"],
        quantity=value, price=data["price"],
    )
    await _saved(message, state, lang, "adm_room_created")
    view = await _rooms_view(db, lang, settings.currency, data["prop_id"])
    if view:
        await message.answer(view[0], reply_markup=view[1])


# Registered last on purpose: only catches non-text messages in the text steps above.
@router.message(NewPropertyStates.name)
@router.message(NewPropertyStates.district)
@router.message(NewPropertyStates.address)
@router.message(NewPropertyStates.description)
@router.message(NewRoomStates.name)
@router.message(NewRoomStates.capacity)
@router.message(NewRoomStates.price)
@router.message(NewRoomStates.quantity)
@router.message(AdminStates.edit_value)
async def wizard_not_text(message: Message, lang: str) -> None:
    await message.answer(t(lang, "send_text_please"))
