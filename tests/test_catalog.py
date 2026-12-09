"""Catalogue mode, the default: hostel / apartment → district → cards → «💰 Нархини билиш»."""

from __future__ import annotations

from aiogram.methods import CopyMessage, ForwardMessage, SendMessage
from aiogram.types import InlineKeyboardMarkup

from bot.callbacks import AdmCB, DistrictCB, KindCB, PropActCB, RoomCB, SupportCB
from bot.i18n import t
from bot.services.catalog import district_key
from tests.conftest import ADMIN, CLIENT
from tests.telegram_mock import alerts, reply_keyboard, sent_texts
from tests.test_flows import start

UZ = "uz_cyrl"


def inline_buttons(requests) -> list[str]:
    return [
        button.text
        for method in requests if isinstance(method, SendMessage) and isinstance(method.reply_markup, InlineKeyboardMarkup)
        for row in method.reply_markup.inline_keyboard for button in row
    ]


async def test_kind_then_district_then_cards_without_prices(tg_catalog):
    tg = tg_catalog
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    assert tg.button_texts(CLIENT) == ["🛏 Ҳостел", "🏢 Квартира (6–12 ой)"]

    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert t(UZ, "stays_choose_district") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == ["📍 Aksaray (1)", "📍 Taksim (1)", t(UZ, "btn_back")]

    await tg.press(CLIENT, data=DistrictCB(kind="apartment", d=district_key("Taksim")))
    card = tg.session.last(CLIENT).text
    assert "Taksim Studio" in card and "6–12 ойлик ижарага" in card
    assert "$" not in card  # prices come from the admin
    buttons = tg.button_texts(CLIENT)
    assert t(UZ, "btn_price") in buttons and t(UZ, "btn_book") not in buttons

    await tg.press(CLIENT, text=t(UZ, "btn_back"))
    assert t(UZ, "stays_choose_district") in tg.session.last(CLIENT).text
    await tg.press(CLIENT, text=t(UZ, "btn_back"))
    assert tg.button_texts(CLIENT) == ["🛏 Ҳостел", "🏢 Квартира (6–12 ой)"]


async def test_places_without_rooms_are_listed_and_grouped_by_district(tg_catalog):
    tg = tg_catalog
    await tg.dp["db"].create_property(kind="hostel", name="New Laleli Hostel", district="  laleli ")
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    assert tg.button_texts(CLIENT) == ["📍 Laleli (2)", "📍 Sultanahmet (1)", t(UZ, "btn_back")]
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=district_key("Laleli")))
    assert "1 / 2" in tg.button_texts(CLIENT)
    await tg.press(CLIENT, text="▶️")
    assert "New Laleli Hostel" in tg.session.last(CLIENT).text


