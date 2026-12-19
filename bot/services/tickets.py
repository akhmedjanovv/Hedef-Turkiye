"""Who of the admins took or answered a client's request.

Every request (a lead, a price question, a new chat with a manager) reaches the admin
chat with «🙋 Мен жавоб бераман» under it. Pressing it, or answering the client with
«Reply», adds a line to that message — «🙋 Жавобгар: Ali · 14:32» or
«✅ Жавоб берди: Ali · 14:35» — on every copy, so all admins see who is on it.
"""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.callbacks import TicketCB
from bot.config import Settings
from bot.db import Database, Ticket
from bot.i18n import t
from bot.services.notify import admin_lang
from bot.utils import db_time_local, esc, today

logger = logging.getLogger(__name__)


def take_kb(lang: str, ticket_id: int) -> InlineKeyboardMarkup:
    button = InlineKeyboardButton(text=t(lang, "ticket_btn_take"), callback_data=TicketCB(id=ticket_id).pack())
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def ticket_markup(lang: str, ticket: Ticket) -> InlineKeyboardMarkup | None:
    """The button stays until someone takes or answers the request."""
    if ticket.taken_by is None and ticket.answered_by is None:
        return take_kb(lang, ticket.id)
    return None


def short_time(raw: str | None) -> str:
    """'14:32' today, '18.12 14:32' on other days (Istanbul time)."""
    moment = db_time_local(raw or "")
    if moment is None:
        return ""
    return f"{moment:%H:%M}" if moment.date() == today() else f"{moment:%d.%m %H:%M}"


def ticket_status(ticket: Ticket, lang: str) -> str:
    """«✅ Жавоб берди: Ali · 14:35», «🙋 Жавобгар: Ali · 14:32» or nothing yet."""
    if ticket.answered_by is not None:
        return t(lang, "ticket_answered", admin=esc(ticket.answered_name), time=short_time(ticket.answered_at))
    if ticket.taken_by is not None:
        return t(lang, "ticket_taken", admin=esc(ticket.taken_name), time=short_time(ticket.taken_at))
    return ""


def busy_alert(ticket: Ticket, lang: str) -> str:
    """Why «🙋 Мен жавоб бераман» did nothing: someone else was first."""
    if ticket.answered_by is not None:
        return t(lang, "ticket_answered_alert", admin=ticket.answered_name, time=short_time(ticket.answered_at))
    return t(lang, "ticket_taken_alert", admin=ticket.taken_name, time=short_time(ticket.taken_at))


async def refresh_ticket(bot: Bot, db: Database, settings: Settings, ticket: Ticket) -> None:
    """Show the request's status on its message in every admin chat."""
    for chat_id, message_id, header in await db.ticket_headers(ticket.id):
        lang = await admin_lang(db, settings, chat_id)
        status = ticket_status(ticket, lang)
        try:
            await bot.edit_message_text(
                f"{header}\n\n{status}" if status else header,
                chat_id=chat_id, message_id=message_id, reply_markup=ticket_markup(lang, ticket),
            )
        except TelegramAPIError as error:  # deleted by an admin, or already shows this
            logger.info("Cannot update request message %s in %s: %s", message_id, chat_id, error)
