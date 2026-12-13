"""Long-term rent contracts: the monthly schedule, what the tenant owes and what is due to the owner.

A contract says: the tenant pays ``rent`` every month from ``start_day`` for ``months`` months;
the owner gets ``owner_rent`` on the same days; a deposit is held and returned at the end, and
the agency may take a one-time commission. Payments are ordinary money movements (``fin_tx``)
linked to the contract (``link_type = 'rent'``) and counted in the contract's currency
(``link_amount``). They are spread over the months oldest first.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from web.module import Debt
from web.periods import add_months
from web.store import Store, Writer

LINK = "rent"
SCHEMA = """
CREATE TABLE IF NOT EXISTS rent_contracts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    object       TEXT NOT NULL,
    property_id  INTEGER,
    tenant_id    INTEGER NOT NULL REFERENCES contacts(id),
    owner_id     INTEGER REFERENCES contacts(id),
    currency     TEXT NOT NULL,
    rent         INTEGER NOT NULL,
    owner_rent   INTEGER NOT NULL DEFAULT 0,
    deposit      INTEGER NOT NULL DEFAULT 0,
    commission   INTEGER NOT NULL DEFAULT 0,
    start_day    TEXT NOT NULL,
    months       INTEGER NOT NULL,
    status       TEXT NOT NULL DEFAULT 'active',
    closed_day   TEXT,
    note         TEXT NOT NULL DEFAULT '',
    created_by   INTEGER REFERENCES web_users(id),
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_rent_tenant ON rent_contracts(tenant_id);
CREATE INDEX IF NOT EXISTS idx_rent_owner ON rent_contracts(owner_id);
"""

STATUSES = {"active": "Амалда", "closed": "Ёпилган"}
MAX_MONTHS = 60


@dataclass
class Money:
    """Payments linked to one contract, in the contract's currency."""

    rent_paid: int = 0  # from the tenant ('rent_in')
    owner_paid: int = 0  # to the owner ('rent_out')
    deposit_in: int = 0
    deposit_out: int = 0
    commission_paid: int = 0
    income: int = 0  # everything counted in profit
    expense: int = 0

    @property
    def deposit_held(self) -> int:
        return self.deposit_in - self.deposit_out

    @property
    def profit(self) -> int:
        return self.income - self.expense


@dataclass
class Installment:
    number: int
    due: date
    rent: int
    rent_paid: int
    owner_rent: int
    owner_paid: int
    counted: bool  # the day has come (and the contract was not closed before it)

    @staticmethod
    def _state(amount: int, paid: int, counted: bool, due: date, today: date) -> str:
        if amount <= 0:
            return "none"
        if paid >= amount:
            return "paid"
        if not counted:
            return "partial" if paid else "future"
        if due < today:
            return "late"
        return "partial" if paid else "due"

    def tenant_state(self, today: date) -> str:
        return self._state(self.rent, self.rent_paid, self.counted, self.due, today)

    def owner_state(self, today: date) -> str:
        return self._state(self.owner_rent, self.owner_paid, self.counted, self.due, today)


