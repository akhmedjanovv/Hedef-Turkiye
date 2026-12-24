"""Admin: confirm / decline / cancel orders (works in the admin group and in private chats)."""

from __future__ import annotations

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.callbacks import ModCB, ReqCB
from bot.config import Settings
from bot.constants import ACTIVE_STATUSES
from bot.db import Booking, Database
from bot.i18n import t
from bot.keyboards import moderation_kb
from bot.services import houses
from bot.services.messages import edit_or_send
from bot.services.notify import notify_status_change
from bot.services.render import Order, admin_order_text, status_label
from bot.utils import esc, fmt_date, today

router = Router(name="admin_moderation")

# act → (new status, statuses it may be applied to)
ACTIONS = {
    "ok": ("confirmed", ("pending",)),
    "no": ("rejected", ("pending",)),
    "cancel": ("cancelled", ACTIVE_STATUSES),
}


async def load_order(db: Database, kind: str, order_id: int) -> Order | None:
    if kind == "b":
        return await db.get_booking(order_id)
    if kind == "t":
        return await db.get_transfer(order_id)
    return None


async def send_order(message: Message, db: Database, lang: str, settings: Settings, kind: str, order_id: int) -> None:
    order = await load_order(db, kind, order_id)
    if order is None:
        await message.answer(t(lang, "adm_not_found"))
        return
    await message.answer(
        admin_order_text(order, lang, settings.currency), reply_markup=moderation_kb(lang, kind, order.id, order.status, order=order),
    )


@router.callback_query(ModCB.filter())
async def on_moderate(
    cb: CallbackQuery, callback_data: ModCB, db: Database, bot: Bot, lang: str, settings: Settings, is_admin: bool
) -> None:
    if not is_admin:
        await cb.answer(t(lang, "not_admin", id=cb.from_user.id), show_alert=True)
        return
    # In the shared admin group, keep texts in the bot's default language.
    view_lang = lang if cb.message.chat.type == ChatType.PRIVATE else settings.default_lang
    kind, from_list = callback_data.kind, callback_data.src == "l"
    order = await load_order(db, kind, callback_data.id)
    if order is None:
        await cb.answer(t(lang, "adm_not_found"), show_alert=True)
        return

    if callback_data.act == "view":
        await cb.answer()
        await edit_or_send(
            cb.message, admin_order_text(order, view_lang, settings.currency),
            moderation_kb(view_lang, kind, order.id, order.status, from_list=from_list, order=order),
        )
        return

    if isinstance(order, Booking) and order.room_is_unit:
        await _house_action(cb, callback_data, order, db, bot, lang, view_lang, settings)
        return

    action = ACTIONS.get(callback_data.act)
    if action is None:
        await cb.answer()
        return
    new_status, allowed_from = action
    setter = db.set_booking_status if kind == "b" else db.set_transfer_status
    changed = await setter(order.id, new_status, allowed_from)
    order = await load_order(db, kind, order.id)

    text = admin_order_text(order, view_lang, settings.currency)
    if changed:
        await cb.answer(t(lang, "adm_done"))
        text += "\n" + t(view_lang, "adm_processed", status=status_label(order, view_lang),
                         admin=esc(cb.from_user.full_name))
        await notify_status_change(bot, db, settings, order)
    else:
        await cb.answer(t(lang, "adm_already", status=status_label(order, lang)), show_alert=True)
    await edit_or_send(
        cb.message, text, moderation_kb(view_lang, kind, order.id, order.status, from_list=from_list, order=order)
    )


# Buttons → actions of a whole-house stay (see services/houses.py).
_HOUSE_ACTS = {"ok": "confirm", "no": "reject", "cancel": "cancel", "in": "arrived", "outok": "left"}
_ACTION_NOTES = {"confirm": "act_confirmed", "reject": "act_rejected", "cancel": "act_cancelled",
                 "arrived": "act_arrived", "left": "act_left"}


