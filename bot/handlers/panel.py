"""/panel: a one-time sign-in link to the accounting platform (the web part).

Works for everyone the platform knows: bot admins (ADMIN_IDS) and the staff
added in the platform's «Созламалар → Фойдаланувчилар». Others get their
Telegram ID, so they can pass it to an admin.

This router is registered before the main menu, so ``/start panel`` (the
«Ботни очиш» button on the platform's sign-in page) lands here too.
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.types import User as TgUser

from bot.callbacks import AdmCB
from bot.config import Settings
from bot.i18n import t
from bot.utils import esc
from web.auth import LOGIN_TTL, create_login_token, user_for_telegram
from web.store import Store

router = Router(name="panel")
router.message.filter(F.chat.type == ChatType.PRIVATE)

DEEP_LINK = "panel"


@router.message(Command("panel"))
@router.message(CommandStart(deep_link=True, magic=F.args == DEEP_LINK))
async def cmd_panel(message: Message, lang: str, settings: Settings, store: Store | None = None) -> None:
    await send_panel_link(message, message.from_user, lang, settings, store)


@router.callback_query(AdmCB.filter(F.act == "panel"))
async def on_panel(cb: CallbackQuery, lang: str, settings: Settings, store: Store | None = None) -> None:
    await cb.answer()
    await send_panel_link(cb.message, cb.from_user, lang, settings, store)


async def send_panel_link(message: Message, tg_user: TgUser | None, lang: str, settings: Settings,
                          store: Store | None) -> None:
    if store is None or not settings.web_enabled:
        await message.answer(t(lang, "panel_disabled"))
        return
    if tg_user is None:
        return
    account = await user_for_telegram(store, settings.admin_ids, tg_user.id, tg_user.full_name)
    if account is None:
        await message.answer(t(lang, "panel_no_access", id=tg_user.id))
        return
    if not settings.web_base_url:
        await message.answer(t(lang, "panel_no_url"))
        return
    url = f"{settings.web_base_url.rstrip('/')}/login/{await create_login_token(store, account)}"
    text = t(lang, "panel_link", minutes=int(LOGIN_TTL.total_seconds() // 60))
    if url.startswith("https://"):
        button = InlineKeyboardButton(text=t(lang, "btn_open_panel"), url=url)
        try:
            await message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]))
            return
        except TelegramBadRequest:  # e.g. https://localhost: Telegram refuses such buttons
            pass
    # A local address while testing on a computer (http://localhost:8080): send the link as text.
    await message.answer(f"{text}\n\n{esc(url)}")
