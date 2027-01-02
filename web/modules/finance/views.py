"""Pages: «Кирим-чиқим» (money in and out), «Кассалар» (cash desks) and «Контактлар»."""

from __future__ import annotations

import csv
import io
import json
import math
from collections.abc import Collection, Mapping
from decimal import Decimal
from typing import Any

from aiohttp import web

from bot.utils import today
from web import money
from web.keys import MODULES, STORE
from web.module import LinkInfo, Widget
from web.modules.finance import data
from web.modules.finance.forms import clean_telegram, picker_contacts, read_contact, resolve_link, resolve_links
from web.periods import PRESETS, Period, month_end, month_start, period_from_query
from web.render import (
    Form,
    current_user,
    flash,
    gettext_for,
    local_path,
    parse_int,
    redirect,
    render,
    require_admin,
    url,
)

PAGE_SIZE = 50
SAVED = "Сақланди"
NO_RATE = "{code} курси киритилмаган: Созламалар → Валюталар"


def setup(app: web.Application) -> None:
    routes = app.router
    routes.add_get("/tx", tx_list)
    routes.add_get("/tx/export.csv", tx_export)
    for path, handler in (
        ("/tx/new", tx_new),
        (r"/tx/{id:\d+}/edit", tx_edit),
        ("/move/new", move_new),
        (r"/move/{id:\d+}/edit", move_edit),
        ("/accounts/new", account_new),
        (r"/accounts/{id:\d+}/edit", account_edit),
        ("/contacts/new", contact_new),
        (r"/contacts/{id:\d+}/edit", contact_edit),
    ):
        routes.add_get(path, handler)
        routes.add_post(path, handler)
    routes.add_post(r"/tx/{id:\d+}/delete", tx_delete)
    routes.add_get("/accounts", accounts_page)
    routes.add_get("/contacts", contacts_page)
    routes.add_get(r"/contacts/{id:\d+}", contact_view)


# ---------------------------------------------------------------- helpers


def _id(request: web.Request) -> int:
    return int(request.match_info["id"])


def _rates_json(rates: Mapping[str, Decimal | None]) -> str:
    return json.dumps({code: float(rate) for code, rate in rates.items() if rate})


def _symbols_json(codes: Collection[str]) -> str:
    return json.dumps({code: money.symbol(code) for code in codes}, ensure_ascii=False)


async def _form_data(request: web.Request) -> Form:
    return Form(await request.post())


async def _account_field(request: web.Request, form: Form, name: str,
                         allowed_archived: Collection[int] = ()) -> data.Account | None:
    account = await data.get_account(request.app[STORE], form.ident(name))
    if account is None or (account.is_archived and account.id not in allowed_archived):
        form.error(name, "Кассани танланг")
        return None
    return account


def _rate_for(form: Form, name: str, account: data.Account | None, rates: Mapping[str, Decimal | None],
              old: data.Tx | None = None) -> Decimal | None:
    """The rate a movement is saved with. An edited movement keeps the rate of its day."""
    if account is None:
        return None
    if old is not None and old.currency == account.currency:
        return old.rate
    rate = rates.get(account.currency)
    if not rate:
        form.error(name, NO_RATE.format(code=account.currency))
    return rate


async def _accounts_with(request: web.Request, ids: Collection[int]) -> list[data.Account]:
    """Open cash desks, plus archived ones a movement being edited already uses."""
    store = request.app[STORE]
    accounts = await data.list_accounts(store)
    for account_id in ids:
        if all(account.id != account_id for account in accounts):
            extra = await data.get_account(store, account_id)
            if extra is not None:
                accounts.append(extra)
    return accounts


# ------------------------------------------------------------ movement list


def _tx_filter(request: web.Request) -> tuple[data.TxFilter, Period]:
    query = request.query
    period = period_from_query(query, today())
    kind = query.get("kind", "")
    flt = data.TxFilter(
        date_from=period.start,
        date_to=period.end,
        account_id=parse_int(query.get("account")),
        category_id=parse_int(query.get("category")),
        contact_id=parse_int(query.get("contact")),
        spent_by=parse_int(query.get("spent_by")),
        kind=kind if kind in ("in", "out", "move") else "",
        query=" ".join(query.get("q", "").split())[:100],
    )
    return flt, period


