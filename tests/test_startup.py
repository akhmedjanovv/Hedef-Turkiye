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


# ------------------------------------------------- the bot does not hold the platform up

class _FakeBot:
    """get_me answers with the next outcome: an exception to raise, or the bot's name."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def get_me(self):
        from aiogram.types import User

        self.calls += 1
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return User(id=42, is_bot=True, first_name="Hedef", username=outcome)


class _FakeDispatcher:
    def __init__(self, failures: int = 0):
        self.failures = failures
        self.started = 0
        self.running = False
        self._stop = None

    def resolve_used_update_types(self):
        return ["message"]

    async def start_polling(self, bot, **options):
        import asyncio

        assert options["handle_signals"] is False and options["close_bot_session"] is False
        self.started += 1
        if self.failures:
            self.failures -= 1
            raise RuntimeError("polling broke")
        self._stop = asyncio.Event()
        self.running = True
        await self._stop.wait()
        self.running = False

    async def stop_polling(self):
        if not self.running:
            raise RuntimeError("Polling is not started")
        self._stop.set()


def _quiet_start(monkeypatch):
    from bot import main

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "prepare_bot", nothing)
    monkeypatch.setattr(main.miniapp, "apply_menu_button", nothing)
    monkeypatch.setattr(main.miniapp, "daily_loop", nothing)
    monkeypatch.setattr(main, "RETRY_DELAYS", (0.01,))
    return main


async def _until(condition, seconds: float = 3) -> None:
    import asyncio

    for _ in range(int(seconds / 0.01)):
        if condition():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("never happened")


async def test_a_refused_token_leaves_the_platform_working(monkeypatch):
    import asyncio

    from aiogram.exceptions import TelegramUnauthorizedError
    from aiogram.methods import GetMe

    from web.keys import BotState

    main = _quiet_start(monkeypatch)
    fake = _FakeBot(TelegramUnauthorizedError(method=GetMe(), message="Unauthorized"))
    state, stopping = BotState(), asyncio.Event()
    task = asyncio.create_task(main.run_bot(fake, None, make_settings(), _FakeDispatcher(), state, stopping,
                                            with_platform=True))
    await _until(lambda: fake.calls >= 3)  # it keeps trying instead of stopping the program
    assert state.problem == "token" and state.username == "" and not task.done()
    stopping.set()
    await asyncio.wait_for(task, 3)


async def test_without_the_platform_a_refused_token_stops_the_program(monkeypatch):
    import pytest
    from aiogram.exceptions import TelegramUnauthorizedError
    from aiogram.methods import GetMe

    from web.keys import BotState

    main = _quiet_start(monkeypatch)
    fake = _FakeBot(TelegramUnauthorizedError(method=GetMe(), message="Unauthorized"))
    import asyncio

    with pytest.raises(TelegramUnauthorizedError):
        await main.run_bot(fake, None, make_settings(), _FakeDispatcher(), BotState(), asyncio.Event(),
                           with_platform=False)


async def test_the_bot_waits_for_telegram_and_stops_cleanly(monkeypatch):
    import asyncio

    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import GetMe

    from web.keys import BotState

    main = _quiet_start(monkeypatch)
    down = TelegramNetworkError(method=GetMe(), message="Request timeout error")
    fake = _FakeBot(down, down, "hedefturkiye_bot")
    dispatcher, state, stopping = _FakeDispatcher(failures=1), BotState(problem="network"), asyncio.Event()
    task = asyncio.create_task(main.run_bot(fake, None, make_settings(), dispatcher, state, stopping,
                                            with_platform=True))
    await _until(lambda: dispatcher.running)
    assert fake.calls == 4  # twice no answer, then polling broke once and started again
    assert dispatcher.started == 2
    assert state.username == "hedefturkiye_bot" and state.problem == ""
    stopping.set()  # Ctrl+C or a deploy: polling is stopped properly, and run_bot returns
    await asyncio.wait_for(task, 3)
    assert not dispatcher.running


async def test_an_answer_that_cannot_be_read_is_tried_again(monkeypatch):
    import asyncio

    from aiogram.exceptions import ClientDecodeError

    from web.keys import BotState

    main = _quiet_start(monkeypatch)
    fake = _FakeBot(ClientDecodeError("Failed to deserialize object", ValueError("bad"), {}),
                    RuntimeError("something unexpected"), "hedefturkiye_bot")
    dispatcher, state, stopping = _FakeDispatcher(), BotState(), asyncio.Event()
    task = asyncio.create_task(main.run_bot(fake, None, make_settings(), dispatcher, state, stopping,
                                            with_platform=True))
    await _until(lambda: dispatcher.running)
    assert fake.calls == 3 and state.username == "hedefturkiye_bot"
    stopping.set()
    await asyncio.wait_for(task, 3)
