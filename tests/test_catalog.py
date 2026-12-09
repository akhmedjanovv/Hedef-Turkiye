"""Catalogue mode, the default: hostel / apartment → district → who is it for → cards → ask the price."""

from __future__ import annotations

import sqlite3

from aiogram.methods import CopyMessage, ForwardMessage, SendMessage
from aiogram.types import InlineKeyboardMarkup

from bot.callbacks import AdmCB, AudienceCB, DistrictCB, KindCB, PlaceReqCB, PropActCB, RoomCB, SupportCB
from bot.config import _districts
from bot.constants import DEFAULT_DISTRICTS
from bot.db import SCHEMA, Database
from bot.i18n import t
from bot.services.catalog import district_key
from tests.conftest import ADMIN, CLIENT, _telegram, make_settings
from tests.telegram_mock import alerts, reply_keyboard, sent_texts
from tests.test_flows import open_cards, start

UZ = "uz_cyrl"
FATIH, ZEYTINBURNU, BAYRAMPASA = (district_key(name) for name in ("Fatih", "Zeytinburnu", "Bayrampaşa"))


def inline_buttons(requests) -> list[str]:
    return [
        button.text
        for method in requests if isinstance(method, SendMessage) and isinstance(method.reply_markup, InlineKeyboardMarkup)
        for row in method.reply_markup.inline_keyboard for button in row
    ]


def last_notification(tg, chat_id: int, marker: str):
    return next(m for m in reversed(tg.session.chat(chat_id)) if marker in (m.text or ""))


async def test_kind_district_audience_then_cards_without_prices(tg_catalog):
    tg = tg_catalog
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    assert tg.button_texts(CLIENT) == ["🛏 Ҳостел", "🏢 Квартира (6–12 ой)"]

    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert t(UZ, "stays_choose_district") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == ["📍 Fatih (1)", "📍 Zeytinburnu (1)", "📍 Bayrampaşa", t(UZ, "btn_back")]

    await tg.press(CLIENT, data=DistrictCB(kind="apartment", d=ZEYTINBURNU))
    assert t(UZ, "stays_choose_audience") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == ["🎓 Студент", "👨‍👩‍👧 Оила", "✍️ Бошқа", t(UZ, "btn_back")]

    await tg.press(CLIENT, data=AudienceCB(kind="apartment", d=ZEYTINBURNU, a="family"))
    card = tg.session.last(CLIENT).text
    assert "Zeytinburnu Studio" in card and "6–12 ойлик ижарага" in card
    assert "$" not in card  # prices come from the admin
    buttons = tg.button_texts(CLIENT)
    assert t(UZ, "btn_price") in buttons and t(UZ, "btn_book") not in buttons

    await tg.press(CLIENT, text=t(UZ, "btn_back"))
    assert t(UZ, "stays_choose_audience") in tg.session.last(CLIENT).text
    await tg.press(CLIENT, text=t(UZ, "btn_back"))
    assert t(UZ, "stays_choose_district") in tg.session.last(CLIENT).text
    await tg.press(CLIENT, text=t(UZ, "btn_back"))
    assert tg.button_texts(CLIENT) == ["🛏 Ҳостел", "🏢 Квартира (6–12 ой)"]


