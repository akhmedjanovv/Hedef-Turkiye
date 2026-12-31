"""Start-up: settings → database → accounting platform (web) → dispatcher → long polling.

The platform starts first and does not wait for Telegram: if the bot cannot connect (Telegram does
not answer, or it refused BOT_TOKEN), the platform keeps working and the bot tries again by itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import sys
from urllib.parse import urlparse

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import ClientDecodeError, TelegramAPIError, TelegramUnauthorizedError
from aiogram.fsm.storage.base import BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, ErrorEvent
from aiogram.utils.token import TokenValidationError
from aiohttp.web import AppRunner

from bot.config import Settings
from bot.db import Database
from bot.handlers import router as root_router
from bot.i18n import set_default_lang, t
from bot.middlewares import UserMiddleware
from bot.seed import seed
from bot.services import miniapp
from web.app import prepare_store, start_web
from web.keys import BotState
from web.store import Store

logger = logging.getLogger(__name__)

USER_COMMANDS = ("start", "orders", "lang", "help")
ADMIN_COMMANDS = ("admin", "panel")
# Telegram language code → interface language, for the command menu and bot descriptions.
TELEGRAM_LANGS = (("uz", "uz_cyrl"), ("ru", "ru"), ("en", "en"))


def create_dispatcher(db: Database, settings: Settings, storage: BaseStorage | None = None, *,
                      store: Store | None = None) -> Dispatcher:
    dispatcher = Dispatcher(storage=storage or MemoryStorage())
    dispatcher["db"] = db
    dispatcher["settings"] = settings
    if store is not None:  # the accounting platform is running (handlers get it as ``store``)
        dispatcher["store"] = store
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
        names = USER_COMMANDS + (ADMIN_COMMANDS if admin else ())
        return [BotCommand(command=name, description=t(lang, f"cmd_{name}")) for name in names]

    await bot.set_my_commands(commands(settings.default_lang))
    for language_code, lang in TELEGRAM_LANGS:
        await bot.set_my_commands(commands(lang), language_code=language_code)
    for admin_id in settings.admin_ids:
        try:
            await bot.set_my_commands(
                commands(settings.default_lang, admin=True), scope=BotCommandScopeChat(chat_id=admin_id)
            )
        except TelegramAPIError:
            logger.info("Admin %s has not started the bot yet — the /admin command menu is skipped", admin_id)


# Descriptions set by earlier versions of this bot; they are replaced with the current texts.
PREVIOUS_DESCRIPTIONS = frozenset({
    "🇹🇷 Истанбулда яшаш жойи ва трансфер.\n\n🏨 Ҳостел, квартира ва уйларни бронь қилинг\n"
    "🚖 Аэропортдан кутиб олиш ва кузатиш\nℹ️ Шаҳар бўйича фойдали маълумотлар\n"
    "💬 Менежер билан тўғридан-тўғри алоқа\n\nБошлаш учун пастдаги тугмани босинг 👇",
    "🇹🇷 Жильё и трансфер в Стамбуле.\n\n🏨 Бронирование хостелов, квартир и домов\n"
    "🚖 Встреча в аэропорту и проводы\nℹ️ Полезная информация о городе\n"
    "💬 Прямая связь с менеджером\n\nНажмите кнопку ниже, чтобы начать 👇",
    "🇹🇷 Stays and transfers in Istanbul.\n\n🏨 Book hostels, apartments and houses\n"
    "🚖 Airport pickup and drop-off\nℹ️ Useful tips about the city\n"
    "💬 Talk to a manager directly\n\nTap the button below to start 👇",
})
PREVIOUS_SHORT_DESCRIPTIONS = frozenset({
    "Истанбулда ҳостел, квартира, уйлар ва аэропорт трансфери 🏨🚖",
    "Хостелы, квартиры, дома и трансфер из аэропорта в Стамбуле 🏨🚖",
    "Hostels, apartments, houses and airport transfers in Istanbul 🏨🚖",
})


async def set_descriptions(bot: Bot, settings: Settings) -> None:
    """Fill in the bot's description ("What can this bot do?") where it is empty or still has
    a text from an earlier version of this bot. Texts written in @BotFather are never overwritten."""
    for language_code, lang in ((None, settings.default_lang), *TELEGRAM_LANGS):
        current = (await bot.get_my_description(language_code=language_code)).description
        if not current or current in PREVIOUS_DESCRIPTIONS:
            await bot.set_my_description(t(lang, "bot_description"), language_code=language_code)
        current_short = (await bot.get_my_short_description(language_code=language_code)).short_description
        if not current_short or current_short in PREVIOUS_SHORT_DESCRIPTIONS:
            await bot.set_my_short_description(t(lang, "bot_short_description"), language_code=language_code)


async def prepare_bot(bot: Bot, settings: Settings) -> None:
    """Take over an existing bot: disconnect an old webhook and set up menus and descriptions."""
    webhook = await bot.get_webhook_info()
    if webhook.url:
        # The bot was attached to another service (a bot builder or an old server).
        # While a webhook is set, Telegram refuses to deliver updates to this program.
        logger.warning("The bot was connected to %s — disconnecting it, this program answers from now on.",
                       urlparse(webhook.url).hostname or "another service")
        await bot.delete_webhook(drop_pending_updates=False)
    await set_commands(bot, settings)
    try:
        await set_descriptions(bot, settings)
    except TelegramAPIError as error:  # not critical for the bot to work
        logger.warning("Cannot set the bot description: %s", error)


async def start_platform(settings: Settings, bot: Bot, state: BotState, db: Database | None = None
                         ) -> tuple[Store, AppRunner] | None:
    """Start the accounting platform next to the bot, on the same database file.

    If it cannot start (for example, the port is taken), the bot keeps working without it.
    ``state`` gets the bot's name once Telegram answers (for the «Telegram орқали кириш» button).
    """
    store = Store(settings.db_path)
    try:
        await prepare_store(store, settings)
        runner = await start_web(store, settings, bot=bot, bot_username=state, db=db)
    except Exception:
        logger.exception("The accounting platform could not start; the bot keeps working without it")
        await store.close()
        return None
    if not settings.web_base_url:
        logger.warning("The platform has no public address: on Railway open Settings → Networking → "
                       "Generate Domain (port %s), or set WEB_BASE_URL.", settings.web_port)
    return store, runner


RETRY_DELAYS = (5, 15, 60, 300)  # seconds between tries while Telegram does not answer


async def run_bot(bot: Bot, db: Database, settings: Settings, dispatcher: Dispatcher, state: BotState,
                  stopping: asyncio.Event, *, with_platform: bool) -> None:
    """Answer in Telegram until ``stopping`` is set.

    Without the platform a rejected token stops the program, as it always did. With it the platform
    keeps working (people sign in with a password) and the bot tries again every few minutes.
    """
    jobs: asyncio.Task | None = None
    failures = 0
    try:
        while not stopping.is_set():
            try:
                await prepare_bot(bot, settings)
                me = await bot.get_me()
            except TelegramUnauthorizedError:
                if not with_platform:
                    raise
                state.problem = "token"
                logger.error("Telegram rejected BOT_TOKEN, so the bot is not answering; the platform keeps "
                             "working. Copy the current token from @BotFather → /mybots → API Token.")
            except (TelegramAPIError, ClientDecodeError) as error:  # no answer, or one it cannot read
                state.problem = "network"
                logger.warning("Telegram does not answer (%s); the bot tries again", error)
            except Exception:
                if not with_platform:
                    raise
                state.problem = "network"
                logger.exception("The bot could not start; the platform keeps working and the bot tries again")
            else:
                failures = 0
                state.username, state.problem = me.username or "", ""
                if with_platform:
                    await miniapp.apply_menu_button(bot, db, settings)
                if jobs is None:
                    jobs = asyncio.create_task(miniapp.daily_loop(bot, db, settings))
                logger.info("Bot @%s is running. Press Ctrl+C to stop.", me.username)
                if await _poll(bot, dispatcher, stopping):
                    return
            delay = RETRY_DELAYS[min(failures, len(RETRY_DELAYS) - 1)]
            failures += 1
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), timeout=delay)
    finally:
        if jobs is not None:
            jobs.cancel()


async def _poll(bot: Bot, dispatcher: Dispatcher, stopping: asyncio.Event) -> bool:
    """Take updates until the program stops (True) or polling breaks off with an error (False)."""
    polling = asyncio.create_task(dispatcher.start_polling(
        bot, allowed_updates=dispatcher.resolve_used_update_types(), handle_signals=False, close_bot_session=False,
    ))
    stop = asyncio.create_task(stopping.wait())
    try:
        done, _ = await asyncio.wait({polling, stop}, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        polling.cancel()
        stop.cancel()
        raise
    if polling not in done:  # stopping: let the updates being handled finish
        try:
            await dispatcher.stop_polling()
        except RuntimeError:  # polling had not started yet
            polling.cancel()
        await asyncio.gather(polling, return_exceptions=True)
        return True
    stop.cancel()
    error = None if polling.cancelled() else polling.exception()
    if error is None:
        return True
    logger.error("Polling stopped with an error; the bot starts again", exc_info=error)
    return False


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    if not settings.bot_token:
        sys.exit("BOT_TOKEN is not set. Copy .env.example to .env and put the token from @BotFather there.")
    try:
        bot = Bot(
            settings.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
        )
    except TokenValidationError:
        sys.exit("BOT_TOKEN in .env looks wrong. Copy it again from @BotFather — it looks like 123456789:AAH...")
    if not settings.admin_ids:
        logger.warning("ADMIN_IDS is empty: nobody will receive new orders and the admin panel is unavailable.")
    set_default_lang(settings.default_lang)

    db = Database(settings.db_path)
    await db.connect()
    platform: tuple[Store, AppRunner] | None = None
    stopping = asyncio.Event()  # Ctrl+C, or Railway stopping the old copy during a deploy
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(NotImplementedError, RuntimeError):  # not on Windows: Ctrl+C still works there
            loop.add_signal_handler(sig, stopping.set)
    try:
        await seed(db, settings)
        state = BotState()
        if settings.web_enabled:
            platform = await start_platform(settings, bot, state, db)
        dispatcher = create_dispatcher(db, settings, store=platform[0] if platform else None)
        await run_bot(bot, db, settings, dispatcher, state, stopping, with_platform=platform is not None)
    except TelegramUnauthorizedError:
        sys.exit("Telegram rejected BOT_TOKEN: it is wrong or was revoked. "
                 "Copy the current token from @BotFather → /mybots → API Token.")
    finally:
        if platform is not None:
            store, runner = platform
            await runner.cleanup()
            await store.close()
        await db.close()
        await bot.session.close()
