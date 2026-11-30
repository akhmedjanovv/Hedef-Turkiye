"""Middleware that loads the user and injects ``user``, ``lang`` and ``is_admin`` into handlers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.filters import Filter
from aiogram.types import CallbackQuery, Message, TelegramObject
from aiogram.types import User as TgUser

from bot.config import Settings
from bot.db import Database
from bot.i18n import normalize_lang, t


def guess_lang(tg_user: TgUser | None) -> str | None:
    """Best guess before the user has picked a language."""
    code = (tg_user.language_code or "").lower() if tg_user else ""
    if code.startswith("ru"):
        return "ru"
    if code.startswith("en"):
        return "en"
    return None


class UserMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        db: Database = data["db"]
        settings: Settings = data["settings"]
        tg_user: TgUser | None = data.get("event_from_user")
        chat = data.get("event_chat")

        user = None
        if tg_user is not None and not tg_user.is_bot:
            if chat is None or chat.type == ChatType.PRIVATE:
                user = await db.upsert_user(tg_user.id, tg_user.full_name, tg_user.username)
            else:  # admin group: don't register group members as bot users
                user = await db.get_user(tg_user.id)

        lang = normalize_lang(user.lang if user and user.lang else guess_lang(tg_user))
        data["user"] = user
        data["lang"] = lang
        data["is_admin"] = tg_user is not None and tg_user.id in settings.admin_ids

        # Buttons on very old or deleted messages can't be edited — ask to start over.
        if isinstance(event, CallbackQuery) and not isinstance(event.message, Message):
            await event.answer(t(lang, "expired"), show_alert=True)
            return None
        return await handler(event, data)


class IsAdmin(Filter):
    async def __call__(self, event: TelegramObject, is_admin: bool = False) -> bool:
        return is_admin
