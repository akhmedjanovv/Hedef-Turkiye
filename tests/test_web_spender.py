"""«Ким чиқим қилди»: who made an expense. Chosen on the form (whoever enters it by default), shown and filtered
in the list, exported to CSV and counted per person in the report. Older databases get the column on start."""

from __future__ import annotations

import re

from bot.utils import today
from tests.conftest import ADMIN
from tests.web_kit import STAFF, make_web
from web.modules import MODULES
from web.modules.finance import data
from web.store import Store


async def _setup(admin) -> tuple[int, int, int]:
    """A dollar cash desk, and the ids of the signed-in admin («Ali») and a staff member («Vali»)."""
    await admin.add_staff()
    page = await admin.post("/accounts/new", {"name": "Нақд доллар", "currency": "USD", "kind": "cash"})
    assert page.status == 302, page.error_texts()
    account = await admin.scalar("SELECT id FROM fin_accounts")
    me = await admin.scalar("SELECT id FROM web_users WHERE telegram_id = ?", (ADMIN,))
    staff = await admin.scalar("SELECT id FROM web_users WHERE telegram_id = ?", (STAFF,))
    return account, me, staff


async def _category(web, code: str) -> int:
    return await web.scalar("SELECT id FROM fin_categories WHERE code = ?", (code,))


async def _expense(web, account: int, amount: str, code: str = "repair", **extra):
    return await web.post("/tx/new", {"kind": "out", "day": today().isoformat(), "account_id": account,
                                      "amount": amount, "category_id": await _category(web, code), **extra})


def _chips(page) -> dict[str, bool]:
    """Person id → chosen, from the «Ким чиқим қилди» choice on the form."""
    return {value: bool(checked)
            for value, checked in re.findall(r'name="spent_by" value="(\d+)"( checked)?', page.text)}


async def test_the_form_offers_everyone_and_picks_whoever_enters_the_expense(admin):
    _, me, staff = await _setup(admin)
    form = await admin.get("/tx/new?kind=out")
    assert form.has("Ким чиқим қилди", "Vali")
    assert _chips(form) == {str(me): True, str(staff): False}
    assert _chips(await admin.get("/tx/new?kind=in")) == {}  # income has no such choice

    await admin.login(STAFF, "Vali")
    assert _chips(await admin.get("/tx/new?kind=out")) == {str(me): False, str(staff): True}


async def test_an_expense_keeps_who_made_it_in_the_list_the_filter_and_the_csv(admin):
    account, me, staff = await _setup(admin)
    assert (await _expense(admin, account, "40", spent_by=staff, note="Эшик қулфи")).status == 302
    assert (await _expense(admin, account, "15", code="office", spent_by=me)).status == 302
    rows = await admin.store.all("SELECT amount, spent_by, created_by FROM fin_tx ORDER BY id")
    assert [tuple(row) for row in rows] == [(4000, staff, me), (1500, me, me)]

    listing = await admin.get("/tx?period=all")
    assert listing.has('class="tx-who"', "Эшик қулфи", "2 та ёзув")
    assert f'<option value="{staff}">Vali</option>' in listing.text
    only_vali = await admin.get(f"/tx?period=all&spent_by={staff}")
    assert only_vali.has("Эшик қулфи", "1 та ёзув", f'<option value="{staff}" selected>Vali</option>')

    response = await admin.client.get("/tx/export.csv?period=all")
    body = (await response.read()).decode("utf-8")
    assert body.splitlines()[0].endswith(";Ҳужжат;Чиқим қилган;Киритди")
    assert "Эшик қулфи;;Vali;Ali" in body  # made by Vali, entered by Ali


async def test_only_people_on_the_list_and_only_expenses(admin):
    account, _, staff = await _setup(admin)
    page = await _expense(admin, account, "10", spent_by=99999)
    assert page.status == 400 and "Рўйхатдан танланг" in page.error_texts()
    assert await admin.scalar("SELECT COUNT(*) FROM fin_tx") == 0

    assert (await _expense(admin, account, "10")).status == 302  # nobody chosen is allowed
    income = await admin.post("/tx/new", {"kind": "in", "day": today().isoformat(), "account_id": account,
                                          "amount": "100", "category_id": await _category(admin, "hostel_in"),
                                          "spent_by": staff})
    assert income.status == 302
    assert [row["spent_by"] for row in await admin.store.all("SELECT spent_by FROM fin_tx")] == [None, None]


