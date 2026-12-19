"""💬 Chat with a manager through the bot.

Client messages are forwarded to the admin chat(s). An admin answers simply by
replying ("Reply") to the forwarded message — the bot copies the answer back.
Each new request comes with «🙋 Мен жавоб бераман», and its message then shows
which admin took or answered it (see services/tickets.py).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import date
from functools import partial
from typing import Any
from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReactionTypeEmoji
from aiogram.types import User as TgUser

from bot.callbacks import SupportCB, TicketCB
from bot.config import Settings
from bot.constants import AUDIENCE_EMOJI, KIND_EMOJI, PRICE_REQUEST_COOLDOWN
from bot.db import Database, Property
from bot.i18n import normalize_lang, t
from bot.keyboards import support_kb
from bot.services.catalog import kind_title
from bot.services.messages import edit_or_send
from bot.services.notify import admin_lang, admin_targets, deliver, group_moved
from bot.services.render import client_line, stay_dates
from bot.services.tickets import busy_alert, refresh_ticket, take_kb
from bot.states import SupportStates
from bot.utils import esc, truncate

logger = logging.getLogger(__name__)

router = Router(name="support")
router.message.filter(F.chat.type == ChatType.PRIVATE)

# The admin side, registered before everything else so admin replies are never taken for
# other input: «Reply» answers, «🙋 Мен жавоб бераман» and the admin group's new ID.
reply_router = Router(name="support_reply")

# (client id, what was asked) → when admins were last told about it, and the request's ticket.
_recent_requests: dict[tuple[int, str], tuple[float, int]] = {}
# How much of the client's own «✍️ Бошқа» text goes into the ready-made message to the admin.
DRAFT_NOTE_LIMIT = 80


def reset_recent_requests() -> None:
    _recent_requests.clear()


@router.callback_query(SupportCB.filter(F.act == "start"))
async def start_support(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await state.set_state(SupportStates.chatting)
    await state.update_data(header_sent=False)
    await cb.message.answer(t(lang, "support_intro"), reply_markup=support_kb(lang))


def _recent_ticket(client_id: int, topic: str) -> int | None:
    """The same request the client sent a few minutes ago (e.g. a double tap), if any."""
    recent = _recent_requests.get((client_id, topic))
    if recent is None or time.monotonic() - recent[0] >= PRICE_REQUEST_COOLDOWN:
        return None
    return recent[1]


async def _notify_admins(
    db: Database, settings: Settings, bot: Bot, client_id: int, render: Callable[[str], str],
    lead_id: int | None = None,
) -> int | None:
    """Send a client's request to the admins, with «🙋 Мен жавоб бераман» under it.

    The admin answers by replying to it. Returns the request's ticket if at least one admin got it.
    """
    ticket_id = await db.create_ticket(client_id, lead_id)
    delivered = False
    for chat_id in await admin_targets(db, settings):
        lang = await admin_lang(db, settings, chat_id)
        text = render(lang)
        send = partial(bot.send_message, text=text, reply_markup=take_kb(lang, ticket_id))
        try:
            target, sent = await deliver(bot, db, settings, chat_id, send)
        except TelegramAPIError as error:
            logger.warning("Cannot send a client request to %s: %s", chat_id, error)
            continue
        await db.add_support_link(target, sent.message_id, client_id, ticket_id, header=text)
        delivered = True
    return ticket_id if delivered else None


async def _open_chat(state: FSMContext, ticket_id: int) -> None:
    """Whatever the client writes next goes to the same admins, without a second header."""
    await state.set_state(SupportStates.chatting)
    await state.update_data(header_sent=True, ticket_id=ticket_id)


def write_admin_kb(lang: str, settings: Settings, draft: str | None = None) -> InlineKeyboardMarkup | None:
    """«✍️ Админга ёзиш»: opens the admin's own Telegram chat (CONTACT_TELEGRAM), if it is set.

    ``draft`` is typed into the client's message field there (t.me/<username>?text=…),
    so the client only presses «send». Apps that don't support it just open the chat.
    """
    if not settings.telegram_url:
        return None
    url = settings.telegram_url + (f"?text={quote(draft, safe='')}" if draft else "")
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_write_admin"), url=url)]])


def lead_draft(
    lang: str, kind: str, district: str, audience: str, note: str | None = None,
    check_in: date | None = None, check_out: date | None = None,
) -> str:
    """The client's ready-made message to the admin: «…сўров қолдирдим: Квартира (6–12 ой), Fatih тумани, ким учун: Оила.»"""
    if note:  # «✍️ Бошқа»: the client's own words say who it is for
        who = truncate(note, DRAFT_NOTE_LIMIT)
    else:
        who = t(lang, f"aud_{audience}").removeprefix(AUDIENCE_EMOJI.get(audience, "")).strip()
    dates = ""
    if check_in and check_out:  # hostels: «, 20.12.2026 дан 25.12.2026 гача»
        dates = t(lang, "lead_draft_dates", check_in=f"{check_in:%d.%m.%Y}", check_out=f"{check_out:%d.%m.%Y}")
    return t(lang, "lead_draft", kind=t(lang, f"kinds_{kind}"), district=district, audience=who, dates=dates)


