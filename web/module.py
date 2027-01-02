"""What a section of the platform is made of.

Adding a section (for example «Вазифалар»):

1. Create ``web/modules/tasks/__init__.py`` with ``MODULE = Module(...)``:
   its tables (``schema``), routes (``setup``), menu items (``nav``), optional widgets for the
   home page (``dashboard``) and templates (``web/modules/tasks/templates/tasks/*.html``).
2. Add the module to ``MODULES`` in ``web/modules/__init__.py``.

Tables are created with ``CREATE TABLE IF NOT EXISTS`` at start-up, so existing data stays.
Use ``store.write()`` for changes and ``w.audit(...)`` so the journal shows who did what.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aiohttp import web

if TYPE_CHECKING:
    from web.store import Store


@dataclass(frozen=True)
class NavItem:
    path: str
    title: str  # Uzbek Cyrillic; Latin is generated
    icon: str  # a name from templates/icons.html
    order: int = 100
    admin_only: bool = False
    # An admin may take it off the menu in «Созламалар → Бўлимлар» (``about`` is shown there).
    optional: bool = False
    about: str = ""


@dataclass(frozen=True)
class Widget:
    """A card on the home page."""

    template: str
    context: Mapping[str, Any] = field(default_factory=dict)
    order: int = 100
    wide: bool = False


@dataclass(frozen=True)
class LinkInfo:
    """A document money can be linked to (a rent contract, a transfer): shown on the payment form."""

    title: str
    currency: str
    url: str
    # category code → (suggested amount in hundredths of `currency`, contact id)
    suggestions: Mapping[str, tuple[int, int | None]] = field(default_factory=dict)


LinkResolver = Callable[["Store", int], Awaitable[LinkInfo | None]]


@dataclass(frozen=True)
class Debt:
    """Money someone owes the business ('in') or the business owes someone ('out'): shown in reports."""

    direction: str  # 'in' or 'out'
    title: str
    url: str
    amount: int  # hundredths of `currency`
    currency: str
    contact_id: int | None = None
    contact_name: str = ""
    since: date | None = None  # unpaid since this day


@dataclass(frozen=True)
class Module:
    key: str
    title: str
    setup: Callable[[web.Application], None]
    schema: str = ""
    nav: tuple[NavItem, ...] = ()
    templates: Path | None = None
    dashboard: Callable[[web.Request], Awaitable[list[Widget]]] | None = None
    seed: Callable[[Store], Awaitable[None]] | None = None
    links: Mapping[str, LinkResolver] = field(default_factory=dict)
    # cards for a contact's page (their contracts, transfers...): (request, contact id) → widgets
    contact_panels: Callable[[web.Request, int], Awaitable[list[Widget]]] | None = None
    # unpaid money for «Ҳисоботлар → Қарзлар»
    debts: Callable[[web.Request], Awaitable[list[Debt]]] | None = None
