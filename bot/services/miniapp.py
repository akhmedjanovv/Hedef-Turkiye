"""The Mini App inside Telegram: the button next to the message field, the button under /start,
and the daily jobs (the admins' morning plan, the clients' evening reminder).

Until an admin switches on «open to everyone» in the app's settings, only the admins get the
buttons, so the app can be filled with houses and tried out while clients keep using the bot.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, MenuButtonCommands, MenuButtonWebApp, WebAppInfo

from bot.config import Settings
from bot.db import Database
from bot.i18n import t
from bot.services import houses
from bot.utils import now_local

logger = logging.getLogger(__name__)

OPEN_SETTING = "miniapp_open"  # «1»: every client sees the app; otherwise only the admins
# Istanbul time, [from, until): a job missed in its hours (the server was down) waits for the next day,
# so nobody gets the morning plan at night or a reminder after 22:00.
DIGEST_HOURS = (9, 21)  # the admins' plan for the day
REMINDER_HOURS = (18, 22)  # the evening before check-in: the address and the way there


async def is_open(db: Database) -> bool:
    return await db.get_app_setting(OPEN_SETTING) == "1"


def app_url(settings: Settings) -> str | None:
    """The app's address, or None while the web part is off or has no https address."""
    return houses.miniapp_url(settings) if settings.web_enabled else None


async def apply_menu_button(bot: Bot, db: Database, settings: Settings) -> None:
    """The button left of the message field: the app for the admins, and for everyone once it is open."""
    url = app_url(settings)
    if url is None:
        return
    button = MenuButtonWebApp(text=settings.brand_name[:30] or "App", web_app=WebAppInfo(url=url))
    try:
        if await is_open(db):
            await bot.set_chat_menu_button(menu_button=button)
        else:
            current = await bot.get_chat_menu_button()
            # Put the commands back only if the button is ours (one set in @BotFather stays).
            if isinstance(current, MenuButtonWebApp) and current.web_app.url.startswith(url):
                await bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    except TelegramAPIError as error:
        logger.warning("Cannot set the Mini App menu button: %s", error)
    for admin_id in settings.admin_ids:
        try:
            await bot.set_chat_menu_button(chat_id=admin_id, menu_button=button)
        except TelegramAPIError:
            logger.info("Admin %s has not started the bot yet — no Mini App button for them", admin_id)


async def welcome(db: Database, settings: Settings, lang: str, *, is_admin: bool) -> tuple[str, InlineKeyboardMarkup] | None:
    """The message with the «open the app» button sent after the greeting, if this person may use it."""
    if app_url(settings) is None:
        return None
    opened = await is_open(db)
    if not (opened or is_admin):
        return None
    button = houses.app_button(settings, lang, "" if opened else "/admin")
    if button is None:
        return None
    return t(lang, "miniapp_welcome" if opened else "miniapp_admin_hint"), InlineKeyboardMarkup(
        inline_keyboard=[[button]]
    )


# ------------------------------------------------------------ daily jobs


async def run_due_jobs(bot: Bot, db: Database, settings: Settings, now: datetime | None = None) -> list[str]:
    """Send what is due and not sent yet today. Safe to call often (and after a restart)."""
    now = now or now_local()
    day = now.date().isoformat()
    done = []
    if DIGEST_HOURS[0] <= now.hour < DIGEST_HOURS[1] and await db.get_app_setting("digest_day") != day:
        await db.set_app_setting("digest_day", day)  # first: a failure must not repeat it every minute
        await houses.send_digest(bot, db, settings, now.date())
        done.append("digest")
    if REMINDER_HOURS[0] <= now.hour < REMINDER_HOURS[1] and await db.get_app_setting("reminder_day") != day:
        await db.set_app_setting("reminder_day", day)
        await houses.send_reminders(bot, db, settings, now.date())
        done.append("reminders")
    return done


async def daily_loop(bot: Bot, db: Database, settings: Settings) -> None:
    while True:
        try:
            await run_due_jobs(bot, db, settings)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Daily jobs failed")
        await asyncio.sleep(60)
