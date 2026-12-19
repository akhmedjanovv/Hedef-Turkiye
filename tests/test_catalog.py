"""The 🏨 section by default: hostel / apartment → district → who is it for → the request goes to the admin.

Also: «📊 Сўровлар» in the admin panel, and the cards that open instead when booking is on.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from aiogram.methods import CopyMessage, EditMessageText, ForwardMessage, SendMessage
from aiogram.types import InlineKeyboardMarkup

from bot.callbacks import (
    AdmCB,
    AudienceCB,
    CalCB,
    DistrictCB,
    FlowCB,
    KindCB,
    PlaceReqCB,
    PriceCB,
    PropActCB,
    RoomCB,
    SupportCB,
)
from bot.config import _districts
from bot.constants import DEFAULT_DISTRICTS
from bot.db import SCHEMA, Database
from bot.handlers import support
from bot.i18n import t
from bot.services.catalog import district_key, districts
from bot.services.render import stay_dates
from bot.utils import fmt_date, today
from tests.conftest import ADMIN, CLIENT, CLIENT2, _telegram, make_settings
from tests.telegram_mock import alerts, reply_keyboard, sent_texts
from tests.test_flows import choose_place, pick_date, shows_calendar, start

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


def lead_numbers(text: str) -> list[int]:
    return [int(number) for number in re.findall(r"№(\d+)", text)]


def write_admin_link(message) -> tuple[str, str]:
    """«✍️ Админга ёзиш» on a message → (the chat it opens, the text typed in for the client)."""
    [button] = [button for button in message.buttons() if button.url]
    url = urlsplit(button.url)
    return f"{url.netloc}{url.path}", parse_qs(url.query)["text"][0]


# ------------------------------------------------------------ the client side


async def test_kind_district_and_who_send_the_request_to_the_admin(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    assert tg.button_texts(CLIENT) == ["🛏 Ҳостел", "🏢 Квартира (6–12 ой)"]

    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert t(UZ, "stays_choose_district") in tg.session.last(CLIENT).text
    # No «(1)» counts: the client doesn't see the places, the admin offers them.
    assert tg.button_texts(CLIENT) == ["📍 Fatih", "📍 Zeytinburnu", "📍 Bayrampaşa", t(UZ, "btn_back")]
    await tg.press(CLIENT, data=DistrictCB(kind="apartment", d=ZEYTINBURNU))
    assert t(UZ, "stays_choose_audience") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == ["🎓 Студент", "👨‍👩‍👧 Оила", "✍️ Бошқа", t(UZ, "btn_back")]
    await tg.press(CLIENT, text=t(UZ, "btn_back"))
    assert t(UZ, "stays_choose_district") in tg.session.last(CLIENT).text
    await tg.press(CLIENT, data=DistrictCB(kind="apartment", d=ZEYTINBURNU))

    requests = await tg.press(CLIENT, data=AudienceCB(kind="apartment", d=ZEYTINBURNU, a="family"))
    [notification] = sent_texts(requests, ADMIN)
    assert "Янги сўров №1" in notification and "🏢 Квартира (6–12 ой) · 📍 Zeytinburnu" in notification
    assert "👨‍👩‍👧 Оила" in notification
    assert f'<a href="tg://user?id={CLIENT}">Ali</a> @user{CLIENT}' in notification
    # The question turns into the confirmation; no property cards.
    assert any(isinstance(m, EditMessageText) for m in requests)
    confirmation = tg.session.last(CLIENT)
    assert confirmation.text == t(
        UZ, "lead_sent", kind="🏢 Квартира (6–12 ой)", district="Zeytinburnu", audience="👨‍👩‍👧 Оила\n",
        dates="", hint=t(UZ, "lead_hint_button"),
    )
    assert confirmation.buttons()[0].text == t(UZ, "btn_write_admin")
    # It opens the admin's own chat with the client's message already typed in.
    assert write_admin_link(confirmation) == (
        "t.me/hedef_manager",
        "Ассалому алайкум! Ботда сўров қолдирдим: Квартира (6–12 ой), Zeytinburnu тумани, ким учун: Оила.",
    )
    [lead] = await db.list_leads(limit=10)
    assert (lead.user_id, lead.kind, lead.district, lead.audience, lead.note) == (
        CLIENT, "apartment", "Zeytinburnu", "family", None
    )

    # Whatever the client writes next reaches the admin; the admin's «Reply» comes back.
    requests = await tg.send(CLIENT, "Бюджет 600$ гача")
    assert any(isinstance(m, ForwardMessage) and m.chat_id == ADMIN for m in requests)
    requests = await tg.send(ADMIN, "2+1 бор, 650$", reply_to=last_notification(tg, ADMIN, "Янги сўров"))
    assert t(UZ, "support_reply_header") in sent_texts(requests, CLIENT)
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
    # Any menu button leaves the chat with the admin.
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    assert tg.button_texts(CLIENT) == ["🛏 Ҳостел", "🏢 Квартира (6–12 ой)"]


async def test_other_asks_the_client_to_write_and_the_text_goes_to_the_admin(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await start(tg, CLIENT, lang="ru")
    await tg.send(CLIENT, t("ru", "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=FATIH))
    requests = await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=FATIH, a="other"))
    assert sent_texts(requests) == [t("ru", "ask_other_text")]
    assert reply_keyboard(requests) == [t("ru", "btn_cancel")]
    requests = await tg.send(CLIENT, "x")
    assert sent_texts(requests) == [t("ru", "bad_other_text")]

    requests = await tg.send(CLIENT, "2 нафар  ишчи, 3 ойга")
    saved, calendar = sent_texts(requests, CLIENT)
    assert saved == t("ru", "other_text_saved", text="2 нафар ишчи, 3 ойга")
    assert t("ru", "btn_stays") in reply_keyboard(requests)  # the main menu is back
    # A hostel also needs the days; nothing reaches the admin before that.
    assert calendar.startswith("<b>🛏 Хостел · 📍 Fatih</b>\n✍️ Другое: «2 нафар ишчи, 3 ойга»\n\n")
    assert t("ru", "ask_check_in") in calendar and shows_calendar(tg, CLIENT)
    assert not sent_texts(requests, ADMIN)

    check_in, check_out = today() + timedelta(days=2), today() + timedelta(days=92)  # «3 ойга»
    await pick_date(tg, CLIENT, check_in)
    requests = await pick_date(tg, CLIENT, check_out)
    dates = stay_dates(check_in, check_out, "ru")
    assert dates.endswith(" · 90 ночей")
    assert f"🛏 Хостел · 📍 Fatih\n✍️ Другое: «2 нафар ишчи, 3 ойга»\n{dates}\n" in tg.session.last(CLIENT).text
    assert t("ru", "btn_write_admin") in tg.button_texts(CLIENT)
    assert write_admin_link(tg.session.last(CLIENT))[1] == (
        "Здравствуйте! Пишу по запросу из бота: Хостел, район Fatih, для кого: 2 нафар ишчи, 3 ойга, "
        f"с {check_in:%d.%m.%Y} по {check_out:%d.%m.%Y}."
    )
    [request] = sent_texts(requests, ADMIN)  # the admin reads it in their own language
    admin_dates = stay_dates(check_in, check_out, UZ)
    assert f"🛏 Ҳостел · 📍 Fatih\n✍️ Бошқа: «2 нафар ишчи, 3 ойга»\n{admin_dates}\n" in request
    [lead] = await db.list_leads(limit=10)
    assert (lead.audience, lead.note, lead.check_in, lead.check_out) == (
        "other", "2 нафар ишчи, 3 ойга", check_in, check_out
    )


async def test_hostel_request_asks_from_which_day_to_which_day(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=FATIH))
    requests = await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=FATIH, a="student"))
    # District → who it is for → the check-in day; the admin hears nothing yet.
    assert not sent_texts(requests, ADMIN)
    question = tg.session.last(CLIENT).text
    assert question == f"<b>🛏 Ҳостел · 📍 Fatih</b>\n🎓 Студент\n\n{t(UZ, 'ask_check_in')}"
    assert any(isinstance(m, EditMessageText) for m in requests)  # the question turns into the calendar
    yesterday = today() - timedelta(days=1)
    requests = await tg.press_raw(
        CLIENT, CalCB(act="day", y=yesterday.year, m=yesterday.month, d=yesterday.day).pack(), tg.session.last(CLIENT)
    )
    assert alerts(requests) == [t(UZ, "date_unavailable")]
    # «⬅️ Орқага» goes back to «who is it for».
    await tg.press(CLIENT, data=FlowCB(act="back"))
    assert t(UZ, "stays_choose_audience") in tg.session.last(CLIENT).text
    await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=FATIH, a="student"))

    check_in, check_out = today() + timedelta(days=40), today() + timedelta(days=47)  # a later month: ▶️
    requests = await pick_date(tg, CLIENT, check_in)
    assert not sent_texts(requests, ADMIN)
    question = tg.session.last(CLIENT).text
    assert t(UZ, "line_check_in", date=fmt_date(check_in, UZ)) in question and t(UZ, "ask_check_out") in question
    # Check-out can't be the check-in day or before it.
    for day in (check_in, check_in - timedelta(days=1)):
        requests = await tg.press_raw(
            CLIENT, CalCB(act="day", y=day.year, m=day.month, d=day.day).pack(), tg.session.last(CLIENT)
        )
        assert alerts(requests) == [t(UZ, "date_unavailable")]
    # Back to the check-in day, then the days again.
    await tg.press(CLIENT, data=FlowCB(act="back"))
    question = tg.session.last(CLIENT).text
    assert t(UZ, "ask_check_in") in question and "✅" not in question
    await pick_date(tg, CLIENT, check_in)
    requests = await pick_date(tg, CLIENT, check_out)

    dates = stay_dates(check_in, check_out, UZ)
    assert dates == f"📅 <b>{fmt_date(check_in, UZ)}</b> — <b>{fmt_date(check_out, UZ)}</b> · 7 кеча"
    [notification] = sent_texts(requests, ADMIN)
    assert f"🛏 Ҳостел · 📍 Fatih\n🎓 Студент\n{dates}\n" in notification
    confirmation = tg.session.last(CLIENT)
    assert f"🛏 Ҳостел · 📍 Fatih\n🎓 Студент\n{dates}\n" in confirmation.text
    assert write_admin_link(confirmation)[1] == (
        "Ассалому алайкум! Ботда сўров қолдирдим: Ҳостел, Fatih тумани, ким учун: Студент, "
        f"{check_in:%d.%m.%Y} дан {check_out:%d.%m.%Y} гача."
    )
    [lead] = await db.list_leads(limit=10)
    assert (lead.kind, lead.audience, lead.check_in, lead.check_out) == ("hostel", "student", check_in, check_out)
    # What the client writes next still reaches the admin.
    requests = await tg.send(CLIENT, "Ассалому алайкум")
    assert any(isinstance(m, ForwardMessage) and m.chat_id == ADMIN for m in requests)

    # «🕓 Охирги сўровлар» shows the days too.
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="leads"))
    await tg.press(ADMIN, text=t(UZ, "adm_btn_recent_leads"))
    assert f"🎓 Студент\n{dates}\n🙍 " in tg.session.last(ADMIN).text

    # An apartment request still goes out right away, without days.
    requests = await choose_place(tg, CLIENT, "apartment", "Fatih", "family")
    [notification] = sent_texts(requests, ADMIN)
    assert "Янги сўров №2" in notification and "📅" not in notification
    assert "📅" not in tg.session.last(CLIENT).text


async def test_the_same_request_right_away_does_not_disturb_the_admin_again(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    requests = await choose_place(tg, CLIENT, "hostel", "Fatih", "student")
    assert len(sent_texts(requests, ADMIN)) == 1
    requests = await choose_place(tg, CLIENT, "hostel", "Fatih", "student")
    assert not sent_texts(requests, ADMIN)
    assert t(UZ, "lead_hint_button") in tg.session.last(CLIENT).text  # the client is still answered
    requests = await choose_place(tg, CLIENT, "hostel", "Fatih", "family")  # a different request
    assert len(sent_texts(requests, ADMIN)) == 1
    assert [lead.audience for lead in await db.list_leads(limit=10)] == ["family", "student"]


async def test_without_the_admin_username_there_is_no_write_button(seeded_db):
    tg = await _telegram(seeded_db, make_settings(booking_enabled=False, contact_telegram=""))
    try:
        await start(tg, ADMIN)
        await start(tg, CLIENT)
        await choose_place(tg, CLIENT, "apartment", "Bayrampaşa", "student")
        confirmation = tg.session.last(CLIENT)
        assert t(UZ, "lead_hint") in confirmation.text and not confirmation.buttons()
    finally:
        tg.close()


def test_the_typed_in_message_keeps_the_link_short():
    note = "ж" * 200
    draft = support.lead_draft("uz_cyrl", "apartment", "Bayrampaşa", "other", note)
    assert draft.endswith("ким учун: " + "ж" * (support.DRAFT_NOTE_LIMIT - 1) + "….")
    markup = support.write_admin_kb("uz_cyrl", make_settings(), draft)
    assert len(markup.inline_keyboard[0][0].url) < 1000
    assert support.write_admin_kb("uz_cyrl", make_settings(contact_telegram=""), draft) is None


async def test_districts_of_places_outside_the_list_are_added(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await db.create_property(kind="hostel", name="New Fatih Hostel", district="  fatih ")
    await db.create_property(kind="hostel", name="Sarıyer Hostel", district="Sarıyer")
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    assert tg.button_texts(CLIENT) == ["📍 Fatih", "📍 Zeytinburnu", "📍 Bayrampaşa", "📍 Sarıyer", t(UZ, "btn_back")]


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


async def test_the_default_list_has_the_15_districts_from_the_survey(seeded_db):
    assert len(DEFAULT_DISTRICTS) == 15 and DEFAULT_DISTRICTS[:3] == ("Fatih", "Zeytinburnu", "Bayrampaşa")
    tg = await _telegram(seeded_db, make_settings(booking_enabled=False, districts=DEFAULT_DISTRICTS))
    try:
        await start(tg, CLIENT)
        await tg.send(CLIENT, t(UZ, "btn_stays"))
        await tg.press(CLIENT, data=KindCB(kind="hostel"))
        message = tg.session.last(CLIENT)
        rows = [[button.text for button in row] for row in message.markup.inline_keyboard]
        assert rows[0] == ["📍 Fatih", "📍 Zeytinburnu"]  # two per row when there are many
        assert rows[-1] == [t(UZ, "btn_back")]
        assert sum(len(row) for row in rows[:-1]) == 15
        assert "📍 Başakşehir" in rows[-2]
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
    # Buttons of earlier menus: the removed «house» type and old carousels.
    requests = await tg.press_raw(CLIENT, KindCB(kind="house").pack(), old_message)
    assert t(UZ, "stays_choose_kind") in sent_texts(requests)
    for stale in ("prop:hostel:1", f"card:hostel:{FATIH}:1"):
        requests = await tg.press_raw(CLIENT, stale, tg.session.last(CLIENT))
        assert alerts(requests) == [t(UZ, "expired")]
    # Price buttons on cards sent before the request flow still reach the admin.
    requests = await tg.press_raw(CLIENT, PriceCB(pid=prop.id, a="student").pack(), tg.session.last(CLIENT))
    [request] = sent_texts(requests, ADMIN)
    assert "Нарх сўрови" in request and prop.name in request and "🎓 Студент" in request
    assert t(UZ, "price_request_sent", name=prop.name) in sent_texts(requests, CLIENT)
    requests = await tg.send(ADMIN, "1 ой — 250$", reply_to=last_notification(tg, ADMIN, "Нарх сўрови"))
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
    requests = await tg.press_raw(CLIENT, PropActCB(act="price", pid=prop.id).pack(), tg.session.last(CLIENT))
    assert any(prop.name in text for text in sent_texts(requests, ADMIN))
    # «📩 Сўров юбориш» under an old «no suitable place» message becomes a request.
    requests = await tg.press_raw(
        CLIENT, PlaceReqCB(kind="apartment", d=BAYRAMPASA, a="family").pack(), tg.session.last(CLIENT)
    )
    assert any("Янги сўров" in text for text in sent_texts(requests, ADMIN))
    assert await db.count_leads() == 1


# ------------------------------------------------------- booking mode: cards


async def test_with_booking_on_the_client_sees_the_places_that_suit_them(tg):
    db = tg.dp["db"]
    laleli, sultanahmet = await db.list_properties("hostel")
    await db.update_property(laleli.id, audience={"student"})
    await db.update_property(sultanahmet.id, audience={"family"})
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    assert tg.button_texts(CLIENT)[0] == "📍 Fatih (2)"  # how many places there are to book

    requests = await choose_place(tg, CLIENT, "hostel", "Fatih", "student")
    assert "Hedef Hostel Laleli" in tg.session.last(CLIENT).text
    assert "1 / 2" not in tg.button_texts(CLIENT)
    assert not sent_texts(requests, ADMIN)  # the client books in the bot instead
    await choose_place(tg, CLIENT, "hostel", "Fatih", "family")
    assert "Hedef Hostel Sultanahmet" in tg.session.last(CLIENT).text

    await choose_place(tg, CLIENT, "hostel", "Fatih", "other", note="Турист, 1 ҳафтага")
    assert t(UZ, "stays_no_match") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == [t(UZ, "btn_request_place"), t(UZ, "btn_back")]
    requests = await tg.press(CLIENT, data=PlaceReqCB(kind="hostel", d=FATIH, a="other"))
    [request] = sent_texts(requests, ADMIN)
    assert "Янги сўров" in request and "✍️ Бошқа: «Турист, 1 ҳафтага»" in request and "Fatih" in request
    assert t(UZ, "btn_write_admin") in tg.button_texts(CLIENT)


# ------------------------------------------------- admin: «📊 Сўровлар»


async def test_admin_sees_requests_sorted_by_district_and_who_asks(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await start(tg, CLIENT)
    await db.create_lead(CLIENT, "apartment", "Fatih", "family")
    await db.create_lead(CLIENT2, "hostel", "Fatih", "student")
    await db.create_lead(CLIENT2, "hostel", "fatih", "student")  # the same district
    await db.create_lead(CLIENT, "apartment", "Esenyurt", "other", "3 нафар <ишчи>")
    old = await db.create_lead(CLIENT, "hostel", "Zeytinburnu", "student")
    await db.conn.execute("UPDATE leads SET created_at = datetime('now', '-40 days') WHERE id = ?", (old,))
    await db.conn.commit()

    await tg.send(ADMIN, t(UZ, "btn_admin"))
    assert tg.button_texts(ADMIN)[0] == t(UZ, "adm_btn_leads", n=4)  # first, with today's number
    await tg.press(ADMIN, data=AdmCB(act="leads"))
    summary = tg.session.last(ADMIN).text
    assert "Жами: <b>5</b> та сўров" in summary
    assert "🎓 Студент: <b>3</b> · 👨‍👩‍👧 Оила: <b>1</b> · ✍️ Бошқа: <b>1</b>" in summary
    assert "🛏 Ҳостел: <b>3</b> · 🏢 Квартира: <b>2</b>" in summary
    assert [line for line in summary.splitlines() if line.startswith("📍")] == [
        "📍 <b>Fatih</b> — 3: 🎓 2 · 👨‍👩‍👧 1 (🛏 2 · 🏢 1)",
        "📍 <b>Esenyurt</b> — 1: ✍️ 1 (🏢 1)",
        "📍 <b>Zeytinburnu</b> — 1: 🎓 1 (🛏 1)",
    ]
    assert "✅ Ҳаммаси" in tg.button_texts(ADMIN)

    await tg.press(ADMIN, text="Бугун")
    summary = tg.session.last(ADMIN).text
    assert "Жами: <b>4</b> та сўров" in summary and "Zeytinburnu" not in summary
    assert "✅ Бугун" in tg.button_texts(ADMIN)

    await tg.press(ADMIN, text=t(UZ, "adm_btn_recent_leads"))
    recent = tg.session.last(ADMIN).text
    assert lead_numbers(recent) == [5, 4, 3, 2, 1]  # newest first
    assert "✍️ Бошқа: «3 нафар &lt;ишчи&gt;»" in recent
    assert f'<a href="tg://user?id={CLIENT}">Ali</a> @user{CLIENT}' in recent
    await tg.press(ADMIN, text=t(UZ, "btn_back"))
    assert "✅ Бугун" in tg.button_texts(ADMIN)  # back to the same period
    await tg.press(ADMIN, text=t(UZ, "btn_back"))
    assert t(UZ, "adm_title") == tg.session.last(ADMIN).text


async def test_requests_list_is_split_into_pages(tg_catalog):
    tg = tg_catalog
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="leads"))
    assert t(UZ, "adm_leads_empty") in tg.session.last(ADMIN).text
    await tg.press(ADMIN, text=t(UZ, "adm_btn_recent_leads"))
    assert t(UZ, "adm_recent_leads_empty") in tg.session.last(ADMIN).text

    for _ in range(12):
        await db.create_lead(CLIENT, "hostel", "Fatih", "student")
    await tg.press(ADMIN, text=t(UZ, "btn_back"))
    await tg.press(ADMIN, text=t(UZ, "adm_btn_recent_leads"))
    assert lead_numbers(tg.session.last(ADMIN).text) == list(range(12, 2, -1))
    assert "1 / 2" in tg.button_texts(ADMIN)
    await tg.press(ADMIN, text="▶️")
    assert lead_numbers(tg.session.last(ADMIN).text) == [2, 1]
    # Clients can't open it.
    await start(tg, CLIENT)
    requests = await tg.press_raw(CLIENT, AdmCB(act="leads").pack(), tg.session.last(CLIENT))
    assert alerts(requests) == [t(UZ, "expired")]


# ------------------------------------------------------- admin: properties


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
    assert t(UZ, "adm_prop_ready") in sent_texts(requests)
    buttons = inline_buttons(requests)
    assert t(UZ, "adm_btn_edit_aud") in buttons and t(UZ, "adm_btn_add_room") not in buttons
    assert not any(text.startswith("🛏 Хоналар") for text in buttons)  # rooms only matter for booking
    prop = await db.get_property(prop.id)
    assert (prop.district, prop.is_active) == ("Bayrampaşa", True)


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
    groups = await districts(db, "apartment", require_rooms=False, configured=("Fatih", "Zeytinburnu"))
    assert [(group.name, len(group.properties)) for group in groups] == [("Fatih", 2), ("Zeytinburnu", 0)]


# ------------------------------------------------------------------ settings


def test_districts_setting():
    assert _districts(" Fatih, fatih ,Zeytinburnu,, Bayrampaşa ") == ("Fatih", "Zeytinburnu", "Bayrampaşa")
    assert _districts("") == DEFAULT_DISTRICTS


async def test_database_from_an_older_version_is_brought_up_to_date(tmp_path):
    path = tmp_path / "old.db"
    old_schema = SCHEMA.split("CREATE TABLE IF NOT EXISTS leads")[0]
    old_schema = old_schema.replace("    audience     TEXT NOT NULL DEFAULT 'student,family,other',\n", "")
    old_schema = re.sub(r"    (ticket_id|header) .*\n", "", old_schema)
    assert "audience" not in old_schema and "ticket_id" not in old_schema
    old_leads = (
        "CREATE TABLE leads (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, kind TEXT NOT NULL, "
        "district TEXT NOT NULL DEFAULT '', audience TEXT NOT NULL, note TEXT, "
        "created_at TEXT NOT NULL DEFAULT (datetime('now')));"
    )
    with sqlite3.connect(path) as conn:
        conn.executescript(old_schema + old_leads)
        conn.execute("INSERT INTO properties (kind, name) VALUES ('house', 'Old house')")
        conn.execute("INSERT INTO support_links (chat_id, message_id, user_id) VALUES (?, 5, ?)", (ADMIN, CLIENT))
        conn.execute("INSERT INTO leads (user_id, kind, district, audience) VALUES (?, 'apartment', 'Fatih', 'family')",
                     (CLIENT,))
    db = Database(path)
    await db.connect()
    try:
        [prop] = await db.list_properties(include_inactive=True)
        assert prop.kind == "apartment" and prop.audience == {"student", "family", "other"}
        # Old requests have no days; new hostel requests keep them.
        check_in, check_out = today(), today() + timedelta(days=3)
        await db.create_lead(CLIENT, "hostel", "Fatih", "student", check_in=check_in, check_out=check_out)
        new, old = await db.list_leads(limit=10)
        assert (old.kind, old.check_in, old.check_out) == ("apartment", None, None)
        assert (new.kind, new.check_in, new.check_out) == ("hostel", check_in, check_out)
        # Client messages from before keep working; new ones know their request.
        assert await db.get_support_link(ADMIN, 5) == (CLIENT, None)
        ticket_id = await db.create_ticket(CLIENT)
        await db.add_support_link(ADMIN, 6, CLIENT, ticket_id, header="📩 <b>Мижоздан хабар</b>")
        assert await db.get_support_link(ADMIN, 6) == (CLIENT, ticket_id)
        assert await db.ticket_headers(ticket_id) == [(ADMIN, 6, "📩 <b>Мижоздан хабар</b>")]
    finally:
        await db.close()
