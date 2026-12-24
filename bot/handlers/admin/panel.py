"""Admin panel: main menu, statistics, unprocessed orders and the next 7 days.

«📊 Сўровлар» (requests from the 🏨 section) lives in leads.py.
"""

from __future__ import annotations

from datetime import date, timedelta

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import AdmCB, ModCB
from bot.config import Settings
from bot.constants import STATUS_EMOJI
from bot.db import Booking, Database, Transfer
from bot.handlers.admin import moderation
from bot.i18n import plural, t
from bot.keyboards import back_kb
from bot.middlewares import IsAdmin
from bot.services import miniapp
from bot.services.houses import app_button
from bot.services.messages import edit_or_send
from bot.services.render import vehicle_label
from bot.utils import days_ago_utc, esc, fmt_date, fmt_money, now_local, split_text, today

router = Router(name="admin_panel")
router.message.filter(F.chat.type == ChatType.PRIVATE, IsAdmin())
router.callback_query.filter(IsAdmin())

DIRECTION_ICON = {"arrival": "🛬", "departure": "🛫", "city": "🗺"}


def admin_menu_kb(lang: str, pending: int, leads_today: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "adm_btn_leads", n=leads_today), callback_data=AdmCB(act="leads"))
    builder.button(text=t(lang, "adm_btn_stats"), callback_data=AdmCB(act="stats"))
    builder.button(text=t(lang, "adm_btn_pending", n=pending), callback_data=AdmCB(act="pending"))
    builder.button(text=t(lang, "adm_btn_upcoming"), callback_data=AdmCB(act="upcoming"))
    builder.button(text=t(lang, "adm_btn_props"), callback_data=AdmCB(act="props"))
    builder.button(text=t(lang, "adm_btn_prices"), callback_data=AdmCB(act="prices"))
    builder.button(text=t(lang, "adm_btn_broadcast"), callback_data=AdmCB(act="broadcast"))
    builder.button(text=t(lang, "adm_btn_panel"), callback_data=AdmCB(act="panel"))
    builder.adjust(1, 2, 2, 2, 1)
    return builder.as_markup()


async def send_admin_menu(
    message: Message, db: Database, lang: str, *, edit: bool = False, settings: Settings | None = None
) -> None:
    markup = admin_menu_kb(lang, await db.count_pending(), await db.count_leads(days_ago_utc(1)))
    if settings is not None and miniapp.app_url(settings) and message.chat.type == ChatType.PRIVATE:
        button = app_button(settings, lang, "/admin", "btn_open_admin")
        if button is not None:
            markup = InlineKeyboardMarkup(inline_keyboard=[[button], *markup.inline_keyboard])
    if edit:
        await edit_or_send(message, t(lang, "adm_title"), markup)
    else:
        await message.answer(t(lang, "adm_title"), reply_markup=markup)


@router.callback_query(AdmCB.filter(F.act == "menu"))
async def on_menu(cb: CallbackQuery, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    await state.clear()
    await cb.answer()
    await send_admin_menu(cb.message, db, lang, edit=True, settings=settings)


@router.callback_query(AdmCB.filter(F.act == "stats"))
async def on_stats(cb: CallbackQuery, db: Database, lang: str, settings: Settings) -> None:
    now = now_local()
    month_start = date(now.year, now.month, 1)
    next_month = date(now.year + (now.month == 12), now.month % 12 + 1, 1)
    bookings = await db.status_counts("bookings")
    transfers = await db.status_counts("transfers")
    text = t(
        lang, "adm_stats",
        users=await db.count_users(),
        users_today=await db.count_users(days_ago_utc(1)),
        b_total=sum(bookings.values()), b_pending=bookings.get("pending", 0),
        b_confirmed=bookings.get("confirmed", 0), b_rejected=bookings.get("rejected", 0),
        b_cancelled=bookings.get("cancelled", 0),
        t_total=sum(transfers.values()), t_pending=transfers.get("pending", 0),
        t_confirmed=transfers.get("confirmed", 0), t_rejected=transfers.get("rejected", 0),
        t_cancelled=transfers.get("cancelled", 0),
        revenue=fmt_money(await db.revenue_between(month_start, next_month), settings.currency),
    )
    await cb.answer()
    await edit_or_send(cb.message, text, back_kb(lang, AdmCB(act="menu").pack()))


@router.callback_query(AdmCB.filter(F.act == "pending"))
async def on_pending(cb: CallbackQuery, db: Database, lang: str) -> None:
    bookings = await db.list_bookings(status="pending", limit=30)
    transfers = await db.list_transfers(status="pending", limit=30)
    builder = InlineKeyboardBuilder()
    for booking in bookings:
        builder.button(
            text=f"🏨 {booking.code} · {booking.check_in:%d.%m}–{booking.check_out:%d.%m} · {booking.contact_name}",
            callback_data=ModCB(kind="b", id=booking.id, act="view", src="l"),
        )
    for transfer in transfers:
        builder.button(
            text=f"🚖 {transfer.code} · {transfer.ride_date:%d.%m} {transfer.ride_time} · {transfer.contact_name}",
            callback_data=ModCB(kind="t", id=transfer.id, act="view", src="l"),
        )
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="menu"))
    builder.adjust(1)
    text = t(lang, "adm_pending_title") if bookings or transfers else t(lang, "adm_no_pending")
    await cb.answer()
    await edit_or_send(cb.message, text, builder.as_markup())


