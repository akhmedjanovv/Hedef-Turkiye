"""Safe wrappers around editing and deleting Telegram messages."""

from __future__ import annotations

import logging

from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, Message

logger = logging.getLogger(__name__)


def _not_modified(error: Exception) -> bool:
    return "message is not modified" in str(error).lower()


async def safe_delete(message: Message) -> None:
    try:
        await message.delete()
    except TelegramAPIError:
        pass  # too old or already deleted — not important


async def edit_or_send(message: Message, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    """Replace a text message in place; photo messages are deleted and re-sent as text."""
    if message.text is not None:
        try:
            await message.edit_text(text, reply_markup=reply_markup)
            return
        except TelegramBadRequest as error:
            if _not_modified(error):
                return
            logger.info("Cannot edit message, sending a new one: %s", error)
    await safe_delete(message)
    await message.answer(text, reply_markup=reply_markup)


async def edit_markup(message: Message, reply_markup: InlineKeyboardMarkup | None) -> None:
    try:
        await message.edit_reply_markup(reply_markup=reply_markup)
    except TelegramBadRequest as error:
        if not _not_modified(error):
            logger.info("Cannot edit keyboard: %s", error)
