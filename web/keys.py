"""Typed keys for objects kept on the aiohttp application."""

from __future__ import annotations

from typing import Any

import jinja2
from aiohttp import web

from bot.config import Settings
from web.auth import Session
from web.module import LinkResolver, Module, NavItem
from web.store import Store

STORE = web.AppKey("store", Store)
SETTINGS = web.AppKey("settings", Settings)
BOT = web.AppKey("bot", Any)  # aiogram Bot, or None in tests
BOT_USERNAME = web.AppKey("bot_username", str)
DB = web.AppKey("db", Any)  # the bot's Database (bot/db.py), for the Mini App; None if not started with the bot
MODULES = web.AppKey("modules", list[Module])
NAV = web.AppKey("nav", list[NavItem])
LINKS = web.AppKey("links", dict[str, LinkResolver])
JINJA = web.AppKey("jinja", jinja2.Environment)
SESSION = web.RequestKey("session", Session)  # the signed-in person's session, set by auth_middleware
