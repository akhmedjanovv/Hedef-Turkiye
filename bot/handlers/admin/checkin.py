"""Admin: from when guests check in to the hostels and until when they check out.

Clients see it in 🏨 Яшаш жойлари → 🛏 Ҳостел → «🕑 Кириш ва чиқиш вақти».
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import AdmCB
from bot.db import Database
from bot.i18n import t
from bot.keyboards import cancel_kb, main_menu_kb
from bot.middlewares import IsAdmin
from bot.services.catalog import HOSTEL_TIME_KEYS, hostel_times
from bot.services.messages import edit_or_send
from bot.states import AdminStates
from bot.utils import parse_time

router = Router(name="admin_checkin")
router.message.filter(F.chat.type == ChatType.PRIVATE, IsAdmin())
router.callback_query.filter(IsAdmin())


def parse_clock(raw: str | None) -> str | None:
    """'14:00', '14.00', '1400' or just '14' → '14:00'."""
    text = (raw or "").strip()
    return parse_time(text) or (parse_time(f"{text}:00") if text.isdigit() and len(text) <= 2 else None)


async def _times_view(db: Database, lang: str) -> tuple[str, InlineKeyboardMarkup]:
    check_in, check_out = await hostel_times(db)
    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "adm_btn_check_in_time"), callback_data=AdmCB(act="htime", val="in"))
    builder.button(text=t(lang, "adm_btn_check_out_time"), callback_data=AdmCB(act="htime", val="out"))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="menu"))
    builder.adjust(2, 1)
    return t(lang, "adm_hostel_times", check_in=check_in, check_out=check_out), builder.as_markup()


@router.callback_query(AdmCB.filter(F.act == "htimes"))
async def on_times(cb: CallbackQuery, state: FSMContext, db: Database, lang: str) -> None:
    await state.clear()
    await cb.answer()
    await edit_or_send(cb.message, *(await _times_view(db, lang)))


@router.callback_query(AdmCB.filter(F.act == "htime"))
async def on_time(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str) -> None:
    if callback_data.val not in HOSTEL_TIME_KEYS:
        await cb.answer(t(lang, "expired"), show_alert=True)
        return
    check_in, check_out = await hostel_times(db)
    await cb.answer()
    await state.set_state(AdminStates.hostel_time)
    await state.update_data(which=callback_data.val)
    question = "adm_ask_check_in_time" if callback_data.val == "in" else "adm_ask_check_out_time"
    current = check_in if callback_data.val == "in" else check_out
    await cb.message.answer(t(lang, question, current=current), reply_markup=cancel_kb(lang))


@router.message(AdminStates.hostel_time, F.text)
async def on_time_value(message: Message, state: FSMContext, db: Database, lang: str) -> None:
    value = parse_clock(message.text)
    if value is None:
        await message.answer(t(lang, "adm_bad_time"))
        return
    which = (await state.get_data()).get("which")
    await state.clear()
    if which not in HOSTEL_TIME_KEYS:  # set together with the state, so only after a lost state
        await message.answer(t(lang, "expired"), reply_markup=main_menu_kb(lang, True))
        return
    await db.set_setting(HOSTEL_TIME_KEYS[which], value)
    await message.answer(t(lang, "adm_saved"), reply_markup=main_menu_kb(lang, True))
    text, markup = await _times_view(db, lang)
    await message.answer(text, reply_markup=markup)
