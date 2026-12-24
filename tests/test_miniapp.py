"""The Mini App: Telegram's signature, whole-house stays, apartment requests, the admins' section,
photos, texts and the bot side (buttons, the shared phone number, the daily messages)."""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from aiogram.methods import GetChatMenuButton, SendMessage, SetChatMenuButton
from aiogram.types import Contact, MenuButtonCommands, MenuButtonWebApp, WebAppInfo

from bot.i18n import t
from bot.services import miniapp
from bot.services.houses import miniapp_url
from bot.utils import today
from tests.conftest import ADMIN, CLIENT, CLIENT2, make_settings
from tests.miniapp_kit import sign_init_data
from tests.telegram_mock import MockSession, make_bot
from web.keys import BOT
from web.miniapp.auth import verify_init_data
from web.miniapp.common import media_sig
from web.miniapp.texts import EN, RU, UZ_CYRL, texts_for

UZ = "uz_cyrl"
STATIC = Path(__file__).resolve().parent.parent / "web" / "miniapp" / "static"


def day(n: int) -> str:
    return (today() + timedelta(days=n)).isoformat()


def texts_to(session: MockSession, chat_id: int) -> list[str]:
    return [m.text for m in session.requests if isinstance(m, SendMessage) and m.chat_id == chat_id]


# ------------------------------------------------------------ the signature


def test_init_data_is_checked():
    token = "42:TEST"
    good = sign_init_data(token, CLIENT, first_name="Aziz")
    user = verify_init_data(good, token)
    assert user is not None and user.id == CLIENT and user.first_name == "Aziz" and user.allows_write

    assert verify_init_data(good, "42:OTHER") is None  # signed for another bot
    assert verify_init_data(good.replace("Aziz", "Vali"), token) is None  # changed after signing
    assert verify_init_data(sign_init_data(token, CLIENT, auth_date=time.time() - 2 * 86400), token) is None
    assert verify_init_data(sign_init_data(token, CLIENT, auth_date=time.time() + 3600), token) is None
    assert verify_init_data(sign_init_data(token, CLIENT, is_bot=True), token) is None
    assert verify_init_data("", token) is None


async def test_api_needs_a_signature_and_the_app_is_closed_at_first(app_api):
    response = await app_api.client.get("/app/api/boot")
    assert response.status == 401
    response = await app_api.client.get("/app/api/boot", headers={"X-Init-Data": sign_init_data("1:X", CLIENT)})
    assert response.status == 401

    boot = await app_api.ok(CLIENT, "boot")  # the app starts and says it is not open yet
    assert boot["open"] is False and boot["user"]["is_admin"] is False and "texts" in boot
    assert (await app_api.get(CLIENT, "houses")).error == "closed"
    assert (await app_api.get(CLIENT, "admin/board")).error == "admin_only"

    house = await app_api.add_house()  # admins fill the app while it is closed
    assert (await app_api.ok(ADMIN, "houses"))["items"][0]["id"] == house["id"]

    settings = await app_api.ok(ADMIN, "admin/settings", {"open": True})
    assert settings["open"] is True
    assert [item["id"] for item in (await app_api.ok(CLIENT, "houses"))["items"]] == [house["id"]]


# ------------------------------------------------------- whole-house stays


