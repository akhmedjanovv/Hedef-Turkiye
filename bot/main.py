"""Bot start-up: settings → database → dispatcher → long polling."""

from __future__ import annotations

import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, ErrorEvent

from bot.config import Settings
from bot.db import Database
from bot.handlers import router as root_router
from bot.i18n import set_default_lang, t
from bot.middlewares import UserMiddleware
from bot.seed import seed

logger = logging.getLogger(__name__)

USER_COMMANDS = ("start", "orders", "lang", "help")


def create_dispatcher(db: Database, settings: Settings, storage: BaseStorage | None = None) -> Dispatcher:
    dispatcher = Dispatcher(storage=storage or MemoryStorage())
    dispatcher["db"] = db
    dispatcher["settings"] = settings
    middleware = UserMiddleware()
    dispatcher.message.outer_middleware(middleware)
    dispatcher.callback_query.outer_middleware(middleware)
    dispatcher.include_router(root_router)
    dispatcher.errors.register(on_error)
    return dispatcher


async def on_error(event: ErrorEvent, db: Database) -> bool:
    """Log the error and tell the user something went wrong instead of staying silent."""
    logger.error("Error while handling update %s", event.update.update_id, exc_info=event.exception)
    update = event.update
    tg_user = (update.message and update.message.from_user) or (
        update.callback_query and update.callback_query.from_user
    )
    lang = None
    if tg_user:
        user = await db.get_user(tg_user.id)
        lang = user.lang if user else None
    try:
        if update.callback_query:
            await update.callback_query.answer(t(lang, "error"), show_alert=True)
        elif update.message and update.message.chat.type == ChatType.PRIVATE:
            await update.message.answer(t(lang, "error"))
    except TelegramAPIError:
        pass
    return True


async def set_commands(bot: Bot, settings: Settings) -> None:
    def commands(lang: str, *, admin: bool = False) -> list[BotCommand]:
        names = USER_COMMANDS + (("admin",) if admin else ())
        return [BotCommand(command=name, description=t(lang, f"cmd_{name}")) for name in names]

    await bot.set_my_commands(commands(settings.default_lang))
    for language_code, lang in (("uz", "uz_cyrl"), ("ru", "ru"), ("en", "en")):
        await bot.set_my_commands(commands(lang), language_code=language_code)
    for admin_id in settings.admin_ids:
        try:
            await bot.set_my_commands(
                commands(settings.default_lang, admin=True), scope=BotCommandScopeChat(chat_id=admin_id)
            )
        except TelegramAPIError:
            logger.info("Admin %s has not started the bot yet — the /admin command menu is skipped", admin_id)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    if not settings.bot_token:
        sys.exit("BOT_TOKEN is not set. Copy .env.example to .env and put the token from @BotFather there.")
    if not settings.admin_ids:
        logger.warning("ADMIN_IDS is empty: nobody will receive new orders and the admin panel is unavailable.")
    set_default_lang(settings.default_lang)

    db = Database(settings.db_path)
    await db.connect()
    await seed(db, settings)

    bot = Bot(
        settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    dispatcher = create_dispatcher(db, settings)
    try:
        await set_commands(bot, settings)
        me = await bot.get_me()
        logger.info("Bot @%s is running. Press Ctrl+C to stop.", me.username)
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        await db.close()
        await bot.session.close()
