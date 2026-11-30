"""Final steps shared by bookings and transfers: name → phone → comment → confirmation."""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.callbacks import FlowCB
from bot.config import Settings
from bot.constants import MAX_COMMENT
from bot.db import Database, User
from bot.i18n import t, texts_of
from bot.keyboards import confirm_kb, main_menu_kb, name_kb, phone_kb, skip_cancel_kb
from bot.services import orders as order_service
from bot.services.messages import edit_or_send
from bot.services.notify import notify_new_order
from bot.services.render import order_details
from bot.states import ContactStates
from bot.utils import normalize_phone

router = Router(name="checkout")
router.message.filter(F.chat.type == ChatType.PRIVATE)


async def ask_name(message: Message, state: FSMContext, lang: str, user: User | None) -> None:
    """Entry point used by the stay and transfer dialogs once their own steps are done."""
    await state.set_state(ContactStates.name)
    await message.answer(t(lang, "ask_name"), reply_markup=name_kb(lang, user.contact_name if user else None))


@router.message(ContactStates.name, F.text)
async def got_name(message: Message, state: FSMContext, lang: str, user: User | None) -> None:
    name = " ".join(message.text.split())
    if not 2 <= len(name) <= 64 or name.startswith("/"):
        await message.answer(t(lang, "bad_name"))
        return
    await state.update_data(contact_name=name)
    await state.set_state(ContactStates.phone)
    await message.answer(t(lang, "ask_phone"), reply_markup=phone_kb(lang, user.phone if user else None))


@router.message(ContactStates.phone, F.contact)
async def got_contact(message: Message, state: FSMContext, lang: str) -> None:
    await _save_phone(message, state, lang, message.contact.phone_number)


@router.message(ContactStates.phone, F.text)
async def got_phone_text(message: Message, state: FSMContext, lang: str) -> None:
    await _save_phone(message, state, lang, message.text)


async def _save_phone(message: Message, state: FSMContext, lang: str, raw: str) -> None:
    phone = normalize_phone(raw)
    if phone is None:
        await message.answer(t(lang, "bad_phone"))
        return
    await state.update_data(phone=phone)
    await state.set_state(ContactStates.comment)
    flow = (await state.get_data()).get("flow")
    key = "ask_comment_stay" if flow == "stay" else "ask_comment_transfer"
    await message.answer(t(lang, key), reply_markup=skip_cancel_kb(lang))


@router.message(ContactStates.comment, F.text)
async def got_comment(
    message: Message, state: FSMContext, lang: str, db: Database, settings: Settings, is_admin: bool
) -> None:
    text = message.text.strip()
    await state.update_data(comment=None if text in texts_of("btn_skip") else text[:MAX_COMMENT])
    data = await state.get_data()
    if data.get("flow") == "stay":
        draft = await order_service.stay_draft(db, data, message.from_user.id)
        title = t(lang, "summary_stay_title")
    else:
        draft = await order_service.transfer_draft(db, data, message.from_user.id)
        title = t(lang, "summary_transfer_title")
    if draft is None:
        await state.clear()
        await message.answer(t(lang, "not_available"), reply_markup=main_menu_kb(lang, is_admin))
        return
    await state.set_state(ContactStates.confirm)
    # Bring the main menu back and show the summary with confirm/cancel buttons.
    await message.answer(t(lang, "check_summary"), reply_markup=main_menu_kb(lang, is_admin))
    details = order_details(draft, lang, settings.currency)
    await message.answer(f"{title}\n\n{details}\n\n{t(lang, 'summary_question')}", reply_markup=confirm_kb(lang))


@router.message(ContactStates.name)
@router.message(ContactStates.phone)
@router.message(ContactStates.comment)
async def need_text(message: Message, lang: str) -> None:
    await message.answer(t(lang, "send_text_please"))


@router.callback_query(ContactStates.confirm, FlowCB.filter(F.act == "confirm"))
async def on_confirm(
    cb: CallbackQuery, state: FSMContext, lang: str, db: Database, settings: Settings, bot: Bot
) -> None:
    data = await state.get_data()
    await state.clear()
    user_id = cb.from_user.id
    await db.set_user_contact(user_id, data.get("contact_name"), data.get("phone"))
    if data.get("flow") == "stay":
        order = await order_service.create_stay(db, data, user_id)
        created_key, failed_key = "booking_created", "booking_failed_unavailable"
    else:
        order = await order_service.create_transfer(db, data, user_id)
        created_key, failed_key = "transfer_created", "expired"
    await cb.answer()
    if order is None:
        await edit_or_send(cb.message, t(lang, failed_key))
        return
    details = order_details(order, lang, settings.currency)
    await edit_or_send(cb.message, t(lang, created_key, code=order.code, details=details))
    await notify_new_order(bot, db, settings, order)