async def test_price_request_reaches_admin_and_the_reply_comes_back(tg_catalog):
    tg = tg_catalog
    await start(tg, ADMIN)
    await start(tg, CLIENT, lang="ru")
    await tg.send(CLIENT, t("ru", "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=district_key("Laleli")))

    requests = await tg.press(CLIENT, text=t("ru", "btn_price"))
    [request] = sent_texts(requests, ADMIN)
    assert "Нарх сўрови" in request and "Hedef Hostel Laleli" in request and "Laleli" in request
    assert any("Hedef Hostel Laleli" in text for text in sent_texts(requests, CLIENT))
    assert reply_keyboard(requests) == [t("ru", "btn_main_menu")]

    # A second tap right away doesn't disturb the admins again.
    requests = await tg.press(CLIENT, text=t("ru", "btn_price"))
    assert not sent_texts(requests, ADMIN)

    # The admin replies to the request; the client gets the answer in the bot.
    notification = next(m for m in reversed(tg.session.chat(ADMIN)) if "Нарх сўрови" in (m.text or ""))
    requests = await tg.send(ADMIN, "Бир кеча — 15$", reply_to=notification)
    assert t("ru", "support_reply_header") in sent_texts(requests, CLIENT)
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)

    # Follow-up questions from the client go to the same admins.
    requests = await tg.send(CLIENT, "А на месяц?")
    assert any(isinstance(m, ForwardMessage) and m.chat_id == ADMIN for m in requests)
    requests = await tg.send(CLIENT, t("ru", "btn_main_menu"))
    assert sent_texts(requests) == [t("ru", "cancelled")]


async def test_empty_section_offers_to_write_to_the_admin(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    for prop in await db.list_properties("apartment"):
        await db.update_property(prop.id, is_active=False)
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert t(UZ, "stays_empty") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == [t(UZ, "btn_write_manager"), t(UZ, "btn_back")]
    requests = await tg.press(CLIENT, data=SupportCB(act="start"))
    assert t(UZ, "support_intro") in sent_texts(requests)


async def test_old_buttons_are_handled_after_the_update(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    prop = (await db.list_properties("hostel"))[0]
    room = (await db.list_rooms(prop.id))[0]
    await start(tg, CLIENT)
    old_message = tg.session.last(CLIENT)
    requests = await tg.press_raw(CLIENT, PropActCB(act="book", pid=prop.id).pack(), old_message)
    assert alerts(requests) == [t(UZ, "booking_off")]
    requests = await tg.press_raw(CLIENT, RoomCB(rid=room.id).pack(), old_message)
    assert alerts(requests) == [t(UZ, "booking_off")]
    # The removed «house» type and the old carousel bring the client back to the new menu.
    requests = await tg.press_raw(CLIENT, KindCB(kind="house").pack(), old_message)
    assert t(UZ, "stays_choose_kind") in sent_texts(requests)
    requests = await tg.press_raw(CLIENT, "prop:hostel:1", tg.session.last(CLIENT))
    assert alerts(requests) == [t(UZ, "expired")]


async def test_admin_adds_a_place_without_rooms_using_a_suggested_district(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="props"))
    await tg.press(ADMIN, data=AdmCB(act="prop_new"))
    assert tg.button_texts(ADMIN) == ["🛏 Ҳостел", "🏢 Квартира", t(UZ, "btn_back")]
    await tg.press(ADMIN, data=AdmCB(act="pnew", val="apartment"))
    requests = await tg.send(ADMIN, "Aksaray 1+1")
    assert reply_keyboard(requests) == ["Aksaray", "Laleli", "Sultanahmet", "Taksim", t(UZ, "btn_cancel")]
    requests = await tg.send(ADMIN, "Aksaray")  # tapped a suggested district
    assert reply_keyboard(requests) == [t(UZ, "btn_cancel")]
    await tg.send(ADMIN, "Aksaray Mah. 5")
    await tg.send(ADMIN, "6–12 ойга ижара. Нархини админдан сўранг.")
    [prop] = [p for p in await db.list_properties(include_inactive=True) if p.name == "Aksaray 1+1"]
    await tg.press(ADMIN, data=AdmCB(act="photos_done", id=prop.id))
    requests = await tg.press(ADMIN, data=AdmCB(act="loc_skip", id=prop.id))
    assert t(UZ, "adm_prop_created_visible") in sent_texts(requests)
    buttons = inline_buttons(requests)
    assert t(UZ, "adm_btn_add_room") not in buttons
    assert not any(text.startswith("🛏 Хоналар") for text in buttons)  # rooms only matter for booking

    # Clients see it right away, in the same district as the other apartment.
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert "📍 Aksaray (2)" in tg.button_texts(CLIENT)


async def test_admin_edits_district_with_suggestions(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    taksim = next(p for p in await db.list_properties("apartment") if p.district == "Taksim")
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="props"))
    await tg.press(ADMIN, data=AdmCB(act="prop", id=taksim.id))
    requests = await tg.press(ADMIN, data=AdmCB(act="pe", id=taksim.id, val="district"))
    assert "Aksaray" in reply_keyboard(requests)
    await tg.send(ADMIN, "  aksaray  ")
    assert (await db.get_property(taksim.id)).district == "aksaray"
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert tg.button_texts(CLIENT) == ["📍 Aksaray (2)", t(UZ, "btn_back")]
