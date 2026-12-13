"""Pages of «Трансферлар»: rides, their drivers and payments, and orders taken over from the bot."""

from __future__ import annotations

import json
import re
from datetime import timedelta

from aiohttp import web

from bot.utils import today
from web import money
from web.keys import SETTINGS, STORE
from web.module import Debt, LinkInfo, Widget
from web.modules.finance import data as finance
from web.modules.finance.forms import picker_contacts, read_contact
from web.modules.transfers import data
from web.periods import PRESETS, period_from_query
from web.render import Form, current_user, flash, gettext_for, parse_int, redirect, render, require_admin, url
from web.store import Store

SAVED = "Сақланди"
TABS = (("planned", "Режада"), ("done", "Бажарилган"), ("cancelled", "Бекор қилинган"), ("all", "Ҳаммаси"))
_TIME = re.compile(r"([01]?\d|2[0-3])[:.]([0-5]\d)")


def setup(app: web.Application) -> None:
    routes = app.router
    routes.add_get("/transfers", job_list)
    routes.add_get("/transfers/bot", bot_list)
    routes.add_post(r"/transfers/bot/{order:\d+}/import", bot_import)
    for path, handler in (("/transfers/new", job_new), (r"/transfers/{id:\d+}/edit", job_edit)):
        routes.add_get(path, handler)
        routes.add_post(path, handler)
    routes.add_get(r"/transfers/{id:\d+}", job_view)
    routes.add_post(r"/transfers/{id:\d+}/status", job_status)
    routes.add_post(r"/transfers/{id:\d+}/delete", job_delete)


async def _job(request: web.Request) -> data.Job:
    job = await data.get_job(request.app[STORE], int(request.match_info["id"]))
    if job is None:
        raise web.HTTPNotFound()
    return job


# ------------------------------------------------------------------- list


async def job_list(request: web.Request) -> web.Response:
    store = request.app[STORE]
    query = request.query
    status = query.get("status", "planned")
    status = status if status in dict(TABS) else "planned"
    search = " ".join(query.get("q", "").split())[:100]
    period = period_from_query(query, today(), default="all" if status == "planned" else "month")
    jobs = await data.list_jobs(
        store, status=None if status == "all" else status, date_from=period.start, date_to=period.end,
        query=search, newest_first=status != "planned",
    )
    totals: dict[str, dict[str, int]] = {}
    for job in jobs:
        if job.status == "cancelled":
            continue
        row = totals.setdefault(job.currency, {"price": 0, "cost": 0, "count": 0})
        row["price"] += job.price
        row["cost"] += job.driver_cost
        row["count"] += 1
    counts = {row["status"]: row["n"] for row in await store.all(
        "SELECT status, COUNT(*) AS n FROM transfer_jobs GROUP BY status")}
    counts["all"] = sum(counts.values())
    return await render(request, "transfers/list.html", {
        "jobs": jobs, "status": status, "tabs": TABS, "counts": counts, "search": search, "period": period,
        "presets": PRESETS, "totals": sorted(totals.items()), "today": today(), "statuses": data.STATUSES,
        "bot_count": len(await data.bot_orders(store)),
    })


# ------------------------------------------------------------------- view


async def job_view(request: web.Request) -> web.Response:
    store = request.app[STORE]
    job = await _job(request)
    back = f"/transfers/{job.id}"
    link = f"{data.LINK}:{job.id}"
    return await render(request, "transfers/view.html", {
        "job": job,
        "statuses": data.STATUSES,
        "vehicles": data.VEHICLES,
        "pay_client": url("/tx/new", kind="in", link=link, category="transfer_in", back=back),
        "pay_driver": url("/tx/new", kind="out", link=link, category="transfer_out", back=back),
        "pay_other": url("/tx/new", kind="out", link=link, back=back),
        "txs": (await finance.linked_tx(store, data.LINK, [job.id]))[job.id],
        "links": {},
        "base": await finance.base_currency(store),
    })