async def test_a_house_is_booked_whole_and_never_twice(app_api):
    await app_api.open_app()
    house = await app_api.add_house(price=80, min_nights=3)
    hid = house["id"]

    found = await app_api.ok(CLIENT, f"houses?in={day(10)}&out={day(14)}&g=3")
    assert [(item["id"], item["total"], item["nights"]) for item in found["items"]] == [(hid, 320, 4)]

    booking = await app_api.ok(CLIENT, "bookings", {
        "house_id": hid, "check_in": day(10), "check_out": day(14), "guests": 3, "name": "Aziz Karimov",
        "phone": "+998 90 123 45 67",
    })
    assert booking["status"] == "pending" and booking["total"] == 320 and booking["whole"] is True
    assert "address" not in booking  # the exact place only after the admin confirms
    assert any(booking["code"] in text for text in texts_to(app_api.session, ADMIN))  # the admins are told

    def stay(check_in: int, check_out: int, **extra):
        return app_api.post(CLIENT2, "bookings", {
            "house_id": hid, "check_in": day(check_in), "check_out": day(check_out), "guests": 2,
            "name": "Vali", "phone": "+90 532 111 22 33", **extra,
        })

    assert (await stay(12, 16)).error == "taken"  # overlaps the pending request
    assert (await stay(14, 16)).error == "min_nights"  # free, but shorter than the house allows
    assert (await stay(14, 17)).status == 200  # starts on the day the first guests leave
    assert (await stay(20, 23, guests=9)).error == "guests"

    busy = (await app_api.ok(CLIENT, f"houses/{hid}"))["busy"]
    assert busy == [[day(10), day(17)]]  # both stays, joined
    short = await app_api.ok(CLIENT, f"houses?in={day(30)}&out={day(32)}&g=1")
    assert short["items"] == [] and short["longer"] == [{"id": hid, "name": house["name"], "min_nights": 3}]

    confirmed = await app_api.ok(ADMIN, f"admin/bookings/{booking['id']}", {"action": "confirm"})
    assert confirmed["status"] == "confirmed"
    mine = await app_api.ok(CLIENT, f"orders/b/{booking['id']}")
    assert mine["address"] == "Aksaray 12" and mine["map"]
    assert (await app_api.get(CLIENT2, f"orders/b/{booking['id']}")).status == 404  # someone else's
    assert texts_to(app_api.session, CLIENT)  # the client hears about it in the bot

    moved = await app_api.post(ADMIN, f"admin/bookings/{booking['id']}", {
        "action": "dates", "check_in": day(12), "check_out": day(16)})
    assert moved.error == "taken"


async def test_arrival_early_departure_and_closed_days(app_api):
    await app_api.open_app()
    hid = (await app_api.add_house(price=50, min_nights=3))["id"]
    stay = await app_api.ok(ADMIN, "admin/bookings", {
        "house_id": hid, "check_in": day(0), "check_out": day(5), "name": "Bekzod", "phone": "+998931112233",
        "guests": 2})
    assert stay["status"] == "confirmed" and stay["total"] == 250 and stay["source"] == "admin"

    board = await app_api.ok(ADMIN, "admin/board")
    assert [b["id"] for b in board["arrivals"]] == [stay["id"]]

    arrived = await app_api.ok(ADMIN, f"admin/bookings/{stay['id']}", {"action": "arrived"})
    assert arrived["display"] == "staying" and arrived["arrived_at"]
    assert (await app_api.post(ADMIN, f"admin/bookings/{stay['id']}", {"action": "arrived"})).error == "already_arrived"

    left = await app_api.ok(ADMIN, f"admin/bookings/{stay['id']}", {"action": "left"})  # left on the first day
    assert left["status"] == "completed" and left["check_out"] == day(1)
    free = await app_api.ok(CLIENT, f"houses?in={day(1)}&out={day(4)}&g=2")
    assert [item["id"] for item in free["items"]] == [hid]  # the house is free again at once

    block = await app_api.ok(ADMIN, "admin/bookings", {"house_id": hid, "check_in": day(7), "check_out": day(9),
                                                       "block": True})
    assert block["block"] is True
    assert (await app_api.ok(CLIENT, f"houses?in={day(6)}&out={day(10)}&g=2"))["items"] == []
    busy = await app_api.ok(ADMIN, f"admin/houses/{hid}/busy?except={block['id']}")
    assert busy["busy"] == []  # the finished stay holds no nights, and the block being edited is left out
    assert (await app_api.ok(ADMIN, f"admin/houses/{hid}/busy"))["busy"] == [[day(7), day(9)]]
    await app_api.ok(ADMIN, f"admin/bookings/{block['id']}", {"action": "unblock"})
    assert len((await app_api.ok(CLIENT, f"houses?in={day(6)}&out={day(10)}&g=2"))["items"]) == 1

    calendar = await app_api.ok(ADMIN, f"admin/calendar?start={day(-1)}&days=14")
    assert [h["id"] for h in calendar["houses"]] == [hid]
    assert [s["id"] for s in calendar["stays"]] == [stay["id"]]


