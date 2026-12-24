"""Last-resort handlers for anything the other routers did not handle."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, ChatMemberUpdated, Message

from bot.config import Settings
from bot.db import Database
from bot.i18n import t
from bot.keyboards import main_menu_kb
from bot.utils import esc, normalize_phone

router = Router(name="fallback")


@router.callback_query()
async def stale_button(cb: CallbackQuery, lang: str) -> None:
    """Buttons from an old dialog (e.g. after the bot restarted)."""
    await cb.answer(t(lang, "expired"), show_alert=True)


@router.message(Command("id"))
async def chat_id(message: Message, db: Database, settings: Settings, lang: str, is_admin: bool) -> None:
    """Send /id in the managers' group to learn the value for ADMIN_CHAT_ID (and whether it is set).

    In a private chat it is the person's own ID, the value for ADMIN_IDS.
    """
    text = f"Chat ID: <code>{message.chat.id}</code>"
    if message.chat.type != ChatType.PRIVATE:
        connected = bool(settings.admin_chat_id) and (
            await db.current_chat_id(settings.admin_chat_id) == message.chat.id
        )
        text += "\n\n" + t(lang, "id_group_connected" if connected else "id_group_hint")
    else:
        text += "\n\n" + t(lang, "id_admin" if is_admin else "id_user_hint")
    await message.answer(text)


@router.message(F.chat.type == ChatType.PRIVATE, F.contact, StateFilter(None))
async def shared_contact(message: Message, db: Database, lang: str) -> None:
    """«My number» in the Mini App sends the person's contact to this chat: remember the phone."""
    contact = message.contact
    if contact.user_id != message.from_user.id:
        await message.answer(t(lang, "use_menu"))
        return
    phone = normalize_phone(contact.phone_number)
    if phone is None:
        return
    await db.set_user_contact(message.from_user.id, None, phone)
    await message.answer(t(lang, "contact_saved", phone=esc(phone)))


@router.message(F.chat.type == ChatType.PRIVATE)
async def unknown_message(message: Message, state: FSMContext, lang: str, is_admin: bool) -> None:
    if await state.get_state() is not None:
        await message.answer(t(lang, "unexpected_input"))
        return
    await message.answer(t(lang, "use_menu"), reply_markup=main_menu_kb(lang, is_admin))


@router.my_chat_member(F.chat.type == ChatType.PRIVATE)
async def blocked_or_unblocked(event: ChatMemberUpdated, db: Database) -> None:
    """Remember who blocked the bot so broadcasts skip them."""
    await db.set_user_active(event.from_user.id, event.new_chat_member.status not in ("kicked", "left"))
