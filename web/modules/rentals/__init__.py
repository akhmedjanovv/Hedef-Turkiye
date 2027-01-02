"""«Ижара»: long-term rent contracts with their monthly schedule, debts and profit."""

from __future__ import annotations

from pathlib import Path

from web.module import Module, NavItem
from web.modules.rentals import data, views

MODULE = Module(
    key="rentals",
    title="Ижара",
    setup=views.setup,
    schema=data.SCHEMA,
    nav=(NavItem("/rent", "Ижара", "building", order=40, optional=True,
                 about="6–12 ойлик ижара шартномалари ва ҳар ойлик тўлов жадвали."),),
    templates=Path(__file__).resolve().parent / "templates",
    dashboard=views.dashboard,
    links={data.LINK: views.link_info},
    contact_panels=views.contact_panels,
    debts=views.debts,
)
