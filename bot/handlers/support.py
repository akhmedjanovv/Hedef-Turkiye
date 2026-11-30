"""💬 Chat with a manager through the bot.

Client messages are forwarded to the admin chat(s). An admin answers simply by
replying ("Reply") to the forwarded message — the bot copies the answer back.
"""

from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReactionTypeEmoji

from bot.callbacks import SupportCB
from bot.config import Settings
from bot.db import Database
from bot.i18n import normalize_lang, t
from bot.keyboards import support_kb
from bot.services.notify import admin_lang
from bot.services.render import client_line
from bot.states import SupportStates

logger = logging.getLogger(__name__)

router = Router(name="support")
router.message.filter(F.chat.type == ChatType.PRIVATE)

# Registered before everything else so admin replies are never taken for other input.
reply_router = Router(name="support_reply")


@router.callback_query(SupportCB.filter(F.act == "start"))
async def start_support(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await state.set_state(SupportStates.chatting)
    await state.update_data(header_sent=False)
    await cb.message.answer(t(lang, "support_intro"), reply_markup=support_kb(lang))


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