async def test_clients_cancel_and_cannot_flood(app_api):
    await app_api.open_app()
    hid = (await app_api.add_house())["id"]
    ids = []
    for n in range(3):
        reply = await app_api.post(CLIENT, "bookings", {
            "house_id": hid, "check_in": day(10 + 4 * n), "check_out": day(13 + 4 * n), "guests": 1,
            "name": "Ali Valiyev", "phone": "+998901234567"})
        assert reply.status == 200, reply
        ids.append(reply.data["id"])
    fourth = await app_api.post(CLIENT, "bookings", {
        "house_id": hid, "check_in": day(40), "check_out": day(43), "guests": 1, "name": "Ali Valiyev",
        "phone": "+998901234567"})
    assert fourth.error == "too_many_pending"

    cancelled = await app_api.ok(CLIENT, f"orders/b/{ids[0]}/cancel", {})
    assert cancelled["status"] == "cancelled"
    orders = await app_api.ok(CLIENT, "orders")
    assert {o["id"] for o in orders["stays"]} == set(ids)


# ------------------------------------------------------------ apartments


async def test_apartment_request_and_confirmation(app_api):
    await app_api.open_app()
    flat = await app_api.add_apartment(min_months=6)
    fid = flat["id"]
    assert [a["id"] for a in (await app_api.ok(CLIENT, "apartments"))["items"]] == [fid]

    request = {"apartment_id": fid, "name": "Malika", "phone": "+998977007070", "move_in": day(14), "months": 3}
    assert (await app_api.post(CLIENT, "requests", request)).error == "min_months"
    created = await app_api.ok(CLIENT, "requests", {**request, "months": 6})
    assert created["status"] == "new" and created["apartment"] == "Esenyurt 2+1"
    assert (await app_api.post(CLIENT, "requests", {**request, "months": 12})).error == "already_requested"
    assert (await app_api.ok(CLIENT, f"apartments/{fid}"))["requested"] is True
    assert any(created["code"] in text for text in texts_to(app_api.session, ADMIN))

    new = await app_api.ok(ADMIN, "admin/requests?status=new")
    assert [r["id"] for r in new["items"]] == [created["id"]]
    done = await app_api.ok(ADMIN, f"admin/requests/{created['id']}", {"action": "confirm", "mark_rented": True})
    assert done["status"] == "confirmed"
    assert (await app_api.ok(CLIENT, "apartments"))["items"] == []  # rented out: no longer shown
    assert (await app_api.get(CLIENT, f"apartments/{fid}")).status == 404
    assert texts_to(app_api.session, CLIENT)


# ------------------------------------------------------- the admins' editor


async def test_house_editor_checks_and_warnings(app_api):
    bad = await app_api.post(ADMIN, "admin/properties", {"kind": "hostel", "name": "X"})
    assert bad.error == "bad_field" and bad.data["field"] == "name"
    house = await app_api.ok(ADMIN, "admin/properties", {"kind": "hostel", "name": "Yangi uy"})
    assert house["min_nights"] == 3 and house["is_active"] is False
    assert house["listed"] is False and set(house["warnings"]) == {"no_price", "no_photos", "no_location", "no_guests"}

    updated = await app_api.ok(ADMIN, f"admin/properties/{house['id']}", {
        "price": "65", "min_nights": 5, "max_guests": 4, "is_active": True, "lat": "41.01", "lon": "28.95",
        "check_in_time": "15:00", "amenities": ["wifi", "kitchen", "nonsense"], "description": {"ru": "Тихо"}})
    assert updated["price"] == 65 and updated["min_nights"] == 5 and updated["amenities"] == ["wifi", "kitchen"]
    assert "no_price" not in updated["warnings"] and "no_location" not in updated["warnings"]
    assert (await app_api.post(ADMIN, f"admin/properties/{house['id']}", {"min_nights": 0})).error == "bad_field"

    link = await app_api.ok(ADMIN, "admin/map-link", {"text": "https://www.google.com/maps/@41.0094,28.9561,17z"})
    assert (round(link["lat"], 4), round(link["lon"], 4)) == (41.0094, 28.9561)

    photo = await app_api.upload(ADMIN, f"admin/properties/{house['id']}/photos", b"\xff\xd8\xff fake jpeg")
    assert photo.status == 200 and len(photo.data["photos"]) == 1

    await app_api.ok(ADMIN, "admin/bookings", {"house_id": house["id"], "check_in": day(3), "check_out": day(5),
                                               "name": "Ali"})
    assert (await app_api.post(ADMIN, f"admin/properties/{house['id']}/delete", {})).error == "has_stays"
    await app_api.ok(ADMIN, f"admin/properties/{house['id']}/delete", {"force": True})
    assert (await app_api.ok(ADMIN, "admin/properties?kind=hostel"))["items"] == []


