"""Admin «📊 Сўровлар»: who asks for what place where.

The summary counts the requests of a period by district, by who the place is for
(студент / оила / бошқа) and by kind (ҳостел / квартира). «🕓 Охирги сўровлар» lists
the requests themselves, newest first, with a link to each client and who answered it.
"""

from __future__ import annotations

from collections import Counter

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import NOOP, AdmCB
from bot.constants import AUDIENCE_EMOJI, AUDIENCES, KIND_EMOJI, LEAD_PERIODS, LEADS_PAGE_SIZE, PROPERTY_KINDS
from bot.db import Database, Lead, Ticket
from bot.i18n import t
from bot.middlewares import IsAdmin
from bot.services.catalog import district_key, kind_title, normalize_district
from bot.services.messages import edit_or_send
from bot.services.render import stay_dates
from bot.services.tickets import ticket_status
from bot.utils import days_ago_utc, db_time_local, esc, truncate, user_link

router = Router(name="admin_leads")
router.callback_query.filter(IsAdmin())

DEFAULT_PERIOD = "all"


def _period(raw: str) -> str:
    return raw if raw in LEAD_PERIODS else DEFAULT_PERIOD


def _since(period: str) -> str | None:
    days = LEAD_PERIODS[period]
    return days_ago_utc(days) if days else None


def _counts_line(counts: Counter, keys: tuple[str, ...], emoji: dict[str, str]) -> str:
    """'🎓 4 · 👨‍👩‍👧 3' — only what was asked for."""
    return " · ".join(f"{emoji[key]} {counts[key]}" for key in keys if counts[key])


async def summary_text(db: Database, lang: str, period: str) -> str:
    rows = await db.lead_counts(_since(period))
    title = t(lang, "adm_leads_title", period=t(lang, f"adm_leads_period_{period}"))
    total = sum(n for *_, n in rows)
    if not total:
        return f"{title}\n\n{t(lang, 'adm_leads_empty')}"

    by_kind: Counter = Counter()
    by_audience: Counter = Counter()
    names: dict[str, str] = {}
    district_kinds: dict[str, Counter] = {}
    district_audiences: dict[str, Counter] = {}
    for district, kind, audience, n in rows:
        key = district_key(district)  # 'Fatih' and 'fatih' are one district
        names.setdefault(key, normalize_district(district) or "—")
        by_kind[kind] += n
        by_audience[audience] += n
        district_kinds.setdefault(key, Counter())[kind] += n
        district_audiences.setdefault(key, Counter())[audience] += n

    lines = [
        title,
        "",
        t(lang, "adm_leads_total", n=total),
        " · ".join(f"{t(lang, f'aud_{a}')}: <b>{by_audience[a]}</b>" for a in AUDIENCES),
        " · ".join(f"{KIND_EMOJI[k]} {t(lang, f'kind_{k}')}: <b>{by_kind[k]}</b>" for k in PROPERTY_KINDS),
        "",
        t(lang, "adm_leads_by_district"),
    ]
    order = sorted(names, key=lambda key: (-district_kinds[key].total(), names[key].casefold()))
    for key in order:
        audiences = _counts_line(district_audiences[key], AUDIENCES, AUDIENCE_EMOJI)
        kinds = _counts_line(district_kinds[key], PROPERTY_KINDS, KIND_EMOJI)
        lines.append(f"📍 <b>{esc(names[key])}</b> — {district_kinds[key].total()}: {audiences} ({kinds})")
    return "\n".join(lines)


def summary_kb(lang: str, period: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for option in LEAD_PERIODS:
        label = t(lang, f"adm_leads_period_{option}")
        builder.button(
            text=f"✅ {label}" if option == period else label, callback_data=AdmCB(act="leads", val=option)
        )
    builder.button(text=t(lang, "adm_btn_recent_leads"), callback_data=AdmCB(act="leads_list", val=period))
    builder.button(text=t(lang, "btn_back"), callback_data=AdmCB(act="menu"))
    builder.adjust(2, 2, 1, 1)
    return builder.as_markup()


@router.callback_query(AdmCB.filter(F.act == "leads"))
async def on_leads(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str) -> None:
    period = _period(callback_data.val)
    await cb.answer()
    await edit_or_send(cb.message, await summary_text(db, lang, period), summary_kb(lang, period))


# ------------------------------------------------------------- recent requests


def _lead_entry(lead: Lead, lang: str, ticket: Ticket | None = None) -> str:
    when = db_time_local(lead.created_at)
    header = f"<b>{t(lang, 'adm_lead_number', id=lead.id)}</b>" + (f" · {when:%d.%m.%Y %H:%M}" if when else "")
    audience = t(lang, f"aud_{lead.audience}") if lead.audience in AUDIENCES else esc(lead.audience)
    if lead.note:
        audience += f": «{esc(truncate(lead.note, 120))}»"
    client = user_link(lead.user_id, truncate(lead.full_name, 40))
    if lead.username:
        client += f" @{esc(lead.username)}"
    kind = kind_title(lead.kind, lang) if lead.kind in PROPERTY_KINDS else esc(lead.kind)
    district = esc(truncate(lead.district, 40) or "—")
    dates = stay_dates(lead.check_in, lead.check_out, lang)  # hostel requests
    entry = f"{header}\n{kind} · 📍 {district}\n{audience}\n" + (f"{dates}\n" if dates else "") + f"🙍 {client}"
    if ticket is not None:  # requests from before the «🙋 Мен жавоб бераман» button have none
        entry += "\n" + (ticket_status(ticket, lang) or t(lang, "ticket_waiting"))
    return entry


@router.callback_query(AdmCB.filter(F.act == "leads_list"))
async def on_leads_list(cb: CallbackQuery, callback_data: AdmCB, db: Database, lang: str) -> None:
    period = _period(callback_data.val)
    total = await db.count_leads()
    pages = max(1, -(-total // LEADS_PAGE_SIZE))
    page = min(max(callback_data.id, 0), pages - 1)
    leads = await db.list_leads(limit=LEADS_PAGE_SIZE, offset=page * LEADS_PAGE_SIZE)
    tickets = await db.lead_tickets(lead.id for lead in leads)
    title = t(lang, "adm_recent_leads_title")
    if leads:
        text = "\n\n".join([title, *(_lead_entry(lead, lang, tickets.get(lead.id)) for lead in leads)])
    else:
        text = f"{title}\n\n{t(lang, 'adm_recent_leads_empty')}"

    rows: list[list[InlineKeyboardButton]] = []
    if pages > 1:
        rows.append([
            InlineKeyboardButton(
                text="◀️", callback_data=AdmCB(act="leads_list", id=(page - 1) % pages, val=period).pack()
            ),
            InlineKeyboardButton(text=f"{page + 1} / {pages}", callback_data=NOOP),
            InlineKeyboardButton(
                text="▶️", callback_data=AdmCB(act="leads_list", id=(page + 1) % pages, val=period).pack()
            ),
        ])
    rows.append([InlineKeyboardButton(text=t(lang, "btn_back"), callback_data=AdmCB(act="leads", val=period).pack())])
    await cb.answer()
    await edit_or_send(cb.message, text, InlineKeyboardMarkup(inline_keyboard=rows))
