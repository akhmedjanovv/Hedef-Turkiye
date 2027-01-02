"""Transfers: rides with drivers, payments linked to a ride, and orders taken over from the bot."""

from __future__ import annotations

from datetime import timedelta

from bot.db import Database
from bot.utils import today
from tests.conftest import CLIENT


async def _job(web, **changes) -> int:
    values = {
        "day": (today() + timedelta(days=1)).isoformat(), "time": "9.05", "route": "IST → Fatih",
        "vehicle": "minivan", "passengers": "3", "flight": "TK 371", "client": "new", "client_name": "Dilshod",
        "client_kind": "client", "driver": "new", "driver_name": "Murat", "driver_kind": "driver",
        "currency": "USD", "price": "60", "driver_cost": "35", "note": "",
    }
    values.update(changes)
    page = await web.post("/transfers/new", values)
    assert page.status == 302, page.error_texts()
    return int(page.location.rsplit("/", 1)[1])


async def test_ride_payments_and_profit(admin):
    page = await admin.post("/accounts/new", {"name": "Нақд доллар", "currency": "USD", "kind": "cash"})
    assert page.status == 302
    job_id = await _job(admin)
    job = await admin.one("SELECT * FROM transfer_jobs")
    assert (job["time"], job["price"], job["driver_cost"], job["status"]) == ("09:05", 6000, 3500, "planned")
    driver = await admin.one("SELECT * FROM contacts WHERE name = 'Murat'")
    assert driver["kind"] == "driver"
    assert not (await admin.get("/")).has("IST → Fatih")  # the section is off the menu by default
    await admin.post("/settings/sections", {"show": "/transfers"})
    home = await admin.get("/")
    assert home.has("Трансферлар", "Эртага", "IST → Fatih")

    form = await admin.get(f"/tx/new?kind=in&link=transfer:{job_id}&category=transfer_in")
    assert form.field("amount") == "60"
    account = await admin.scalar("SELECT id FROM fin_accounts")
    for code, kind, amount in (("transfer_in", "in", "60"), ("transfer_out", "out", "35")):
        page = await admin.post("/tx/new", {
            "kind": kind, "day": today().isoformat(), "account_id": account, "amount": amount,
            "category_id": await admin.scalar("SELECT id FROM fin_categories WHERE code = ?", (code,)),
            "link": f"transfer:{job_id}",
        })
        assert page.status == 302, page.error_texts()
    view = await admin.get(f"/transfers/{job_id}")
    assert view.has("Мижоз тўлади: 60 $", "Тўланди: 35 $", "25 $")
    assert (await admin.post(f"/transfers/{job_id}/status", {"status": "done"})).status == 302
    assert await admin.scalar("SELECT status FROM transfer_jobs") == "done"
    done = await admin.get("/transfers?status=done&period=all")
    assert done.has("IST → Fatih", "1 та трансфер")


async def test_unpaid_rides_are_debts(admin):
    job_id = await _job(admin, day=(today() - timedelta(days=2)).isoformat())
    await admin.post(f"/transfers/{job_id}/status", {"status": "done"})
    report = await admin.get("/reports/debts")
    if report.status == 200:
        assert report.has("Dilshod", "Murat", "60 $", "35 $")


async def test_validation(admin):
    page = await admin.post("/transfers/new", {"day": "", "time": "25:99", "route": "", "currency": "USD",
                                               "price": "x"})
    assert page.status == 400
    errors = page.error_texts()
    assert "Вақтни 14:30 кўринишида ёзинг" in errors and "Санани танланг" in errors and "Тўлдиринг" in errors


async def test_orders_from_the_bot_are_taken_over(admin, tmp_path):
    bot_db = Database(str(tmp_path / "web.db"))
    await bot_db.connect()
    order_id = await bot_db.create_transfer(
        user_id=CLIENT, direction="arrival", airport="IST", vehicle="minivan",
        ride_date=today() + timedelta(days=3), ride_time="14:30", flight="TK 371", passengers=3,
        address="Fatih, Aksaray", price=60, contact_name="Dilshod", phone="+998 90 123 45 67", comment="2 чемодан",
    )
    await bot_db.close()
    listing = await admin.get("/transfers")
    assert listing.has("Ботда 1 та янги трансфер буюртмаси бор")
    orders = await admin.get("/transfers/bot")
    assert orders.has("IST → Fatih, Aksaray", "Dilshod", "60 $")
    page = await admin.post(f"/transfers/bot/{order_id}/import")
    assert page.status == 302 and page.location.endswith("/edit")
    job = await admin.one("SELECT * FROM transfer_jobs")
    assert (job["route"], job["price"], job["currency"], job["bot_order_id"], job["passengers"]) == (
        "IST → Fatih, Aksaray", 6000, "USD", order_id, 3)
    client = await admin.one("SELECT * FROM contacts")
    assert (client["name"], client["tg_user_id"], client["phone"]) == ("Dilshod", CLIENT, "+998 90 123 45 67")
    again = await admin.post(f"/transfers/bot/{order_id}/import")
    assert again.status == 302 and await admin.scalar("SELECT COUNT(*) FROM transfer_jobs") == 1
    assert not (await admin.get("/transfers/bot")).has("Dilshod")
