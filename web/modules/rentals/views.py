"""Pages of «Ижара»: contracts, their monthly schedule and the payments made on them."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from aiohttp import web

from bot.utils import today
from web import money
from web.keys import STORE
from web.module import Debt, LinkInfo, Widget
from web.modules.finance import data as finance
from web.modules.finance.forms import picker_contacts, read_contact
from web.modules.rentals import data
from web.render import Form, current_user, flash, parse_int, redirect, render, require_admin, url
from web.store import Store

SAVED = "Сақланди"
TABS = (("active", "Амалда"), ("closed", "Ёпилган"), ("all", "Ҳаммаси"))


def setup(app: web.Application) -> None:
    routes = app.router
    routes.add_get("/rent", rent_list)
    for path, handler in (("/rent/new", rent_new), (r"/rent/{id:\d+}/edit", rent_edit)):
        routes.add_get(path, handler)
        routes.add_post(path, handler)
    routes.add_get(r"/rent/{id:\d+}", rent_view)
    routes.add_post(r"/rent/{id:\d+}/close", rent_close)
    routes.add_post(r"/rent/{id:\d+}/reopen", rent_reopen)
    routes.add_post(r"/rent/{id:\d+}/delete", rent_delete)


async def _contract(request: web.Request) -> data.Contract:
    contract = await data.get_contract(request.app[STORE], int(request.match_info["id"]))
    if contract is None:
        raise web.HTTPNotFound()
    return contract


# ----------------------------------------------------------------- pages


async def rent_list(request: web.Request) -> web.Response:
    store = request.app[STORE]
    status = request.query.get("status", "active")
    status = status if status in dict(TABS) else "active"
    search = " ".join(request.query.get("q", "").split())[:100]
    contracts = await data.list_contracts(store, status=None if status == "all" else status, query=search)
    day = today()
    rows = [{"contract": contract, "debt": contract.tenant_debt(day), "next": contract.next_rent(day)}
            for contract in contracts]
    debts: dict[str, int] = {}
    for row in rows:
        if row["debt"] > 0:
            currency = row["contract"].currency
            debts[currency] = debts.get(currency, 0) + row["debt"]
    counts = {row["status"]: row["n"] for row in await store.all(
        "SELECT status, COUNT(*) AS n FROM rent_contracts GROUP BY status")}
    counts["all"] = sum(counts.values())
    return await render(request, "rentals/list.html", {
        "rows": rows, "status": status, "tabs": TABS, "counts": counts, "search": search,
        "debt_totals": sorted(debts.items()),
    })


@dataclass
class _Action:
    title: str
    url: str
    icon: str
    cls: str


def _actions(contract: data.Contract) -> list[_Action]:
    back = f"/rent/{contract.id}"
    link = f"{data.LINK}:{contract.id}"

    def pay(kind: str, category: str = "") -> str:
        return url("/tx/new", kind=kind, link=link, category=category, back=back)

    actions = [_Action("Мижоздан ижара олиш", pay("in", "rent_in"), "plus", "btn-in")]
    if contract.owner_rent or contract.owner_id:
        actions.append(_Action("Уй эгасига тўлаш", pay("out", "rent_out"), "minus", "btn-out"))
    if contract.deposit_missing:
        actions.append(_Action("Депозит олиш", pay("in", "deposit_in"), "plus", "btn-light"))
    if contract.money.deposit_held > 0:
        actions.append(_Action("Депозитни қайтариш", pay("out", "deposit_out"), "minus", "btn-light"))
    if contract.commission_left:
        actions.append(_Action("Комиссия олиш", pay("in", "commission"), "plus", "btn-light"))
    actions.append(_Action("Бошқа харажат", pay("out"), "minus", "btn-light"))
    return actions


async def rent_view(request: web.Request) -> web.Response:
    store = request.app[STORE]
    contract = await _contract(request)
    day = today()
    txs = (await finance.linked_tx(store, data.LINK, [contract.id]))[contract.id]
    properties = dict(await data.bot_properties(store)) if contract.property_id else {}
    return await render(request, "rentals/view.html", {
        "contract": contract,
        "schedule": contract.schedule(day),
        "today": day,
        "tenant_debt": contract.tenant_debt(day),
        "owner_debt": contract.owner_debt(day),
        "actions": _actions(contract),
        "txs": txs,
        "links": {},
        "base": await finance.base_currency(store),
        "property_name": properties.get(contract.property_id or 0, ""),
    })


async def rent_new(request: web.Request) -> web.Response:
    return await _contract_form(request, None)


async def rent_edit(request: web.Request) -> web.Response:
    return await _contract_form(request, await _contract(request))


async def _contract_form(request: web.Request, contract: data.Contract | None) -> web.Response:
    store = request.app[STORE]
    user = current_user(request)
    currencies = [row["code"] for row in await finance.currency_rows(store)]
    properties = await data.bot_properties(store)
    has_payments = bool(contract and await data.linked_count(store, contract.id))
    if request.method == "POST":
        form = Form(await request.post())
        obj = form.text("object", required=True, max_len=120)
        property_id = form.ident("property_id")
        if property_id and property_id not in dict(properties):
            form.error("property_id", "Рўйхатдан танланг")
        tenant = await read_contact(request, form, "tenant", kind="client", required=True)
        owner = await read_contact(request, form, "owner", kind="owner")
        currency = contract.currency if contract and has_payments else form.choice("currency", currencies)
        rent = form.amount("rent")
        owner_rent = form.amount_or_zero("owner_rent")
        deposit = form.amount_or_zero("deposit")
        commission = form.amount_or_zero("commission")
        start = form.day("start_day")
        months = form.integer("months", required=True, minimum=1, maximum=data.MAX_MONTHS)
        note = form.text("note", max_len=1000)
        if form.ok and currency and rent and start and months:
            async with store.write() as w:
                tenant_id = await tenant.resolve(w, user.id)
                owner_id = await owner.resolve(w, user.id)
                assert tenant_id is not None
                entry = data.ContractInput(
                    object=obj, property_id=property_id, tenant_id=tenant_id, owner_id=owner_id, currency=currency,
                    rent=rent, owner_rent=owner_rent, deposit=deposit, commission=commission, start_day=start,
                    months=months, note=note,
                )
                contract_id = await data.save_contract(w, entry, user.id, contract.id if contract else None)
            await flash(request, SAVED)
            redirect(f"/rent/{contract_id}")
    elif contract is not None:
        form = Form({
            "object": contract.object, "property_id": str(contract.property_id or ""),
            "tenant": str(contract.tenant_id), "owner": str(contract.owner_id or ""), "currency": contract.currency,
            "rent": money.amount_input(contract.rent),
            "owner_rent": money.amount_input(contract.owner_rent),
            "deposit": money.amount_input(contract.deposit),
            "commission": money.amount_input(contract.commission),
            "start_day": contract.start_day.isoformat(), "months": str(contract.months), "note": contract.note,
        })
    else:
        query = request.query
        form = Form({
            "currency": await finance.base_currency(store), "months": "12", "start_day": today().isoformat(),
            "tenant": str(parse_int(query.get("tenant")) or ""), "owner": str(parse_int(query.get("owner")) or ""),
        })
    return await render(request, "rentals/form.html", {
        "form": form,
        "contract": contract,
        "has_payments": has_payments,
        "currency": contract.currency if contract else form.raw("currency"),
        "currency_options": [(code, f"{code} · {money.symbol(code)}") for code in currencies],
        "symbols_json": _symbols(currencies),
        "properties": properties,
        "tenants": await picker_contacts(request, kind="client", current=parse_int(form.raw("tenant"))),
        "owners": await picker_contacts(request, kind="owner", current=parse_int(form.raw("owner"))),
    }, status=400 if form.errors else 200)


def _symbols(codes: list[str]) -> str:
    return json.dumps({code: money.symbol(code) for code in codes}, ensure_ascii=False)


async def rent_close(request: web.Request) -> web.Response:
    contract = await _contract(request)
    form = Form(await request.post())
    closed = form.day("closed_day", required=False) or today()
    if contract.is_active:
        async with request.app[STORE].write() as w:
            await data.set_status(w, contract, "closed", max(closed, contract.start_day), current_user(request).id)
        await flash(request, "Шартнома ёпилди")
    redirect(f"/rent/{contract.id}")


async def rent_reopen(request: web.Request) -> web.Response:
    contract = await _contract(request)
    if not contract.is_active:
        async with request.app[STORE].write() as w:
            await data.set_status(w, contract, "active", None, current_user(request).id)
        await flash(request, "Шартнома қайта очилди")
    redirect(f"/rent/{contract.id}")


async def rent_delete(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    contract = await _contract(request)
    if await data.linked_count(store, contract.id):
        await flash(request, "Шартномада тўловлар бор: аввал уларни ўчиринг.", "error")
        redirect(f"/rent/{contract.id}")
    async with store.write() as w:
        await w.execute("DELETE FROM rent_contracts WHERE id = ?", (contract.id,))
        await w.audit(user.id, "delete", "rent", contract.id, contract.object)
    await flash(request, "Ўчирилди")
    redirect("/rent")


# ------------------------------------------------ hooks for other sections


async def link_info(store: Store, contract_id: int) -> LinkInfo | None:
    contract = await data.get_contract(store, contract_id)
    if contract is None:
        return None
    return LinkInfo(title=contract.title, currency=contract.currency, url=f"/rent/{contract.id}",
                    suggestions=contract.suggestions(today()))


async def dashboard(request: web.Request) -> list[Widget]:
    contracts = await data.list_contracts(request.app[STORE], status="active")
    if not contracts:
        return []
    day = today()
    soon = day + timedelta(days=7)
    late: list[dict[str, Any]] = []
    upcoming: list[dict[str, Any]] = []
    owners: list[dict[str, Any]] = []
    for contract in contracts:
        debt = contract.tenant_debt(day)
        first = next((row for row in contract.schedule(day) if row.counted and row.rent_paid < row.rent), None)
        upcoming_row = contract.next_rent(day)
        if debt > 0 and first is not None and first.due < day:
            late.append({"contract": contract, "amount": debt, "days": (day - first.due).days})
        elif upcoming_row is not None and upcoming_row.due <= soon:
            amount = debt if debt > 0 else upcoming_row.rent - upcoming_row.rent_paid
            upcoming.append({"contract": contract, "amount": amount, "due": upcoming_row.due})
        owner_row = contract.next_owner(day)
        if owner_row is not None and owner_row.due <= soon:
            owed = contract.owner_debt(day)
            amount = owed if owed > 0 else owner_row.owner_rent - owner_row.owner_paid
            owners.append({"contract": contract, "amount": amount, "due": owner_row.due})
    late.sort(key=lambda item: -item["days"])
    upcoming.sort(key=lambda item: item["due"])
    owners.sort(key=lambda item: item["due"])
    return [Widget("rentals/w_due.html", {
        "late": late[:8], "upcoming": upcoming[:8], "owners": owners[:8], "active": len(contracts), "today": day,
    }, order=30)]


async def contact_panels(request: web.Request, contact_id: int) -> list[Widget]:
    store = request.app[STORE]
    contracts = await data.list_contracts(store, contact_id=contact_id)
    contact = await finance.get_contact(store, contact_id)
    if not contracts and (contact is None or contact.kind not in ("client", "owner")):
        return []
    return [Widget("rentals/p_contact.html", {
        "contracts": contracts, "contact_id": contact_id, "today": today(),
        "new_url": url("/rent/new", **{"owner" if contact and contact.kind == "owner" else "tenant": contact_id}),
    }, order=10)]


async def debts(request: web.Request) -> list[Debt]:
    return data.debts(await data.list_contracts(request.app[STORE]), today())