def _booking_line(booking: Booking, label: str, lang: str) -> str:
    return (
        f"{label}: {booking.code} · {esc(booking.property_name)} · {esc(booking.contact_name)} · "
        f"{plural(lang, booking.guests, 'pl_people')} · {esc(booking.phone)} {STATUS_EMOJI[booking.status]}"
    )


def _transfer_line(transfer: Transfer, lang: str) -> str:
    route = DIRECTION_ICON.get(transfer.direction, "🚖") + (f" {transfer.airport}" if transfer.airport else "")
    return (
        f"🚖 <b>{transfer.ride_time}</b> · {transfer.code} · {route} · {vehicle_label(transfer.vehicle, lang)} · "
        f"{esc(transfer.contact_name)} · {esc(transfer.phone)} {STATUS_EMOJI[transfer.status]}"
    )


@router.callback_query(AdmCB.filter(F.act == "upcoming"))
async def on_upcoming(cb: CallbackQuery, db: Database, lang: str) -> None:
    """Who arrives, who leaves and which transfers run — day by day for a week."""
    start = today()
    end = start + timedelta(days=6)
    bookings = await db.bookings_between(start, end)
    transfers = await db.transfers_between(start, end)
    lines = [t(lang, "adm_upcoming_title")]
    for offset in range(7):
        day = start + timedelta(days=offset)
        day_lines = [_booking_line(b, t(lang, "adm_up_checkin"), lang) for b in bookings if b.check_in == day]
        day_lines += [_booking_line(b, t(lang, "adm_up_checkout"), lang) for b in bookings if b.check_out == day]
        day_lines += [_transfer_line(tr, lang) for tr in transfers if tr.ride_date == day]
        if day_lines:
            lines.append(f"\n<b>📆 {fmt_date(day, lang)}</b>")
            lines.extend(day_lines)
    if len(lines) == 1:
        lines.append("\n" + t(lang, "adm_upcoming_empty"))

    await cb.answer()
    back = back_kb(lang, AdmCB(act="menu").pack())
    chunks = split_text("\n".join(lines))
    if len(chunks) == 1:
        await edit_or_send(cb.message, chunks[0], back)
        return
    for chunk in chunks[:-1]:
        await cb.message.answer(chunk)
    await cb.message.answer(chunks[-1], reply_markup=back)


@router.message(Command("b", "t"))
async def cmd_lookup(message: Message, command: CommandObject, db: Database, lang: str, settings: Settings) -> None:
    """/b 12 — show booking B-12, /t 5 — show transfer T-5."""
    raw = (command.args or "").strip().upper().lstrip("#")
    raw = raw.removeprefix("B-").removeprefix("T-")
    if not raw.isdigit():
        await message.answer(t(lang, "adm_lookup_usage"))
        return
    await moderation.send_order(message, db, lang, settings, command.command.lower(), int(raw))
