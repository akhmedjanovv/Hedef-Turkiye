"""The money core of the web platform: cash desks, income and expenses, transfers, contacts."""

from __future__ import annotations

from bot.utils import today
from tests.web_kit import STAFF


async def _category(web, code: str) -> int:
    return await web.scalar("SELECT id FROM fin_categories WHERE code = ?", (code,))


async def _account(web, name: str = "Нақд доллар", currency: str = "USD", opening: str = "") -> int:
    page = await web.post("/accounts/new", {"name": name, "currency": currency, "kind": "cash",
                                            "opening_balance": opening})
    assert page.status == 302, page.error_texts()
    return await web.scalar("SELECT id FROM fin_accounts WHERE name = ?", (name,))


async def _set_rate(web, code: str, rate: float) -> None:
    await web.store.execute("UPDATE fin_currencies SET rate = ? WHERE code = ?", (rate, code))


async def test_sign_in_with_a_one_time_link(web):
    page = await web.get("/")
    assert page.status == 302 and page.location == "/login"
    assert (await web.get("/login")).has("/panel", "t.me/test_bot")

    from web.auth import create_login_token, user_for_telegram

    user = await user_for_telegram(web.store, web.settings.admin_ids, 1000, "Ali")
    token = await create_login_token(web.store, user)
    confirm = await web.get(f"/login/{token}")
    assert confirm.status == 200 and confirm.has("data-autosubmit", "Ali")
    # Browsers send «Origin: null» from pages with «no-referrer», which the origin check refuses.
    assert confirm.headers["Referrer-Policy"] == "same-origin"
    assert (await web.post(f"/login/{token}", csrf=False, headers={"Origin": "null"})).status == 403
    origin = str(web.client.make_url("/")).rstrip("/")
    signed_in = await web.post(f"/login/{token}", csrf=False, headers={"Origin": origin})
    assert signed_in.status == 302 and signed_in.location == "/"
    assert "HttpOnly" in signed_in.headers["Set-Cookie"]
    assert (await web.get("/")).status == 200
    again = await web.post(f"/login/{token}", csrf=False)
    assert again.status == 400 and again.has("эскирган")


async def test_strangers_get_no_access(web):
    from web.auth import user_for_telegram

    assert await user_for_telegram(web.store, web.settings.admin_ids, 777, "Stranger") is None


async def test_forms_need_the_csrf_token(admin):
    page = await admin.post("/contacts/new", {"name": "Ali", "kind": "client"}, csrf=False)
    assert page.status == 403
    page = await admin.post("/contacts/new", {"name": "Ali", "kind": "client"},
                            headers={"Origin": "https://evil.example"})
    assert page.status == 403
    assert await admin.scalar("SELECT COUNT(*) FROM contacts") == 0
    # A browser on the public address, behind a proxy that changes the Host header.
    page = await admin.post("/contacts/new", {"name": "Ali", "kind": "client"},
                            headers={"Origin": admin.settings.web_base_url})
    assert page.status == 302


async def test_first_run_checklist_and_pages_open(admin):
    home = await admin.get("/")
    assert home.status == 200 and home.has("Бошлаш учун 3 қадам", "/accounts/new")
    for path in ("/tx", "/accounts", "/contacts", "/tx/new", "/tx/new?kind=out", "/move/new", "/contacts/new",
                 "/accounts/new", "/tx?period=all", "/tx?from=2026-01-01&to=2026-12-31&kind=move"):
        page = await admin.get(path)
        assert page.status == 200, (path, page.text[:500])
    headers = home.headers
    assert "script-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY" and headers["Cache-Control"] == "no-store"


