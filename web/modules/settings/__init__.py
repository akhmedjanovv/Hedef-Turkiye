"""«Созламалар» (admins only): currencies and rates, categories, users, the journal and backups."""

from __future__ import annotations

from pathlib import Path

from web.module import Module, NavItem
from web.modules.settings import views

MODULE = Module(
    key="settings",
    title="Созламалар",
    setup=views.setup,
    nav=(NavItem("/settings", "Созламалар", "sliders", order=90, admin_only=True),),
    templates=Path(__file__).resolve().parent / "templates",
)