async def test_photos_are_served_only_with_their_signature(app_api):
    house = await app_api.add_house()
    await app_api.db.update_property(house["id"], photos=["file-full"], thumbs=["file-thumb"])
    calls = []

    async def get_file(file_id, **_):
        calls.append(file_id)
        return SimpleNamespace(file_path=f"photos/{file_id}.jpg")

    async def download_file(path, destination=None, **_):
        destination.write(b"\x89PNG fake " + path.encode())

    bot = app_api.client.app[BOT]
    bot.get_file, bot.download_file = get_file, download_file

    good = media_sig(app_api.settings, house["id"], 0, "t", "file-thumb")
    response = await app_api.client.get(f"/app/media/{house['id']}/0/t?s={good}")
    assert response.status == 200 and response.content_type == "image/png"
    assert "immutable" in response.headers["Cache-Control"]
    again = await app_api.client.get(f"/app/media/{house['id']}/0/t?s={good}")
    assert again.status == 200 and calls == ["file-thumb"]  # fetched from Telegram once
    assert (await app_api.client.get(f"/app/media/{house['id']}/0/f?s={good}")).status == 404
    assert (await app_api.client.get(f"/app/media/{house['id']}/0/t?s=forged")).status == 404
    assert (await app_api.client.get(f"/app/media/{house['id']}/5/t?s={good}")).status == 404


async def test_the_page_is_served_with_safe_headers(app_api):
    response = await app_api.client.get("/app/")
    page = await response.text()
    assert response.status == 200 and "telegram-web-app.js" in page and "/app/static/core.js?v=" in page
    csp = response.headers["Content-Security-Policy"]
    assert "frame-ancestors" in csp and "https://web.telegram.org" in csp
    assert (await app_api.client.get("/app/static/core.js")).status == 200


# ----------------------------------------------------------------- texts


def test_every_text_exists_in_every_language():
    placeholders = re.compile(r"\{(\w+)\}")
    assert set(UZ_CYRL) == set(RU) == set(EN)
    for key, value in UZ_CYRL.items():
        expected = set(placeholders.findall(value))
        assert set(placeholders.findall(RU[key])) == expected, key
        assert set(placeholders.findall(EN[key])) == expected, key
    latin = texts_for("uz_latn")
    assert set(latin) == set(UZ_CYRL)
    assert not re.search("[\u0400-\u04ff]", " ".join(latin.values())), "Cyrillic left in the Latin texts"

    used = set()
    for name in ("core.js", "client.js", "admin.js"):
        source = (STATIC / name).read_text(encoding="utf-8")
        used |= set(re.findall(r"\bT\('([a-z0-9_]+)'\s*[,)]", source))  # T('key') and T('key', {…})
        used |= set(re.findall(r",\s*'(pl_[a-z]+)'\)", source))  # P(n, 'pl_…')
    missing = sorted(key for key in used if key not in UZ_CYRL)
    assert not missing, missing


def test_app_links_carry_the_screen_in_the_query():
    settings = make_settings(web_base_url="https://hedef.example")
    assert miniapp_url(settings) == "https://hedef.example/app/"
    assert miniapp_url(settings, "/order/b/12") == "https://hedef.example/app/?r=/order/b/12"
    assert miniapp_url(make_settings(web_base_url="http://localhost:8080")) is None  # Telegram needs https


# --------------------------------------------------------------- the bot