async def test_income_in_the_cash_desk_currency(admin):
    account = await _account(admin, opening="100")
    page = await admin.post("/tx/new", {
        "kind": "in", "day": today().isoformat(), "account_id": account, "amount": "1 250,50",
        "category_id": await _category(admin, "rent_in"), "contact": "new", "contact_name": "Ali Valiyev",
        "contact_phone": "+90 555 111 22 33", "contact_kind": "client", "note": "Декабр ижараси",
    })
    page = await admin.follow(page)
    assert page.has("Сақланди", "Ali Valiyev", "Декабр ижараси")
    tx = await admin.one("SELECT * FROM fin_tx")
    assert (tx["amount"], tx["currency"], tx["amount_base"], tx["kind"]) == (125050, "USD", 125050, "in")
    contact = await admin.one("SELECT * FROM contacts")
    assert (contact["name"], contact["phone"], contact["kind"]) == ("Ali Valiyev", "+90 555 111 22 33", "client")
    accounts = await admin.get("/accounts")
    assert accounts.has("1 350,50") and accounts.has("1 та ёзув")
    home = await admin.get("/")
    assert home.has("1 250,50") and not home.has("Бошлаш учун 3 қадам")


async def test_a_currency_without_a_rate_is_refused(admin):
    account = await _account(admin, "Нақд лира", "TRY")
    page = await admin.post("/tx/new", {
        "kind": "out", "day": today().isoformat(), "account_id": account, "amount": "500",
        "category_id": await _category(admin, "utilities"),
    })
    assert page.status == 400 and "TRY курси киритилмаган: Созламалар → Валюталар" in page.error_texts()
    await _set_rate(admin, "TRY", 34.5)
    page = await admin.post("/tx/new", {
        "kind": "out", "day": today().isoformat(), "account_id": account, "amount": "500",
        "category_id": await _category(admin, "utilities"),
    })
    assert page.status == 302
    tx = await admin.one("SELECT * FROM fin_tx")
    assert (tx["amount"], tx["currency"], tx["amount_base"], tx["rate"]) == (50000, "TRY", 1449, 34.5)


async def test_category_must_match_the_direction(admin):
    account = await _account(admin)
    page = await admin.post("/tx/new", {
        "kind": "in", "day": today().isoformat(), "account_id": account, "amount": "10",
        "category_id": await _category(admin, "salary"),
    })
    assert page.status == 400 and "Категорияни танланг" in page.error_texts()


async def test_editing_keeps_the_rate_of_the_day(admin):
    account = await _account(admin, "Нақд лира", "TRY")
    await _set_rate(admin, "TRY", 30)
    await admin.post("/tx/new", {"kind": "in", "day": "2026-01-10", "account_id": account, "amount": "3000",
                                 "category_id": await _category(admin, "hostel_in")})
    tx_id = await admin.scalar("SELECT id FROM fin_tx")
    await _set_rate(admin, "TRY", 40)
    form = await admin.get(f"/tx/{tx_id}/edit")
    assert form.field("amount") == "3000"
    page = await admin.post(f"/tx/{tx_id}/edit", {
        "day": "2026-01-10", "account_id": account, "amount": "6000",
        "category_id": await _category(admin, "hostel_in"), "back": "/tx?period=all",
    })
    assert page.status == 302 and page.location == "/tx?period=all"
    tx = await admin.one("SELECT * FROM fin_tx")
    assert (tx["amount"], tx["rate"], tx["amount_base"], tx["updated_by"] is not None) == (600000, 30, 20000, True)


