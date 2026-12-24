"""Keyboards used in several places."""

from __future__ import annotations

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import AdmCB, FlowCB, LangCB, ModCB, NumCB
from bot.constants import LANG_TITLES, LANGS
from bot.i18n import t


def lang_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for code in LANGS:
        builder.button(text=LANG_TITLES[code], callback_data=LangCB(code=code))
    builder.adjust(2)
    return builder.as_markup()


def main_menu_kb(lang: str, is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=t(lang, "btn_stays")), KeyboardButton(text=t(lang, "btn_transfer"))],
        [KeyboardButton(text=t(lang, "btn_orders")), KeyboardButton(text=t(lang, "btn_info"))],
        [KeyboardButton(text=t(lang, "btn_contacts")), KeyboardButton(text=t(lang, "btn_lang"))],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=t(lang, "btn_admin"))])
    return ReplyKeyboardMarkup(
        keyboard=rows, resize_keyboard=True, input_field_placeholder=t(lang, "menu_placeholder")
    )


def _reply(rows: list[list[KeyboardButton]]) -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def cancel_kb(lang: str) -> ReplyKeyboardMarkup:
    return _reply([[KeyboardButton(text=t(lang, "btn_cancel"))]])


def skip_cancel_kb(lang: str) -> ReplyKeyboardMarkup:
    return _reply([[KeyboardButton(text=t(lang, "btn_skip"))], [KeyboardButton(text=t(lang, "btn_cancel"))]])


def name_kb(lang: str, saved_name: str | None) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=saved_name)]] if saved_name else []
    rows.append([KeyboardButton(text=t(lang, "btn_cancel"))])
    return _reply(rows)


def phone_kb(lang: str, saved_phone: str | None) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=t(lang, "btn_share_phone"), request_contact=True)]]
    if saved_phone:
        rows.append([KeyboardButton(text=saved_phone)])
    rows.append([KeyboardButton(text=t(lang, "btn_cancel"))])
    return _reply(rows)


def address_kb(lang: str, suggestions: list[str]) -> ReplyKeyboardMarkup:
    rows = [[KeyboardButton(text=t(lang, "btn_share_location"), request_location=True)]]
    rows.extend([KeyboardButton(text=label)] for label in suggestions)
    rows.append([KeyboardButton(text=t(lang, "btn_cancel"))])
    return _reply(rows)


def support_kb(lang: str) -> ReplyKeyboardMarkup:
    return _reply([[KeyboardButton(text=t(lang, "btn_main_menu"))]])


def nav_row(lang: str, *, back: bool = True, cancel: bool = True) -> list[InlineKeyboardButton]:
    row = []
    if back:
        row.append(InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=FlowCB(act="back").pack()))
    if cancel:
        row.append(InlineKeyboardButton(text=t(lang, "btn_cancel"), callback_data=FlowCB(act="cancel").pack()))
    return row


def numbers_kb(lang: str, maximum: int, *, back: bool = True, per_row: int = 5) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for number in range(1, maximum + 1):
        builder.button(text=str(number), callback_data=NumCB(n=number))
    builder.adjust(per_row)
    builder.row(*nav_row(lang, back=back))
    return builder.as_markup()


def confirm_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "btn_confirm"), callback_data=FlowCB(act="confirm").pack())],
        [InlineKeyboardButton(text=t(lang, "btn_cancel"), callback_data=FlowCB(act="cancel").pack())],
    ])


def back_kb(lang: str, callback_data: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=callback_data)]]
    )


def moderation_kb(lang: str, kind: str, order_id: int, status: str, *, from_list: bool = False,
                  order: object | None = None) -> InlineKeyboardMarkup | None:
    """Admin buttons under an order: confirm/decline for new ones, cancel for confirmed ones.

    A confirmed whole-house stay also gets «🛬 Келди» and then «🏁 Кетди».
    """
    src = "l" if from_list else "n"
    builder = InlineKeyboardBuilder()
    house = getattr(order, "room_is_unit", False) and not getattr(order, "is_block", False)
    if status == "pending":
        builder.button(text=t(lang, "adm_btn_confirm"), callback_data=ModCB(kind=kind, id=order_id, act="ok", src=src))
        builder.button(text=t(lang, "adm_btn_reject"), callback_data=ModCB(kind=kind, id=order_id, act="no", src=src))
    elif status == "confirmed" and house and getattr(order, "arrived_at", None):
        builder.button(text=t(lang, "adm_btn_left"), callback_data=ModCB(kind=kind, id=order_id, act="out", src=src))
    elif status == "confirmed":
        if house:
            builder.button(
                text=t(lang, "adm_btn_arrived"), callback_data=ModCB(kind=kind, id=order_id, act="in", src=src)
            )
        builder.button(
            text=t(lang, "adm_btn_cancel"), callback_data=ModCB(kind=kind, id=order_id, act="cancel", src=src)
        )
    builder.adjust(2)
    if from_list:
        builder.row(InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=AdmCB(act="pending").pack()))
    markup = builder.as_markup()
    return markup if markup.inline_keyboard else None
