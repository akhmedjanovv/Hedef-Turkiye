"""«Профил»: who is signed in, and a login and password for opening the platform without the bot."""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from bot.i18n import t
from bot.services.notify import send_to_user
from web.auth import (
    ROLES,
    WebUser,
    clear_password,
    login_problem,
    normalize_login,
    password_info,
    password_problem,
    set_password,
    suggest_login,
)
from web.keys import BOT, DB, STORE
from web.render import Form, current_user, flash, redirect, render

logger = logging.getLogger(__name__)
_SENDING: set[asyncio.Task] = set()  # notices on their way to the bot (kept so they finish)


def setup(app: web.Application) -> None:
    app.router.add_get("/account", account_page)
    app.router.add_post("/account/password", password_save)
    app.router.add_post("/account/password/delete", password_delete)


def tell_in_bot(app: web.Application, user: WebUser, key: str) -> None:
    """A word in the bot when someone's password changes: if it was not them, they will know.
    Sent in the background: the bot may be slow or down, the change itself is already saved."""
    bot, db = app[BOT], app[DB]
    if bot is None or db is None:
        return

    async def send() -> None:
        try:
            await asyncio.wait_for(send_to_user(bot, db, user.telegram_id, lambda lang: t(lang, key)), timeout=30)
        except Exception:
            logger.warning("Cannot tell user %s about their password", user.telegram_id, exc_info=True)

    task = asyncio.create_task(send())
    _SENDING.add(task)
    task.add_done_callback(_SENDING.discard)


async def account_page(request: web.Request, form: Form | None = None) -> web.Response:
    me = current_user(request)
    info = await password_info(request.app[STORE], me.id)
    if form is None:
        form = Form({"login": info.login if info else suggest_login(me.name)})
    return await render(request, "account.html", {"form": form, "info": info, "roles": ROLES},
                        status=400 if form.errors else 200)


async def password_save(request: web.Request) -> web.Response:
    me = current_user(request)
    data = await request.post()
    login = normalize_login(data.get("login"))[:64]
    password, repeat = str(data.get("password") or ""), str(data.get("repeat") or "")
    form = Form({"login": login})
    if problem := login_problem(login):
        form.error("login", problem)
    if problem := password_problem(login, password, repeat):
        form.error("password", problem)
    if form.ok and not await set_password(request.app[STORE], me, login, password, by=me):
        form.error("login", "Бу логин банд. Бошқасини танланг.")
    if not form.ok:
        return await account_page(request, form)
    tell_in_bot(request.app, me, "panel_password_set")
    await flash(request, "Сақланди. Энди иловага логин ва пароль билан ҳам кира оласиз.")
    redirect("/account")


async def password_delete(request: web.Request) -> web.Response:
    me = current_user(request)
    if await clear_password(request.app[STORE], me.id, by=me):
        tell_in_bot(request.app, me, "panel_password_cleared")
        await flash(request, "Пароль ўчирилди. Энди Telegram орқали кирасиз.")
    redirect("/account")
