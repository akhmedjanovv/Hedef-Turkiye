"""Reports (profit and loss, lines of business, debts) and the admins' settings."""

from __future__ import annotations

from datetime import timedelta

from bot.utils import today
from tests.web_kit import STAFF
from web.periods import add_months, month_start


async def _category(web, code: str) -> int:
    return await web.scalar("SELECT id FROM fin_categories WHERE code = ?", (code,))


async def _setup_money(web) -> int:
    page = await web.post("/accounts/new", {"name": "Нақд доллар", "currency": "USD", "kind": "cash"})
    assert page.status == 302
    return await web.scalar("SELECT id FROM fin_accounts")


async def _tx(web, account: int, code: str, kind: str, amount: str, day=None, **extra) -> None:
    page = await web.post("/tx/new", {"kind": kind, "day": (day or today()).isoformat(), "account_id": account,
                                      "amount": amount, "category_id": await _category(web, code), **extra})
    assert page.status == 302, page.error_texts()


async def test_profit_report_by_category_line_and_month(admin):
    account = await _setup_money(admin)
    await _tx(admin, account, "hostel_in", "in", "1000")
    await _tx(admin, account, "transfer_in", "in", "300")
    await _tx(admin, account, "transfer_out", "out", "200")
    await _tx(admin, account, "salary", "out", "400")
    await _tx(admin, account, "deposit_in", "in", "999")
    last_month = add_months(month_start(today()), -1)
    await _tx(admin, account, "hostel_in", "in", "50", day=last_month)
    page = await admin.get("/reports")
    assert page.status == 200
    assert page.has("1 300 $", "600 $", "700 $")  # income, expense, profit this month
    assert page.has("Ҳостел", "Трансферлар", "Умумий", "Депозит олинди", "999 $", "Ойлар бўйича")
    assert page.has('class="viz-in"', "<title>Кирим: 1 300 $</title>")
    year = await admin.get("/reports?period=all")
    assert year.has("1 350 $")
    earlier = await admin.get(f"/reports?trend={last_month:%Y-%m}")
    assert earlier.status == 200


async def test_debts_page_collects_from_every_section(admin):
    page = await admin.post("/rent/new", {
        "object": "Bayrampaşa 1+1", "tenant": "new", "tenant_name": "Sardor", "owner": "new",
        "owner_name": "Ayşe Hanım", "currency": "USD", "rent": "450", "owner_rent": "350",
        "start_day": (today() - timedelta(days=3)).isoformat(), "months": "12",
    })
    assert page.status == 302, page.error_texts()
    debts = await admin.get("/reports/debts")
    assert debts.status == 200
    assert debts.has("Бизга қарздорлар", "Sardor", "450 $", "Ayşe Hanım", "350 $")


async def test_rates_are_saved_and_checked(admin):
    page = await admin.get("/settings/currencies")
    assert page.status == 200 and page.has("1 USD =", "TRY", "киритилмаган")
    page = await admin.post("/settings/currencies", {"rate_TRY": "34,25", "rate_UZS": "12 850", "rate_EUR": ""})
    assert page.status == 302
    rows = {row["code"]: row["rate"] for row in await admin.store.all("SELECT code, rate FROM fin_currencies")}
    assert rows["TRY"] == 34.25 and rows["UZS"] == 12850 and rows["EUR"] is None and rows["USD"] == 1
    bad = await admin.post("/settings/currencies", {"rate_TRY": "abc"})
    assert bad.status == 400 and "Курс нотўғри: масалан 34,5 ёки 12 850" in bad.error_texts()
    added = await admin.post("/settings/currencies/add", {"code": "gbp"})
    assert added.status == 302 and await admin.scalar("SELECT 1 FROM fin_currencies WHERE code = 'GBP'")
    deleted = await admin.post("/settings/currencies/GBP/delete")
    assert deleted.status == 302 and not await admin.scalar("SELECT 1 FROM fin_currencies WHERE code = 'GBP'")
    journal = await admin.get("/settings/audit")
    assert journal.has("курсларни янгилади", "1 USD = 34,25 TRY")


