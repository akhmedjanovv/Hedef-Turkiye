"""«Созламалар» (admins only): currencies and rates, categories, people with access, the journal and backups."""

from __future__ import annotations

import math
import tempfile
from pathlib import Path

from aiohttp import web

from bot.utils import today
from web import account, cloudflare, money
from web.auth import ROLES, WebUser, clear_password
from web.keys import NAV, SETTINGS, STORE
from web.modules.finance import data as finance
from web.render import Form, flash, parse_int, redirect, render, require_admin
from web.sections import hidden_paths, save_hidden
from web.store import db_time, utc_now

SAVED = "Сақланди"
AUDIT_PAGE = 100
ACTIONS = {
    "create": "қўшди", "update": "ўзгартирди", "delete": "ўчирди", "login": "кирди", "close": "ёпди",
    "reopen": "қайта очди", "status:done": "бажарилди деб белгилади", "status:cancelled": "бекор қилди",
    "status:planned": "режага қайтарди", "rates": "курсларни янгилади", "backup": "захира нусха олди",
}
ENTITIES = {
    "tx": "ёзув", "move": "ўтказма", "account": "касса", "contact": "контакт", "rent": "ижара",
    "transfer": "трансфер", "category": "категория", "currency": "валюта", "user": "фойдаланувчи",
    "settings": "созламалар",
}


def setup(app: web.Application) -> None:
    routes = app.router
    routes.add_get("/settings", settings_home)
    routes.add_get("/settings/currencies", currencies_page)
    routes.add_post("/settings/currencies", currencies_save)
    routes.add_post("/settings/currencies/add", currency_add)
    routes.add_post(r"/settings/currencies/{code:[A-Z]{3}}/delete", currency_delete)
    routes.add_post("/settings/base", base_save)
    routes.add_get("/settings/categories", categories_page)
    routes.add_post("/settings/categories/new", category_new)
    routes.add_get(r"/settings/categories/{id:\d+}", category_edit)
    routes.add_post(r"/settings/categories/{id:\d+}", category_edit)
    routes.add_get("/settings/users", users_page)
    routes.add_post("/settings/users/new", user_new)
    routes.add_post(r"/settings/users/{id:\d+}", user_update)
    routes.add_post(r"/settings/users/{id:\d+}/password/delete", user_password_delete)
    routes.add_get("/settings/audit", audit_page)
    routes.add_get("/settings/backup", backup)
    routes.add_get("/settings/app", app_page)
    routes.add_get("/settings/sections", sections_page)
    routes.add_post("/settings/sections", sections_save)


async def settings_home(request: web.Request) -> web.Response:
    require_admin(request)
    raise web.HTTPFound("/settings/currencies")


# --------------------------------------------------------------- currencies