async def job_status(request: web.Request) -> web.Response:
    job = await _job(request)
    form = Form(await request.post())
    status = form.choice("status", data.STATUSES)
    if status and status != job.status:
        async with request.app[STORE].write() as w:
            await data.set_status(w, job, status, current_user(request).id)
        await flash(request, data.STATUSES[status])
    redirect(f"/transfers/{job.id}")


async def job_delete(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    job = await _job(request)
    if await data.linked_count(store, job.id):
        await flash(request, "Трансферда тўловлар бор: аввал уларни ўчиринг.", "error")
        redirect(f"/transfers/{job.id}")
    async with store.write() as w:
        await w.execute("DELETE FROM transfer_jobs WHERE id = ?", (job.id,))
        await w.audit(user.id, "delete", "transfer", job.id, job.title)
    await flash(request, "Ўчирилди")
    redirect("/transfers")


# ------------------------------------------------------------------- form


async def job_new(request: web.Request) -> web.Response:
    return await _job_form(request, None)


async def job_edit(request: web.Request) -> web.Response:
    return await _job_form(request, await _job(request))


def _clean_time(form: Form) -> str:
    raw = form.raw("time")
    if not raw:
        return ""
    match = _TIME.fullmatch(raw)
    if match is None:
        form.error("time", "Вақтни 14:30 кўринишида ёзинг")
        return ""
    return f"{int(match.group(1)):02d}:{match.group(2)}"


async def _job_form(request: web.Request, job: data.Job | None) -> web.Response:
    store = request.app[STORE]
    user = current_user(request)
    currencies = [row["code"] for row in await finance.currency_rows(store)]
    has_payments = bool(job and await data.linked_count(store, job.id))
    if request.method == "POST":
        form = Form(await request.post())
        day = form.day("day")
        time = _clean_time(form)
        route = form.text("route", required=True, max_len=200)
        vehicle = form.choice("vehicle", data.VEHICLES, required=False) or ""
        passengers = form.integer("passengers", minimum=1, maximum=60) or 1
        flight = form.text("flight", max_len=20)
        client = await read_contact(request, form, "client", kind="client")
        driver = await read_contact(request, form, "driver", kind="driver")
        currency = job.currency if job and has_payments else form.choice("currency", currencies)
        price = form.amount_or_zero("price")
        driver_cost = form.amount_or_zero("driver_cost")
        status = form.choice("status", data.STATUSES) if job else "planned"
        note = form.text("note", max_len=1000)
        if form.ok and day and currency and status:
            async with store.write() as w:
                entry = data.JobInput(
                    day=day, time=time, route=route, vehicle=vehicle, passengers=passengers, flight=flight,
                    client_id=await client.resolve(w, user.id), driver_id=await driver.resolve(w, user.id),
                    currency=currency, price=price, driver_cost=driver_cost, status=status, note=note,
                )
                job_id = await data.save_job(w, entry, user.id, job.id if job else None)
            await flash(request, SAVED)
            redirect(f"/transfers/{job_id}")
    elif job is not None:
        form = Form({
            "day": job.day.isoformat(), "time": job.time, "route": job.route, "vehicle": job.vehicle,
            "passengers": str(job.passengers), "flight": job.flight, "client": str(job.client_id or ""),
            "driver": str(job.driver_id or ""), "currency": job.currency, "price": money.amount_input(job.price),
            "driver_cost": money.amount_input(job.driver_cost), "status": job.status, "note": job.note,
        })
    else:
        query = request.query
        form = Form({
            "day": (today() + timedelta(days=1)).isoformat(), "passengers": "1", "vehicle": "sedan",
            "currency": await finance.base_currency(store), "client": str(parse_int(query.get("client")) or ""),
            "driver": str(parse_int(query.get("driver")) or ""),
        })
    gettext = gettext_for(request)
    return await render(request, "transfers/form.html", {
        "form": form,
        "job": job,
        "has_payments": has_payments,
        "currency": job.currency if job else form.raw("currency"),
        "currency_options": [(code, f"{code} · {money.symbol(code)}") for code in currencies],
        "symbols_json": json.dumps({code: money.symbol(code) for code in currencies}, ensure_ascii=False),
        "vehicle_options": [(code, gettext(label)) for code, label in data.VEHICLES.items()],
        "status_options": [(code, gettext(label)) for code, label in data.STATUSES.items()],
        "clients": await picker_contacts(request, kind="client", current=parse_int(form.raw("client"))),
        "drivers": await picker_contacts(request, kind="driver", current=parse_int(form.raw("driver"))),
    }, status=400 if form.errors else 200)


# ------------------------------------------------------------- bot orders


async def bot_list(request: web.Request) -> web.Response:
    store = request.app[STORE]
    settings = request.app[SETTINGS]
    base = await finance.base_currency(store)
    return await render(request, "transfers/bot.html", {
        "orders": await data.bot_orders(store),
        "currency": data.currency_code(settings.currency, base),
        "vehicles": data.VEHICLES,
    })


async def bot_import(request: web.Request) -> web.Response:
    store = request.app[STORE]
    user = current_user(request)
    order_id = int(request.match_info["order"])
    order = next((item for item in await data.bot_orders(store) if item.id == order_id), None)
    if order is None:
        await flash(request, "Бу буюртма аллақачон қабул қилинган ёки топилмади.", "error")
        redirect("/transfers/bot")
    currency = data.currency_code(request.app[SETTINGS].currency, await finance.base_currency(store))
    async with store.write() as w:
        client_id = await data.client_for_order(w, order, user.id)
        note = " · ".join(part for part in (f"Бот буюртмаси №{order.id}", order.comment) if part)
        entry = data.JobInput(
            day=order.day, time=order.time, route=order.route, vehicle=order.vehicle, passengers=order.passengers,
            flight=order.flight, client_id=client_id, driver_id=None, currency=currency,
            price=round((order.price or 0) * 100), driver_cost=0,
            status="done" if order.status == "completed" else "planned", note=note, bot_order_id=order.id,
        )
        job_id = await data.save_job(w, entry, user.id)
    await flash(request, "Буюртма қабул қилинди: ҳайдовчи ва унинг ҳақини киритинг.")
    redirect(f"/transfers/{job_id}/edit")


# ------------------------------------------------ hooks for other sections


async def link_info(store: Store, job_id: int) -> LinkInfo | None:
    job = await data.get_job(store, job_id)
    if job is None:
        return None
    return LinkInfo(title=job.title, currency=job.currency, url=f"/transfers/{job.id}",
                    suggestions=job.suggestions())


async def dashboard(request: web.Request) -> list[Widget]:
    store = request.app[STORE]
    day = today()
    soon = await data.list_jobs(store, status="planned", date_from=day, date_to=day + timedelta(days=1))
    overdue = await data.list_jobs(store, status="planned", date_to=day - timedelta(days=1))
    orders = len(await data.bot_orders(store))
    if not soon and not overdue and not orders:
        return []
    return [Widget("transfers/w_upcoming.html", {
        "jobs": soon, "overdue": len(overdue), "orders": orders, "today": day,
    }, order=40)]


async def contact_panels(request: web.Request, contact_id: int) -> list[Widget]:
    store = request.app[STORE]
    jobs = await data.list_jobs(store, contact_id=contact_id, newest_first=True, limit=20)
    contact = await finance.get_contact(store, contact_id)
    if not jobs and (contact is None or contact.kind not in ("client", "driver")):
        return []
    field = "driver" if contact and contact.kind == "driver" else "client"
    return [Widget("transfers/p_contact.html", {
        "jobs": jobs, "contact_id": contact_id, "new_url": url("/transfers/new", **{field: contact_id}),
        "statuses": data.STATUSES,
    }, order=20)]


async def debts(request: web.Request) -> list[Debt]:
    return data.debts(await data.list_jobs(request.app[STORE], status="done", limit=100_000))

