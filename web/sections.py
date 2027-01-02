"""Sections an admin can take off the menu (Созламалар → Бўлимлар).

A hidden section keeps its data and its pages: only its menu item and its home-page cards go.
Ticking it again brings everything back.
"""

from __future__ import annotations

from collections.abc import Iterable

from web.store import Store

SETTING_KEY = "hidden_sections"
# The owner asked to take these off the menu; an admin can bring any of them back.
DEFAULT_HIDDEN = frozenset({"/rent", "/transfers", "/contacts"})
_UNSET = "-"


async def hidden_paths(store: Store) -> frozenset[str]:
    """Menu paths of the hidden sections."""
    raw = await store.get_setting(SETTING_KEY, _UNSET)
    if raw == _UNSET:
        return DEFAULT_HIDDEN
    return frozenset(part for part in raw.split(",") if part)


async def save_hidden(store: Store, paths: Iterable[str], user_id: int | None) -> None:
    hidden = sorted(set(paths))
    async with store.write() as w:
        await w.execute(
            "INSERT INTO web_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (SETTING_KEY, ",".join(hidden)),
        )
        await w.audit(user_id, "update", "sections", None, "ёпиқ: " + (", ".join(hidden) or "йўқ"))
