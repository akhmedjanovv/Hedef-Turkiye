"""💬 Chat with a manager through the bot.

Client messages are forwarded to the admin chat(s). An admin answers simply by
replying ("Reply") to the forwarded message — the bot copies the answer back.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReactionTypeEmoji
from aiogram.types import User as TgUser

from bot.callbacks import SupportCB
from bot.config import Settings
from bot.constants import AUDIENCE_EMOJI, KIND_EMOJI, PRICE_REQUEST_COOLDOWN
from bot.db import Database, Property
from bot.i18n import normalize_lang, t
from bot.keyboards import support_kb
from bot.services.catalog import kind_title
from bot.services.messages import edit_or_send
from bot.services.notify import admin_lang
from bot.services.render import client_line
from bot.states import SupportStates
from bot.utils import esc, truncate

logger = logging.getLogger(__name__)

router = Router(name="support")
router.message.filter(F.chat.type == ChatType.PRIVATE)

# Registered before everything else so admin replies are never taken for other input.
reply_router = Router(name="support_reply")

# (client id, what was asked) → when admins were last told about it.
_recent_requests: dict[tuple[int, str], float] = {}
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


def _is_repeat(client_id: int, topic: str) -> bool:
    """The client already sent the same request a few minutes ago (e.g. a double tap)."""
    asked_at = _recent_requests.get((client_id, topic))
    return asked_at is not None and time.monotonic() - asked_at < PRICE_REQUEST_COOLDOWN


async def _notify_admins(
    db: Database, settings: Settings, bot: Bot, client_id: int, render: Callable[[str], str]
) -> bool:
    """Send a client's request to the admins. The admin answers by replying to it.

    Returns True if at least one admin got it.
    """
    delivered = False
    for chat_id in settings.notification_targets():
        text = render(await admin_lang(db, settings, chat_id))
        try:
            sent = await bot.send_message(chat_id, text)
        except TelegramAPIError as error:
            logger.warning("Cannot send a client request to %s: %s", chat_id, error)
            continue
        await db.add_support_link(chat_id, sent.message_id, client_id)
        delivered = True
    return delivered


async def _open_chat(state: FSMContext) -> None:
    """Whatever the client writes next goes to the same admins, without a second header."""
    await state.set_state(SupportStates.chatting)
    await state.update_data(header_sent=True)


def write_admin_kb(lang: str, settings: Settings, draft: str | None = None) -> InlineKeyboardMarkup | None:
    """«✍️ Админга ёзиш»: opens the admin's own Telegram chat (CONTACT_TELEGRAM), if it is set.

    ``draft`` is typed into the client's message field there (t.me/<username>?text=…),
    so the client only presses «send». Apps that don't support it just open the chat.
    """
    if not settings.telegram_url:
        return None
    url = settings.telegram_url + (f"?text={quote(draft, safe='')}" if draft else "")
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_write_admin"), url=url)]])


def lead_draft(lang: str, kind: str, district: str, audience: str, note: str | None = None) -> str:
    """The client's ready-made message to the admin: «…сўров қолдирдим: Квартира (6–12 ой), Fatih тумани, ким учун: Оила.»"""
    if note:  # «✍️ Бошқа»: the client's own words say who it is for
        who = truncate(note, DRAFT_NOTE_LIMIT)
    else:
        who = t(lang, f"aud_{audience}").removeprefix(AUDIENCE_EMOJI.get(audience, "")).strip()
    return t(lang, "lead_draft", kind=t(lang, f"kinds_{kind}"), district=district, audience=who)


def _audience_line(audience: str | None, lang: str, note: str | None = None) -> str:
    """'🎓 Студент' or '✍️ Бошқа: «2 нафар ишчи»' on its own line, or nothing."""
    if not audience:
        return ""
    label = t(lang, f"aud_{audience}")
    return f"{label}: «{esc(note)}»\n" if note else f"{label}\n"