async def test_base_currency_changes_only_before_money_is_recorded(admin):
    page = await admin.post("/settings/base", {"base": "TRY"})
    assert page.status == 302
    assert await admin.store.get_setting("base_currency") == "TRY"
    assert await admin.scalar("SELECT rate FROM fin_currencies WHERE code = 'TRY'") == 1
    assert await admin.scalar("SELECT rate FROM fin_currencies WHERE code = 'USD'") is None
    await admin.post("/settings/currencies", {"rate_USD": "0,029"})
    account = await _setup_money(admin)
    await _tx(admin, account, "other_in", "in", "10")
    locked = await admin.post("/settings/base", {"base": "USD"})
    assert locked.status == 302 and await admin.store.get_setting("base_currency") == "TRY"


async def test_categories(admin):
    await _setup_money(admin)  # the income/expense form needs a cash desk
    page = await admin.post("/settings/categories/new", {"direction": "out", "name": "Интернет", "in_pnl": "1"})
    assert page.status == 302
    new_id = await admin.scalar("SELECT id FROM fin_categories WHERE name = 'Интернет'")
    assert (await admin.get("/tx/new?kind=out")).has("Интернет")
    await admin.post(f"/settings/categories/{new_id}", {"name": "Интернет ва алоқа", "in_pnl": "1", "is_archived": "1"})
    assert not (await admin.get("/tx/new?kind=out")).has("Интернет ва алоқа")
    system = await _category(admin, "rent_in")
    await admin.post(f"/settings/categories/{system}", {"name": "Ижара", "is_archived": "1"})
    row = await admin.one("SELECT * FROM fin_categories WHERE id = ?", (system,))
    assert (row["name"], row["is_archived"], row["in_pnl"]) == ("Ижара", 0, 1)


async def test_users_are_managed_by_admins_only(web):
    await web.login()
    page = await web.post("/settings/users/new", {"telegram_id": str(STAFF), "name": "Vali", "role": "staff"})
    assert page.status == 302
    duplicate = await web.post("/settings/users/new", {"telegram_id": str(STAFF), "name": "Vali", "role": "staff"})
    assert duplicate.status == 400 and "Бу Telegram ID аллақачон рўйхатда" in duplicate.error_texts()
    admin_csrf = web.csrf
    await web.login(STAFF)
    assert (await web.get("/settings/currencies")).status == 403
    assert (await web.get("/settings/backup")).status == 403
    assert not (await web.get("/")).has('href="/settings"')
    staff_id = await web.scalar("SELECT id FROM web_users WHERE telegram_id = ?", (STAFF,))
    await web.login()
    assert web.csrf == admin_csrf or web.csrf
    off = await web.post(f"/settings/users/{staff_id}", {"role": "staff", "is_active": "0"})
    assert off.status == 302
    assert await web.scalar("SELECT is_active FROM web_users WHERE id = ?", (staff_id,)) == 0
    assert await web.scalar("SELECT COUNT(*) FROM web_sessions WHERE user_id = ?", (staff_id,)) == 0
    env_admin = await web.scalar("SELECT id FROM web_users WHERE source = 'env'")
    blocked = await web.post(f"/settings/users/{env_admin}", {"role": "staff"})
    assert blocked.status == 302 and await web.scalar("SELECT role FROM web_users WHERE id = ?", (env_admin,)) == "admin"


async def test_backup_is_a_working_database(admin, tmp_path):
    import sqlite3

    response = await admin.client.get("/settings/backup")
    assert response.status == 200
    assert "attachment" in response.headers["Content-Disposition"]
    copy = tmp_path / "copy.db"
    copy.write_bytes(await response.read())
    with sqlite3.connect(copy) as conn:
        assert conn.execute("SELECT COUNT(*) FROM fin_categories").fetchone()[0] >= 16
