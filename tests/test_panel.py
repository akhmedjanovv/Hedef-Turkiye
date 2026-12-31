"""/panel in the bot: one-time sign-in links to the accounting platform."""

from __future__ import annotations

import pytest_asyncio

from bot.callbacks import AppLoginCB
from bot.i18n import CHOOSE_LANG_TEXT, t
from tests.conftest import _DISPATCHER, ADMIN, CLIENT, _telegram, make_settings
from web import cloudflare
from web.app import prepare_store
from web.auth import (
    app_login_of,
    app_login_state,
    create_app_login,
    finish_app_login,
    peek_login_token,
    start_session,
)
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


async def test_the_app_signs_in_once_the_bot_confirms(platform):
    tg, store = platform
    code, secret = await create_app_login(store, "iPhone · Safari")
    await tg.send(ADMIN, f"/start in_{code}")  # the app's «Telegram орқали кириш» button
    question = tg.session.last(ADMIN)
    assert question.text.startswith("💼") and "iPhone · Safari" in question.text
    assert [button.text for button in question.buttons()] == [t(UZ, "btn_app_login_yes"), t(UZ, "btn_app_login_no")]

    await tg.press(ADMIN, text=t(UZ, "btn_app_login_yes"))
    assert tg.session.last(ADMIN).text == t(UZ, "panel_app_done")
    assert tg.session.last(ADMIN).buttons() == []
    user, _ = await finish_app_login(store, secret)
    assert user.telegram_id == ADMIN and user.is_admin

    await tg.press_raw(ADMIN, AppLoginCB(act="yes", code=code).pack(), tg.session.last(ADMIN))  # the old button
    assert tg.session.last(ADMIN).text == t(UZ, "panel_app_gone")


async def test_strangers_and_old_codes_cannot_confirm(platform):
    tg, store = platform
    code, secret = await create_app_login(store, "Android · Chrome")
    await tg.send(CLIENT, f"/start in_{code}")
    assert tg.session.last(CLIENT).text == t(UZ, "panel_no_access", id=CLIENT)
    await tg.press_raw(CLIENT, AppLoginCB(act="yes", code=code).pack())  # a made-up button press
    assert app_login_state(await app_login_of(store, secret)) == "waiting"

    await tg.send(ADMIN, "/start in_nosuchcode")
    assert tg.session.last(ADMIN).text == t(UZ, "panel_app_gone")

    await tg.send(ADMIN, f"/start in_{code}")
    await tg.press(ADMIN, text=t(UZ, "btn_app_login_no"))
    assert tg.session.last(ADMIN).text == t(UZ, "panel_app_refused")
    assert await finish_app_login(store, secret) is None


async def test_links_point_at_the_cloudflare_address_once_it_works(platform):
    tg, store = platform
    await store.set_setting(cloudflare.URL_SETTING, "https://hisob.hedef-global-group.workers.dev")
    await tg.send(ADMIN, "/panel")
    [button] = tg.session.last(ADMIN).buttons()
    assert button.url.startswith("https://hisob.hedef-global-group.workers.dev/login/")


async def test_a_password_change_is_told_in_the_bot(platform, seeded_db):
    import asyncio

    from web import account
    from web.auth import WebUser
    from web.keys import BOT, DB

    tg, _store = platform
    user = WebUser(id=1, telegram_id=ADMIN, name="Ali", role="admin", source="env", script="cyrl", is_active=True)
    app = {BOT: tg.bot, DB: seeded_db}
    account.tell_in_bot(app, user, "panel_password_set")
    await asyncio.gather(*account._SENDING)
    assert tg.session.last(ADMIN).text == t(UZ, "panel_password_set")
    account.tell_in_bot({BOT: None, DB: None}, user, "panel_password_cleared")  # no bot: nothing to send
    assert not account._SENDING
