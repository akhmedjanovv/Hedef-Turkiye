"""«Кирим-чиқим», «Кассалар» ва «Контактлар»: the money core the other sections build on."""

from __future__ import annotations

from pathlib import Path

from web.module import Module, NavItem
from web.modules.finance import data, views

MODULE = Module(
    key="finance",
    title="Кирим-чиқим",
    setup=views.setup,
    schema=data.SCHEMA,
    nav=(
        NavItem("/tx", "Кирим-чиқим", "list", order=20),
        NavItem("/accounts", "Кассалар", "wallet", order=30),
        NavItem("/contacts", "Контактлар", "users", order=60, optional=True,
                about="Мижозлар, уй эгалари ва ҳайдовчилар рўйхати. Кирим-чиқимда контакт танлаш ишлайверади."),
    ),
    templates=Path(__file__).resolve().parent / "templates",
    dashboard=views.dashboard,
    seed=data.seed,
)
