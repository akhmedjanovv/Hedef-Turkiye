"""Typed keys for objects kept on the aiohttp application."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jinja2
from aiohttp import web

from bot.config import Settings
from web.auth import LoginGuard, Session
from web.module import LinkResolver, Module, NavItem
from web.store import Store


@dataclass
class BotState:
    """What the platform knows about the bot. The bot fills it in once Telegram answers, so the
    platform starts (and people sign in with a password) even while the bot cannot."""

    username: str = ""
    problem: str = ""  # "" · "token": Telegram refused BOT_TOKEN · "network": Telegram does not answer


STORE = web.AppKey("store", Store)
SETTINGS = web.AppKey("settings", Settings)
BOT = web.AppKey("bot", Any)  # aiogram Bot, or None in tests
BOT_STATE = web.AppKey("bot_state", BotState)
LOGIN_GUARD = web.AppKey("login_guard", LoginGuard)  # counts wrong passwords
DB = web.AppKey("db", Any)  # the bot's Database (bot/db.py), for the Mini App; None if not started with the bot
MODULES = web.AppKey("modules", list[Module])
NAV = web.AppKey("nav", list[NavItem])
LINKS = web.AppKey("links", dict[str, LinkResolver])
JINJA = web.AppKey("jinja", jinja2.Environment)
SESSION = web.RequestKey("session", Session)  # the signed-in person's session, set by auth_middleware