async def _house_action(
    cb: CallbackQuery, callback_data: ModCB, booking: Booking, db: Database, bot: Bot, lang: str, view_lang: str,
    settings: Settings,
) -> None:
    from_list = callback_data.src == "l"
    if callback_data.act == "out" and today() < booking.check_out and booking.status == "confirmed":
        # Leaving before the last day frees the remaining nights — ask first.
        await cb.answer()
        markup = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=t(view_lang, "adm_btn_left_yes"), callback_data=ModCB(
                kind="b", id=booking.id, act="outok", src=callback_data.src).pack()),
            InlineKeyboardButton(text=t(view_lang, "btn_back"), callback_data=ModCB(
                kind="b", id=booking.id, act="view", src=callback_data.src).pack()),
        ]])
        text = admin_order_text(booking, view_lang, settings.currency) + "\n\n" + t(
            view_lang, "adm_left_early", date=fmt_date(booking.check_out, view_lang)
        )
        await edit_or_send(cb.message, text, markup)
        return
    action = _HOUSE_ACTS.get("outok" if callback_data.act == "out" else callback_data.act)
    if action is None:
        await cb.answer()
        return
    try:
        booking = await houses.apply_action(
            db, bot, settings, booking, action, admin_name=cb.from_user.full_name,
            skip_message=(cb.message.chat.id, cb.message.message_id),
        )
    except houses.StayError as error:
        await cb.answer(_stay_error(error, lang, booking), show_alert=True)
        booking = await db.get_booking(booking.id) or booking
        changed = False
    else:
        await cb.answer(t(lang, "adm_done"))
        changed = True
    text = admin_order_text(booking, view_lang, settings.currency)
    if changed:
        text += "\n" + t(view_lang, "adm_processed", status=t(view_lang, _ACTION_NOTES[action]),
                         admin=esc(cb.from_user.full_name))
    await edit_or_send(
        cb.message, text, moderation_kb(view_lang, "b", booking.id, booking.status, from_list=from_list, order=booking)
    )


def _stay_error(error: houses.StayError, lang: str, booking: Booking) -> str:
    if error.code == "already":
        return t(lang, "adm_already", status=status_label(booking, lang))
    if error.code == "too_early":
        return t(lang, "adm_too_early", date=fmt_date(booking.check_in, lang))
    return t(lang, f"err_{error.code}")


@router.callback_query(ReqCB.filter())
async def on_request(
    cb: CallbackQuery, callback_data: ReqCB, db: Database, bot: Bot, lang: str, settings: Settings, is_admin: bool
) -> None:
    """✅ / 🚫 under a client's request for an apartment."""
    if not is_admin:
        await cb.answer(t(lang, "not_admin", id=cb.from_user.id), show_alert=True)
        return
    view_lang = lang if cb.message.chat.type == ChatType.PRIVATE else settings.default_lang
    lead = await db.get_lead(callback_data.id)
    if lead is None or lead.property_id is None:
        await cb.answer(t(lang, "adm_not_found"), show_alert=True)
        return
    action = {"ok": "confirm", "no": "reject"}.get(callback_data.act)
    if action is None:
        await cb.answer()
        return
    try:
        lead = await houses.apply_request_action(
            db, bot, settings, lead, action, admin_name=cb.from_user.full_name,
            skip_message=(cb.message.chat.id, cb.message.message_id),
        )
    except houses.StayError:
        await cb.answer(t(lang, "adm_already", status=t(lang, f"rq_{lead.status}")), show_alert=True)
        lead = await db.get_lead(lead.id) or lead
        changed = False
    else:
        await cb.answer(t(lang, "adm_done"))
        changed = True
    prop = await db.get_property(lead.property_id) if lead.property_id else None
    text = houses.request_text(lead, prop, view_lang, settings)
    if changed:
        text += "\n" + t(view_lang, "adm_processed", status=t(view_lang, f"act_{lead.status}"),
                         admin=esc(cb.from_user.full_name))
    await edit_or_send(cb.message, text, houses.request_kb(view_lang, lead))