async def test_buttons_follow_the_open_switch(db):
    settings = make_settings(web_base_url="https://hedef.example", admin_ids=frozenset({ADMIN}))
    session = MockSession()
    bot = make_bot(session)
    assert await miniapp.welcome(db, settings, UZ, is_admin=False) is None
    text, markup = await miniapp.welcome(db, settings, UZ, is_admin=True)
    assert text == t(UZ, "miniapp_admin_hint")
    assert markup.inline_keyboard[0][0].web_app.url == "https://hedef.example/app/?r=/admin"

    session.menu_buttons[None] = MenuButtonWebApp(text="Bot", web_app=WebAppInfo(url="https://other.example/"))
    await miniapp.apply_menu_button(bot, db, settings)
    assert isinstance(session.menu_buttons[ADMIN], MenuButtonWebApp)
    assert session.menu_buttons[None].web_app.url == "https://other.example/"  # someone else's button stays

    await db.set_app_setting(miniapp.OPEN_SETTING, "1")
    await miniapp.apply_menu_button(bot, db, settings)
    assert session.menu_buttons[None].web_app.url == "https://hedef.example/app/"
    text, markup = await miniapp.welcome(db, settings, UZ, is_admin=False)
    assert text == t(UZ, "miniapp_welcome") and markup.inline_keyboard[0][0].web_app.url.endswith("/app/")

    await db.set_app_setting(miniapp.OPEN_SETTING, "0")
    await miniapp.apply_menu_button(bot, db, settings)
    assert isinstance(session.menu_buttons[None], MenuButtonCommands)  # ours goes away again
    assert all(isinstance(m, (SetChatMenuButton, GetChatMenuButton)) for m in session.requests)
    assert await miniapp.welcome(db, make_settings(web_base_url="https://x.example", web_enabled=False), UZ,
                                 is_admin=True) is None


async def test_start_offers_the_app_once_it_is_open(seeded_db):
    from tests.conftest import _telegram

    tg = await _telegram(seeded_db, make_settings(web_base_url="https://hedef.example"))
    await seeded_db.ensure_user(CLIENT, "Ali", "user2000")
    await seeded_db.set_user_lang(CLIENT, UZ)
    try:
        await tg.send(CLIENT, "/start")
        assert not any(b.web_app for m in tg.session.chat(CLIENT) for b in m.buttons())
        await seeded_db.set_app_setting(miniapp.OPEN_SETTING, "1")
        await tg.send(CLIENT, "/start")
        buttons = [b for m in tg.session.chat(CLIENT) for b in m.buttons() if b.web_app]
        assert buttons and buttons[-1].web_app.url == "https://hedef.example/app/"
    finally:
        tg.close()


async def test_a_shared_phone_number_is_saved(tg):
    await tg.send(CLIENT, "/start")
    await tg.send_contact(CLIENT, "998 90 123 45 67")
    user = await tg.dp["db"].get_user(CLIENT)
    assert user.phone == "+998901234567"
    assert tg.session.last(CLIENT).text == t(UZ, "contact_saved", phone="+998901234567")

    someone_else = Contact(phone_number="998900000000", first_name="Vali", user_id=CLIENT2)
    await tg._feed(message=tg._user_message(CLIENT, contact=someone_else))  # a contact forwarded from the list
    assert (await tg.dp["db"].get_user(CLIENT)).phone == "+998901234567"
    assert tg.session.last(CLIENT).text == t(UZ, "use_menu")


async def test_daily_messages_go_once_and_in_their_hours(db):
    settings = make_settings(web_base_url="https://hedef.example")
    session = MockSession()
    bot = make_bot(session)
    istanbul = ZoneInfo("Europe/Istanbul")
    base = datetime.combine(today(), datetime.min.time(), tzinfo=istanbul)

    assert await miniapp.run_due_jobs(bot, db, settings, base.replace(hour=7)) == []
    assert await miniapp.run_due_jobs(bot, db, settings, base.replace(hour=9, minute=1)) == ["digest"]
    assert await miniapp.run_due_jobs(bot, db, settings, base.replace(hour=12)) == []
    assert await miniapp.run_due_jobs(bot, db, settings, base.replace(hour=18, minute=5)) == ["reminders"]
    assert await miniapp.run_due_jobs(bot, db, settings, base.replace(hour=19)) == []
    late = base + timedelta(days=1, hours=23)  # the server was down all the next day: nothing at night
    assert await miniapp.run_due_jobs(bot, db, settings, late) == []
    assert await db.get_app_setting("digest_day") == today().isoformat()
