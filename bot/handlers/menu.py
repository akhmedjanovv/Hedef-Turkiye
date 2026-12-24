"""/start, language choice and the main-menu buttons.

This router is registered before the step-by-step dialogs, so pressing a menu
button always works — even in the middle of a booking.
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.callbacks import NOOP, FlowCB, LangCB
from bot.config import Settings
from bot.constants import LANGS
from bot.db import Database, User
from bot.handlers import info, orders, stays, transfer
from bot.handlers.admin import panel as admin_panel
from bot.i18n import CHOOSE_LANG_TEXT, t, texts_of
from bot.keyboards import lang_kb, main_menu_kb
from bot.services import miniapp
from bot.services.messages import safe_delete
from bot.utils import esc

router = Router(name="menu")
router.message.filter(F.chat.type == ChatType.PRIVATE)


async def send_welcome(message: Message, lang: str, is_admin: bool, settings: Settings, db: Database) -> None:
    await message.answer(
        t(lang, "welcome", name=esc(message.chat.first_name or ""), brand=esc(settings.brand_name)),
        reply_markup=main_menu_kb(lang, is_admin),
    )
    app = await miniapp.welcome(db, settings, lang, is_admin=is_admin)
    if app is not None:
        text, markup = app
        await message.answer(text, reply_markup=markup)


@router.message(CommandStart())
async def cmd_start(
    message: Message, state: FSMContext, db: Database, user: User | None, lang: str, is_admin: bool,
    settings: Settings,
) -> None:
    await state.clear()
    if user is None or not user.lang:
        await message.answer(CHOOSE_LANG_TEXT, reply_markup=lang_kb())
        return
    await send_welcome(message, lang, is_admin, settings, db)


@router.callback_query(LangCB.filter())
async def on_language(
    cb: CallbackQuery, callback_data: LangCB, db: Database, user: User | None, is_admin: bool, settings: Settings
) -> None:
    code = callback_data.code
    if code not in LANGS:
        await cb.answer()
        return
    first_time = user is None or not user.lang
    await db.set_user_lang(cb.from_user.id, code)
    await cb.answer(t(code, "lang_saved"))
    await safe_delete(cb.message)
    if first_time:
        await send_welcome(cb.message, code, is_admin, settings, db)
    else:
        await cb.message.answer(t(code, "lang_changed"), reply_markup=main_menu_kb(code, is_admin))


@router.message(F.text.in_(texts_of("btn_stays")))
async def menu_stays(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await stays.open_catalog(message, lang)


@router.message(F.text.in_(texts_of("btn_transfer")))
async def menu_transfer(message: Message, state: FSMContext, lang: str) -> None:
    await transfer.start_transfer(message, state, lang)


@router.message(F.text.in_(texts_of("btn_orders")))
@router.message(Command("orders"))
async def menu_orders(message: Message, state: FSMContext, db: Database, lang: str) -> None:
    await state.clear()
    await orders.send_orders(message, db, lang, message.from_user.id)


@router.message(F.text.in_(texts_of("btn_info")))
async def menu_info(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await info.send_info_menu(message, lang)


@router.message(F.text.in_(texts_of("btn_contacts")))
async def menu_contacts(message: Message, state: FSMContext, lang: str, settings: Settings) -> None:
    await state.clear()
    await info.send_contacts(message, lang, settings)


@router.message(F.text.in_(texts_of("btn_lang")))
@router.message(Command("lang"))
async def menu_lang(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t(lang, "choose_lang"), reply_markup=lang_kb())


@router.message(F.text.in_(texts_of("btn_admin")))
@router.message(Command("admin"))
async def menu_admin(
    message: Message, state: FSMContext, db: Database, lang: str, is_admin: bool, settings: Settings
) -> None:
    if not is_admin:
        await message.answer(t(lang, "use_menu"), reply_markup=main_menu_kb(lang))
        return
    await state.clear()
    await admin_panel.send_admin_menu(message, db, lang, settings=settings)


@router.message(Command("help"))
async def cmd_help(message: Message, lang: str) -> None:
    await message.answer(t(lang, "help"))


@router.message(Command("cancel"))
@router.message(F.text.in_(texts_of("btn_cancel", "btn_main_menu")))
async def cancel(message: Message, state: FSMContext, lang: str, is_admin: bool) -> None:
    had_state = await state.get_state() is not None
    await state.clear()
    await message.answer(t(lang, "cancelled" if had_state else "main_menu"), reply_markup=main_menu_kb(lang, is_admin))


@router.callback_query(FlowCB.filter(F.act == "cancel"))
async def cancel_inline(cb: CallbackQuery, state: FSMContext, lang: str, is_admin: bool) -> None:
    await state.clear()
    await cb.answer()
    await safe_delete(cb.message)
    await cb.message.answer(t(lang, "cancelled"), reply_markup=main_menu_kb(lang, is_admin))


@router.callback_query(F.data == NOOP)
async def noop(cb: CallbackQuery) -> None:
    await cb.answer()
