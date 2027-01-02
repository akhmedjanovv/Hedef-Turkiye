"""«Ҳисоботлар»: profit and loss for a period, by category and by line of business, the 12-month trend,
and everyone who owes money or is owed money (collected from every section's ``debts`` hook)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from aiohttp import web

from bot.utils import today
from web.keys import MODULES, STORE
from web.module import Debt
from web.modules.finance import data as finance
from web.periods import PRESETS, add_months, month_end, month_start, parse_month, period_from_query
from web.render import render, url
from web.store import Store

# Lines of business. Money linked to a contract or a ride belongs to that line; other money by category.
LINES = {"rent": "Ижара", "transfer": "Трансферлар", "hostel": "Ҳостел", "general": "Умумий"}
_LINK_LINES = {"rent": "rent", "transfer": "transfer"}
_CATEGORY_LINES = {"rent_in": "rent", "rent_out": "rent", "transfer_in": "transfer", "transfer_out": "transfer",
                   "hostel_in": "hostel"}


def setup(app: web.Application) -> None:
    app.router.add_get("/reports", profit_page)
    app.router.add_get("/reports/debts", debts_page)


@dataclass
class CategoryRow:
    name: str
    total: int
    count: int
    share: float = 0.0  # of the biggest row, for the bar


@dataclass
class LineRow:
    key: str
    income: int = 0
    expense: int = 0

    @property
    def profit(self) -> int:
        return self.income - self.expense


@dataclass
class MonthRow:
    year: int
    month: int
    income: int = 0
    expense: int = 0
    income_share: float = 0.0
    expense_share: float = 0.0

    @property
    def profit(self) -> int:
        return self.income - self.expense

    @property
    def key(self) -> str:
        return f"{self.year:04d}-{self.month:02d}"


@dataclass
class ProfitReport:
    income: list[CategoryRow] = field(default_factory=list)
    expense: list[CategoryRow] = field(default_factory=list)
    other_in: list[CategoryRow] = field(default_factory=list)  # deposits: not profit
    other_out: list[CategoryRow] = field(default_factory=list)
    lines: list[LineRow] = field(default_factory=list)

    @property
    def total_income(self) -> int:
        return sum(row.total for row in self.income)

    @property
    def total_expense(self) -> int:
        return sum(row.total for row in self.expense)

    @property
    def profit(self) -> int:
        return self.total_income - self.total_expense


def _period_sql(start: date | None, end: date | None) -> tuple[str, list[Any]]:
    parts, params = [], []
    if start:
        parts.append("t.day >= ?")
        params.append(start.isoformat())
    if end:
        parts.append("t.day <= ?")
        params.append(end.isoformat())
    return "".join(f" AND {part}" for part in parts), params


def _with_shares(rows: list[CategoryRow]) -> list[CategoryRow]:
    biggest = max((row.total for row in rows), default=0)
    for row in rows:
        row.share = round(row.total / biggest * 100, 1) if biggest > 0 else 0
    return rows


async def profit_report(store: Store, start: date | None, end: date | None) -> ProfitReport:
    where, params = _period_sql(start, end)
    rows = await store.all(
        f"""SELECT t.kind, c.name, COALESCE(c.in_pnl, 1) AS in_pnl, SUM(t.amount_base) AS total, COUNT(*) AS n
            FROM fin_tx t LEFT JOIN fin_categories c ON c.id = t.category_id
            WHERE t.kind IN ('in', 'out'){where}
            GROUP BY t.kind, c.id ORDER BY total DESC""",
        params,
    )
    report = ProfitReport()
    for row in rows:
        item = CategoryRow(row["name"] or "Категориясиз", row["total"] or 0, row["n"])
        if row["kind"] == "in":
            (report.income if row["in_pnl"] else report.other_in).append(item)
        else:
            (report.expense if row["in_pnl"] else report.other_out).append(item)
    for group in (report.income, report.expense, report.other_in, report.other_out):
        _with_shares(group)

    lines = {key: LineRow(key) for key in LINES}
    for row in await store.all(
        f"""SELECT t.kind, t.link_type, c.code, SUM(t.amount_base) AS total
            FROM fin_tx t JOIN fin_categories c ON c.id = t.category_id
            WHERE t.kind IN ('in', 'out') AND c.in_pnl = 1{where}
            GROUP BY t.kind, t.link_type, c.code""",
        params,
    ):
        key = _LINK_LINES.get(row["link_type"] or "") or _CATEGORY_LINES.get(row["code"] or "", "general")
        if row["kind"] == "in":
            lines[key].income += row["total"] or 0
        else:
            lines[key].expense += row["total"] or 0
    report.lines = [line for line in lines.values() if line.income or line.expense]
    return report


async def month_trend(store: Store, last: date, months: int = 12) -> list[MonthRow]:
    first = add_months(month_start(last), -(months - 1))
    rows = {}
    for number in range(months):
        day = add_months(first, number)
        rows[f"{day.year:04d}-{day.month:02d}"] = MonthRow(day.year, day.month)
    for row in await store.all(
        """SELECT substr(t.day, 1, 7) AS ym, t.kind, SUM(t.amount_base) AS total
           FROM fin_tx t JOIN fin_categories c ON c.id = t.category_id
           WHERE t.kind IN ('in', 'out') AND c.in_pnl = 1 AND t.day >= ? AND t.day <= ?
           GROUP BY ym, t.kind""",
        (first.isoformat(), month_end(last).isoformat()),
    ):
        month = rows.get(row["ym"])
        if month is None:
            continue
        if row["kind"] == "in":
            month.income = row["total"] or 0
        else:
            month.expense = row["total"] or 0
    biggest = max((max(row.income, row.expense) for row in rows.values()), default=0)
    for row in rows.values():
        row.income_share = round(row.income / biggest * 100, 1) if biggest else 0
        row.expense_share = round(row.expense / biggest * 100, 1) if biggest else 0
    return list(rows.values())


async def profit_page(request: web.Request) -> web.Response:
    store = request.app[STORE]
    day = today()
    period = period_from_query(request.query, day)
    trend_end = min(parse_month(request.query.get("trend"), min(period.end or day, day)), month_start(day))
    later = add_months(trend_end, 12)
    # «Ким қанча чиқим қилди»: each person links to their expenses in the list, for the same period
    same_period = ({"from": request.query.get("from", ""), "to": request.query.get("to", "")}
                   if period.preset == "custom" else {"period": period.preset})
    spenders = await finance.spending_by_person(store, period.start, period.end)
    return await render(request, "reports/profit.html", {
        "period": period,
        "presets": PRESETS,
        "report": await profit_report(store, period.start, period.end),
        "spenders": spenders,
        "spender_links": {row.person_id: url("/tx", kind="out", spent_by=row.person_id, **same_period)
                          for row in spenders if row.person_id},
        "trend": await month_trend(store, trend_end),
        "trend_earlier": f"{add_months(trend_end, -12):%Y-%m}",
        "trend_later": f"{later:%Y-%m}" if later <= month_start(day) else "",
        "lines": LINES,
        "base": await finance.base_currency(store),
    })


@dataclass
class DebtGroup:
    contact_id: int | None
    contact_name: str
    items: list[Debt]
    totals: dict[str, int]  # currency → amount
    total_base: int | None  # all of it in the base currency (None if a rate is missing)


def group_debts(debts: Sequence[Debt], rates: Mapping[str, Decimal | None]) -> list[DebtGroup]:
    groups: dict[tuple[int | None, str], DebtGroup] = {}
    for debt in debts:
        key = (debt.contact_id, debt.contact_name if debt.contact_id is None else "")
        group = groups.setdefault(key, DebtGroup(debt.contact_id, debt.contact_name or "—", [], {}, 0))
        group.items.append(debt)
        group.totals[debt.currency] = group.totals.get(debt.currency, 0) + debt.amount
        in_base = finance.to_base(debt.amount, debt.currency, rates)
        group.total_base = None if in_base is None or group.total_base is None else group.total_base + in_base
    return sorted(groups.values(), key=lambda group: -(group.total_base or 0))


async def debts_page(request: web.Request) -> web.Response:
    store = request.app[STORE]
    found: list[Debt] = []
    for module in request.app[MODULES]:
        if module.debts is not None:
            found.extend(await module.debts(request))
    rates = await finance.get_rates(store)
    owed_to_us = group_debts([debt for debt in found if debt.direction == "in"], rates)
    we_owe = group_debts([debt for debt in found if debt.direction == "out"], rates)
    return await render(request, "reports/debts.html", {
        "owed_to_us": owed_to_us,
        "we_owe": we_owe,
        "sum_in": sum(group.total_base or 0 for group in owed_to_us),
        "sum_out": sum(group.total_base or 0 for group in we_owe),
        "missing": any(group.total_base is None for group in [*owed_to_us, *we_owe]),
        "base": await finance.base_currency(store),
        "today": today(),
    })
