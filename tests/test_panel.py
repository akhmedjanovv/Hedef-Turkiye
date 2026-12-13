"""/panel in the bot: one-time sign-in links to the accounting platform."""

from __future__ import annotations

import pytest_asyncio

from bot.i18n import CHOOSE_LANG_TEXT, t
from tests.conftest import _DISPATCHER, ADMIN, CLIENT, _telegram, make_settings
from web.app import prepare_store
from web.auth import peek_login_token, start_session
from web.store import Store

UZ = "uz_cyrl"
BASE = "https://hisob.example.com"


@pytest_asyncio.fixture
async def platform(seeded_db, tmp_path):
    """The bot with the platform running, as in bot/main.py."""
    settings = make_settings(web_base_url=BASE)
    store = Store(tmp_path / "web.db")
    await prepare_store(store, settings)
    telegram = await _telegram(seeded_db, settings)
    _DISPATCHER["store"] = store
    yield telegram, store
    _DISPATCHER.workflow_data.pop("store", None)
    telegram.close()
    await store.close()


def link_token(tg, chat_id: int) -> str:
    [button] = tg.session.last(chat_id).buttons()
    assert button.text == t(UZ, "btn_open_panel")
    assert button.url.startswith(f"{BASE}/login/")
    return button.url.rsplit("/", 1)[1]


async def test_admin_gets_a_one_time_sign_in_link(platform):
    tg, store = platform
    await tg.send(ADMIN, "/panel")
    assert tg.session.last(ADMIN).text == t(UZ, "panel_link", minutes=10)
    token = link_token(tg, ADMIN)

    user = await peek_login_token(store, token)  # opening the page does not use the link up
    assert user is not None and user.telegram_id == ADMIN and user.is_admin
    assert await start_session(store, token) is not None
    assert await start_session(store, token) is None  # the link works only once


async def test_admin_menu_has_the_platform_button(platform):
    tg, store = platform
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    assert tg.button_texts(ADMIN)[-1] == t(UZ, "adm_btn_panel")
    await tg.press(ADMIN, text=t(UZ, "adm_btn_panel"))
    assert await peek_login_token(store, link_token(tg, ADMIN)) is not None


async def test_staff_get_links_and_strangers_get_their_id(platform):
    tg, store = platform
    await tg.send(CLIENT, "/panel")
    message = tg.session.last(CLIENT)
    assert message.text == t(UZ, "panel_no_access", id=CLIENT)
    assert message.buttons() == []

    # An admin adds the person in «Созламалар → Фойдаланувчилар».
    await store.execute("INSERT INTO web_users (telegram_id, name, role) VALUES (?, 'Ali', 'staff')", (CLIENT,))
    await tg.send(CLIENT, "/start panel")  # the «Ботни очиш» button on the platform's sign-in page
    user = await peek_login_token(store, link_token(tg, CLIENT))
    assert user is not None and user.telegram_id == CLIENT and not user.is_admin

    await store.execute("UPDATE web_users SET is_active = 0 WHERE telegram_id = ?", (CLIENT,))
    await tg.send(CLIENT, "/panel")
    assert tg.session.last(CLIENT).text == t(UZ, "panel_no_access", id=CLIENT)


async def test_plain_start_still_opens_the_bot(platform):
    tg, _ = platform
    await tg.send(CLIENT, "/start")
    assert tg.session.last(CLIENT).text == CHOOSE_LANG_TEXT


async def test_panel_says_what_is_missing(seeded_db, tmp_path):
    settings = make_settings()  # no public address yet
    store = Store(tmp_path / "web.db")
    await prepare_store(store, settings)
    tg = await _telegram(seeded_db, settings)
    try:
        await tg.send(ADMIN, "/panel")  # the platform is not running
        assert tg.session.last(ADMIN).text == t(UZ, "panel_disabled")

        _DISPATCHER["store"] = store
        await tg.send(ADMIN, "/panel")
        assert tg.session.last(ADMIN).text == t(UZ, "panel_no_url")

        # On a computer, a local address is sent as text: Telegram refuses such buttons.
        _DISPATCHER["settings"] = make_settings(web_base_url="http://localhost:8080")
        await tg.send(ADMIN, "/panel")
        message = tg.session.last(ADMIN)
        assert message.buttons() == [] and "http://localhost:8080/login/" in message.text
    finally:
        _DISPATCHER.workflow_data.pop("store", None)
        tg.close()
        await store.close()