async def _currency_usage(request: web.Request) -> dict[str, int]:
    """How many cash desks, movements and documents use each currency."""
    store = request.app[STORE]
    usage: dict[str, int] = {}
    for table in ("fin_accounts", "fin_tx", "rent_contracts", "transfer_jobs"):
        if not await store.scalar("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)):
            continue
        for row in await store.all(f"SELECT currency, COUNT(*) AS n FROM {table} GROUP BY currency"):
            usage[row["currency"]] = usage.get(row["currency"], 0) + row["n"]
    return usage


async def _currencies_render(request: web.Request, form: Form | None = None) -> web.Response:
    require_admin(request)
    store = request.app[STORE]
    base = await finance.base_currency(store)
    rows = await finance.currency_rows(store)
    if form is None:
        form = Form({f"rate_{row['code']}": money.rate_input(money.as_rate(row["rate"])) for row in rows})
    has_tx = await store.scalar("SELECT 1 FROM fin_tx LIMIT 1") is not None
    return await render(request, "settings/currencies.html", {
        "form": form,
        "rows": rows,
        "base": base,
        "usage": await _currency_usage(request),
        "base_locked": has_tx,
        "base_options": [(row["code"], row["code"]) for row in rows],
    }, status=400 if form.errors else 200)


async def currencies_page(request: web.Request) -> web.Response:
    return await _currencies_render(request)


async def currencies_save(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    form = Form(await request.post())
    base = await finance.base_currency(store)
    rows = await finance.currency_rows(store)
    changes: dict[str, float | None] = {}
    for row in rows:
        code = row["code"]
        if code == base:
            continue
        raw = form.raw(f"rate_{code}")
        if not raw:
            continue
        rate = money.parse_rate(raw)
        if rate is None:
            form.error(f"rate_{code}", "Курс нотўғри: масалан 34,5 ёки 12 850")
            continue
        if money.as_rate(row["rate"]) != rate:
            changes[code] = float(rate)
    if not form.ok:
        return await _currencies_render(request, form)
    if changes:
        now = db_time(utc_now())
        async with store.write() as w:
            for code, rate in changes.items():
                await w.execute("UPDATE fin_currencies SET rate = ?, updated_at = ? WHERE code = ?", (rate, now, code))
            summary = ", ".join(f"1 {base} = {money.rate_input(money.as_rate(rate))} {code}"
                                for code, rate in changes.items())
            await w.audit(user.id, "rates", "currency", None, summary)
    await flash(request, SAVED)
    redirect("/settings/currencies")


async def currency_add(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    form = Form(await request.post())
    code = form.raw("code").upper()
    if not money.is_currency_code(code):
        await flash(request, "Валюта коди 3 та лотин ҳарфи бўлади: масалан GBP", "error")
        redirect("/settings/currencies")
    async with store.write() as w:
        exists = await w.one("SELECT 1 FROM fin_currencies WHERE code = ?", (code,))
        if exists is None:
            await w.execute(
                "INSERT INTO fin_currencies (code, sort_order)"
                " VALUES (?, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM fin_currencies))",
                (code,),
            )
            await w.audit(user.id, "create", "currency", None, code)
    await flash(request, f"{code} қўшилди: курсини киритинг" if exists is None else f"{code} аллақачон бор")
    redirect("/settings/currencies")


async def currency_delete(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    code = request.match_info["code"]
    if code == await finance.base_currency(store) or (await _currency_usage(request)).get(code):
        await flash(request, "Бу валюта ишлатилган: ўчириб бўлмайди.", "error")
        redirect("/settings/currencies")
    async with store.write() as w:
        await w.execute("DELETE FROM fin_currencies WHERE code = ?", (code,))
        await w.audit(user.id, "delete", "currency", None, code)
    await flash(request, "Ўчирилди")
    redirect("/settings/currencies")


async def base_save(request: web.Request) -> web.Response:
    """The base currency can change only before any money was recorded (totals are kept in it)."""
    user = require_admin(request)
    store = request.app[STORE]
    form = Form(await request.post())
    codes = [row["code"] for row in await finance.currency_rows(store)]
    code = form.choice("base", codes)
    if code is None or await store.scalar("SELECT 1 FROM fin_tx LIMIT 1") is not None:
        await flash(request, "Асосий валютани ўзгартириб бўлмайди: ёзувлар бор.", "error")
        redirect("/settings/currencies")
    async with store.write() as w:
        await w.execute("UPDATE web_settings SET value = ? WHERE key = ?", (code, finance.BASE_KEY))
        await w.execute("UPDATE fin_currencies SET rate = NULL, updated_at = NULL WHERE code != ?", (code,))
        await w.execute("UPDATE fin_currencies SET rate = 1, updated_at = ? WHERE code = ?",
                        (db_time(utc_now()), code))
        await w.audit(user.id, "update", "settings", None, f"Асосий валюта: {code}")
    await flash(request, "Асосий валюта ўзгарди: бошқа валюталар курсини қайта киритинг.")
    redirect("/settings/currencies")


# --------------------------------------------------------------- categories


async def categories_page(request: web.Request, form: Form | None = None) -> web.Response:
    require_admin(request)
    store = request.app[STORE]
    categories = await finance.list_categories(store, include_archived=True)
    counts = {row["category_id"]: row["n"] for row in await store.all(
        "SELECT category_id, COUNT(*) AS n FROM fin_tx WHERE category_id IS NOT NULL GROUP BY category_id")}
    return await render(request, "settings/categories.html", {
        "form": form or Form({"direction": "out", "in_pnl": "1"}),
        "income": [c for c in categories if c.direction == "in"],
        "expense": [c for c in categories if c.direction == "out"],
        "counts": counts,
    }, status=400 if form and form.errors else 200)


async def category_new(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    form = Form(await request.post())
    direction = form.choice("direction", ("in", "out"))
    name = form.text("name", required=True, max_len=60)
    if not form.ok or direction is None:
        return await categories_page(request, form)
    async with store.write() as w:
        category_id = await w.execute(
            "INSERT INTO fin_categories (direction, name, in_pnl, sort_order)"
            " VALUES (?, ?, ?, (SELECT COALESCE(MAX(sort_order), 0) + 1 FROM fin_categories))",
            (direction, name, int(form.checked("in_pnl"))),
        )
        await w.audit(user.id, "create", "category", category_id, name)
    await flash(request, SAVED)
    redirect("/settings/categories")


async def category_edit(request: web.Request) -> web.Response:
    user = require_admin(request)
    store = request.app[STORE]
    category = await finance.get_category(store, int(request.match_info["id"]))
    if category is None:
        raise web.HTTPNotFound()
    system = category.code is not None  # the sections rely on these: they are never archived
    if request.method == "POST":
        form = Form(await request.post())
        name = form.text("name", required=True, max_len=60)
        in_pnl = category.in_pnl if system else form.checked("in_pnl")
        archived = False if system else form.checked("is_archived")
        if form.ok:
            async with store.write() as w:
                await w.execute("UPDATE fin_categories SET name = ?, in_pnl = ?, is_archived = ? WHERE id = ?",
                                (name, int(in_pnl), int(archived), category.id))
                await w.audit(user.id, "update", "category", category.id, name)
            await flash(request, SAVED)
            redirect("/settings/categories")
    else:
        form = Form({"name": category.name, "in_pnl": "1" if category.in_pnl else "",
                     "is_archived": "1" if category.is_archived else ""})
    return await render(request, "settings/category_form.html", {
        "form": form, "category": category, "system": system,
    }, status=400 if form.errors else 200)


# -------------------------------------------------------------------- users


async def users_page(request: web.Request, form: Form | None = None) -> web.Response:
    me = require_admin(request)
    rows = await request.app[STORE].all(
        "SELECT u.*, p.login AS password_login FROM web_users u LEFT JOIN web_passwords p ON p.user_id = u.id"
        " ORDER BY u.is_active DESC, u.role, u.name COLLATE NOCASE, u.id")
    return await render(request, "settings/users.html", {
        "form": form or Form({"role": "staff"}),
        "rows": rows,
        "me": me,
        "roles": ROLES,
        "role_options": list(ROLES.items()),
        "bot_admins": sorted(request.app[SETTINGS].admin_ids),
    }, status=400 if form and form.errors else 200)


async def user_new(request: web.Request) -> web.Response:
    me = require_admin(request)
    store = request.app[STORE]
    form = Form(await request.post())
    telegram_id = form.integer("telegram_id", required=True, minimum=1, maximum=10**13)
    name = form.text("name", required=True, max_len=80)
    role = form.choice("role", ROLES)
    if telegram_id and await store.one("SELECT 1 FROM web_users WHERE telegram_id = ?", (telegram_id,)):
        form.error("telegram_id", "Бу Telegram ID аллақачон рўйхатда")
    if not form.ok or telegram_id is None or role is None:
        return await users_page(request, form)
    async with store.write() as w:
        user_id = await w.execute("INSERT INTO web_users (telegram_id, name, role, source) VALUES (?, ?, ?, 'manual')",
                                  (telegram_id, name, role))
        await w.audit(me.id, "create", "user", user_id, f"{name} · {telegram_id} · {role}")
    await flash(request, "Қўшилди: у Telegram орқали киради, кейин «Профил»да ўзига пароль ўрнатиши мумкин.")
    redirect("/settings/users")


async def user_update(request: web.Request) -> web.Response:
    me = require_admin(request)
    store = request.app[STORE]
    row = await store.one("SELECT * FROM web_users WHERE id = ?", (int(request.match_info["id"]),))
    if row is None:
        raise web.HTTPNotFound()
    if row["source"] == "env" or row["id"] == me.id:
        await flash(request, "Бу фойдаланувчини бу ердан ўзгартириб бўлмайди.", "error")
        redirect("/settings/users")
    form = Form(await request.post())
    role = form.choice("role", ROLES, required=False) or row["role"]
    active = form.raw("is_active") == "1" if "is_active" in form.data else bool(row["is_active"])
    async with store.write() as w:
        await w.execute("UPDATE web_users SET role = ?, is_active = ? WHERE id = ?", (role, int(active), row["id"]))
        if not active:
            await w.execute("DELETE FROM web_sessions WHERE user_id = ?", (row["id"],))
        await w.audit(me.id, "update", "user", row["id"],
                      f"{row['name']} · {role} · {'фаол' if active else 'ўчирилган'}")
    await flash(request, SAVED)
    redirect("/settings/users")


async def user_password_delete(request: web.Request) -> web.Response:
    """Take someone's login and password away (they sign in through the bot until they set a new one)."""
    me = require_admin(request)
    store = request.app[STORE]
    row = await store.one("SELECT * FROM web_users WHERE id = ?", (int(request.match_info["id"]),))
    if row is None:
        raise web.HTTPNotFound()
    if row["id"] == me.id:
        redirect("/account")
    if await clear_password(store, row["id"], by=me):
        account.tell_in_bot(request.app, WebUser.from_row(row), "panel_password_cleared")
        await flash(request, "Пароль ўчирилди: у энди Telegram орқали киради.")
    redirect("/settings/users")


# ------------------------------------------------------------------ sections


async def sections_page(request: web.Request) -> web.Response:
    require_admin(request)
    return await render(request, "settings/sections.html", {
        "sections": [item for item in request.app[NAV] if item.optional],
        "hidden": await hidden_paths(request.app[STORE]),
    })


async def sections_save(request: web.Request) -> web.Response:
    me = require_admin(request)
    shown = set((await request.post()).getall("show", []))
    optional = [item.path for item in request.app[NAV] if item.optional]
    await save_hidden(request.app[STORE], [path for path in optional if path not in shown], me.id)
    await flash(request, "Сақланди.")
    redirect("/settings/sections")


# ------------------------------------------------------------------ journal


async def audit_page(request: web.Request) -> web.Response:
    require_admin(request)
    store = request.app[STORE]
    total = await store.scalar("SELECT COUNT(*) FROM web_audit", (), 0)
    pages = max(1, math.ceil(total / AUDIT_PAGE))
    page = min(max(parse_int(request.query.get("page")) or 1, 1), pages)
    rows = await store.all(
        "SELECT a.*, u.name AS user_name FROM web_audit a LEFT JOIN web_users u ON u.id = a.user_id"
        " ORDER BY a.id DESC LIMIT ? OFFSET ?",
        (AUDIT_PAGE, (page - 1) * AUDIT_PAGE),
    )
    return await render(request, "settings/audit.html", {
        "rows": rows, "page": page, "pages": pages, "actions": ACTIONS, "entities": ENTITIES,
    })


# ------------------------------------------------------------------- backup


async def backup(request: web.Request) -> web.StreamResponse:
    """A copy of the whole database (bot and platform) to keep somewhere safe."""
    user = require_admin(request)
    store = request.app[STORE]
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / "copy.db"
        await store.backup_to(target)
        body = target.read_bytes()
    async with store.write() as w:
        await w.audit(user.id, "backup", "settings", None, f"{len(body) // 1024} KB")
    return web.Response(
        body=body, content_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="hisob-{today().isoformat()}.db"'},
    )


# ------------------------------------------------------------------ the app


async def app_page(request: web.Request) -> web.Response:
    """«Илова»: how to install the platform on a phone, its address and the Cloudflare connection."""
    require_admin(request)
    store, settings = request.app[STORE], request.app[SETTINGS]
    state = await cloudflare.status(store)
    return await render(request, "settings/app.html", {
        "address": await cloudflare.app_url(store) or settings.web_base_url,
        "server_address": settings.web_base_url,
        "cf_ok": state.get("ok") is True,
        "cf_error": str(state.get("error") or ""),
        "cf_at": str(state.get("at") or ""),
        "has_token": bool(settings.cloudflare_token),
    })
