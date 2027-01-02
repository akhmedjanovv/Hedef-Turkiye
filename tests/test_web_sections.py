"""Sections taken off the menu («Созламалар → Бўлимлар»): Ижара, Трансферлар and Контактлар are hidden
as the owner chose; their data and pages stay, and an admin can bring them back."""

from __future__ import annotations

import re

from tests.web_kit import STAFF


def menu(page) -> list[str]:
    block = page.text.split('<nav class="sidebar"', 1)[1].split("</nav>", 1)[0]
    return re.findall(r'class="nav-link[^"]*" href="([^"]+)"', block)


async def test_the_three_sections_are_off_the_menu_by_default(admin):
    home = await admin.get("/")
    assert menu(home) == ["/", "/tx", "/accounts", "/reports", "/settings"]
    for path in ("/rent", "/transfers", "/contacts"):  # the pages and their data are still there
        assert (await admin.get(path)).status == 200, path


async def test_an_admin_brings_a_section_back_and_hides_it_again(admin):
    page = await admin.get("/settings/sections")
    assert page.status == 200 and page.has("Ижара", "Трансферлар", "Контактлар", "Маълумотлари ўчмайди")
    assert 'name="show" value="/rent" checked' not in page.text
    saved = await admin.post("/settings/sections", {"show": "/transfers"})
    assert saved.status == 302 and saved.location == "/settings/sections"
    assert menu(await admin.get("/")) == ["/", "/tx", "/accounts", "/transfers", "/reports", "/settings"]
    assert 'name="show" value="/transfers" checked' in (await admin.get("/settings/sections")).text
    assert await admin.scalar("SELECT summary FROM web_audit WHERE entity = 'sections'") == "ёпиқ: /contacts, /rent"

    await admin.post("/settings/sections", {})  # nothing ticked: all three go
    assert "/transfers" not in menu(await admin.get("/"))


async def test_staff_cannot_change_the_menu(admin):
    await admin.add_staff()
    await admin.login(STAFF, "Vali")
    assert menu(await admin.get("/")) == ["/", "/tx", "/accounts", "/reports"]
    assert (await admin.get("/settings/sections")).status == 403
    assert (await admin.post("/settings/sections", {"show": "/rent"})).status == 403