async def send_lead(
    message: Message, state: FSMContext, lang: str, db: Database, settings: Settings, bot: Bot,
    client: TgUser, kind: str, district: str, audience: str, note: str | None = None, *, edit: bool = False,
) -> None:
    """The client chose the kind, the district and who the place is for: tell the admins right away.

    The request is saved for «📊 Сўровлар» in the admin panel. The client gets a confirmation
    with «✍️ Админга ёзиш» and can keep writing here — the messages go to the admins.
    """
    topic = f"lead:{kind}:{district.casefold()}:{audience}:{note or ''}"
    delivered = _is_repeat(client.id, topic)
    if not delivered:
        lead_id = await db.create_lead(client.id, kind, district, audience, note)

        def render(admin_language: str) -> str:
            return t(
                admin_language, "adm_lead",
                id=lead_id, kind=kind_title(kind, admin_language), district=esc(district or "—"),
                audience=_audience_line(audience, admin_language, note),
                client=client_line(client.id, client.full_name, client.username, admin_language),
            )

        delivered = await _notify_admins(db, settings, bot, client.id, render)
        if delivered:
            _recent_requests[(client.id, topic)] = time.monotonic()
    if not delivered:  # still saved: the admins see it in «📊 Сўровлар»
        await message.answer(t(lang, "support_unavailable"))
        return
    await _open_chat(state)
    markup = write_admin_kb(lang, settings, lead_draft(lang, kind, district, audience, note))
    text = t(
        lang, "lead_sent",
        kind=kind_title(kind, lang), district=esc(district), audience=_audience_line(audience, lang, note),
        hint=t(lang, "lead_hint_button" if markup else "lead_hint"),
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
            audience=_audience_line(audience, admin_language, note),
            client=client_line(client.id, client.full_name, client.username, admin_language),
        )

    topic = f"price:{prop.id}:{audience}"
    delivered = _is_repeat(client.id, topic)
    if not delivered:
        delivered = await _notify_admins(db, settings, bot, client.id, render)
        if delivered:
            _recent_requests[(client.id, topic)] = time.monotonic()
    if not delivered:
        await message.answer(t(lang, "support_unavailable"))
        return
    await _open_chat(state)
    await message.answer(t(lang, "price_request_sent", name=esc(prop.name)), reply_markup=support_kb(lang))


@router.message(SupportStates.chatting)
async def forward_to_admins(
    message: Message, state: FSMContext, lang: str, db: Database, settings: Settings, bot: Bot
) -> None:
    first_message = not (await state.get_data()).get("header_sent")
    delivered = False
    for chat_id in settings.notification_targets():
        try:
            if first_message:
                header_lang = await admin_lang(db, settings, chat_id)
                client = client_line(message.from_user.id, message.from_user.full_name,
                                     message.from_user.username, header_lang)
                header = await bot.send_message(chat_id, t(header_lang, "support_header", client=client))
                await db.add_support_link(chat_id, header.message_id, message.from_user.id)
            forwarded = await message.forward(chat_id)
            await db.add_support_link(chat_id, forwarded.message_id, message.from_user.id)
            delivered = True
        except TelegramAPIError as error:
            logger.warning("Cannot forward a client message to %s: %s", chat_id, error)

    if not delivered:
        await message.answer(t(lang, "support_unavailable"))
        return
    if first_message:
        await state.update_data(header_sent=True)
        await message.answer(t(lang, "support_sent"))
    else:
        try:
            await message.react([ReactionTypeEmoji(emoji="👍")])
        except TelegramAPIError:
            pass


async def _support_target(message: Message, db: Database, is_admin: bool = False) -> dict[str, Any] | bool:
    """Filter: an admin replied to a forwarded client message."""
    reply = message.reply_to_message
    if not is_admin or reply is None:
        return False
    user_id = await db.get_support_user(message.chat.id, reply.message_id)
    return {"support_user_id": user_id} if user_id else False


@reply_router.message(_support_target)
async def admin_reply(message: Message, support_user_id: int, db: Database, bot: Bot, lang: str) -> None:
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