@dataclass
class Contract:
    id: int
    object: str
    property_id: int | None
    tenant_id: int
    tenant_name: str
    tenant_phone: str
    owner_id: int | None
    owner_name: str | None
    currency: str
    rent: int
    owner_rent: int
    deposit: int
    commission: int
    start_day: date
    months: int
    status: str
    closed_day: date | None
    note: str
    created_at: str
    updated_at: str | None
    money: Money = field(default_factory=Money)

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Contract:
        return cls(
            id=row["id"], object=row["object"], property_id=row["property_id"], tenant_id=row["tenant_id"],
            tenant_name=row["tenant_name"] or "", tenant_phone=row["tenant_phone"] or "", owner_id=row["owner_id"],
            owner_name=row["owner_name"], currency=row["currency"], rent=row["rent"], owner_rent=row["owner_rent"],
            deposit=row["deposit"], commission=row["commission"], start_day=date.fromisoformat(row["start_day"]),
            months=row["months"], status=row["status"],
            closed_day=date.fromisoformat(row["closed_day"]) if row["closed_day"] else None,
            note=row["note"], created_at=row["created_at"], updated_at=row["updated_at"],
        )

    # ---- dates
    @property
    def end_day(self) -> date:
        """The day the last month ends (the tenant moves out)."""
        return add_months(self.start_day, self.months)

    @property
    def due_days(self) -> list[date]:
        return [add_months(self.start_day, number) for number in range(self.months)]

    def counts(self, due: date, today: date) -> bool:
        """Whether the month starting on ``due`` has to be paid by ``today``."""
        if self.closed_day is not None and due >= self.closed_day:
            return False  # the tenant left before this month started
        return due <= today

    def due_count(self, today: date) -> int:
        return sum(1 for due in self.due_days if self.counts(due, today))

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    # ---- money
    def schedule(self, today: date) -> list[Installment]:
        """Months with payments spread over them, oldest first."""
        rent_left, owner_left = self.money.rent_paid, self.money.owner_paid
        rows = []
        for number, due in enumerate(self.due_days, start=1):
            rent_paid = min(max(rent_left, 0), self.rent)
            owner_paid = min(max(owner_left, 0), self.owner_rent)
            rent_left -= rent_paid
            owner_left -= owner_paid
            rows.append(Installment(number, due, self.rent, rent_paid, self.owner_rent, owner_paid,
                                    self.counts(due, today)))
        return rows

    def tenant_due(self, today: date) -> int:
        return self.rent * self.due_count(today)

    def tenant_debt(self, today: date) -> int:
        """Rent the tenant should have paid by now and hasn't (negative: paid ahead)."""
        return self.tenant_due(today) - self.money.rent_paid

    def owner_debt(self, today: date) -> int:
        """Rent the owner should have got by now."""
        return self.owner_rent * self.due_count(today) - self.money.owner_paid

    @property
    def commission_left(self) -> int:
        return max(self.commission - self.money.commission_paid, 0)

    @property
    def deposit_missing(self) -> int:
        return max(self.deposit - self.money.deposit_held, 0) if self.is_active else 0

    @property
    def expected_profit(self) -> int:
        months = self.months
        if self.closed_day is not None:
            months = sum(1 for due in self.due_days if due < self.closed_day)
        return (self.rent - self.owner_rent) * months + self.commission

    def next_rent(self, today: date) -> Installment | None:
        """The first month the tenant hasn't fully paid (also a future one)."""
        for row in self.schedule(today):
            if row.rent_paid < row.rent and (row.counted or self.is_active):
                return row
        return None

    def next_owner(self, today: date) -> Installment | None:
        if self.owner_rent <= 0:
            return None
        for row in self.schedule(today):
            if row.owner_paid < row.owner_rent and (row.counted or self.is_active):
                return row
        return None

    def suggestions(self, today: date) -> dict[str, tuple[int, int | None]]:
        """Amounts the payment form proposes, by category code (see LinkInfo)."""
        result: dict[str, tuple[int, int | None]] = {}
        tenant_row = self.next_rent(today)
        debt = self.tenant_debt(today)
        if debt > 0:
            result["rent_in"] = (debt, self.tenant_id)
        elif tenant_row is not None:
            result["rent_in"] = (tenant_row.rent - tenant_row.rent_paid, self.tenant_id)
        owner_row = self.next_owner(today)
        owed = self.owner_debt(today)
        if owed > 0:
            result["rent_out"] = (owed, self.owner_id)
        elif owner_row is not None:
            result["rent_out"] = (owner_row.owner_rent - owner_row.owner_paid, self.owner_id)
        if self.deposit_missing:
            result["deposit_in"] = (self.deposit_missing, self.tenant_id)
        if self.money.deposit_held > 0:
            result["deposit_out"] = (self.money.deposit_held, self.tenant_id)
        if self.commission_left:
            result["commission"] = (self.commission_left, self.tenant_id)
        return result

    @property
    def title(self) -> str:
        return f"Ижара №{self.id} · {self.object}"


# ------------------------------------------------------------------ queries

_SELECT = """
SELECT r.*, t.name AS tenant_name, t.phone AS tenant_phone, o.name AS owner_name
FROM rent_contracts r
JOIN contacts t ON t.id = r.tenant_id
LEFT JOIN contacts o ON o.id = r.owner_id
"""


async def _attach_money(store: Store, contracts: Sequence[Contract]) -> None:
    if not contracts:
        return
    by_id = {contract.id: contract for contract in contracts}
    marks = ",".join("?" * len(by_id))
    rows = await store.all(
        f"""SELECT t.link_id, t.kind, c.code, COALESCE(c.in_pnl, 0) AS in_pnl,
                   SUM(COALESCE(t.link_amount, t.amount)) AS total
            FROM fin_tx t LEFT JOIN fin_categories c ON c.id = t.category_id
            WHERE t.link_type = ? AND t.link_id IN ({marks})
            GROUP BY t.link_id, t.kind, c.code, in_pnl""",
        (LINK, *by_id),
    )
    for row in rows:
        money = by_id[row["link_id"]].money
        total = row["total"] or 0
        code = row["code"]
        if code == "rent_in":
            money.rent_paid += total
        elif code == "rent_out":
            money.owner_paid += total
        elif code == "deposit_in":
            money.deposit_in += total
        elif code == "deposit_out":
            money.deposit_out += total
        elif code == "commission":
            money.commission_paid += total
        if row["in_pnl"]:
            if row["kind"] == "in":
                money.income += total
            elif row["kind"] == "out":
                money.expense += total


