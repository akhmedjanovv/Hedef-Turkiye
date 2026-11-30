"""ℹ️ Useful information about Istanbul and 📞 contacts."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import InfoCB, SupportCB
from bot.config import Settings
from bot.i18n import t
from bot.keyboards import back_kb
from bot.services.messages import edit_or_send
from bot.utils import esc

router = Router(name="info")

TOPICS = ("transport", "airports", "money", "sim", "places", "emergency")


def _menu_kb(lang: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for topic in TOPICS:
        builder.button(text=t(lang, f"info_btn_{topic}"), callback_data=InfoCB(topic=topic))
    builder.adjust(2)
    return builder.as_markup()


async def send_info_menu(message: Message, lang: str) -> None:
    await message.answer(t(lang, "info_title"), reply_markup=_menu_kb(lang))


@router.callback_query(InfoCB.filter(F.topic == "menu"))
async def on_menu(cb: CallbackQuery, lang: str) -> None:
    await cb.answer()
    await edit_or_send(cb.message, t(lang, "info_title"), _menu_kb(lang))


@router.callback_query(InfoCB.filter(F.topic.in_(TOPICS)))
async def on_topic(cb: CallbackQuery, callback_data: InfoCB, lang: str) -> None:
    await cb.answer()
    await edit_or_send(cb.message, t(lang, f"info_{callback_data.topic}"), back_kb(lang, InfoCB(topic="menu").pack()))


async def send_contacts(message: Message, lang: str, settings: Settings) -> None:
    lines = [t(lang, "contacts_title", brand=esc(settings.brand_name)), ""]
    if settings.contact_phone:
        lines.append(t(lang, "contacts_phone", value=esc(settings.contact_phone)))
    if settings.contact_telegram:
        lines.append(t(lang, "contacts_telegram", value=f"@{esc(settings.contact_telegram)}"))
    if settings.contact_whatsapp:
        lines.append(t(lang, "contacts_whatsapp", value=esc(settings.contact_whatsapp)))
    if settings.contact_instagram:
        lines.append(t(lang, "contacts_instagram", value=f"@{esc(settings.contact_instagram)}"))
    if settings.office_address:
        lines.append(t(lang, "contacts_address", value=esc(settings.office_address)))
    if settings.working_hours:
        lines.append(t(lang, "contacts_hours", value=esc(settings.working_hours)))
    lines += ["", t(lang, "contacts_footer")]

    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "btn_write_manager"), callback_data=SupportCB(act="start"))
    if settings.telegram_url:
        builder.button(text="✈️ Telegram", url=settings.telegram_url)
    if settings.whatsapp_url:
        builder.button(text="💬 WhatsApp", url=settings.whatsapp_url)
    if settings.instagram_url:
        builder.button(text="📸 Instagram", url=settings.instagram_url)
    if settings.has_office_location:
        builder.button(text=t(lang, "btn_office_map"), callback_data=InfoCB(topic="office"))
    builder.adjust(1, 2)
    await message.answer("\n".join(lines), reply_markup=builder.as_markup())


@router.callback_query(InfoCB.filter(F.topic == "office"))
async def on_office(cb: CallbackQuery, lang: str, settings: Settings) -> None:
    if not settings.has_office_location:
        await cb.answer(t(lang, "no_location"), show_alert=True)
        return
    await cb.answer()
    await cb.message.answer_venue(
        latitude=settings.office_lat, longitude=settings.office_lon, title=settings.brand_name,
        address=settings.office_address or settings.brand_name,
    )
