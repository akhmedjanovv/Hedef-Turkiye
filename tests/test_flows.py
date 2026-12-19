"""End-to-end dialogs: updates go through the real dispatcher, Telegram is faked by MockSession."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

from aiogram.methods import CopyMessage, EditMessageText, ForwardMessage, SendPhoto, SendVenue, SetMessageReaction

from bot.callbacks import (
    AdmCB,
    AudienceCB,
    CalCB,
    DistrictCB,
    FlowCB,
    KindCB,
    LangCB,
    ModCB,
    NumCB,
    OrderCB,
    PropActCB,
    RoomCB,
    SupportCB,
    TicketCB,
    TrCB,
)
from bot.handlers.admin import broadcast
from bot.i18n import t
from bot.services.catalog import district_key
from bot.services.tickets import short_time
from bot.utils import today
from tests.conftest import ADMIN, ADMIN2, ADMIN_GROUP, CLIENT, CLIENT2, _telegram, make_settings
from tests.telegram_mock import Telegram, alerts, reply_keyboard, sent_texts

UZ = "uz_cyrl"


# ------------------------------------------------------------------- helpers


async def start(tg: Telegram, user_id: int, lang: str = UZ) -> None:
    await tg.send(user_id, "/start")
    await tg.press(user_id, data=LangCB(code=lang))


def last_buttons(tg: Telegram, chat_id: int) -> list[str]:
    return [button.callback_data for button in tg.session.last(chat_id).buttons()]


async def pick_date(tg: Telegram, chat_id: int, day: date):
    """Press the day in the calendar, flipping months with ▶️ when needed."""
    target = CalCB(act="day", y=day.year, m=day.month, d=day.day).pack()
    for _ in range(15):
        if target in last_buttons(tg, chat_id):
            return await tg.press(chat_id, data=target)
        next_month = next(
            button for button in tg.session.last(chat_id).buttons()
            if button.text == "▶️" and button.callback_data.startswith("cal:nav")
        )
        await tg.press(chat_id, data=next_month.callback_data)
    raise AssertionError(f"{day} is not reachable in the calendar")


async def room_by_price(tg: Telegram, prop_name: str, price: float):
    db = tg.dp["db"]
    prop = next(p for p in await db.list_properties() if p.name == prop_name)
    room = next(r for r in await db.list_rooms(prop.id) if r.price == price)
    return prop, room


async def book_stay(tg: Telegram, user_id: int, prop_id: int, room_id: int, check_in: date, check_out: date,
                    guests: int, *, name: str = "Ali Valiyev", lang: str = UZ):
    await tg.press_raw(user_id, PropActCB(act="book", pid=prop_id).pack(), tg.session.last(user_id))
    if RoomCB(rid=room_id).pack() in last_buttons(tg, user_id):
        await tg.press(user_id, data=RoomCB(rid=room_id))
    await pick_date(tg, user_id, check_in)
    await pick_date(tg, user_id, check_out)
    if NumCB(n=guests).pack() in last_buttons(tg, user_id):
        await tg.press(user_id, data=NumCB(n=guests))
    await tg.send(user_id, name)
    await tg.send(user_id, "+998 90 123 45 67")
    await tg.send(user_id, t(lang, "btn_skip"))
    return await tg.press(user_id, data=FlowCB(act="confirm"))


# ---------------------------------------------------------------- start/lang


async def test_start_asks_for_language_then_shows_main_menu(tg):
    requests = await tg.send(CLIENT, "/start")
    assert "Тилни танланг" in sent_texts(requests)[0]
    requests = await tg.press(CLIENT, data=LangCB(code="uz_latn"))
    assert "Assalomu alaykum" in sent_texts(requests)[0]
    assert "🏨 Yashash joylari" in reply_keyboard(requests)
    assert t("uz_latn", "btn_admin") not in reply_keyboard(requests)  # not an admin
    user = await tg.dp["db"].get_user(CLIENT)
    assert user.lang == "uz_latn"

    # Second /start goes straight to the menu; Latin buttons work.
    requests = await tg.send(CLIENT, "/start")
    assert "Assalomu alaykum" in sent_texts(requests)[0]
    requests = await tg.send(CLIENT, "🏨 Yashash joylari")
    assert "Qanday turdagi joy kerak?" in sent_texts(requests)[0]


async def test_admin_sees_admin_button_and_can_switch_language(tg):
    await start(tg, ADMIN)
    requests = await tg.send(ADMIN, t(UZ, "btn_lang"))
    assert sent_texts(requests) == [t(UZ, "choose_lang")]
    requests = await tg.press(ADMIN, data=LangCB(code="ru"))
    assert t("ru", "lang_changed") in sent_texts(requests)
    assert t("ru", "btn_admin") in reply_keyboard(requests)
    requests = await tg.send(ADMIN, t("ru", "btn_info"))
    assert "Полезная информация" in sent_texts(requests)[0]
    requests = await tg.press(ADMIN, text=t("ru", "info_btn_transport"))
    assert "Istanbulkart" in sent_texts(requests)[0]


# ---------------------------------------------------------------- catalogue


FATIH = district_key("Fatih")


def shows_calendar(tg: Telegram, chat_id: int) -> bool:
    return any((data or "").startswith("cal:day") for data in last_buttons(tg, chat_id))


async def choose_place(tg: Telegram, user_id: int, kind: str, district: str, audience: str, note: str = "2 нафар ишчи",
                       dates: tuple[date, date] | None = None):
    """🏨 → kind → district → who is it for (for «✍️ Бошқа» the client also writes ``note``).

    With booking off this sends the request to the admins (a hostel request first asks for the days:
    ``dates``, tomorrow → in 3 days by default); with booking on the cards open.
    """
    await tg.send(user_id, t(UZ, "btn_stays"))
    await tg.press(user_id, data=KindCB(kind=kind))
    await tg.press(user_id, data=DistrictCB(kind=kind, d=district_key(district)))
    requests = await tg.press(user_id, data=AudienceCB(kind=kind, d=district_key(district), a=audience))
    if audience == "other":
        requests = await tg.send(user_id, note)
    if shows_calendar(tg, user_id):
        check_in, check_out = dates or (today() + timedelta(days=1), today() + timedelta(days=3))
        await pick_date(tg, user_id, check_in)
        requests = await pick_date(tg, user_id, check_out)
    return requests


async def test_catalogue_kinds_districts_audience_cards_photos_and_map(tg):
    db = tg.dp["db"]
    second = await db.create_property(kind="hostel", name="Second Fatih Hostel", district="  fatih ")
    await db.create_room(property_id=second, name={UZ: "Ўрин"}, capacity=1, quantity=4, price=12)
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    assert tg.button_texts(CLIENT) == ["🛏 Ҳостел", "🏢 Квартира (6–12 ой)"]

    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    # The chosen districts are always listed; the same district written differently is one button.
    assert tg.button_texts(CLIENT) == ["📍 Fatih (3)", "📍 Zeytinburnu", "📍 Bayrampaşa", t(UZ, "btn_back")]
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=FATIH))
    assert t(UZ, "stays_choose_audience") in tg.session.last(CLIENT).text
    assert tg.button_texts(CLIENT) == ["🎓 Студент", "👨‍👩‍👧 Оила", "✍️ Бошқа", t(UZ, "btn_back")]
    await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=FATIH, a="student"))
    card = tg.session.last(CLIENT)
    assert "Hedef Hostel Laleli" in card.text and "$15" in card.text  # booking mode shows prices
    assert "1 / 3" in tg.button_texts(CLIENT) and t(UZ, "btn_book") in tg.button_texts(CLIENT)
    await tg.press(CLIENT, text="▶️")
    assert "Second Fatih Hostel" in tg.session.last(CLIENT).text
    await tg.press(CLIENT, text="▶️")
    await tg.press(CLIENT, text="▶️")  # wraps around to the first card
    assert "Hedef Hostel Laleli" in tg.session.last(CLIENT).text

    requests = await tg.press(CLIENT, text=t(UZ, "btn_map"))
    assert any(isinstance(m, SendVenue) for m in requests)
    requests = await tg.press(CLIENT, text=t(UZ, "btn_back"))  # card → who is it for (the map came after it)
    assert any(t(UZ, "stays_choose_audience") in text for text in sent_texts(requests))
    requests = await tg.press(CLIENT, text=t(UZ, "btn_back"))  # → districts
    assert any(t(UZ, "stays_choose_district") in text for text in sent_texts(requests))
    requests = await tg.press(CLIENT, text=t(UZ, "btn_back"))  # → kinds
    assert t(UZ, "stays_choose_kind") in sent_texts(requests)

    # A property with photos is shown as a photo card; navigation swaps the media.
    laleli = (await db.list_properties("hostel"))[0]
    await db.update_property(laleli.id, photos=["p1", "p2", "p3"])
    await db.update_property(second, photos=["s1"])
    requests = await choose_place(tg, CLIENT, "hostel", "Fatih", "family")
    assert any(isinstance(m, SendPhoto) for m in requests)
    await tg.press(CLIENT, text="▶️")
    assert tg.session.last(CLIENT).photo == "s1"
    await tg.press(CLIENT, text="◀️")
    requests = await tg.press(CLIENT, text=t(UZ, "btn_photos", n=3))
    assert sum(1 for m in requests if m.__class__.__name__ == "SendMediaGroup") == 1


async def test_disabled_property_is_hidden(tg):
    db = tg.dp["db"]
    for prop in await db.list_properties("apartment"):
        if prop.district == "Zeytinburnu":
            await db.update_property(prop.id, is_active=False)
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="apartment"))
    assert tg.button_texts(CLIENT) == ["📍 Fatih (1)", "📍 Zeytinburnu", "📍 Bayrampaşa", t(UZ, "btn_back")]


# ------------------------------------------------------------------- booking


async def test_full_stay_booking_and_admin_confirmation(tg, future):
    db = tg.dp["db"]
    await start(tg, CLIENT)
    await choose_place(tg, CLIENT, "hostel", "Fatih", "student")
    await tg.press(CLIENT, text=t(UZ, "btn_book"))
    _, dorm = await room_by_price(tg, "Hedef Hostel Laleli", 15)
    await tg.press(CLIENT, data=RoomCB(rid=dorm.id))
    await pick_date(tg, CLIENT, future(10))
    await pick_date(tg, CLIENT, future(13))
    assert "3 кеча" in tg.session.last(CLIENT).text
    await tg.press(CLIENT, data=NumCB(n=2))

    requests = await tg.send(CLIENT, "<b>Ali</b> & Valiyev")  # HTML must be escaped everywhere
    assert t(UZ, "btn_share_phone") in reply_keyboard(requests)
    requests = await tg.send(CLIENT, "12")
    assert sent_texts(requests) == [t(UZ, "bad_phone")]
    await tg.send_contact(CLIENT, "998901234567")
    requests = await tg.send(CLIENT, "Кечқурун соат 22:00 да келамиз")
    summary = tg.session.last(CLIENT).text
    assert "$90" in summary and "&lt;b&gt;Ali&lt;/b&gt; &amp; Valiyev" in summary
    assert t(UZ, "btn_stays") in reply_keyboard(requests)  # main menu is back

    requests = await tg.press(CLIENT, data=FlowCB(act="confirm"))
    [booking] = await db.list_bookings(user_id=CLIENT)
    assert (booking.status, booking.guests, booking.units, booking.total_price) == ("pending", 2, 2, 90)
    assert booking.phone == "+998901234567" and booking.comment == "Кечқурун соат 22:00 да келамиз"
    assert "B-1" in sent_texts(requests, CLIENT)[0]
    assert any("Янги бронь B-1" in text for text in sent_texts(requests, ADMIN))
    assert tg.button_texts(ADMIN) == [t(UZ, "adm_btn_confirm"), t(UZ, "adm_btn_reject")]

    # Next time the name and phone are offered as one-tap buttons.
    user = await db.get_user(CLIENT)
    assert (user.contact_name, user.phone) == ("<b>Ali</b> & Valiyev", "+998901234567")

    requests = await tg.press(ADMIN, data=ModCB(kind="b", id=booking.id, act="ok"))
    assert (await db.get_booking(booking.id)).status == "confirmed"
    assert any("Бронингиз тасдиқланди" in text for text in sent_texts(requests, CLIENT))
    assert tg.button_texts(ADMIN) == [t(UZ, "adm_btn_cancel")]

    # A second click (e.g. by another admin) changes nothing.
    stale = tg.session.last(ADMIN)
    requests = await tg.press_raw(ADMIN, ModCB(kind="b", id=booking.id, act="no").pack(), stale)
    assert alerts(requests) and "аллақачон" in alerts(requests)[0]
    assert (await db.get_booking(booking.id)).status == "confirmed"


async def test_availability_prevents_overbooking(tg, future):
    db = tg.dp["db"]
    prop, female_dorm = await room_by_price(tg, "Hedef Hostel Laleli", 17)  # 4 beds
    check_in, check_out = future(20), future(22)
    for user_id in (CLIENT, CLIENT2):
        await start(tg, user_id)

    await book_stay(tg, CLIENT, prop.id, female_dorm.id, check_in, check_out, guests=3)
    # Only one bed is left, so the guests step is skipped and the name is asked right away.
    await tg.press_raw(CLIENT2, PropActCB(act="book", pid=prop.id).pack(), tg.session.last(CLIENT2))
    await tg.press(CLIENT2, data=RoomCB(rid=female_dorm.id))
    await pick_date(tg, CLIENT2, check_in)
    requests = await pick_date(tg, CLIENT2, check_out)
    assert t(UZ, "ask_name") in sent_texts(requests)
    await tg.send(CLIENT2, "Malika")
    await tg.send(CLIENT2, "+998 91 000 00 00")
    await tg.send(CLIENT2, t(UZ, "btn_skip"))
    await tg.press(CLIENT2, data=FlowCB(act="confirm"))
    assert sum(b.units for b in await db.list_bookings()) == 4

    # The room is now full for these dates.
    await tg.press_raw(CLIENT2, PropActCB(act="book", pid=prop.id).pack(), tg.session.last(CLIENT2))
    await tg.press(CLIENT2, data=RoomCB(rid=female_dorm.id))
    await pick_date(tg, CLIENT2, check_in)
    requests = await pick_date(tg, CLIENT2, check_out)
    assert t(UZ, "no_availability_alert") in alerts(requests)
    assert "бўш жой қолмаган" in tg.session.last(CLIENT2).text
    # ...but other dates are fine.
    await pick_date(tg, CLIENT2, future(30))
    await pick_date(tg, CLIENT2, future(31))
    assert NumCB(n=4).pack() in last_buttons(tg, CLIENT2)


async def test_last_bed_taken_while_client_was_typing(tg, future):
    db = tg.dp["db"]
    prop, studio = await room_by_price(tg, "Zeytinburnu Studio", 55)  # 2 studios
    await start(tg, CLIENT)
    await tg.press_raw(CLIENT, PropActCB(act="book", pid=prop.id).pack(), tg.session.last(CLIENT))
    await pick_date(tg, CLIENT, future(40))
    await pick_date(tg, CLIENT, future(41))
    await tg.press(CLIENT, data=NumCB(n=2))
    await tg.send(CLIENT, "Ali")
    await tg.send(CLIENT, "+998901234567")
    await tg.send(CLIENT, t(UZ, "btn_skip"))
    # Meanwhile both studios get booked by someone else.
    await db.create_booking(user_id=CLIENT2, room_id=studio.id, check_in=future(40), check_out=future(41), guests=4,
                            units=2, total_price=110, contact_name="X", phone="+1", comment=None)
    requests = await tg.press(CLIENT, data=FlowCB(act="confirm"))
    assert sent_texts(requests) == [t(UZ, "booking_failed_unavailable")]
    assert not await db.list_bookings(user_id=CLIENT)


async def test_back_and_cancel_buttons_in_booking(tg, future):
    db = tg.dp["db"]
    prop, dorm = await room_by_price(tg, "Hedef Hostel Laleli", 15)
    await start(tg, CLIENT)
    await tg.press_raw(CLIENT, PropActCB(act="book", pid=prop.id).pack(), tg.session.last(CLIENT))
    await tg.press(CLIENT, data=RoomCB(rid=dorm.id))
    await tg.press(CLIENT, data=FlowCB(act="back"))  # check-in → room list
    assert RoomCB(rid=dorm.id).pack() in last_buttons(tg, CLIENT)
    await tg.press(CLIENT, data=RoomCB(rid=dorm.id))
    await pick_date(tg, CLIENT, future(5))
    await tg.press(CLIENT, data=FlowCB(act="back"))  # check-out → check-in
    assert t(UZ, "ask_check_in") in tg.session.last(CLIENT).text
    await pick_date(tg, CLIENT, future(5))
    await pick_date(tg, CLIENT, future(6))
    await tg.press(CLIENT, data=FlowCB(act="back"))  # guests → check-out
    assert t(UZ, "ask_check_out") in tg.session.last(CLIENT).text

    requests = await tg.press(CLIENT, data=FlowCB(act="cancel"))
    assert sent_texts(requests) == [t(UZ, "cancelled")]
    requests = await tg.send(CLIENT, "салом")
    assert sent_texts(requests) == [t(UZ, "use_menu")]

    # Cancelling from the reply keyboard in the middle of the contact steps.
    await book_stay_until_name(tg, prop.id, dorm.id, future(5), future(6))
    requests = await tg.send(CLIENT, t(UZ, "btn_cancel"))
    assert sent_texts(requests) == [t(UZ, "cancelled")]
    assert not await db.list_bookings()


async def book_stay_until_name(tg: Telegram, prop_id: int, room_id: int, check_in: date, check_out: date) -> None:
    await tg.press_raw(CLIENT, PropActCB(act="book", pid=prop_id).pack(), tg.session.last(CLIENT))
    await tg.press(CLIENT, data=RoomCB(rid=room_id))
    await pick_date(tg, CLIENT, check_in)
    await pick_date(tg, CLIENT, check_out)
    await tg.press(CLIENT, data=NumCB(n=1))


async def test_menu_button_interrupts_a_dialog(tg, future):
    prop, dorm = await room_by_price(tg, "Hedef Hostel Laleli", 15)
    await start(tg, CLIENT)
    await book_stay_until_name(tg, prop.id, dorm.id, future(3), future(4))
    requests = await tg.send(CLIENT, t(UZ, "btn_transfer"))  # not taken as a name
    assert "Трансфер хизмати" in sent_texts(requests)[0]
    assert not await tg.dp["db"].list_bookings()


# ------------------------------------------------------------------ transfer


async def test_airport_pickup_transfer(tg, future):
    db = tg.dp["db"]
    await start(tg, CLIENT)
    await tg.send(CLIENT, t(UZ, "btn_transfer"))
    await tg.press(CLIENT, data=TrCB(step="dir", val="arrival"))
    await tg.press(CLIENT, data=TrCB(step="apt", val="IST"))
    assert "🚗 Седан · 👤 3 кишигача · $45" in tg.button_texts(CLIENT)
    await tg.press(CLIENT, data=TrCB(step="veh", val="sedan"))
    await pick_date(tg, CLIENT, future(5))
    await tg.press(CLIENT, data=TrCB(step="h", val="14"))
    await tg.press(CLIENT, data=TrCB(step="m", val="30"))
    requests = await tg.send(CLIENT, "tk  1234")
    assert reply_keyboard(requests) == [t(UZ, "btn_cancel")]
    await tg.press(CLIENT, data=NumCB(n=2))
    await tg.send(CLIENT, "Grand Hotel, Laleli")
    await tg.send(CLIENT, "Ali Valiyev")
    await tg.send_contact(CLIENT, "998901234567")
    await tg.send(CLIENT, "Болалар ўриндиғи керак")
    assert "$45" in tg.session.last(CLIENT).text
    requests = await tg.press(CLIENT, data=FlowCB(act="confirm"))

    [transfer] = await db.list_transfers(user_id=CLIENT)
    assert (transfer.direction, transfer.airport, transfer.vehicle, transfer.price) == ("arrival", "IST", "sedan", 45)
    assert (transfer.ride_date, transfer.ride_time, transfer.flight) == (future(5), "14:30", "TK 1234")
    assert (transfer.passengers, transfer.address) == (2, "Grand Hotel, Laleli")
    assert "T-1" in sent_texts(requests, CLIENT)[0]
    assert any("Янги трансфер T-1" in text for text in sent_texts(requests, ADMIN))

    requests = await tg.press(ADMIN, data=ModCB(kind="t", id=transfer.id, act="no"))
    assert (await db.get_transfer(transfer.id)).status == "rejected"
    assert any("тасдиқланмади" in text for text in sent_texts(requests, CLIENT))


async def test_city_transfer_with_typed_values_and_location(tg, future):
    db = tg.dp["db"]
    await start(tg, CLIENT, lang="en")
    await tg.send(CLIENT, t("en", "btn_transfer"))
    await tg.press(CLIENT, data=TrCB(step="dir", val="city"))
    assert all("by agreement" in text for text in tg.button_texts(CLIENT)[:3])
    await tg.press(CLIENT, data=TrCB(step="veh", val="minivan"))
    await pick_date(tg, CLIENT, future(2))
    requests = await tg.send(CLIENT, "25:99")
    assert sent_texts(requests) == [t("en", "bad_time")]
    await tg.send(CLIENT, "10.30")
    requests = await tg.send(CLIENT, "9")  # a minivan seats 6
    assert sent_texts(requests) == [t("en", "tr_bad_passengers", seats=6)]
    await tg.send(CLIENT, "4")
    await tg.send_location(CLIENT, 41.0123, 28.9456)
    await tg.send(CLIENT, "John Smith")
    await tg.send(CLIENT, "+44 7700 900123")
    await tg.send(CLIENT, t("en", "btn_skip"))
    assert t("en", "price_by_agreement") in tg.session.last(CLIENT).text
    await tg.press(CLIENT, data=FlowCB(act="confirm"))

    [transfer] = await db.list_transfers(user_id=CLIENT)
    assert transfer.price is None and transfer.airport is None and transfer.ride_time == "10:30"
    assert transfer.address == "https://maps.google.com/?q=41.012300,28.945600"
    assert transfer.passengers == 4 and transfer.phone == "+447700900123"


async def test_transfer_back_buttons_and_suggested_address(tg, future):
    db = tg.dp["db"]
    prop, studio = await room_by_price(tg, "Zeytinburnu Studio", 55)
    await start(tg, CLIENT)
    await book_stay(tg, CLIENT, prop.id, studio.id, future(3), future(6), guests=2)

    await tg.send(CLIENT, t(UZ, "btn_transfer"))
    await tg.press(CLIENT, data=TrCB(step="dir", val="departure"))
    await tg.press(CLIENT, data=FlowCB(act="back"))
    assert TrCB(step="dir", val="arrival").pack() in last_buttons(tg, CLIENT)
    await tg.press(CLIENT, data=TrCB(step="dir", val="departure"))
    await tg.press(CLIENT, data=TrCB(step="apt", val="SAW"))
    await tg.press(CLIENT, data=FlowCB(act="back"))  # vehicle → airport
    await tg.press(CLIENT, data=TrCB(step="apt", val="SAW"))
    await tg.press(CLIENT, data=TrCB(step="veh", val="minibus"))
    await tg.press(CLIENT, data=FlowCB(act="back"))  # date → vehicle
    await tg.press(CLIENT, data=TrCB(step="veh", val="minibus"))
    await pick_date(tg, CLIENT, future(6))
    await tg.press(CLIENT, data=TrCB(step="h", val="6"))
    await tg.press(CLIENT, data=FlowCB(act="back"))  # minute → hour
    await tg.press(CLIENT, data=TrCB(step="h", val="7"))
    await tg.press(CLIENT, data=TrCB(step="m", val="0"))
    await tg.send(CLIENT, t(UZ, "btn_skip"))
    requests = await tg.press(CLIENT, data=NumCB(n=10))
    assert "🏨 Zeytinburnu Studio" in reply_keyboard(requests)  # the client's own booking
    await tg.send(CLIENT, "🏨 Zeytinburnu Studio")
    await tg.send(CLIENT, "Ali Valiyev")
    await tg.send(CLIENT, "+998901234567")
    await tg.send(CLIENT, t(UZ, "btn_skip"))
    await tg.press(CLIENT, data=FlowCB(act="confirm"))
    [transfer] = await db.list_transfers(user_id=CLIENT)
    assert (transfer.airport, transfer.vehicle, transfer.ride_time, transfer.flight) == ("SAW", "minibus", "07:00", None)
    assert transfer.address == "Zeytinburnu Studio, Zeytinburnu / İstanbul" and transfer.price == 110


# -------------------------------------------------------------------- orders


async def test_client_sees_and_cancels_orders(tg, future):
    db = tg.dp["db"]
    await start(tg, CLIENT)
    requests = await tg.send(CLIENT, t(UZ, "btn_orders"))
    assert sent_texts(requests) == [t(UZ, "orders_empty")]

    prop, room = await room_by_price(tg, "Aksaray Family Apartment 2+1", 75)
    await book_stay(tg, CLIENT, prop.id, room.id, future(7), future(9), guests=5)
    [booking] = await db.list_bookings(user_id=CLIENT)
    assert booking.total_price == 150

    await tg.send(CLIENT, t(UZ, "btn_orders"))
    assert tg.button_texts(CLIENT)[0].startswith("🕓 🏨 B-1")
    await tg.press(CLIENT, data=OrderCB(act="view", kind="b", id=booking.id))
    await tg.press(CLIENT, text=t(UZ, "order_cancel_btn"))
    await tg.press(CLIENT, text=t(UZ, "btn_no"))
    await tg.press(CLIENT, text=t(UZ, "order_cancel_btn"))
    requests = await tg.press(CLIENT, text=t(UZ, "btn_yes_cancel"))
    assert (await db.get_booking(booking.id)).status == "cancelled"
    assert any("Мижоз буюртмани бекор қилди: B-1" in text for text in sent_texts(requests, ADMIN))
    assert t(UZ, "order_cancel_btn") not in tg.button_texts(CLIENT)

    # Another user can't open or cancel it.
    await start(tg, CLIENT2)
    requests = await tg.press_raw(CLIENT2, OrderCB(act="cancel_yes", kind="b", id=booking.id).pack(),
                                  tg.session.last(CLIENT2))
    assert alerts(requests) == [t(UZ, "order_cannot_cancel")]


# ------------------------------------------------------- contacts & support


async def test_contacts_and_support_chat(tg):
    db = tg.dp["db"]
    await start(tg, ADMIN)  # admin uses Uzbek
    await start(tg, CLIENT, lang="ru")
    requests = await tg.send(CLIENT, t("ru", "btn_contacts"))
    text = sent_texts(requests)[0]
    assert "+90 555 000 00 00" in text and "@hedef_manager" in text
    assert "💬 WhatsApp" in tg.button_texts(CLIENT)
    requests = await tg.press(CLIENT, text=t("ru", "btn_office_map"))
    assert any(isinstance(m, SendVenue) for m in requests)

    await tg.press(CLIENT, data=SupportCB(act="start"))
    requests = await tg.send(CLIENT, "Здравствуйте, есть завтрак?")
    assert any("Мижоздан хабар" in text for text in sent_texts(requests, ADMIN))
    assert any(isinstance(m, ForwardMessage) and m.chat_id == ADMIN for m in requests)
    assert t("ru", "support_sent") in sent_texts(requests, CLIENT)
    requests = await tg.send(CLIENT, "И парковка?")  # no second header, just a 👍
    assert not sent_texts(requests) and any(isinstance(m, SetMessageReaction) for m in requests)

    forwarded = tg.session.last(ADMIN)
    requests = await tg.send(ADMIN, "Ҳа, нонушта бор", reply_to=forwarded)
    assert t("ru", "support_reply_header") in sent_texts(requests, CLIENT)
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
    assert t(UZ, "support_reply_sent") in sent_texts(requests, ADMIN)
    assert await db.get_support_user(ADMIN, forwarded.message_id) == CLIENT

    requests = await tg.send(CLIENT, t("ru", "btn_main_menu"))
    assert sent_texts(requests) == [t("ru", "cancelled")]


async def test_admin_group_receives_orders_and_moderates(tg_group, future):
    tg = tg_group
    db = tg.dp["db"]
    await start(tg, CLIENT)
    prop, room = await room_by_price(tg, "Aksaray Family Apartment 2+1", 75)
    requests = await book_stay(tg, CLIENT, prop.id, room.id, future(4), future(5), guests=5)
    assert any("Янги бронь" in text for text in sent_texts(requests, ADMIN_GROUP))
    [booking] = await db.list_bookings()

    # A group member who is not an admin can't press the buttons.
    requests = await tg.press(CLIENT2, data=ModCB(kind="b", id=booking.id, act="ok"), chat_id=ADMIN_GROUP)
    assert alerts(requests) == [t(UZ, "not_admin", id=CLIENT2)]
    await tg.press(ADMIN, data=ModCB(kind="b", id=booking.id, act="ok"), chat_id=ADMIN_GROUP)
    assert (await db.get_booking(booking.id)).status == "confirmed"
    assert "Ali" in tg.session.last(ADMIN_GROUP).text and t(UZ, "st_confirmed") in tg.session.last(ADMIN_GROUP).text

    # Support messages also go to the group, and admins answer there.
    await tg.send(CLIENT, t(UZ, "btn_contacts"))
    await tg.press(CLIENT, data=SupportCB(act="start"))
    await tg.send(CLIENT, "Савол бор")
    forwarded = tg.session.last(ADMIN_GROUP)
    requests = await tg.send(ADMIN, "Жавоб", chat_id=ADMIN_GROUP, reply_to=forwarded)
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
    # Ordinary group chatter is ignored; /id tells the group ID for ADMIN_CHAT_ID.
    requests = await tg.send(CLIENT2, "hello", chat_id=ADMIN_GROUP)
    assert not requests
    requests = await tg.send(ADMIN, "/id", chat_id=ADMIN_GROUP)
    assert sent_texts(requests) == [f"Chat ID: <code>{ADMIN_GROUP}</code>\n\n" + t(UZ, "id_group_connected")]


async def test_admin_group_sees_who_takes_and_who_answers_each_request(tg_team):
    tg = tg_team
    db = tg.dp["db"]
    tg.names.update({ADMIN: "Bek", ADMIN2: "Dilnoza"})
    await start(tg, CLIENT)
    requests = await choose_place(tg, CLIENT, "apartment", "Zeytinburnu", "family")
    [notification] = sent_texts(requests, ADMIN_GROUP)  # only the group, not each admin
    assert "Янги сўров №1" in notification and not sent_texts(requests, ADMIN)
    request = tg.session.last(ADMIN_GROUP)
    assert tg.button_texts(ADMIN_GROUP) == [t(UZ, "ticket_btn_take")]

    # A group member who is not an admin can't take it, and learns the ID to add to ADMIN_IDS.
    requests = await tg.press(CLIENT2, text=t(UZ, "ticket_btn_take"), chat_id=ADMIN_GROUP)
    assert alerts(requests) == [t(UZ, "not_admin", id=CLIENT2)]
    requests = await tg.press(ADMIN, text=t(UZ, "ticket_btn_take"), chat_id=ADMIN_GROUP)
    assert alerts(requests) == [t(UZ, "ticket_took")]
    ticket = await db.get_ticket(1)
    taken = tg.session.messages[(ADMIN_GROUP, request.message_id)]
    assert taken.text == notification + "\n\n" + t(UZ, "ticket_taken", admin="Bek", time=short_time(ticket.taken_at))
    assert not taken.buttons()
    # The other admin pressed the button at the same moment: told who has it. A double tap is quiet.
    requests = await tg.press_raw(ADMIN2, TicketCB(id=1).pack(), request, chat_id=ADMIN_GROUP)
    assert alerts(requests) == [t(UZ, "ticket_taken_alert", admin="Bek", time=short_time(ticket.taken_at))]
    requests = await tg.press_raw(ADMIN, TicketCB(id=1).pack(), request, chat_id=ADMIN_GROUP)
    assert not alerts(requests)
    assert (await db.get_ticket(1)).taken_by == ADMIN

    # The client writes more; whoever answers with «Reply» is shown on the request.
    await tg.send(CLIENT, "Бюджет 600$ гача")
    forwarded = tg.session.last(ADMIN_GROUP)
    requests = await tg.send(ADMIN2, "2+1 бор, 650$", chat_id=ADMIN_GROUP, reply_to=forwarded)
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
    ticket = await db.get_ticket(1)
    answered = tg.session.messages[(ADMIN_GROUP, request.message_id)].text
    assert answered == notification + "\n\n" + t(
        UZ, "ticket_answered", admin="Dilnoza", time=short_time(ticket.answered_at)
    )
    # More answers, also to the request itself, keep the first one.
    requests = await tg.send(ADMIN, "Яна битта вариант бор", chat_id=ADMIN_GROUP, reply_to=request)
    assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
    assert not any(isinstance(m, EditMessageText) for m in requests)

    # Replies from people the bot doesn't know as admins don't reach the client, and say why.
    requests = await tg.send(CLIENT2, "Мен ҳам ёзай", chat_id=ADMIN_GROUP, reply_to=forwarded)
    assert sent_texts(requests) == [t(UZ, "support_not_admin", id=CLIENT2)]
    requests = await tg.send(ADMIN, "Аноним жавоб", chat_id=ADMIN_GROUP, reply_to=forwarded, anonymous=True)
    assert sent_texts(requests) == [t(UZ, "support_anonymous")]
    assert not any(getattr(m, "chat_id", None) == CLIENT for m in requests)

    # A new request gets its own button; «🕓 Охирги сўровлар» shows who answered what.
    await tg.send(CLIENT, t(UZ, "btn_main_menu"))
    await choose_place(tg, CLIENT, "hostel", "Fatih", "student")
    assert tg.button_texts(ADMIN_GROUP) == [t(UZ, "ticket_btn_take")]
    await db.create_lead(CLIENT2, "hostel", "Fatih", "family")  # from before the button: no line
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="leads"))
    await tg.press(ADMIN, text=t(UZ, "adm_btn_recent_leads"))
    newest, waiting, first = tg.session.last(ADMIN).text.split("\n\n")[1:]
    assert "№3" in newest and "⏳" not in newest and "✅" not in newest
    assert "№2" in waiting and waiting.endswith(t(UZ, "ticket_waiting"))
    assert "№1" in first and first.endswith(t(UZ, "ticket_answered", admin="Dilnoza", time=short_time(ticket.answered_at)))


async def test_without_a_group_every_admin_sees_who_took_the_request(seeded_db):
    tg = await _telegram(seeded_db, make_settings(admin_ids=frozenset({ADMIN, ADMIN2}), booking_enabled=False))
    try:
        db = tg.dp["db"]
        tg.names[ADMIN2] = "Dilnoza"
        await start(tg, ADMIN)
        await start(tg, ADMIN2, lang="ru")
        await start(tg, CLIENT)
        await tg.send(CLIENT, t(UZ, "btn_contacts"))
        await tg.press(CLIENT, data=SupportCB(act="start"))
        await tg.send(CLIENT, "Салом, савол бор")
        uz_copy = next(m for m in tg.session.chat(ADMIN) if "Мижоздан хабар" in (m.text or ""))
        ru_copy = next(m for m in tg.session.chat(ADMIN2) if "Сообщение от клиента" in (m.text or ""))
        assert [b.text for b in uz_copy.buttons()] == [t(UZ, "ticket_btn_take")]
        assert [b.text for b in ru_copy.buttons()] == [t("ru", "ticket_btn_take")]

        await tg.press(ADMIN2, text=t("ru", "ticket_btn_take"))
        ticket = await db.get_ticket(1)
        when = short_time(ticket.taken_at)
        # Both copies say it, each in its admin's language, and the buttons are gone.
        assert tg.session.messages[(ADMIN, uz_copy.message_id)].text.endswith(
            t(UZ, "ticket_taken", admin="Dilnoza", time=when))
        assert tg.session.messages[(ADMIN2, ru_copy.message_id)].text.endswith(
            t("ru", "ticket_taken", admin="Dilnoza", time=when))
        assert not tg.session.messages[(ADMIN, uz_copy.message_id)].buttons()

        # The other admin answers anyway: the request now says who answered, everywhere.
        await tg.send(CLIENT, "Нонушта борми?")  # the same conversation: no new header or button
        assert [m.text for m in tg.session.chat(ADMIN) if "Мижоздан хабар" in (m.text or "")] == [
            tg.session.messages[(ADMIN, uz_copy.message_id)].text
        ]
        requests = await tg.send(ADMIN, "Ҳа, бор", reply_to=tg.session.last(ADMIN))
        assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
        when = short_time((await db.get_ticket(1)).answered_at)
        assert tg.session.messages[(ADMIN2, ru_copy.message_id)].text.endswith(
            t("ru", "ticket_answered", admin="Ali", time=when))
    finally:
        tg.close()


async def test_admin_group_that_became_a_supergroup_keeps_getting_requests(seeded_db):
    old_group = -4000123  # basic groups have short IDs; Telegram moves them to -100… supergroups
    tg = await _telegram(seeded_db, make_settings(admin_chat_id=old_group, booking_enabled=False))
    try:
        db = tg.dp["db"]
        tg.session.migrated[old_group] = ADMIN_GROUP
        await start(tg, CLIENT)
        requests = await choose_place(tg, CLIENT, "hostel", "Fatih", "student")
        note, notification = sent_texts(requests, ADMIN_GROUP)
        assert note == t(UZ, "adm_group_moved", id=ADMIN_GROUP) and "Янги сўров №1" in notification
        assert await db.current_chat_id(old_group) == ADMIN_GROUP
        assert t(UZ, "lead_hint_button") in tg.session.last(CLIENT).text  # the client was not told it failed

        # From now on it goes straight to the new ID, and answers there reach the client.
        requests = await tg.send(CLIENT, "Қачон бўш жой бўлади?")
        assert [m.chat_id for m in requests if isinstance(m, ForwardMessage)] == [ADMIN_GROUP]
        requests = await tg.send(ADMIN, "Эртага", chat_id=ADMIN_GROUP, reply_to=tg.session.last(ADMIN_GROUP))
        assert any(isinstance(m, CopyMessage) and m.chat_id == CLIENT for m in requests)
        # Its button is gone; pressed on an old screen it says who answered.
        request = next(m for m in tg.session.chat(ADMIN_GROUP) if "Янги сўров" in (m.text or ""))
        assert not request.buttons()
        requests = await tg.press_raw(ADMIN, TicketCB(id=1).pack(), request, chat_id=ADMIN_GROUP)
        assert alerts(requests) == [t(UZ, "ticket_answered_alert", admin="Ali",
                                      time=short_time((await db.get_ticket(1)).answered_at))]
        requests = await tg.send(ADMIN, "/id", chat_id=ADMIN_GROUP)
        assert sent_texts(requests) == [f"Chat ID: <code>{ADMIN_GROUP}</code>\n\n" + t(UZ, "id_group_connected")]
    finally:
        tg.close()


async def test_bot_follows_the_admin_group_when_telegram_announces_the_move(seeded_db):
    old_group = -4000123
    tg = await _telegram(seeded_db, make_settings(admin_chat_id=old_group))
    try:
        db = tg.dp["db"]
        requests = await tg.service(ADMIN, chat_id=old_group, migrate_to_chat_id=ADMIN_GROUP)
        assert sent_texts(requests) == [t(UZ, "adm_group_moved", id=ADMIN_GROUP)]
        requests = await tg.service(ADMIN, chat_id=ADMIN_GROUP, migrate_from_chat_id=old_group)
        assert not requests  # already known
        assert await db.current_chat_id(old_group) == ADMIN_GROUP
        # Other groups the bot is in are none of its business.
        requests = await tg.service(ADMIN, chat_id=-555, migrate_to_chat_id=-100555)
        assert not requests and await db.current_chat_id(-555) == -555
    finally:
        tg.close()


async def test_id_command_helps_to_set_up_the_group_and_the_admins(tg):
    await start(tg, ADMIN)
    requests = await tg.send(ADMIN, "/id", chat_id=ADMIN_GROUP)  # ADMIN_CHAT_ID is not set yet
    assert sent_texts(requests) == [f"Chat ID: <code>{ADMIN_GROUP}</code>\n\n" + t(UZ, "id_group_hint")]
    requests = await tg.send(ADMIN, "/id")
    assert sent_texts(requests) == [f"Chat ID: <code>{ADMIN}</code>\n\n" + t(UZ, "id_admin")]
    requests = await tg.send(CLIENT, "/id")
    assert sent_texts(requests) == [f"Chat ID: <code>{CLIENT}</code>\n\n" + t(UZ, "id_user_hint")]


# --------------------------------------------------------------------- admin


async def test_admin_panel_screens(tg, future):
    db = tg.dp["db"]
    await start(tg, CLIENT)
    prop, dorm = await room_by_price(tg, "Hedef Hostel Laleli", 15)
    await book_stay(tg, CLIENT, prop.id, dorm.id, future(1), future(3), guests=1)
    await start(tg, ADMIN)

    requests = await tg.send(ADMIN, t(UZ, "btn_admin"))
    assert t(UZ, "adm_btn_pending", n=1) in tg.button_texts(ADMIN)
    requests = await tg.press(ADMIN, data=AdmCB(act="stats"))
    assert "Фойдаланувчилар: <b>2</b>" in sent_texts(requests)[0]
    await tg.press(ADMIN, data=AdmCB(act="menu"))
    await tg.press(ADMIN, data=AdmCB(act="upcoming"))
    upcoming = tg.session.last(ADMIN).text
    assert "B-1" in upcoming and "Hedef Hostel Laleli" in upcoming
    await tg.press(ADMIN, data=AdmCB(act="menu"))
    await tg.press(ADMIN, data=AdmCB(act="pending"))
    await tg.press(ADMIN, data=ModCB(kind="b", id=1, act="view", src="l"))
    await tg.press(ADMIN, data=ModCB(kind="b", id=1, act="ok", src="l"))
    assert (await db.get_booking(1)).status == "confirmed"
    await tg.press(ADMIN, data=AdmCB(act="pending"))
    assert t(UZ, "adm_no_pending") in tg.session.last(ADMIN).text

    requests = await tg.send(ADMIN, "/b 1")
    assert "B-1" in sent_texts(requests)[0]
    requests = await tg.send(ADMIN, "/t abc")
    assert sent_texts(requests) == [t(UZ, "adm_lookup_usage")]

    # Clients can't open the admin panel.
    requests = await tg.send(CLIENT, "/admin")
    assert sent_texts(requests) == [t(UZ, "use_menu")]
    requests = await tg.press_raw(CLIENT, AdmCB(act="stats").pack(), tg.session.last(CLIENT))
    assert alerts(requests) == [t(UZ, "expired")]


async def test_admin_creates_property_with_photos_location_and_room(tg_empty):
    tg = tg_empty
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await choose_place(tg, ADMIN, "hostel", "Fatih", "student")
    assert t(UZ, "stays_no_match") in tg.session.last(ADMIN).text

    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="props"))
    await tg.press(ADMIN, data=AdmCB(act="prop_new"))
    await tg.press(ADMIN, data=AdmCB(act="pnew", val="hostel"))
    await tg.send(ADMIN, "Test <Hostel> & Co")
    await tg.send(ADMIN, "Fatih, Laleli")
    await tg.send(ADMIN, "Laleli Mah. 1, Fatih")
    requests = await tg.send(ADMIN, "Шинам ҳостел, метрога яқин.")
    assert t(UZ, "adm_ask_photos", max=10) in sent_texts(requests)
    [prop] = await db.list_properties(include_inactive=True)

    requests = await tg.send(ADMIN, "not a photo")
    assert sent_texts(requests) == [t(UZ, "adm_send_photo")]
    requests = await tg.send_photo(ADMIN, "photo-1", album="album-1")
    assert sent_texts(requests) == [t(UZ, "adm_photos_receiving")]
    requests = await tg.send_photo(ADMIN, "photo-2", album="album-1")
    assert not sent_texts(requests)
    await tg.press(ADMIN, data=AdmCB(act="photos_done", id=prop.id))
    requests = await tg.send(ADMIN, "somewhere")
    assert sent_texts(requests) == [t(UZ, "adm_bad_location")]
    await tg.send(ADMIN, "41.0101, 28.9502")
    prop = await db.get_property(prop.id)
    assert prop.photos == ["photo-1", "photo-2"] and (prop.latitude, prop.longitude) == (41.0101, 28.9502)
    assert prop.name == "Test <Hostel> & Co" and prop.description == {UZ: "Шинам ҳостел, метрога яқин."}

    # In booking mode a property without rooms is not shown to clients.
    await start(tg, CLIENT, lang="uz_latn")
    await tg.send(CLIENT, t("uz_latn", "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    assert not any("Fatih, Laleli" in text for text in tg.button_texts(CLIENT))

    await tg.press(ADMIN, data=AdmCB(act="room_new", id=prop.id))
    await tg.send(ADMIN, "Умумий хонада ўрин")
    requests = await tg.send(ADMIN, "0")
    assert sent_texts(requests) == [t(UZ, "adm_bad_value")]
    await tg.send(ADMIN, "1")
    await tg.send(ADMIN, "19,5")
    await tg.send(ADMIN, "6")
    [room] = await db.list_rooms(prop.id)
    assert (room.capacity, room.price, room.quantity) == (1, 19.5, 6)

    await tg.send(CLIENT, t("uz_latn", "btn_stays"))
    await tg.press(CLIENT, data=KindCB(kind="hostel"))
    assert "📍 Fatih, Laleli (1)" in tg.button_texts(CLIENT)  # an extra district after the chosen ones
    key = district_key("Fatih, Laleli")
    await tg.press(CLIENT, data=DistrictCB(kind="hostel", d=key))
    requests = await tg.press(CLIENT, data=AudienceCB(kind="hostel", d=key, a="student"))
    photo_cards = [m for m in requests if isinstance(m, SendPhoto)]
    assert photo_cards and "Shinam hostel" in photo_cards[0].caption  # Cyrillic text shown in Latin
    assert "Umumiy xonada oʻrin — <b>$19.50</b>" in photo_cards[0].caption


async def test_admin_edits_property_and_room(tg):
    db = tg.dp["db"]
    prop, dorm = await room_by_price(tg, "Hedef Hostel Laleli", 15)
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="props"))
    await tg.press(ADMIN, data=AdmCB(act="prop", id=prop.id))
    assert "Hedef Hostel Laleli" in tg.session.last(ADMIN).text

    await tg.press(ADMIN, data=AdmCB(act="pe", id=prop.id, val="name"))
    await tg.send(ADMIN, "Hedef Hostel Laleli 2")
    await tg.press(ADMIN, data=AdmCB(act="pe", id=prop.id, val="desc"))
    await tg.press(ADMIN, data=AdmCB(act="pdesc", id=prop.id, val="en"))
    await tg.send(ADMIN, "Lovely hostel")
    await tg.press(ADMIN, data=AdmCB(act="pe", id=prop.id, val="kind"))
    await tg.press(ADMIN, data=AdmCB(act="pkind", id=prop.id, val="apartment"))
    await tg.press(ADMIN, data=AdmCB(act="ptoggle", id=prop.id))
    prop = await db.get_property(prop.id)
    assert (prop.name, prop.kind, prop.is_active) == ("Hedef Hostel Laleli 2", "apartment", False)
    assert prop.description["en"] == "Lovely hostel" and "ru" in prop.description

    await tg.press(ADMIN, data=AdmCB(act="rooms", id=prop.id))
    await tg.press(ADMIN, data=AdmCB(act="room", id=dorm.id))
    await tg.press(ADMIN, data=AdmCB(act="re", id=dorm.id, val="price"))
    await tg.send(ADMIN, "16")
    await tg.press(ADMIN, data=AdmCB(act="re", id=dorm.id, val="name"))
    await tg.press(ADMIN, data=AdmCB(act="rname", id=dorm.id, val="ru"))
    await tg.send(ADMIN, "-")  # delete the Russian name
    room = await db.get_room(dorm.id)
    assert room.price == 16 and "ru" not in room.name

    await tg.press(ADMIN, data=AdmCB(act="rdel", id=dorm.id))
    await tg.press(ADMIN, data=AdmCB(act="rdel_yes", id=dorm.id))
    assert await db.get_room(dorm.id) is None
    await tg.press(ADMIN, data=AdmCB(act="prop", id=prop.id))
    await tg.press(ADMIN, data=AdmCB(act="pe", id=prop.id, val="loc"))
    await tg.press(ADMIN, data=AdmCB(act="loc_clear", id=prop.id))
    await tg.press(ADMIN, data=AdmCB(act="pdel", id=prop.id))
    await tg.press(ADMIN, data=AdmCB(act="pdel_yes", id=prop.id))
    assert await db.get_property(prop.id) is None


async def test_admin_changes_transfer_price(tg):
    db = tg.dp["db"]
    await start(tg, ADMIN)
    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="prices"))
    assert "🚗 Седан · IST — $45" in tg.button_texts(ADMIN)
    await tg.press(ADMIN, data=AdmCB(act="price", val="sedan.IST"))
    requests = await tg.send(ADMIN, "abc")
    assert sent_texts(requests) == [t(UZ, "adm_bad_value")]
    await tg.send(ADMIN, "50")
    assert (await db.get_transfer_prices())[("sedan", "IST")] == 50
    assert "🚗 Седан · IST — $50" in tg.button_texts(ADMIN)


async def test_broadcast_skips_blocked_users(tg):
    db = tg.dp["db"]
    for user_id in (CLIENT, CLIENT2, ADMIN):
        await start(tg, user_id)
    tg.session.blocked.add(CLIENT2)

    await tg.send(ADMIN, t(UZ, "btn_admin"))
    await tg.press(ADMIN, data=AdmCB(act="broadcast"))
    requests = await tg.send(ADMIN, "Янги ҳостел очилди! 🎉")
    assert "<b>3</b>" in sent_texts(requests)[0]
    await tg.press(ADMIN, data=AdmCB(act="bc_send"))
    await asyncio.gather(*broadcast.running_tasks)

    copies = {m.chat_id for m in tg.session.requests if isinstance(m, CopyMessage)}
    assert copies == {CLIENT, CLIENT2, ADMIN}
    assert not (await db.get_user(CLIENT2)).is_active
    report = sent_texts(tg.session.requests, ADMIN)[-1]
    assert "<b>2</b>" in report and "<b>1</b>" in report


async def test_stale_buttons_and_unexpected_input(tg):
    await start(tg, CLIENT)
    requests = await tg.press_raw(CLIENT, NumCB(n=2).pack(), tg.session.last(CLIENT))
    assert alerts(requests) == [t(UZ, "expired")]
    requests = await tg.press_raw(CLIENT, "noop", tg.session.last(CLIENT))
    assert not alerts(requests)

    await tg.send(CLIENT, t(UZ, "btn_transfer"))
    await tg.press(CLIENT, data=TrCB(step="dir", val="arrival"))
    requests = await tg.send(CLIENT, "random text")
    assert sent_texts(requests) == [t(UZ, "unexpected_input")]
    requests = await tg.send(CLIENT, "/help")
    assert "Буйруқлар" in sent_texts(requests)[0]
