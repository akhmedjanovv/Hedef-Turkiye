"""Admin: transfer prices per vehicle and airport."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import AdmCB
from bot.config import Settings
from bot.constants import AIRPORTS, VEHICLES
from bot.db import Database
from bot.i18n import t
from bot.keyboards import cancel_kb, main_menu_kb
from bot.middlewares import IsAdmin
from bot.services.messages import edit_or_send
from bot.states import AdminStates
from bot.utils import esc, fmt_money, fmt_number, parse_number

router = Router(name="admin_prices")
router.message.filter(F.chat.type == ChatType.PRIVATE, IsAdmin())
router.callback_query.filter(IsAdmin())


async def _prices_view(db: Database, lang: str, currency: str) -> tuple[str, InlineKeyboardMarkup]:
    prices = await db.get_transfer_prices()
    builder = InlineKeyboardBuilder()
    for vehicle, info in VEHICLES.items():
        for airport in AIRPORTS:
            builder.button(
                text=t(lang, "adm_price_btn", emoji=info["emoji"], vehicle=t(lang, f"veh_{vehicle}"),
                       airport=airport, price=fmt_money(prices.get((vehicle, airport)), currency)),
                callback_data=AdmCB(act="price", val=f"{vehicle}.{airport}"),
            )
    builder.adjust(2)
    builder.row(InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=AdmCB(act="menu").pack()))
    return t(lang, "adm_prices_title"), builder.as_markup()


@router.callback_query(AdmCB.filter(F.act == "prices"))
async def on_prices(cb: CallbackQuery, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    await state.clear()
    await cb.answer()
    await edit_or_send(cb.message, *(await _prices_view(db, lang, settings.currency)))


@router.callback_query(AdmCB.filter(F.act == "price"))
async def on_price(
    cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, db: Database, lang: str, settings: Settings
) -> None:
    vehicle, _, airport = callback_data.val.partition(".")
    if vehicle not in VEHICLES or airport not in AIRPORTS:
        await cb.answer(t(lang, "expired"), show_alert=True)
        return
    current = (await db.get_transfer_prices()).get((vehicle, airport))
    await cb.answer()
    await state.set_state(AdminStates.edit_price)
    await state.update_data(vehicle=vehicle, airport=airport)
    await cb.message.answer(
        t(lang, "adm_ask_price", vehicle=t(lang, f"veh_{vehicle}"), airport=airport, currency=esc(settings.currency),
          current=fmt_number(current) if current is not None else "—"),
        reply_markup=cancel_kb(lang),
    )


@router.message(AdminStates.edit_price, F.text)
async def on_price_value(message: Message, state: FSMContext, db: Database, lang: str, settings: Settings) -> None:
    value = parse_number(message.text, minimum=0, maximum=100_000, integer=False)
    if value is None:
        await message.answer(t(lang, "adm_bad_value"))
        return
    data = await state.get_data()
    await db.set_transfer_price(data["vehicle"], data["airport"], value)
    await state.clear()
    await message.answer(t(lang, "adm_saved"), reply_markup=main_menu_kb(lang, True))
    text, markup = await _prices_view(db, lang, settings.currency)
    await message.answer(text, reply_markup=markup)
