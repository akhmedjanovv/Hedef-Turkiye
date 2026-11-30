"""Notifications to administrators and clients."""

from __future__ import annotations

import logging
from collections.abc import Callable

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError
from aiogram.types import InlineKeyboardMarkup

from bot.config import Settings
from bot.db import Booking, Database
from bot.i18n import normalize_lang, t
from bot.keyboards import moderation_kb
from bot.services.render import Order, admin_order_text, order_details

logger = logging.getLogger(__name__)

AdminRender = Callable[[str], tuple[str, InlineKeyboardMarkup | None]]


async def admin_lang(db: Database, settings: Settings, chat_id: int) -> str:
    """Group chats use the default language; a private admin chat uses that admin's language."""
    if chat_id > 0:
        admin = await db.get_user(chat_id)
        if admin and admin.lang:
            return admin.lang
    return settings.default_lang


async def send_to_admins(bot: Bot, db: Database, settings: Settings, render: AdminRender) -> int:
    sent = 0
    for chat_id in settings.notification_targets():
        text, markup = render(await admin_lang(db, settings, chat_id))
        try:
            await bot.send_message(chat_id, text, reply_markup=markup)
            sent += 1
        except TelegramAPIError as error:
            logger.warning("Cannot notify admin chat %s: %s", chat_id, error)
    if not settings.notification_targets():
        logger.warning("ADMIN_IDS / ADMIN_CHAT_ID are not set — nobody receives new orders!")
    return sent


async def send_to_user(bot: Bot, db: Database, user_id: int, render: Callable[[str], str]) -> bool:
    user = await db.get_user(user_id)
    lang = normalize_lang(user.lang if user else None)
    try:
        await bot.send_message(user_id, render(lang))
        return True
    except TelegramForbiddenError:
        await db.set_user_active(user_id, False)  # the user blocked the bot
    except TelegramAPIError as error:
        logger.warning("Cannot notify user %s: %s", user_id, error)
    return False


def _kind(order: Order) -> str:
    return "b" if isinstance(order, Booking) else "t"


async def notify_new_order(bot: Bot, db: Database, settings: Settings, order: Order) -> None:
    def render(lang: str) -> tuple[str, InlineKeyboardMarkup | None]:
        text = admin_order_text(order, lang, settings.currency, new=True)
        return text, moderation_kb(lang, _kind(order), order.id, order.status)

    await send_to_admins(bot, db, settings, render)


async def notify_client_cancelled(bot: Bot, db: Database, settings: Settings, order: Order) -> None:
    def render(lang: str) -> tuple[str, InlineKeyboardMarkup | None]:
        text = t(lang, "adm_user_cancelled", code=order.code) + "\n\n" + admin_order_text(order, lang, settings.currency)
        return text, None

    await send_to_admins(bot, db, settings, render)


_STATUS_KEYS = {
    ("b", "confirmed"): "notify_booking_confirmed",
    ("b", "rejected"): "notify_booking_rejected",
    ("b", "cancelled"): "notify_booking_cancelled",
    ("t", "confirmed"): "notify_transfer_confirmed",
    ("t", "rejected"): "notify_transfer_rejected",
    ("t", "cancelled"): "notify_transfer_cancelled",
}


async def notify_status_change(bot: Bot, db: Database, settings: Settings, order: Order) -> bool:
    """Tell the client that an admin confirmed, declined or cancelled the order."""
    key = _STATUS_KEYS.get((_kind(order), order.status))
    if key is None:
        return False
    return await send_to_user(
        bot, db, order.user_id,
        lambda lang: t(lang, key, code=order.code, details=order_details(order, lang, settings.currency)),
    )