async def test_moving_money_and_exchanging_currency(admin):
    dollars = await _account(admin, "Нақд доллар", "USD", opening="1000")
    liras = await _account(admin, "Нақд лира", "TRY")
    await _set_rate(admin, "TRY", 34)
    page = await admin.post("/move/new", {"day": today().isoformat(), "from_account": dollars, "amount_from": "100",
                                          "to_account": liras, "amount_to": "3 450", "note": "Алмаштириш"})
    assert page.status == 302, page.error_texts()
    rows = await admin.store.all("SELECT * FROM fin_tx ORDER BY id")
    assert [(row["kind"], row["amount"], row["currency"]) for row in rows] == [
        ("move_out", 10000, "USD"), ("move_in", 345000, "TRY")]
    assert rows[0]["pair_id"] == rows[1]["id"] and rows[1]["pair_id"] == rows[0]["id"]
    accounts = await admin.get("/accounts")
    assert accounts.has("900") and accounts.has("3 450")
    listing = await admin.get("/tx")
    assert listing.has("Ўтказма → Нақд лира", "Ўтказма ← Нақд доллар")
    edit = await admin.get(f"/tx/{rows[1]['id']}/edit")
    assert edit.status == 302 and edit.location.startswith(f"/move/{rows[1]['id']}/edit")
    form = await admin.get(edit.location)
    assert form.field("amount_from") == "100" and form.field("amount_to") == "3450"
    same = await admin.post("/move/new", {"day": today().isoformat(), "from_account": dollars, "amount_from": "5",
                                          "to_account": dollars})
    assert same.status == 400 and "Бошқа кассани танланг" in same.error_texts()
    deleted = await admin.post(f"/tx/{rows[0]['id']}/delete", {"back": "/accounts"})
    assert deleted.status == 302 and deleted.location == "/accounts"
    assert await admin.scalar("SELECT COUNT(*) FROM fin_tx") == 0


async def test_profit_leaves_deposits_out(admin):
    account = await _account(admin)
    day = today().isoformat()
    for code, kind, amount in (("rent_in", "in", "800"), ("deposit_in", "in", "500"), ("rent_out", "out", "600"),
                               ("ads", "out", "50")):
        page = await admin.post("/tx/new", {"kind": kind, "day": day, "account_id": account, "amount": amount,
                                            "category_id": await _category(admin, code)})
        assert page.status == 302
    listing = await admin.get("/tx")
    assert listing.has("4 та ёзув", "800", "650", "150", "Фойдага кирмайди")
    only_out = await admin.get(f"/tx?kind=out&category={await _category(admin, 'ads')}")
    assert only_out.has("1 та ёзув")


async def test_staff_can_record_money_but_not_manage_cash_desks(web):
    await web.login()
    account = await _account(web)
    await web.add_staff()
    await web.login(STAFF)
    assert (await web.get("/accounts/new")).status == 403
    assert (await web.post("/accounts/new", {"name": "X", "currency": "USD", "kind": "cash"})).status == 403
    page = await web.post("/tx/new", {"kind": "in", "day": today().isoformat(), "account_id": account,
                                      "amount": "10", "category_id": await _category(web, "other_in")})
    assert page.status == 302
    tx_id = await web.scalar("SELECT id FROM fin_tx")
    assert (await web.post(f"/tx/{tx_id}/delete")).status == 403
    assert not (await web.get(f"/tx/{tx_id}/edit")).has("/delete")


async def test_contacts_are_escaped_and_searchable(admin):
    page = await admin.post("/contacts/new", {"name": "<script>alert(1)</script>", "kind": "owner",
                                              "phone": "+90 555", "telegram": "https://t.me/ali_tour"})
    contact_page = await admin.follow(page)
    assert "<script>alert(1)</script>" not in contact_page.text
    assert contact_page.has("&lt;script&gt;alert(1)&lt;/script&gt;", "@ali_tour", "Уй эгаси")
    found = await admin.get("/contacts?q=script")
    assert found.has("1 та контакт")
    bad = await admin.post("/contacts/new", {"name": "Ali", "kind": "client", "telegram": "@a b"})
    assert bad.status == 400 and bad.error_texts()


async def test_csv_export(admin):
    account = await _account(admin)
    await admin.post("/tx/new", {"kind": "out", "day": today().isoformat(), "account_id": account,
                                 "amount": "12,5", "category_id": await _category(admin, "office"),
                                 "note": "=HYPERLINK(1)"})
    response = await admin.client.get("/tx/export.csv")
    body = (await response.read()).decode("utf-8")
    assert response.headers["Content-Type"].startswith("text/csv")
    assert body.startswith("﻿Сана;Тури;Касса;Сумма")
    assert ";-12,50;USD;1;-12,50;Офис харажатлари;" in body and "'=HYPERLINK(1)" in body