async def test_cards_are_filtered_by_who_the_place_is_for(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    laleli, sultanahmet = await db.list_properties("hostel")
    await db.update_property(laleli.id, audience={"student"})
    await db.update_property(sultanahmet.id, audience={"family"})
    await start(tg, CLIENT)

    await open_cards(tg, CLIENT, "hostel", "Fatih", "student")
    assert "Hedef Hostel Laleli" in tg.session.last(CLIENT).text
    assert "1 / 2" not in tg.button_texts(CLIENT)
    await open_cards(tg, CLIENT, "hostel", "Fatih", "family")
    assert "Hedef Hostel Sultanahmet" in tg.session.last(CLIENT).text
    await open_cards(tg, CLIENT, "hostel", "Fatih", "other")
    assert t(UZ, "stays_no_match") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == [t(UZ, "btn_request_place"), t(UZ, "btn_back")]


async def test_place_request_from_a_district_without_places(tg_catalog):
    tg = tg_catalog
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    await open_cards(tg, CLIENT, "apartment", "Bayrampaşa", "family")
    assert t(UZ, "stays_no_match") in tg.session.last(CLIENT).text

    requests = await tg.press(CLIENT, data=PlaceReqCB(kind="apartment", d=BAYRAMPASA, a="family"))
    [request] = sent_texts(requests, ADMIN)
    assert "Жой сўрови" in request and "Квартира (6–12 ой)" in request
    assert "Bayrampaşa" in request and "👨‍👩‍👧 Оила" in request
    assert t(UZ, "place_request_sent") in sent_texts(requests, CLIENT)
    requests = await tg.press(CLIENT, data=PlaceReqCB(kind="apartment", d=BAYRAMPASA, a="family"))
    assert not sent_texts(requests, ADMIN)  # no second notification for the same request

    requests = await tg.send(ADMIN, "Bayrampaşa'да 2+1 бор, 700$", reply_to=last_notification(tg, ADMIN, "Жой сўрови"))
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)


async def test_price_request_says_who_asks_and_the_reply_comes_back(tg_catalog):
    tg = tg_catalog
    await start(tg, ADMIN)
    await start(tg, CLIENT, lang="ru")
    await tg.send(CLIENT, t("ru", "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=FATIH))
    await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=FATIH, a="student"))

    requests = await tg.press(CLIENT, text=t("ru", "btn_price"))
    [request] = sent_texts(requests, ADMIN)
    assert "Нарх сўрови" in request and "Hedef Hostel Laleli" in request and "🎓 Студент" in request
    assert any("Hedef Hostel Laleli" in text for text in sent_texts(requests, CLIENT))
    assert reply_keyboard(requests) == [t("ru", "btn_main_menu")]
    requests = await tg.press(CLIENT, text=t("ru", "btn_price"))
    assert not sent_texts(requests, ADMIN)  # a second tap right away doesn't disturb the admins

    requests = await tg.send(ADMIN, "1 ой — 250$", reply_to=last_notification(tg, ADMIN, "Нарх сўрови"))
    assert t("ru", "support_reply_header") in sent_texts(requests, CLIENT)
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
    requests = await tg.send(CLIENT, "А с завтраком?")
    assert any(isinstance(m, ForwardMessage) and m.chat_id == ADMIN for m in requests)
    requests = await tg.send(CLIENT, t("ru", "btn_main_menu"))
    assert sent_texts(requests) == [t("ru", "cancelled")]


async def test_places_without_rooms_are_listed_and_grouped_by_district(tg_catalog):
    tg = tg_catalog
    await tg.dp["db"].create_property(kind="hostel", name="New Fatih Hostel", district="  fatih ")
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    assert tg.button_texts(CLIENT)[0] == "📍 Fatih (3)"
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=FATIH))
    await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=FATIH, a="family"))
    assert "1 / 3" in tg.button_texts(CLIENT)


async def test_without_any_districts_the_section_offers_to_write_to_the_admin(seeded_db):
    tg = await _telegram(seeded_db, make_settings(booking_enabled=False, districts=()))
    try:
        for prop in await seeded_db.list_properties("apartment"):
            await seeded_db.update_property(prop.id, is_active=False)
        await start(tg, CLIENT)
        await tg.send(CLIENT, t(UZ, "btn_stays"))
        await tg.press(CLIENT, data=KindCB(kind="apartment"))
        assert t(UZ, "stays_empty") in tg.session.last(CLIENT).text
        assert tg.button_texts(CLIENT) == [t(UZ, "btn_write_manager"), t(UZ, "btn_back")]
        requests = await tg.press(CLIENT, data=SupportCB(act="start"))
        assert t(UZ, "support_intro") in sent_texts(requests)
    finally:
        tg.close()


