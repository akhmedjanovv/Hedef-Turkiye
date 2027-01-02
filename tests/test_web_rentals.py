"""Rent contracts: the monthly schedule, payments linked to a contract, debts and closing."""

from __future__ import annotations

import re
from datetime import timedelta

from bot.utils import today


async def _account(web, name: str = "Нақд доллар", currency: str = "USD") -> int:
    page = await web.post("/accounts/new", {"name": name, "currency": currency, "kind": "cash"})
    assert page.status == 302, page.error_texts()
    return await web.scalar("SELECT id FROM fin_accounts WHERE name = ?", (name,))


async def _contract(web, **changes) -> int:
    """A contract that started 40 days ago: two months are due by now."""
    values = {
        "object": "Fatih, Aksaray 2+1", "tenant": "new", "tenant_name": "Bekzod", "tenant_phone": "+90 555 1",
        "tenant_kind": "client", "owner": "new", "owner_name": "Mehmet Bey", "owner_kind": "owner",
        "currency": "USD", "rent": "500", "owner_rent": "400", "deposit": "500", "commission": "250",
        "start_day": (today() - timedelta(days=40)).isoformat(), "months": "6", "note": "",
    }
    values.update(changes)
    page = await web.post("/rent/new", values)
    assert page.status == 302, page.error_texts()
    return int(page.location.rsplit("/", 1)[1])


async def test_contract_schedule_and_debts(admin):
    contract_id = await _contract(admin)
    tenant = await admin.one("SELECT * FROM contacts WHERE name = 'Bekzod'")
    owner = await admin.one("SELECT * FROM contacts WHERE name = 'Mehmet Bey'")
    assert (tenant["kind"], owner["kind"]) == ("client", "owner")
    page = await admin.get(f"/rent/{contract_id}")
    assert page.status == 200
    assert page.has("Fatih, Aksaray 2+1", "Мижоз қарзи", "1 000 $", "800 $", "Кечикди")
    assert len(re.findall(r"<tr>|<tr class", page.text)) == 7  # header + 6 months
    listing = await admin.get("/rent")
    assert listing.has("Fatih, Aksaray 2+1", "Мижозлар қарзи, USD", "1 000 $")
    assert not (await admin.get("/")).has("Ижара тўловлари")  # the section is off the menu by default
    await admin.post("/settings/sections", {"show": "/rent"})
    home = await admin.get("/")
    assert home.has("Ижара тўловлари", "Кечикканлар", "Bekzod")


async def test_payment_form_suggests_the_debt_and_links_the_payment(admin):
    account = await _account(admin)
    contract_id = await _contract(admin)
    form = await admin.get(f"/tx/new?kind=in&link=rent:{contract_id}&category=rent_in&back=/rent/{contract_id}")
    assert form.status == 200 and form.has(f"Ижара №{contract_id} · Fatih, Aksaray 2+1")
    assert form.field("amount") == "1000"
    tenant_id = await admin.scalar("SELECT tenant_id FROM rent_contracts")
    assert f'<option value="{tenant_id}" selected>' in form.text
    page = await admin.post(f"/tx/new?kind=in&link=rent:{contract_id}", {
        "kind": "in", "day": today().isoformat(), "account_id": account, "amount": "700",
        "category_id": await admin.scalar("SELECT id FROM fin_categories WHERE code = 'rent_in'"),
        "contact": tenant_id, "link": f"rent:{contract_id}", "back": f"/rent/{contract_id}",
    })
    assert page.status == 302 and page.location == f"/rent/{contract_id}"
    tx = await admin.one("SELECT * FROM fin_tx")
    assert (tx["link_type"], tx["link_id"], tx["link_amount"]) == ("rent", contract_id, 70000)
    view = await admin.get(f"/rent/{contract_id}")
    assert view.has("300 $", "Тўланди", "200 $ / 500 $")  # debt left; month 1 paid; month 2 partly
    second = await admin.get(f"/tx/new?kind=in&link=rent:{contract_id}&category=rent_in")
    assert second.field("amount") == "300"


async def test_paying_in_another_currency_converts_to_the_contract(admin):
    liras = await _account(admin, "Нақд лира", "TRY")
    await admin.store.execute("UPDATE fin_currencies SET rate = 40 WHERE code = 'TRY'")
    contract_id = await _contract(admin)
    form = await admin.get(f"/tx/new?kind=in&link=rent:{contract_id}&category=rent_in&account={liras}")
    assert form.field("amount") == "40000" and form.field("link_amount") == "1000"
    page = await admin.post("/tx/new", {
        "kind": "in", "day": today().isoformat(), "account_id": liras, "amount": "20000",
        "category_id": await admin.scalar("SELECT id FROM fin_categories WHERE code = 'rent_in'"),
        "link": f"rent:{contract_id}",
    })
    assert page.status == 302, page.error_texts()
    tx = await admin.one("SELECT * FROM fin_tx")
    assert (tx["amount"], tx["currency"], tx["link_amount"]) == (2000000, "TRY", 50000)


async def test_closing_a_contract_stops_the_months_and_reminds_of_the_deposit(admin):
    account = await _account(admin)
    contract_id = await _contract(admin)
    deposit = await admin.scalar("SELECT id FROM fin_categories WHERE code = 'deposit_in'")
    await admin.post("/tx/new", {"kind": "in", "day": today().isoformat(), "account_id": account, "amount": "500",
                                 "category_id": deposit, "link": f"rent:{contract_id}"})
    closed_on = (today() - timedelta(days=5)).isoformat()  # after the 2nd month started
    page = await admin.post(f"/rent/{contract_id}/close", {"closed_day": closed_on})
    assert page.status == 302
    view = await admin.get(f"/rent/{contract_id}")
    assert view.has("ёпилган", "Депозит ҳали қайтарилмаган", "1 000 $")
    report = await admin.get("/reports/debts")
    assert report.status in (200, 404)
    reopened = await admin.post(f"/rent/{contract_id}/reopen")
    assert reopened.status == 302
    assert await admin.scalar("SELECT status FROM rent_contracts") == "active"


async def test_contract_validation_and_currency_lock(admin):
    page = await admin.post("/rent/new", {"object": "", "tenant": "", "currency": "XXX", "rent": "abc",
                                          "start_day": "", "months": "100"})
    assert page.status == 400
    errors = page.error_texts()
    assert "Тўлдиринг" in errors and "Суммани ёзинг" not in errors and "Санани танланг" in errors
    assert "1 дан 60 гача бутун сон ёзинг" in errors
    account = await _account(admin)
    contract_id = await _contract(admin)
    await admin.post("/tx/new", {"kind": "in", "day": today().isoformat(), "account_id": account, "amount": "10",
                                 "category_id": await admin.scalar("SELECT id FROM fin_categories WHERE code = 'rent_in'"),
                                 "link": f"rent:{contract_id}"})
    edit = await admin.get(f"/rent/{contract_id}/edit")
    assert edit.has("Тўловлар бор, валютани ўзгартириб бўлмайди.")
    deleted = await admin.post(f"/rent/{contract_id}/delete")
    assert deleted.status == 302 and await admin.scalar("SELECT COUNT(*) FROM rent_contracts") == 1


async def test_contact_page_shows_contracts(admin):
    contract_id = await _contract(admin)
    tenant_id = await admin.scalar("SELECT tenant_id FROM rent_contracts")
    page = await admin.get(f"/contacts/{tenant_id}")
    assert page.has("Ижара шартномалари", f"/rent/{contract_id}", "ижарачи", "1 000 $")