def audience_line(audience: str | None, lang: str, note: str | None = None) -> str:
    """'🎓 Студент' or '✍️ Бошқа: «2 нафар ишчи»' on its own line, or nothing."""
    if not audience:
        return ""
    label = t(lang, f"aud_{audience}")
    return f"{label}: «{esc(note)}»\n" if note else f"{label}\n"


def dates_line(check_in: date | None, check_out: date | None, lang: str) -> str:
    """The days of a hostel request on their own line, or nothing."""
    text = stay_dates(check_in, check_out, lang)
    return f"{text}\n" if text else ""


async def send_lead(
    message: Message, state: FSMContext, lang: str, db: Database, settings: Settings, bot: Bot,
    client: TgUser, kind: str, district: str, audience: str, note: str | None = None, *,
    check_in: date | None = None, check_out: date | None = None, edit: bool = False,
) -> None:
    """The client chose the kind, the district, who the place is for (and for hostels, the days): tell the admins.

    The request is saved for «📊 Сўровлар» in the admin panel. The client gets a confirmation
    with «✍️ Админга ёзиш» and can keep writing here — the messages go to the admins.
    """
    topic = f"lead:{kind}:{district.casefold()}:{audience}:{note or ''}:{check_in}:{check_out}"
    ticket_id = _recent_ticket(client.id, topic)
    if ticket_id is None:
        lead_id = await db.create_lead(client.id, kind, district, audience, note, check_in, check_out)

        def render(admin_language: str) -> str:
            return t(
                admin_language, "adm_lead",
                id=lead_id, kind=kind_title(kind, admin_language), district=esc(district or "—"),
                audience=audience_line(audience, admin_language, note),
                dates=dates_line(check_in, check_out, admin_language),
                client=client_line(client.id, client.full_name, client.username, admin_language),
            )

        ticket_id = await _notify_admins(db, settings, bot, client.id, render, lead_id)
        if ticket_id is not None:
            _recent_requests[(client.id, topic)] = (time.monotonic(), ticket_id)
    if ticket_id is None:  # still saved: the admins see it in «📊 Сўровлар»
        await message.answer(t(lang, "support_unavailable"))
        return
    await _open_chat(state, ticket_id)
    markup = write_admin_kb(lang, settings, lead_draft(lang, kind, district, audience, note, check_in, check_out))
    text = t(
        lang, "lead_sent",
        kind=kind_title(kind, lang), district=esc(district), audience=audience_line(audience, lang, note),
        dates=dates_line(check_in, check_out, lang), hint=t(lang, "lead_hint_button" if markup else "lead_hint"),
    )
    if edit:
        await edit_or_send(message, text, markup)
    else:
        await message.answer(text, reply_markup=markup)


async def request_price(
    message: Message, state: FSMContext, lang: str, db: Database, settings: Settings, bot: Bot,
    prop: Property, client: TgUser, audience: str | None = None, note: str | None = None,
) -> None:
    """«💰 Нархини билиш» on a property card (cards from before the request flow)."""
    def render(admin_language: str) -> str:
        return t(
            admin_language, "adm_price_request",
            emoji=KIND_EMOJI.get(prop.kind, "🏠"), name=esc(prop.name), district=esc(prop.district or "—"),
            audience=audience_line(audience, admin_language, note),
            client=client_line(client.id, client.full_name, client.username, admin_language),
        )

    topic = f"price:{prop.id}:{audience}"
    ticket_id = _recent_ticket(client.id, topic)
    if ticket_id is None:
        ticket_id = await _notify_admins(db, settings, bot, client.id, render)
        if ticket_id is not None:
            _recent_requests[(client.id, topic)] = (time.monotonic(), ticket_id)
    if ticket_id is None:
        await message.answer(t(lang, "support_unavailable"))
        return
    await _open_chat(state, ticket_id)
    await message.answer(t(lang, "price_request_sent", name=esc(prop.name)), reply_markup=support_kb(lang))