async def test_old_buttons_are_handled_after_the_update(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    prop = (await db.list_properties("hostel"))[0]
    room = (await db.list_rooms(prop.id))[0]
    await start(tg, CLIENT)
    old_message = tg.session.last(CLIENT)
    requests = await tg.press_raw(CLIENT, PropActCB(act="book", pid=prop.id).pack(), old_message)
    assert alerts(requests) == [t(UZ, "booking_off")]
    requests = await tg.press_raw(CLIENT, RoomCB(rid=room.id).pack(), old_message)
    assert alerts(requests) == [t(UZ, "booking_off")]
    # Buttons of earlier menus: the removed «house» type, old carousels and the old price button.
    requests = await tg.press_raw(CLIENT, KindCB(kind="house").pack(), old_message)
    assert t(UZ, "stays_choose_kind") in sent_texts(requests)
    for stale in ("prop:hostel:1", f"card:hostel:{FATIH}:1"):
        requests = await tg.press_raw(CLIENT, stale, tg.session.last(CLIENT))
        assert alerts(requests) == [t(UZ, "expired")]
    requests = await tg.press_raw(CLIENT, PropActCB(act="price", pid=prop.id).pack(), tg.session.last(CLIENT))
    assert any(prop.name in text for text in sent_texts(requests, ADMIN))


async def test_admin_adds_a_place_without_rooms_in_a_chosen_district(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="props"))
    await tg.press(ADMIN, data=AdmCB(act="prop_new"))
    assert tg.button_texts(ADMIN) == ["🛏 Ҳостел", "🏢 Квартира", t(UZ, "btn_back")]
    await tg.press(ADMIN, data=AdmCB(act="pnew", val="apartment"))
    requests = await tg.send(ADMIN, "Bayrampaşa 2+1")
    assert reply_keyboard(requests) == ["Fatih", "Zeytinburnu", "Bayrampaşa", t(UZ, "btn_cancel")]
    requests = await tg.send(ADMIN, "Bayrampaşa")  # tapped a suggested district
    assert reply_keyboard(requests) == [t(UZ, "btn_cancel")]
    await tg.send(ADMIN, "Kartaltepe Mah. 5")
    await tg.send(ADMIN, "6–12 ойга ижара. Нархини админдан сўранг.")
    [prop] = [p for p in await db.list_properties(include_inactive=True) if p.name == "Bayrampaşa 2+1"]
    await tg.press(ADMIN, data=AdmCB(act="photos_done", id=prop.id))
    requests = await tg.press(ADMIN, data=AdmCB(act="loc_skip", id=prop.id))
    assert t(UZ, "adm_prop_created_visible") in sent_texts(requests)
    buttons = inline_buttons(requests)
    assert t(UZ, "adm_btn_edit_aud") in buttons and t(UZ, "adm_btn_add_room") not in buttons
    assert not any(text.startswith("🛏 Хоналар") for text in buttons)  # rooms only matter for booking

    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert "📍 Bayrampaşa (1)" in tg.button_texts(CLIENT)


async def test_admin_sets_who_a_place_is_for(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    prop = (await db.list_properties("hostel"))[0]
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="props"))
    await tg.press(ADMIN, data=AdmCB(act="prop", id=prop.id))
    assert "🎓 Студент, 👨‍👩‍👧 Оила, ✍️ Бошқа" in tg.session.last(ADMIN).text
    await tg.press(ADMIN, text=t(UZ, "adm_btn_edit_aud"))
    await tg.press(ADMIN, text="✅ 👨‍👩‍👧 Оила")
    await tg.press(ADMIN, text="✅ ✍️ Бошқа")
    assert (await db.get_property(prop.id)).audience == {"student"}
    requests = await tg.press(ADMIN, text="✅ 🎓 Студент")  # the last one can't be removed
    assert alerts(requests) == [t(UZ, "adm_audience_min")]
    await tg.press(ADMIN, text="⬜ 👨‍👩‍👧 Оила")
    assert (await db.get_property(prop.id)).audience == {"student", "family"}
    await tg.press(ADMIN, text=t(UZ, "btn_done"))
    assert "🎓 Студент, 👨‍👩‍👧 Оила" in tg.session.last(ADMIN).text


