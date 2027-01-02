"""«Трансферлар»: rides with drivers, prices and payments; orders from the bot are taken over here."""

from __future__ import annotations

from pathlib import Path

from web.module import Module, NavItem
from web.modules.transfers import data, views

MODULE = Module(
    key="transfers",
    title="Трансферлар",
    setup=views.setup,
    schema=data.SCHEMA,
    nav=(NavItem("/transfers", "Трансферлар", "car", order=50, optional=True,
                 about="Аэропорт трансферлари: сана, рейс, ҳайдовчи, нарх ва ҳайдовчига тўлов."),),
    templates=Path(__file__).resolve().parent / "templates",
    dashboard=views.dashboard,
    links={data.LINK: views.link_info},
    contact_panels=views.contact_panels,
    debts=views.debts,
)
