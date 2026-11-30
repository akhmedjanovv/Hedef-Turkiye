"""📋 My orders: list of the client's bookings and transfers, details and cancellation."""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import OrderCB
from bot.config import Settings
from bot.constants import ACTIVE_STATUSES, STATUS_EMOJI
from bot.db import Booking, Database
from bot.i18n import t
from bot.services.messages import edit_or_send
from bot.services.notify import notify_client_cancelled
from bot.services.render import Order, display_status, order_details, status_label
from bot.utils import today

router = Router(name="orders")

MAX_ORDERS = 15


def _kind(order: Order) -> str:
    return "b" if isinstance(order, Booking) else "t"


def _button_text(order: Order) -> str:
    emoji = STATUS_EMOJI.get(display_status(order), "")
    if isinstance(order, Booking):
        return f"{emoji} 🏨 {order.code} · {order.check_in:%d.%m}–{order.check_out:%d.%m} · {order.property_name}"
    return f"{emoji} 🚖 {order.code} · {order.ride_date:%d.%m} {order.ride_time}"


async def _list_view(db: Database, lang: str, user_id: int) -> tuple[str, InlineKeyboardMarkup | None]:
    bookings = await db.list_bookings(user_id=user_id, limit=MAX_ORDERS)
    transfers = await db.list_transfers(user_id=user_id, limit=MAX_ORDERS)
    orders: list[Order] = [*bookings, *transfers]
    if not orders:
        return t(lang, "orders_empty"), None
    orders.sort(key=lambda order: (order.created_at, order.id), reverse=True)
    builder = InlineKeyboardBuilder()
    for order in orders[:MAX_ORDERS]:
        builder.button(text=_button_text(order), callback_data=OrderCB(act="view", kind=_kind(order), id=order.id))
    builder.adjust(1)
    return t(lang, "orders_title"), builder.as_markup()


async def send_orders(message: Message, db: Database, lang: str, user_id: int) -> None:
    text, markup = await _list_view(db, lang, user_id)
    await message.answer(text, reply_markup=markup)


async def _load(db: Database, kind: str, order_id: int, user_id: int) -> Order | None:
    order = await (db.get_booking(order_id) if kind == "b" else db.get_transfer(order_id))
    return order if order is not None and order.user_id == user_id else None


def _can_cancel(order: Order) -> bool:
    start = order.check_in if isinstance(order, Booking) else order.ride_date
    return order.status in ACTIVE_STATUSES and start >= today()


def _details_view(order: Order, lang: str, currency: str) -> tuple[str, InlineKeyboardMarkup]:
    title_key = "order_booking_title" if isinstance(order, Booking) else "order_transfer_title"
    text = (
        f"{t(lang, title_key, code=order.code)}\n\n{order_details(order, lang, currency)}\n\n"
        f"{t(lang, 'lbl_status')}: <b>{status_label(order, lang)}</b>"
    )
    builder = InlineKeyboardBuilder()
    if _can_cancel(order):
        builder.button(text=t(lang, "order_cancel_btn"), callback_data=OrderCB(act="cancel", kind=_kind(order), id=order.id))
    builder.button(text=t(lang, "btn_back"), callback_data=OrderCB(act="list", kind="-", id=0))
    builder.adjust(1)
    return text, builder.as_markup()


@router.callback_query(OrderCB.filter(F.act == "list"))
async def on_list(cb: CallbackQuery, db: Database, lang: str) -> None:
    await cb.answer()
    text, markup = await _list_view(db, lang, cb.from_user.id)
    await edit_or_send(cb.message, text, markup)


@router.callback_query(OrderCB.filter(F.act == "view"))
async def on_view(cb: CallbackQuery, callback_data: OrderCB, db: Database, lang: str, settings: Settings) -> None:
    order = await _load(db, callback_data.kind, callback_data.id, cb.from_user.id)
    if order is None:
        await cb.answer(t(lang, "adm_not_found"), show_alert=True)
        return
    await cb.answer()
    await edit_or_send(cb.message, *_details_view(order, lang, settings.currency))


@router.callback_query(OrderCB.filter(F.act == "cancel"))
async def on_cancel(cb: CallbackQuery, callback_data: OrderCB, db: Database, lang: str) -> None:
    order = await _load(db, callback_data.kind, callback_data.id, cb.from_user.id)
    if order is None or not _can_cancel(order):
        await cb.answer(t(lang, "order_cannot_cancel"), show_alert=True)
        return
    await cb.answer()
    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "btn_yes_cancel"), callback_data=OrderCB(act="cancel_yes", kind=callback_data.kind, id=order.id))
    builder.button(text=t(lang, "btn_no"), callback_data=OrderCB(act="view", kind=callback_data.kind, id=order.id))
    builder.adjust(1)
    await edit_or_send(cb.message, t(lang, "order_cancel_confirm", code=order.code), builder.as_markup())


@router.callback_query(OrderCB.filter(F.act == "cancel_yes"))
async def on_cancel_yes(
    cb: CallbackQuery, callback_data: OrderCB, db: Database, lang: str, settings: Settings, bot: Bot
) -> None:
    order = await _load(db, callback_data.kind, callback_data.id, cb.from_user.id)
    if order is None or not _can_cancel(order):
        await cb.answer(t(lang, "order_cannot_cancel"), show_alert=True)
        return
    setter = db.set_booking_status if isinstance(order, Booking) else db.set_transfer_status
    if not await setter(order.id, "cancelled", ACTIVE_STATUSES):
        await cb.answer(t(lang, "order_cannot_cancel"), show_alert=True)
        return
    await cb.answer(t(lang, "order_cancelled"))
    order = await _load(db, callback_data.kind, callback_data.id, cb.from_user.id)
    await edit_or_send(cb.message, *_details_view(order, lang, settings.currency))
    await notify_client_cancelled(bot, db, settings, order)