async def test_admin_moves_a_place_to_another_district(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    studio = next(p for p in await db.list_properties("apartment") if p.district == "Zeytinburnu")
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="props"))
    await tg.press(ADMIN, data=AdmCB(act="prop", id=studio.id))
    requests = await tg.press(ADMIN, data=AdmCB(act="pe", id=studio.id, val="district"))
    assert reply_keyboard(requests)[:3] == ["Fatih", "Zeytinburnu", "Bayrampaşa"]
    await tg.send(ADMIN, "  fatih  ")
    assert (await db.get_property(studio.id)).district == "fatih"
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert tg.button_texts(CLIENT) == ["📍 Fatih (2)", "📍 Zeytinburnu", "📍 Bayrampaşa", t(UZ, "btn_back")]


def test_districts_setting():
    assert _districts(" Fatih, fatih ,Zeytinburnu,, Bayrampaşa ") == ("Fatih", "Zeytinburnu", "Bayrampaşa")
    assert _districts("") == DEFAULT_DISTRICTS


async def test_database_from_an_older_version_gets_the_audience_column(tmp_path):
    path = tmp_path / "old.db"
    old_schema = SCHEMA.replace("    audience     TEXT NOT NULL DEFAULT 'student,family,other',\n", "")
    assert old_schema != SCHEMA
    with sqlite3.connect(path) as conn:
        conn.executescript(old_schema)
        conn.execute("INSERT INTO properties (kind, name) VALUES ('house', 'Old house')")
    db = Database(path)
    await db.connect()
    try:
        [prop] = await db.list_properties(include_inactive=True)
        assert prop.kind == "apartment" and prop.audience == {"student", "family", "other"}
    finally:
        await db.close()


async def test_other_asks_the_client_to_write_and_the_text_goes_to_the_admin(tg_catalog):
    tg = tg_catalog
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=FATIH))
    requests = await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=FATIH, a="other"))
    assert sent_texts(requests) == [t(UZ, "ask_other_text")]
    assert reply_keyboard(requests) == [t(UZ, "btn_cancel")]
    requests = await tg.send(CLIENT, "x")
    assert sent_texts(requests) == [t(UZ, "bad_other_text")]

    requests = await tg.send(CLIENT, "2 нафар  ишчи, 3 ойга")
    assert t(UZ, "other_text_saved", text="2 нафар ишчи, 3 ойга") in sent_texts(requests)
    assert t(UZ, "btn_stays") in reply_keyboard(requests)  # the main menu is back
    assert "Hedef Hostel Laleli" in tg.session.last(CLIENT).text
    requests = await tg.press(CLIENT, text=t(UZ, "btn_price"))
    [request] = sent_texts(requests, ADMIN)
    assert "✍️ Бошқа: «2 нафар ишчи, 3 ойга»" in request


async def test_other_in_a_district_without_places_sends_the_text_with_the_request(tg_catalog):
    tg = tg_catalog
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    await open_cards(tg, CLIENT, "apartment", "Bayrampaşa", "other", note="Турист, 1 ҳафтага")
    assert t(UZ, "stays_no_match") in tg.session.last(CLIENT).text
    requests = await tg.press(CLIENT, data=PlaceReqCB(kind="apartment", d=BAYRAMPASA, a="other"))
    [request] = sent_texts(requests, ADMIN)
    assert "✍️ Бошқа: «Турист, 1 ҳафтага»" in request and "Bayrampaşa" in request


async def test_the_default_list_has_the_15_districts_from_the_survey(seeded_db):
    assert len(DEFAULT_DISTRICTS) == 15 and DEFAULT_DISTRICTS[:3] == ("Fatih", "Zeytinburnu", "Bayrampaşa")
    tg = await _telegram(seeded_db, make_settings(booking_enabled=False, districts=DEFAULT_DISTRICTS))
    try:
        await start(tg, CLIENT)
        await tg.send(CLIENT, t(UZ, "btn_stays"))
        await tg.press(CLIENT, data=KindCB(kind="hostel"))
        message = tg.session.last(CLIENT)
        rows = [[button.text for button in row] for row in message.markup.inline_keyboard]
        assert rows[0] == ["📍 Fatih (2)", "📍 Zeytinburnu"]  # two per row when there are many
        assert rows[-1] == [t(UZ, "btn_back")]
        assert sum(len(row) for row in rows[:-1]) == 15
        assert "📍 Başakşehir" in rows[-2]
    finally:
        tg.close()