async def test_editing_keeps_a_person_who_was_switched_off_and_can_change_it(admin):
    account, me, staff = await _setup(admin)
    await _expense(admin, account, "40", spent_by=staff)
    tx_id = await admin.scalar("SELECT id FROM fin_tx")
    await admin.store.execute("UPDATE web_users SET is_active = 0 WHERE id = ?", (staff,))
    assert str(staff) not in _chips(await admin.get("/tx/new?kind=out"))
    assert _chips(await admin.get(f"/tx/{tx_id}/edit")) == {str(me): False, str(staff): True}

    fields = {"day": today().isoformat(), "account_id": account, "amount": "45",
              "category_id": await _category(admin, "repair")}
    assert (await admin.post(f"/tx/{tx_id}/edit", {**fields, "spent_by": staff})).status == 302
    assert await admin.scalar("SELECT spent_by FROM fin_tx") == staff
    assert (await admin.post(f"/tx/{tx_id}/edit", {**fields, "spent_by": me})).status == 302
    assert await admin.scalar("SELECT spent_by FROM fin_tx") == me


async def test_the_report_shows_who_spent_how_much(admin):
    account, me, staff = await _setup(admin)
    await _expense(admin, account, "40", spent_by=staff)
    await _expense(admin, account, "25", spent_by=staff)
    await _expense(admin, account, "100", code="ads", spent_by=me)
    await _expense(admin, account, "7")  # nobody named
    await _expense(admin, account, "500", code="deposit_out", spent_by=me)  # deposits stay out of profit

    report = await admin.get("/reports?period=all")
    card = report.plain.split("Ким қанча чиқим қилди", 1)[1].split("</section>", 1)[0]
    assert card.index(">Ali</a>") < card.index(">Vali</a>") < card.index("Белгиланмаган")  # biggest first
    assert all(amount in card for amount in ("172 $", "100 $", "65 $", "7 $")) and "500 $" not in card
    assert f'href="/tx?kind=out&amp;spent_by={staff}&amp;period=all"' in report.text
    assert (await admin.get(f"/tx?kind=out&spent_by={staff}&period=all")).has("2 та ёзув")

    day = today().isoformat()
    custom = await admin.get(f"/reports?from={day}&to={day}")
    assert f'href="/tx?kind=out&amp;spent_by={me}&amp;from={day}&amp;to={day}"' in custom.text


async def test_an_older_database_gets_the_column_and_keeps_its_expenses(tmp_path):
    line = "    spent_by     INTEGER REFERENCES web_users(id),\n"
    assert line in data.SCHEMA
    old = Store(tmp_path / "web.db")  # a database from before «Ким чиқим қилди»
    await old.connect([module.schema.replace(line, "") for module in MODULES])
    account = await old.execute("INSERT INTO fin_accounts (name, currency) VALUES ('Нақд доллар', 'USD')")
    await old.execute("INSERT INTO fin_tx (day, kind, account_id, amount, currency, rate, amount_base, note)"
                      " VALUES (?, 'out', ?, 3000, 'USD', 1, 3000, 'Эски чиқим')", (today().isoformat(), account))
    assert "spent_by" not in {row["name"] for row in await old.all("PRAGMA table_info(fin_tx)")}
    await old.close()

    web, client, store = await make_web(tmp_path)  # the same file, opened by the new code
    try:
        assert "spent_by" in {row["name"] for row in await store.all("PRAGMA table_info(fin_tx)")}
        assert tuple(await store.one("SELECT amount, note, spent_by FROM fin_tx")) == (3000, "Эски чиқим", None)
        await web.login()
        me = await web.scalar("SELECT id FROM web_users WHERE telegram_id = ?", (ADMIN,))
        assert (await _expense(web, account, "12", spent_by=me)).status == 302
        assert (await web.get("/tx?period=all")).has("Эски чиқим", "2 та ёзув")
        assert (await web.get("/reports?period=all")).has("Ким қанча чиқим қилди", "Белгиланмаган", "30 $", "12 $")
    finally:
        await client.close()
        await store.close()
