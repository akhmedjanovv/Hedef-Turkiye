"""/panel: a one-time sign-in link to the accounting platform (the web part).

Works for everyone the platform knows: bot admins (ADMIN_IDS) and the staff
added in the platform's «Созламалар → Фойдаланувчилар». Others get their
Telegram ID, so they can pass it to an admin.

The platform installed as an app signs in the other way round: its «Telegram орқали кириш»
button opens ``/start in_<code>`` here, the person confirms, and the app that asked is in.

This router is registered before the main menu, so ``/start panel`` (the
«Ботни очиш» button on the platform's sign-in page) lands here too.
"""

from __future__ import annotations

from datetime import UTC, datetime

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.types import User as TgUser

from bot.callbacks import AdmCB, AppLoginCB
from bot.config import Settings
from bot.constants import TZ
from bot.i18n import t
from bot.utils import esc
from web.auth import (
    APP_LOGIN_PREFIX,
    LOGIN_TTL,
    answer_app_login,
    create_login_token,
    find_app_login,
    user_for_telegram,
)
from web.cloudflare import app_url
from web.store import DB_TIME, Store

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
    base = await app_url(store) or settings.web_base_url  # the Cloudflare address once it works
    if not base:
        await message.answer(t(lang, "panel_no_url"))
        return
    url = f"{base.rstrip('/')}/login/{await create_login_token(store, account)}"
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


# ------------------------------------------------- signing in inside the app


def _local_time(created_at: str) -> str:
    try:
        moment = datetime.strptime(created_at, DB_TIME).replace(tzinfo=UTC)
    except ValueError:
        return ""
    return moment.astimezone(TZ).strftime("%H:%M")


@router.message(CommandStart(deep_link=True, magic=F.args.startswith(APP_LOGIN_PREFIX)))
async def app_login_ask(message: Message, command: CommandObject, lang: str, settings: Settings,
                        store: Store | None = None) -> None:
    """The app's «Telegram орқали кириш» opened the bot: ask the person to confirm."""
    if store is None or not settings.web_enabled:
        await message.answer(t(lang, "panel_disabled"))
        return
    tg_user = message.from_user
    if tg_user is None:
        return
    if await user_for_telegram(store, settings.admin_ids, tg_user.id, tg_user.full_name) is None:
        await message.answer(t(lang, "panel_no_access", id=tg_user.id))
        return
    login = await find_app_login(store, (command.args or "")[len(APP_LOGIN_PREFIX):])
    if login is None or login.state != "waiting":
        await message.answer(t(lang, "panel_app_gone"))
        return
    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t(lang, "btn_app_login_yes"), callback_data=AppLoginCB(act="yes", code=login.code).pack()),
        InlineKeyboardButton(text=t(lang, "btn_app_login_no"), callback_data=AppLoginCB(act="no", code=login.code).pack()),
    ]])
    await message.answer(
        t(lang, "panel_app_ask", device=esc(login.device or "—"), time=_local_time(login.created_at)),
        reply_markup=keyboard,
    )


@router.callback_query(AppLoginCB.filter())
async def app_login_answer(cb: CallbackQuery, callback_data: AppLoginCB, lang: str, settings: Settings,
                           store: Store | None = None) -> None:
    if store is None or not settings.web_enabled:
        await cb.answer(t(lang, "panel_disabled"), show_alert=True)
        return
    account = await user_for_telegram(store, settings.admin_ids, cb.from_user.id, cb.from_user.full_name)
    if account is None:
        await cb.answer(t(lang, "panel_no_access", id=cb.from_user.id), show_alert=True)
        return
    approve = callback_data.act == "yes"
    answered = await answer_app_login(store, callback_data.code, account, approve=approve)
    await cb.answer()
    text = t(lang, "panel_app_done" if approve else "panel_app_refused") if answered else t(lang, "panel_app_gone")
    if isinstance(cb.message, Message):
        try:
            await cb.message.edit_text(text)
        except TelegramBadRequest:  # the message is too old to edit, or already says this
            await cb.message.answer(text)