async def list_contracts(store: Store, *, status: str | None = None, contact_id: int | None = None,
                         query: str = "") -> list[Contract]:
    sql, params = _SELECT + " WHERE 1 = 1", []
    if status:
        sql += " AND r.status = ?"
        params.append(status)
    if contact_id:
        sql += " AND (r.tenant_id = ? OR r.owner_id = ?)"
        params += [contact_id, contact_id]
    if query:
        like = f"%{query}%"
        sql += " AND (r.object LIKE ? OR t.name LIKE ? OR o.name LIKE ? OR t.phone LIKE ? OR r.note LIKE ?)"
        params += [like] * 5
    rows = await store.all(sql + " ORDER BY r.status, r.start_day DESC, r.id DESC", params)
    contracts = [Contract.from_row(row) for row in rows]
    await _attach_money(store, contracts)
    return contracts


async def get_contract(store: Store, contract_id: int) -> Contract | None:
    row = await store.one(_SELECT + " WHERE r.id = ?", (contract_id,))
    if row is None:
        return None
    contract = Contract.from_row(row)
    await _attach_money(store, [contract])
    return contract


async def linked_count(store: Store, contract_id: int) -> int:
    return await store.scalar("SELECT COUNT(*) FROM fin_tx WHERE link_type = ? AND link_id = ?",
                              (LINK, contract_id), 0)


async def bot_properties(store: Store) -> list[tuple[int, str]]:
    """Places listed in the bot (if the bot's tables are in this database)."""
    if not await store.scalar("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'properties'"):
        return []
    rows = await store.all(
        "SELECT id, name, district FROM properties WHERE is_deleted = 0 ORDER BY sort_order, name"
    )
    return [(row["id"], f"{row['name']} · {row['district']}" if row["district"] else row["name"]) for row in rows]


@dataclass
class ContractInput:
    object: str
    property_id: int | None
    tenant_id: int
    owner_id: int | None
    currency: str
    rent: int
    owner_rent: int
    deposit: int
    commission: int
    start_day: date
    months: int
    note: str


async def save_contract(w: Writer, data: ContractInput, user_id: int | None, contract_id: int | None = None) -> int:
    values = (data.object, data.property_id, data.tenant_id, data.owner_id, data.currency, data.rent,
              data.owner_rent, data.deposit, data.commission, data.start_day.isoformat(), data.months, data.note)
    if contract_id is None:
        contract_id = await w.execute(
            "INSERT INTO rent_contracts (object, property_id, tenant_id, owner_id, currency, rent, owner_rent,"
            " deposit, commission, start_day, months, note, created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*values, user_id),
        )
        action = "create"
    else:
        await w.execute(
            "UPDATE rent_contracts SET object = ?, property_id = ?, tenant_id = ?, owner_id = ?, currency = ?,"
            " rent = ?, owner_rent = ?, deposit = ?, commission = ?, start_day = ?, months = ?, note = ?,"
            " updated_at = datetime('now') WHERE id = ?",
            (*values, contract_id),
        )
        action = "update"
    await w.audit(user_id, action, "rent", contract_id, data.object)
    return contract_id


async def set_status(w: Writer, contract: Contract, status: str, closed_day: date | None,
                     user_id: int | None) -> None:
    await w.execute(
        "UPDATE rent_contracts SET status = ?, closed_day = ?, updated_at = datetime('now') WHERE id = ?",
        (status, closed_day.isoformat() if closed_day else None, contract.id),
    )
    await w.audit(user_id, "close" if status == "closed" else "reopen", "rent", contract.id, contract.object)


def debts(contracts: Iterable[Contract], today: date) -> list[Debt]:
    found: list[Debt] = []
    for contract in contracts:
        url = f"/rent/{contract.id}"
        tenant_debt = contract.tenant_debt(today)
        if tenant_debt > 0:
            first = next((row.due for row in contract.schedule(today)
                          if row.counted and row.rent_paid < row.rent), None)
            found.append(Debt("in", contract.title, url, tenant_debt, contract.currency, contract.tenant_id,
                              contract.tenant_name, first))
        if contract.commission_left and contract.due_count(today):
            found.append(Debt("in", f"{contract.title} · комиссия", url, contract.commission_left,
                              contract.currency, contract.tenant_id, contract.tenant_name, contract.start_day))
        owner_debt = contract.owner_debt(today)
        if owner_debt > 0:
            first = next((row.due for row in contract.schedule(today)
                          if row.counted and row.owner_paid < row.owner_rent), None)
            found.append(Debt("out", contract.title, url, owner_debt, contract.currency, contract.owner_id,
                              contract.owner_name or "", first))
        if not contract.is_active and contract.money.deposit_held > 0:
            found.append(Debt("out", f"{contract.title} · депозит", url, contract.money.deposit_held,
                              contract.currency, contract.tenant_id, contract.tenant_name, contract.closed_day))
    return found