async def tx_list(request: web.Request) -> web.Response:
    store = request.app[STORE]
    flt, period = _tx_filter(request)
    totals = await data.tx_totals(store, flt)
    pages = max(1, math.ceil(totals.count / PAGE_SIZE))
    page = min(max(parse_int(request.query.get("page")) or 1, 1), pages)
    txs = await data.find_tx(store, flt, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
    categories = await data.list_categories(store, include_archived=True)
    gettext = gettext_for(request)
    return await render(request, "finance/tx_list.html", {
        "txs": txs,
        "links": await resolve_links(request, txs),
        "totals": totals,
        "base": await data.base_currency(store),
        "flt": flt,
        "period": period,
        "presets": PRESETS,
        "page": page,
        "pages": pages,
        "accounts": await data.list_accounts(store, include_archived=True),
        "category_groups": [
            (gettext("Кирим"), [(c.id, gettext(c.name)) for c in categories if c.direction == "in"]),
            (gettext("Чиқим"), [(c.id, gettext(c.name)) for c in categories if c.direction == "out"]),
        ],
        "contact": await data.get_contact(store, flt.contact_id),
        "people": await data.list_people(store, include=[flt.spent_by]),
        "filtered": bool(flt.account_id or flt.category_id or flt.contact_id or flt.spent_by or flt.kind or flt.query),
        "export_url": url("/tx/export.csv", **{key: value for key, value in request.query.items() if key != "page"}),
    })


def _csv_cell(value: object) -> str:
    """Text typed by people must not turn into a formula in Excel."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


async def tx_export(request: web.Request) -> web.Response:
    store = request.app[STORE]
    gettext = gettext_for(request)
    flt, period = _tx_filter(request)
    txs = await data.find_tx(store, flt, limit=200_000)
    links = await resolve_links(request, txs)
    base = await data.base_currency(store)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([gettext(title) for title in (
        "Сана", "Тури", "Касса", "Сумма", "Валюта", "Курс", f"Сумма ({base})", "Категория", "Контакт", "Изоҳ",
        "Ҳужжат", "Чиқим қилган", "Киритди",
    )])
    for tx in txs:
        signed = tx.amount if tx.kind in data.INCOMING else -tx.amount
        signed_base = tx.amount_base if tx.kind in data.INCOMING else -tx.amount_base
        kind = gettext(data.TX_KINDS[tx.kind])
        category = gettext(tx.category_name) if tx.category_name else ""
        if tx.is_move:
            category = f"{'→' if tx.kind == 'move_out' else '←'} {tx.pair_account_name or ''}"
        link = links.get(tx.link_raw)
        writer.writerow([
            tx.day.strftime("%d.%m.%Y"), kind, _csv_cell(tx.account_name), money.plain_amount(signed), tx.currency,
            money.rate_input(tx.rate), money.plain_amount(signed_base), _csv_cell(category),
            _csv_cell(tx.contact_name), _csv_cell(tx.note), _csv_cell(link.title if link else ""),
            _csv_cell(tx.spender if tx.spent_by else ""), _csv_cell(tx.author),
        ])
    start = period.start.isoformat() if period.start else "boshi"
    end = period.end.isoformat() if period.end else today().isoformat()
    return web.Response(
        body=("﻿" + buffer.getvalue()).encode("utf-8"),
        content_type="text/csv",
        charset="utf-8",
        headers={"Content-Disposition": f'attachment; filename="kirim-chiqim_{start}_{end}.csv"'},
    )


# ------------------------------------------------------- income / expense


async def tx_new(request: web.Request) -> web.Response:
    return await _tx_form(request, None)


async def tx_edit(request: web.Request) -> web.Response:
    tx = await data.get_tx(request.app[STORE], _id(request))
    if tx is None:
        raise web.HTTPNotFound()
    if tx.is_move:
        redirect(url(f"/move/{tx.id}/edit", back=request.query.get("back")))
    return await _tx_form(request, tx)


async def _category_from_query(request: web.Request, raw: str, kind: str) -> data.Category | None:
    store = request.app[STORE]
    category_id = parse_int(raw)
    if category_id:
        category = await data.get_category(store, category_id)
    else:
        category = await data.category_by_code(store, raw) if raw else None
    if category is None or category.direction != kind or category.is_archived:
        return None
    return category


async def _tx_start_values(request: web.Request, tx: data.Tx | None,
                           rates: Mapping[str, Decimal | None]) -> dict[str, str]:
    """What the form shows when it opens: the movement being edited, or hints from the link."""
    query = request.query
    values = {"back": local_path(query.get("back"), ""), "note": "", "contact": "", "link": ""}
    if tx is not None:
        values.update(
            kind=tx.kind, day=tx.day.isoformat(), account_id=str(tx.account_id),
            amount=money.amount_input(tx.amount), category_id=str(tx.category_id or ""),
            contact=str(tx.contact_id or ""), note=tx.note, link=tx.link_raw, spent_by=str(tx.spent_by or ""),
            link_amount=money.amount_input(tx.link_amount) if tx.link_amount and tx.link_amount != tx.amount else "",
        )
        return values
    store = request.app[STORE]
    kind = query.get("kind") if query.get("kind") in ("in", "out") else "in"
    values.update(kind=kind, day=today().isoformat(), spent_by=str(current_user(request).id))
    link = await resolve_link(request, query.get("link", ""))
    accounts = await data.list_accounts(store)
    account = next((item for item in accounts if str(item.id) == query.get("account")), None)
    if account is None and link is not None:
        account = next((item for item in accounts if item.currency == link[2].currency), None)
    account = account or (accounts[0] if accounts else None)
    if account is not None:
        values["account_id"] = str(account.id)
    category = await _category_from_query(request, query.get("category", ""), kind)
    if category is not None:
        values["category_id"] = str(category.id)
    contact_id = parse_int(query.get("contact"))
    if contact_id and await data.get_contact(store, contact_id):
        values["contact"] = str(contact_id)
    if link is not None:
        link_type, link_id, info = link
        values["link"] = f"{link_type}:{link_id}"
        hint = info.suggestions.get(category.code or "") if category else None
        if hint is not None:
            amount, hint_contact = hint
            if hint_contact and not values["contact"]:
                values["contact"] = str(hint_contact)
            if amount > 0 and account is not None:
                if account.currency == info.currency:
                    values["amount"] = money.amount_input(amount)
                else:
                    converted = data.convert(amount, info.currency, account.currency, rates)
                    if converted:
                        values["amount"] = money.amount_input(converted)
                        values["link_amount"] = money.amount_input(amount)
    return values


async def _tx_form(request: web.Request, tx: data.Tx | None) -> web.Response:
    store = request.app[STORE]
    rates = await data.get_rates(store)
    posted = request.method == "POST"
    form = await _form_data(request) if posted else Form(await _tx_start_values(request, tx, rates))
    kind = tx.kind if tx else (form.raw("kind") if form.raw("kind") in ("in", "out") else "in")
    back = local_path(form.raw("back"), "")
    link = await resolve_link(request, form.raw("link")) if form.raw("link") else None
    if posted and await _save_tx(request, form, tx, kind, link, rates) is not None:
        await flash(request, SAVED)
        redirect(back or (link[2].url if link else "/tx"))
    return await _render_tx_form(request, form, tx, kind, link[2] if link else None, rates, back)


async def _save_tx(request: web.Request, form: Form, tx: data.Tx | None, kind: str,
                   link: tuple[str, int, LinkInfo] | None, rates: Mapping[str, Decimal | None]) -> int | None:
    store = request.app[STORE]
    day = form.day("day")
    account = await _account_field(request, form, "account_id", [tx.account_id] if tx else [])
    amount = form.amount("amount")
    category = await data.get_category(store, form.ident("category_id"))
    if category is None or category.direction != kind or (
        category.is_archived and (tx is None or tx.category_id != category.id)
    ):
        form.error("category_id", "Категорияни танланг")
        category = None
    contact = await read_contact(request, form, "contact", kind="client" if kind == "in" else "other")
    note = form.text("note", max_len=1000)
    spent_by = None
    if kind == "out" and form.raw("spent_by"):
        spent_by = form.ident("spent_by")
        people = await data.list_people(store, include=[tx.spent_by if tx else None])
        if spent_by not in {person.id for person in people}:
            form.error("spent_by", "Рўйхатдан танланг")
    if form.raw("link") and link is None:
        form.error("link", "Бу тўлов боғланган ҳужжат топилмади")
    rate = _rate_for(form, "account_id", account, rates, tx)
    link_amount: int | None = None
    if link is not None and account is not None and amount:
        info = link[2]
        if account.currency == info.currency:
            link_amount = amount
        else:
            link_amount = form.amount("link_amount", required=False)
            if link_amount is None and "link_amount" not in form.errors:
                link_amount = data.convert(amount, account.currency, info.currency, rates)
                if link_amount is None:
                    form.error("link_amount", "Ҳужжат валютасидаги суммани ёзинг")
    if not form.ok or day is None or account is None or amount is None or category is None or rate is None:
        return None
    entry = data.TxInput(
        day=day, kind=kind, account=account, amount=amount, rate=rate, category_id=category.id, contact=contact,
        note=note, link_type=link[0] if link else None, link_id=link[1] if link else None, link_amount=link_amount,
        spent_by=spent_by,
    )
    async with store.write() as w:
        return await data.save_tx(w, entry, current_user(request).id, tx.id if tx else None)


async def _render_tx_form(request: web.Request, form: Form, tx: data.Tx | None, kind: str, link: LinkInfo | None,
                          rates: Mapping[str, Decimal | None], back: str) -> web.Response:
    store = request.app[STORE]
    gettext = gettext_for(request)
    accounts = await _accounts_with(request, [tx.account_id] if tx else [])
    categories = await data.list_categories(store, kind)
    if tx and tx.category_id and all(category.id != tx.category_id for category in categories):
        old = await data.get_category(store, tx.category_id)
        if old is not None:
            categories.append(old)
    chosen = next((item for item in accounts if str(item.id) == form.raw("account_id")), None)
    chosen = chosen or (accounts[0] if accounts else None)
    if tx is None:
        title = "Янги кирим" if kind == "in" else "Янги чиқим"
    else:
        title = "Киримни таҳрирлаш" if kind == "in" else "Чиқимни таҳрирлаш"
    return await render(request, "finance/tx_form.html", {
        "form": form,
        "tx": tx,
        "kind": kind,
        "link": link,
        "back": back,
        "title": title,
        "accounts": accounts,
        "currency": chosen.currency if chosen else "",
        "link_differs": bool(link and chosen and chosen.currency != link.currency),
        "category_options": [(category.id, gettext(category.name)) for category in categories],
        "contacts": await picker_contacts(request, current=parse_int(form.raw("contact"))),
        "people": await data.list_people(store, include=[tx.spent_by if tx else None]) if kind == "out" else [],
        "contact_kinds": [(code, gettext(label)) for code, label in data.CONTACT_KINDS.items()],
        "new_contact_kind": "client" if kind == "in" else "other",
        "rates_json": _rates_json(rates),
        "symbols_json": _symbols_json(rates.keys()),
    }, status=400 if form.errors else 200)


async def tx_delete(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    tx = await data.get_tx(store, _id(request))
    if tx is None:
        raise web.HTTPNotFound()
    async with store.write() as w:
        await data.delete_tx(w, tx, user.id)
    await flash(request, "Ўчирилди")
    form = await _form_data(request)
    redirect(local_path(form.raw("back"), "/tx"))


# ------------------------------------------------------- between cash desks


async def move_new(request: web.Request) -> web.Response:
    return await _move_form(request, None)


async def move_edit(request: web.Request) -> web.Response:
    store = request.app[STORE]
    tx = await data.get_tx(store, _id(request))
    pair = await data.get_tx(store, tx.pair_id) if tx and tx.is_move and tx.pair_id else None
    if tx is None or pair is None:
        raise web.HTTPNotFound()
    legs = (tx, pair) if tx.kind == "move_out" else (pair, tx)
    return await _move_form(request, legs)


async def _move_form(request: web.Request, legs: tuple[data.Tx, data.Tx] | None) -> web.Response:
    store = request.app[STORE]
    rates = await data.get_rates(store)
    posted = request.method == "POST"
    if posted:
        form = await _form_data(request)
    else:
        query = request.query
        values = {"back": local_path(query.get("back"), ""), "note": ""}
        if legs is not None:
            out_leg, in_leg = legs
            values.update(
                day=out_leg.day.isoformat(), from_account=str(out_leg.account_id),
                amount_from=money.amount_input(out_leg.amount), to_account=str(in_leg.account_id),
                amount_to=money.amount_input(in_leg.amount) if in_leg.currency != out_leg.currency else "",
                note=out_leg.note,
            )
        else:
            values.update(day=today().isoformat(), from_account=query.get("from", ""), to_account=query.get("to", ""))
        form = Form(values)
    back = local_path(form.raw("back"), "")
    if posted and await _save_move(request, form, legs, rates):
        await flash(request, SAVED)
        redirect(back or "/accounts")
    accounts = await _accounts_with(request, [leg.account_id for leg in legs] if legs else [])
    chosen = {str(account.id): account.currency for account in accounts}
    currency_from = chosen.get(form.raw("from_account"), "")
    currency_to = chosen.get(form.raw("to_account"), "")
    return await render(request, "finance/move_form.html", {
        "form": form,
        "legs": legs,
        "back": back,
        "accounts": accounts,
        "currency_from": currency_from,
        "currency_to": currency_to,
        "differs": bool(currency_from and currency_to and currency_from != currency_to),
        "rates_json": _rates_json(rates),
        "symbols_json": _symbols_json(rates.keys()),
    }, status=400 if form.errors else 200)


async def _save_move(request: web.Request, form: Form, legs: tuple[data.Tx, data.Tx] | None,
                     rates: Mapping[str, Decimal | None]) -> bool:
    used = [leg.account_id for leg in legs] if legs else []
    day = form.day("day")
    source = await _account_field(request, form, "from_account", used)
    target = await _account_field(request, form, "to_account", used)
    amount_from = form.amount("amount_from")
    note = form.text("note", max_len=1000)
    if source and target and source.id == target.id:
        form.error("to_account", "Бошқа кассани танланг")
    amount_to = amount_from
    if source and target and source.currency != target.currency:
        amount_to = form.amount("amount_to")
    rate_from = _rate_for(form, "from_account", source, rates, legs[0] if legs else None)
    rate_to = _rate_for(form, "to_account", target, rates, legs[1] if legs else None)
    if (not form.ok or day is None or source is None or target is None or amount_from is None
            or amount_to is None or rate_from is None or rate_to is None):
        return False
    entry = data.MoveInput(day=day, source=source, amount_from=amount_from, rate_from=rate_from, target=target,
                           amount_to=amount_to, rate_to=rate_to, note=note)
    async with request.app[STORE].write() as w:
        await data.save_move(w, entry, current_user(request).id, (legs[0].id, legs[1].id) if legs else None)
    return True


# -------------------------------------------------------------- cash desks


async def accounts_page(request: web.Request) -> web.Response:
    store = request.app[STORE]
    rates = await data.get_rates(store)
    accounts = await data.list_accounts(store, include_archived=True)
    rows = [{"account": account, "base": data.to_base(account.balance, account.currency, rates)}
            for account in accounts]
    active = [row for row in rows if not row["account"].is_archived]
    by_currency: dict[str, int] = {}
    for row in active:
        account = row["account"]
        by_currency[account.currency] = by_currency.get(account.currency, 0) + account.balance
    return await render(request, "finance/accounts.html", {
        "rows": active,
        "archived": [row for row in rows if row["account"].is_archived],
        "total": sum(row["base"] or 0 for row in active),
        "missing": sorted({row["account"].currency for row in active if row["base"] is None}),
        "by_currency": sorted(by_currency.items()),
        "base": await data.base_currency(store),
        "kinds": data.ACCOUNT_KINDS,
    })


async def account_new(request: web.Request) -> web.Response:
    require_admin(request)
    return await _account_form(request, None)


async def account_edit(request: web.Request) -> web.Response:
    require_admin(request)
    account = await data.get_account(request.app[STORE], _id(request))
    if account is None:
        raise web.HTTPNotFound()
    return await _account_form(request, account)


async def _account_form(request: web.Request, account: data.Account | None) -> web.Response:
    store = request.app[STORE]
    user = current_user(request)
    currencies = [row["code"] for row in await data.currency_rows(store)]
    locked = bool(account and account.tx_count)  # the currency can't change once money moved
    if request.method == "POST":
        form = await _form_data(request)
        name = form.text("name", required=True, max_len=60)
        kind = form.choice("kind", data.ACCOUNT_KINDS)
        currency = account.currency if account and locked else form.choice("currency", currencies)
        opening = form.amount_or_zero("opening_balance")
        archived = form.checked("is_archived") if account else False
        if form.ok and kind and currency:
            async with store.write() as w:
                if account is None:
                    account_id = await w.execute(
                        "INSERT INTO fin_accounts (name, currency, kind, opening_balance, sort_order)"
                        " VALUES (?, ?, ?, ?, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM fin_accounts))",
                        (name, currency, kind, opening),
                    )
                    await w.audit(user.id, "create", "account", account_id, f"{name} · {currency}")
                else:
                    await w.execute(
                        "UPDATE fin_accounts SET name = ?, currency = ?, kind = ?, opening_balance = ?,"
                        " is_archived = ? WHERE id = ?",
                        (name, currency, kind, opening, int(archived), account.id),
                    )
                    await w.audit(user.id, "update", "account", account.id, f"{name} · {currency}")
            await flash(request, SAVED)
            redirect("/accounts")
    elif account is not None:
        form = Form({
            "name": account.name, "currency": account.currency, "kind": account.kind,
            "opening_balance": money.amount_input(account.opening_balance),
            "is_archived": "1" if account.is_archived else "",
        })
    else:
        form = Form({"kind": "cash", "currency": await data.base_currency(store)})
    gettext = gettext_for(request)
    return await render(request, "finance/account_form.html", {
        "form": form,
        "account": account,
        "locked": locked,
        "currency_options": [(code, f"{code} · {money.symbol(code)}") for code in currencies],
        "kind_options": [(code, gettext(label)) for code, label in data.ACCOUNT_KINDS.items()],
    }, status=400 if form.errors else 200)


# ---------------------------------------------------------------- contacts


async def contacts_page(request: web.Request) -> web.Response:
    store = request.app[STORE]
    query = request.query
    kind = query.get("kind", "")
    kind = kind if kind in data.CONTACT_KINDS else ""
    search = " ".join(query.get("q", "").split())[:100]
    archived = query.get("archived") == "1"
    contacts = await data.list_contacts(store, kind=kind or None, query=search, include_archived=archived,
                                        limit=100_000)
    pages = max(1, math.ceil(len(contacts) / PAGE_SIZE))
    page = min(max(parse_int(query.get("page")) or 1, 1), pages)
    return await render(request, "finance/contacts.html", {
        "contacts": contacts[(page - 1) * PAGE_SIZE: page * PAGE_SIZE],
        "count": len(contacts),
        "kind": kind,
        "kinds": data.CONTACT_KINDS,
        "search": search,
        "archived": archived,
        "page": page,
        "pages": pages,
    })


async def contact_view(request: web.Request) -> web.Response:
    store = request.app[STORE]
    contact = await data.get_contact(store, _id(request))
    if contact is None:
        raise web.HTTPNotFound()
    flt = data.TxFilter(contact_id=contact.id)
    panels: list[Widget] = []
    for module in request.app[MODULES]:
        if module.contact_panels is not None:
            panels.extend(await module.contact_panels(request, contact.id))
    panels.sort(key=lambda widget: widget.order)
    recent = await data.find_tx(store, flt, limit=10)
    return await render(request, "finance/contact_view.html", {
        "contact": contact,
        "kinds": data.CONTACT_KINDS,
        "totals": await data.tx_totals(store, flt),
        "recent": recent,
        "links": await resolve_links(request, recent),
        "panels": panels,
        "base": await data.base_currency(store),
    })


async def contact_new(request: web.Request) -> web.Response:
    return await _contact_form(request, None)


async def contact_edit(request: web.Request) -> web.Response:
    contact = await data.get_contact(request.app[STORE], _id(request))
    if contact is None:
        raise web.HTTPNotFound()
    return await _contact_form(request, contact)


async def _contact_form(request: web.Request, contact: data.Contact | None) -> web.Response:
    store = request.app[STORE]
    user = current_user(request)
    if request.method == "POST":
        form = await _form_data(request)
        kind = form.choice("kind", data.CONTACT_KINDS)
        name = form.text("name", required=True, max_len=120)
        phone = form.text("phone", max_len=40)
        telegram = clean_telegram(form)
        note = form.text("note", max_len=1000)
        archived = form.checked("is_archived") if contact else False
        if form.ok and kind:
            values: tuple[Any, ...] = (kind, name, phone, telegram, note)
            async with store.write() as w:
                if contact is None:
                    contact_id = await w.execute(
                        "INSERT INTO contacts (kind, name, phone, telegram, note) VALUES (?, ?, ?, ?, ?)", values
                    )
                    await w.audit(user.id, "create", "contact", contact_id, name)
                else:
                    contact_id = contact.id
                    await w.execute(
                        "UPDATE contacts SET kind = ?, name = ?, phone = ?, telegram = ?, note = ?, is_archived = ?"
                        " WHERE id = ?",
                        (*values, int(archived), contact_id),
                    )
                    await w.audit(user.id, "update", "contact", contact_id, name)
            await flash(request, SAVED)
            redirect(f"/contacts/{contact_id}")
    elif contact is not None:
        form = Form({
            "kind": contact.kind, "name": contact.name, "phone": contact.phone, "telegram": contact.telegram,
            "note": contact.note, "is_archived": "1" if contact.is_archived else "",
        })
    else:
        kind = request.query.get("kind", "client")
        form = Form({"kind": kind if kind in data.CONTACT_KINDS else "client"})
    gettext = gettext_for(request)
    return await render(request, "finance/contact_form.html", {
        "form": form,
        "contact": contact,
        "kind_options": [(code, gettext(label)) for code, label in data.CONTACT_KINDS.items()],
    }, status=400 if form.errors else 200)


# ---------------------------------------------------------------- home page


async def dashboard(request: web.Request) -> list[Widget]:
    store = request.app[STORE]
    rates = await data.get_rates(store)
    base = await data.base_currency(store)
    accounts = await data.list_accounts(store)
    has_tx = await store.scalar("SELECT 1 FROM fin_tx LIMIT 1") is not None
    missing = sorted({account.currency for account in accounts if not rates.get(account.currency)})
    widgets: list[Widget] = []
    if not accounts or missing or not has_tx:
        widgets.append(Widget("finance/w_setup.html", {
            "has_accounts": bool(accounts), "missing": missing, "has_tx": has_tx,
        }, order=0, wide=True))
    day = today()
    month = await data.tx_totals(store, data.TxFilter(date_from=month_start(day), date_to=month_end(day)))
    widgets.append(Widget("finance/w_summary.html", {"totals": month, "base": base, "day": day}, order=10))
    if accounts:
        rows = [{"account": account, "base": data.to_base(account.balance, account.currency, rates)}
                for account in accounts]
        widgets.append(Widget("finance/w_accounts.html", {
            "rows": rows, "base": base, "total": sum(row["base"] or 0 for row in rows),
            "missing": any(row["base"] is None for row in rows),
        }, order=20))
    recent = await data.find_tx(store, data.TxFilter(), limit=8)
    if recent:
        widgets.append(Widget("finance/w_recent.html", {
            "txs": recent, "links": await resolve_links(request, recent), "base": base,
        }, order=90, wide=True))
    return widgets
