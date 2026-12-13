"""Start-up of an already existing Telegram bot."""

from __future__ import annotations

from aiogram.methods import SetMyCommands

from bot.i18n import t
from bot.main import prepare_bot
from tests.conftest import ADMIN, make_settings
from tests.telegram_mock import MockSession, make_bot


async def test_prepare_bot_takes_over_an_existing_bot():
    session = MockSession()
    session.webhook_url = "https://bot-builder.example/hook/123"  # connected to another service
    session.descriptions["ru"] = "Старое описание"  # written earlier in @BotFather
    bot = make_bot(session)

    await prepare_bot(bot, make_settings())

    assert session.webhook_url == ""  # disconnected, so polling can receive updates
    assert session.descriptions["ru"] == "Старое описание"  # existing texts are kept
    assert session.descriptions[None] == t("uz_cyrl", "bot_description")
    assert session.descriptions["en"] == t("en", "bot_description")
    assert session.short_descriptions["uz"] == t("uz_cyrl", "bot_short_description")
    admin_menus = [m for m in session.requests if isinstance(m, SetMyCommands) and m.scope is not None]
    assert admin_menus and admin_menus[0].scope.chat_id == ADMIN
    admin_commands = [command.command for command in admin_menus[0].commands]
    assert "admin" in admin_commands and "panel" in admin_commands


async def test_prepare_bot_without_webhook_does_not_delete_it():
    session = MockSession()
    await prepare_bot(make_bot(session), make_settings())
    assert not any(type(m).__name__ == "DeleteWebhook" for m in session.requests)


async def test_prepare_bot_replaces_descriptions_from_older_versions():
    from bot.main import PREVIOUS_DESCRIPTIONS, PREVIOUS_SHORT_DESCRIPTIONS

    session = MockSession()
    session.descriptions[None] = next(text for text in PREVIOUS_DESCRIPTIONS if "Истанбулда" in text)
    session.descriptions["ru"] = "Своё описание"  # written by the owner in @BotFather
    session.short_descriptions["en"] = next(text for text in PREVIOUS_SHORT_DESCRIPTIONS if "Hostels" in text)
    await prepare_bot(make_bot(session), make_settings())
    assert session.descriptions[None] == t("uz_cyrl", "bot_description")
    assert "бронь" not in session.descriptions[None]
    assert session.descriptions["ru"] == "Своё описание"
    assert session.short_descriptions["en"] == t("en", "bot_short_description")
