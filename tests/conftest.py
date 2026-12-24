from __future__ import annotations

from datetime import date, timedelta

import pytest
import pytest_asyncio
from aiogram.fsm.storage.memory import MemoryStorage

from bot.config import Settings
from bot.db import Database
from bot.handlers import support
from bot.handlers.admin import broadcast
from bot.i18n import set_default_lang
from bot.main import create_dispatcher
from bot.seed import seed
from bot.utils import today
from tests.telegram_mock import MockSession, Telegram, make_bot

# The `web` and `admin` fixtures of the accounting platform tests, and `app_api` of the Mini App.
pytest_plugins = ("tests.web_kit", "tests.miniapp_kit")

ADMIN = 1000
ADMIN2 = 1001
ADMIN_GROUP = -100123
CLIENT = 2000
CLIENT2 = 3000

# Routers can be attached to only one dispatcher, so all tests share one and
# get a fresh database, settings and FSM storage each time.
_DISPATCHER = create_dispatcher(Database(":memory:"), Settings(bot_token="42:TEST"))


def make_settings(**overrides) -> Settings:
    values = {
        "bot_token": "42:TEST", "admin_ids": frozenset({ADMIN}), "admin_chat_id": None, "currency": "$",
        "contact_phone": "+90 555 000 00 00", "contact_telegram": "hedef_manager",
        "contact_whatsapp": "+90 555 000 00 00", "contact_instagram": "hedef.turkiye",
        "office_address": "Laleli, Fatih", "office_lat": 41.0094, "office_lon": 28.9561,
        "booking_enabled": True, "districts": ("Fatih", "Zeytinburnu", "Bayrampaşa"),
    }
    values.update(overrides)
    return Settings(**values)


@pytest_asyncio.fixture
async def db():
    database = Database(":memory:")
    await database.connect()
    yield database
    await database.close()


@pytest_asyncio.fixture
async def seeded_db(db):
    await seed(db, make_settings())
    return db


async def _telegram(database: Database, settings: Settings) -> Telegram:
    set_default_lang(settings.default_lang)
    broadcast.SEND_DELAY = 0
    support.reset_recent_requests()
    _DISPATCHER["db"] = database
    _DISPATCHER["settings"] = settings
    _DISPATCHER.fsm.storage = MemoryStorage()
    session = MockSession()
    return Telegram(dp=_DISPATCHER, bot=make_bot(session), session=session)


@pytest_asyncio.fixture
async def tg(seeded_db):
    telegram = await _telegram(seeded_db, make_settings())
    yield telegram
    telegram.close()


@pytest_asyncio.fixture
async def tg_group(seeded_db):
    """Notifications go to an admin group instead of private chats."""
    telegram = await _telegram(seeded_db, make_settings(admin_chat_id=ADMIN_GROUP))
    yield telegram
    telegram.close()


@pytest_asyncio.fixture
async def tg_team(seeded_db):
    """Two admins and their group, with the production default (clients send requests, booking off)."""
    settings = make_settings(admin_ids=frozenset({ADMIN, ADMIN2}), admin_chat_id=ADMIN_GROUP, booking_enabled=False)
    telegram = await _telegram(seeded_db, settings)
    yield telegram
    telegram.close()


@pytest_asyncio.fixture
async def tg_empty(db):
    telegram = await _telegram(db, make_settings())
    yield telegram
    telegram.close()


@pytest_asyncio.fixture
async def tg_catalog(seeded_db):
    """The production default: browse places and ask the admin for prices, booking off."""
    telegram = await _telegram(seeded_db, make_settings(booking_enabled=False))
    yield telegram
    telegram.close()


@pytest.fixture
def future():
    """future(n) → the date n days from today (Istanbul time)."""
    return lambda days: today() + timedelta(days=days)


def month_steps(target: date) -> int:
    base = today()
    return (target.year - base.year) * 12 + target.month - base.month