@router.message(SupportStates.chatting)
async def forward_to_admins(
    message: Message, state: FSMContext, lang: str, db: Database, settings: Settings, bot: Bot
) -> None:
    data = await state.get_data()
    first_message = not data.get("header_sent")
    client = message.from_user
    # A new conversation is a new request; later messages belong to the one already open.
    ticket_id = await db.create_ticket(client.id) if first_message else data.get("ticket_id")
    delivered = False
    for chat_id in await admin_targets(db, settings):
        target = chat_id
        try:
            if first_message:
                header_lang = await admin_lang(db, settings, chat_id)
                header = t(header_lang, "support_header",
                           client=client_line(client.id, client.full_name, client.username, header_lang))
                send = partial(bot.send_message, text=header, reply_markup=take_kb(header_lang, ticket_id))
                target, sent = await deliver(bot, db, settings, chat_id, send)
                await db.add_support_link(target, sent.message_id, client.id, ticket_id, header=header)
            target, forwarded = await deliver(bot, db, settings, target, message.forward)
            await db.add_support_link(target, forwarded.message_id, client.id, ticket_id)
            delivered = True
        except TelegramAPIError as error:
            logger.warning("Cannot forward a client message to %s: %s", target, error)

    if not delivered:
        await message.answer(t(lang, "support_unavailable"))
        return
    if first_message:
        await state.update_data(header_sent=True, ticket_id=ticket_id)
        await message.answer(t(lang, "support_sent"))
    else:
        try:
            await message.react([ReactionTypeEmoji(emoji="👍")])
        except TelegramAPIError:
            pass


async def _support_target(message: Message, db: Database) -> dict[str, Any] | bool:
    """Filter: a reply to a client's request or message in an admin chat."""
    reply = message.reply_to_message
    if reply is None:
        return False
    link = await db.get_support_link(message.chat.id, reply.message_id)
    if link is None:
        return False
    user_id, ticket_id = link
    return {"support_user_id": user_id, "ticket_id": ticket_id}


@reply_router.message(_support_target)
async def admin_reply(
    message: Message, support_user_id: int, ticket_id: int | None, db: Database, bot: Bot, settings: Settings,
    lang: str, is_admin: bool,
) -> None:
    if not is_admin:  # a member of the admin group who is not in ADMIN_IDS: say why nothing happens
        if message.sender_chat is not None:  # written «anonymously» as the group: the bot can't tell who
            await message.reply(t(lang, "support_anonymous"))
        else:
            await message.reply(t(lang, "support_not_admin", id=message.from_user.id))
        return
    client = await db.get_user(support_user_id)
    client_lang = normalize_lang(client.lang if client else None)
    try:
        await bot.send_message(support_user_id, t(client_lang, "support_reply_header"))
        await message.copy_to(support_user_id)
    except TelegramForbiddenError:
        await db.set_user_active(support_user_id, False)
        await message.reply(t(lang, "support_reply_failed"))
        return
    except TelegramAPIError as error:
        logger.warning("Cannot deliver an admin reply to %s: %s", support_user_id, error)
        await message.reply(t(lang, "support_reply_failed"))
        return
    await message.reply(t(lang, "support_reply_sent"))
    # The first answer marks the request «✅ Жавоб берди: <admin>» for every admin.
    if ticket_id is not None and await db.answer_ticket(ticket_id, message.from_user.id, message.from_user.full_name):
        await refresh_ticket(bot, db, settings, await db.get_ticket(ticket_id))


@reply_router.callback_query(TicketCB.filter())
async def take_request(
    cb: CallbackQuery, callback_data: TicketCB, db: Database, bot: Bot, settings: Settings, lang: str, is_admin: bool
) -> None:
    """«🙋 Мен жавоб бераман»: the other admins see who is answering the client."""
    if not is_admin:
        await cb.answer(t(lang, "not_admin", id=cb.from_user.id), show_alert=True)
        return
    ticket = await db.get_ticket(callback_data.id)
    if ticket is None:
        await cb.answer(t(lang, "expired"), show_alert=True)
        return
    took = await db.take_ticket(ticket.id, cb.from_user.id, cb.from_user.full_name)
    ticket = await db.get_ticket(ticket.id)
    if took:
        await cb.answer(t(lang, "ticket_took"))
    elif ticket.taken_by == cb.from_user.id and ticket.answered_by is None:
        await cb.answer()  # pressed twice
    else:
        await cb.answer(busy_alert(ticket, lang), show_alert=True)
    await refresh_ticket(bot, db, settings, ticket)


@reply_router.message(F.migrate_to_chat_id)
async def admin_group_upgraded(message: Message, bot: Bot, db: Database, settings: Settings) -> None:
    """The old group's last message: Telegram made it a supergroup with a new ID."""
    await group_moved(bot, db, settings, message.chat.id, message.migrate_to_chat_id)


@reply_router.message(F.migrate_from_chat_id)
async def admin_supergroup_created(message: Message, bot: Bot, db: Database, settings: Settings) -> None:
    """The new supergroup's first message."""
    await group_moved(bot, db, settings, message.migrate_from_chat_id, message.chat.id)
