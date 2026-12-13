"""Form pieces other sections use too: choosing a contact and documents money is linked to."""

from __future__ import annotations

import re
from collections.abc import Iterable

from aiohttp import web

from web.keys import LINKS, STORE
from web.module import LinkInfo
from web.modules.finance import data
from web.render import Form, parse_int

_LINK = re.compile(r"([a-z_]{1,20}):(\d{1,12})")
_TELEGRAM = re.compile(r"[A-Za-z][A-Za-z0-9_]{3,31}")


def parse_link(raw: str) -> tuple[str, int] | None:
    """'rent:12' → ('rent', 12)."""
    match = _LINK.fullmatch(raw or "")
    return (match.group(1), int(match.group(2))) if match else None


async def resolve_link(request: web.Request, raw: str) -> tuple[str, int, LinkInfo] | None:
    parsed = parse_link(raw)
    if parsed is None:
        return None
    resolver = request.app[LINKS].get(parsed[0])
    info = await resolver(request.app[STORE], parsed[1]) if resolver else None
    return (parsed[0], parsed[1], info) if info else None


async def resolve_links(request: web.Request, txs: Iterable[data.Tx]) -> dict[str, LinkInfo]:
    """Titles and pages of the documents a list of movements belongs to, keyed by 'type:id'."""
    store, resolvers = request.app[STORE], request.app[LINKS]
    found: dict[str, LinkInfo] = {}
    for tx in txs:
        key = tx.link_raw
        if not key or key in found or tx.link_type not in resolvers:
            continue
        info = await resolvers[tx.link_type](store, tx.link_id or 0)
        if info is not None:
            found[key] = info
    return found


async def picker_contacts(request: web.Request, *, kind: str | None = None,
                          current: int | None = None) -> list[data.Contact]:
    """Contacts for a «choose a contact» list; the one already chosen is kept even if archived."""
    store = request.app[STORE]
    contacts = await data.list_contacts(store, kind=kind)
    if current and all(contact.id != current for contact in contacts):
        chosen = await data.get_contact(store, current)
        if chosen is not None:
            contacts.insert(0, chosen)
    return contacts


async def read_contact(request: web.Request, form: Form, name: str, *, kind: str = "client",
                       required: bool = False) -> data.ContactChoice:
    """The contact picker's fields: an existing contact (id), «new» with a name and phone, or nobody."""
    raw = form.raw(name)
    if raw == "new":
        new_name = form.text(f"{name}_name", max_len=120)
        if not new_name:
            form.error(f"{name}_name", "Янги контактнинг исмини ёзинг")
        phone = form.text(f"{name}_phone", max_len=40)
        new_kind = form.raw(f"{name}_kind")
        return data.ContactChoice(new_name=new_name, new_phone=phone,
                                  kind=new_kind if new_kind in data.CONTACT_KINDS else kind)
    contact_id = parse_int(raw)
    if contact_id is None:
        if raw or required:
            form.error(name, "Рўйхатдан танланг ёки янгисини қўшинг")
        return data.ContactChoice(kind=kind)
    if await data.get_contact(request.app[STORE], contact_id) is None:
        form.error(name, "Контакт топилмади")
        return data.ContactChoice(kind=kind)
    return data.ContactChoice(contact_id=contact_id, kind=kind)


def clean_telegram(form: Form, name: str = "telegram") -> str:
    """'@ali_tour', 't.me/ali_tour' or 'ali_tour' → 'ali_tour'."""
    raw = form.raw(name)
    handle = re.sub(r"^(https?://)?(t\.me/|telegram\.me/)?@?", "", raw, flags=re.IGNORECASE).strip("/ ")
    if handle and not _TELEGRAM.fullmatch(handle):
        form.error(name, "Telegram номи нотўғри: масалан @ali_tour")
        return raw[:64]
    return handle
