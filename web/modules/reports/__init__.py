"""«Ҳисоботлар»: profit and loss, lines of business, the 12-month trend and debts."""

from __future__ import annotations

from pathlib import Path

from web.module import Module, NavItem
from web.modules.reports import views

MODULE = Module(
    key="reports",
    title="Ҳисоботлар",
    setup=views.setup,
    nav=(NavItem("/reports", "Ҳисоботлар", "chart", order=70),),
    templates=Path(__file__).resolve().parent / "templates",
)
