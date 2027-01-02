"""Cash desks, categories, contacts and money movements — the money core every section uses.

Every movement is one row of ``fin_tx``: income ('in'), expense ('out') or one leg of a
transfer between cash desks ('move_out' + 'move_in', joined by ``pair_id``). Amounts are kept
in the cash desk's currency and, for totals, in the base currency at the rate of that day.
A movement may belong to a document of another section (``link_type`` + ``link_id``, e.g. a
rent contract); ``link_amount`` is then the same money in the document's currency.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from web import money
from web.store import Store, Writer, db_time, utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS fin_currencies (
    code        TEXT PRIMARY KEY,
    rate        REAL,
    updated_at  TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS fin_accounts (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT NOT NULL,
    currency         TEXT NOT NULL,
    kind             TEXT NOT NULL DEFAULT 'cash',
    opening_balance  INTEGER NOT NULL DEFAULT 0,
    is_archived      INTEGER NOT NULL DEFAULT 0,
    sort_order       INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS fin_categories (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    direction    TEXT NOT NULL,
    name         TEXT NOT NULL,
    code         TEXT UNIQUE,
    in_pnl       INTEGER NOT NULL DEFAULT 1,
    is_archived  INTEGER NOT NULL DEFAULT 0,
    sort_order   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS contacts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    kind         TEXT NOT NULL DEFAULT 'client',
    name         TEXT NOT NULL,
    phone        TEXT NOT NULL DEFAULT '',
    telegram     TEXT NOT NULL DEFAULT '',
    note         TEXT NOT NULL DEFAULT '',
    tg_user_id   INTEGER,
    is_archived  INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_contacts_tg ON contacts(tg_user_id);

CREATE TABLE IF NOT EXISTS fin_tx (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    day          TEXT NOT NULL,
    kind         TEXT NOT NULL,
    account_id   INTEGER NOT NULL REFERENCES fin_accounts(id),
    amount       INTEGER NOT NULL,
    currency     TEXT NOT NULL,
    rate         REAL NOT NULL,
    amount_base  INTEGER NOT NULL,
    category_id  INTEGER REFERENCES fin_categories(id),
    contact_id   INTEGER REFERENCES contacts(id),
    link_type    TEXT,
    link_id      INTEGER,
    link_amount  INTEGER,
    pair_id      INTEGER,
    note         TEXT NOT NULL DEFAULT '',
    spent_by     INTEGER REFERENCES web_users(id),
    created_by   INTEGER REFERENCES web_users(id),
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_by   INTEGER REFERENCES web_users(id),
    updated_at   TEXT
);
CREATE INDEX IF NOT EXISTS idx_fin_tx_day ON fin_tx(day);
CREATE INDEX IF NOT EXISTS idx_fin_tx_account ON fin_tx(account_id);
CREATE INDEX IF NOT EXISTS idx_fin_tx_contact ON fin_tx(contact_id);
CREATE INDEX IF NOT EXISTS idx_fin_tx_link ON fin_tx(link_type, link_id);
"""

BASE_KEY = "base_currency"
INCOMING = ("in", "move_in")
ACCOUNT_KINDS = {"cash": "Нақд пул", "card": "Карта", "bank": "Банк ҳисоби"}
CONTACT_KINDS = {
    "client": "Мижоз", "owner": "Уй эгаси", "driver": "Ҳайдовчи", "partner": "Ҳамкор", "staff": "Ходим",
    "other": "Бошқа",
}
TX_KINDS = {"in": "Кирим", "out": "Чиқим", "move_out": "Ўтказма", "move_in": "Ўтказма"}
DEFAULT_CURRENCIES = ("USD", "EUR", "TRY", "UZS")
# code, direction, name, counted in profit (deposits are not: they are returned)
DEFAULT_CATEGORIES = (
    ("rent_in", "in", "Ижара тўлови (мижоздан)", 1),
    ("hostel_in", "in", "Ҳостел тўлови", 1),
    ("commission", "in", "Комиссия ва хизмат ҳақи", 1),
    ("transfer_in", "in", "Трансфер тўлови", 1),
    ("deposit_in", "in", "Депозит олинди", 0),
    ("other_in", "in", "Бошқа кирим", 1),
    ("rent_out", "out", "Уй эгасига ижара", 1),
    ("transfer_out", "out", "Ҳайдовчига тўлов", 1),
    ("utilities", "out", "Коммунал тўловлар", 1),
    ("repair", "out", "Таъмир ва жиҳозлар", 1),
    ("salary", "out", "Маош", 1),
    ("ads", "out", "Реклама", 1),
    ("office", "out", "Офис харажатлари", 1),
    ("transport", "out", "Транспорт ва ёқилғи", 1),
    ("deposit_out", "out", "Депозит қайтарилди", 0),
    ("other_out", "out", "Бошқа чиқим", 1),
)


async def seed(store: Store) -> None:
    """Base currency, the usual currencies and categories. Existing data is never changed."""
    async with store.write() as w:
        await w.execute("INSERT OR IGNORE INTO web_settings (key, value) VALUES (?, 'USD')", (BASE_KEY,))
        base = (await w.one("SELECT value FROM web_settings WHERE key = ?", (BASE_KEY,)))["value"]
        if await w.one("SELECT 1 FROM fin_currencies") is None:
            for order, code in enumerate(DEFAULT_CURRENCIES):
                await w.execute("INSERT INTO fin_currencies (code, sort_order) VALUES (?, ?)", (code, order))
        await w.execute("INSERT OR IGNORE INTO fin_currencies (code, sort_order) VALUES (?, -1)", (base,))
        await w.execute("UPDATE fin_currencies SET rate = 1, updated_at = COALESCE(updated_at, ?) WHERE code = ?",
                        (db_time(utc_now()), base))
        # «Ким чиқим қилди» came later: older databases get the column (their rows stay as they are).
        if "spent_by" not in {row["name"] for row in await w.all("PRAGMA table_info(fin_tx)")}:
            await w.execute("ALTER TABLE fin_tx ADD COLUMN spent_by INTEGER REFERENCES web_users(id)")
        for order, (code, direction, name, in_pnl) in enumerate(DEFAULT_CATEGORIES):
            await w.execute(
                "INSERT OR IGNORE INTO fin_categories (code, direction, name, in_pnl, sort_order)"
                " VALUES (?, ?, ?, ?, ?)",
                (code, direction, name, in_pnl, order),
            )


# ------------------------------------------------------------------ models


@dataclass
class Account:
    id: int
    name: str
    currency: str
    kind: str
    opening_balance: int
    is_archived: bool
    sort_order: int
    balance: int = 0
    tx_count: int = 0

    @property
    def label(self) -> str:
        return f"{self.name} · {self.currency}"

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Account:
        keys = row.keys()
        return cls(
            id=row["id"], name=row["name"], currency=row["currency"], kind=row["kind"],
            opening_balance=row["opening_balance"], is_archived=bool(row["is_archived"]),
            sort_order=row["sort_order"],
            balance=row["balance"] if "balance" in keys else row["opening_balance"],
            tx_count=row["tx_count"] if "tx_count" in keys else 0,
        )


@dataclass
class Category:
    id: int
    direction: str
    name: str
    code: str | None
    in_pnl: bool
    is_archived: bool
    sort_order: int

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Category:
        return cls(
            id=row["id"], direction=row["direction"], name=row["name"], code=row["code"],
            in_pnl=bool(row["in_pnl"]), is_archived=bool(row["is_archived"]), sort_order=row["sort_order"],
        )


@dataclass
class Contact:
    id: int
    kind: str
    name: str
    phone: str
    telegram: str
    note: str
    tg_user_id: int | None
    is_archived: bool
    created_at: str

    @property
    def label(self) -> str:
        return f"{self.name} · {self.phone}" if self.phone else self.name

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Contact:
        return cls(
            id=row["id"], kind=row["kind"], name=row["name"], phone=row["phone"], telegram=row["telegram"],
            note=row["note"], tg_user_id=row["tg_user_id"], is_archived=bool(row["is_archived"]),
            created_at=row["created_at"],
        )


@dataclass
class Tx:
    id: int
    day: date
    kind: str
    account_id: int
    account_name: str
    amount: int
    currency: str
    rate: Decimal
    amount_base: int
    category_id: int | None
    category_name: str | None
    category_code: str | None
    in_pnl: bool
    contact_id: int | None
    contact_name: str | None
    link_type: str | None
    link_id: int | None
    link_amount: int | None
    pair_id: int | None
    note: str
    author: str | None
    created_at: str
    updated_at: str | None
    editor: str | None = None
    pair_account_name: str | None = None
    spent_by: int | None = None  # who made the expense (a platform user)
    spender: str | None = None

    @property
    def is_move(self) -> bool:
        return self.kind in ("move_in", "move_out")

    @property
    def link_raw(self) -> str:
        return f"{self.link_type}:{self.link_id}" if self.link_type and self.link_id else ""

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Tx:
        return cls(
            id=row["id"], day=date.fromisoformat(row["day"]), kind=row["kind"], account_id=row["account_id"],
            account_name=row["account_name"], amount=row["amount"], currency=row["currency"],
            rate=money.as_rate(row["rate"]) or Decimal(1), amount_base=row["amount_base"],
            category_id=row["category_id"], category_name=row["category_name"],
            category_code=row["category_code"], in_pnl=bool(row["in_pnl"]), contact_id=row["contact_id"],
            contact_name=row["contact_name"], link_type=row["link_type"], link_id=row["link_id"],
            link_amount=row["link_amount"], pair_id=row["pair_id"], note=row["note"], author=row["author"],
            created_at=row["created_at"], updated_at=row["updated_at"], editor=row["editor"],
            pair_account_name=row["pair_account_name"], spent_by=row["spent_by"], spender=row["spender"],
        )


# --------------------------------------------------------------- currencies


async def base_currency(store: Store) -> str:
    return await store.get_setting(BASE_KEY, "USD")


async def get_rates(store: Store) -> dict[str, Decimal | None]:
    """Currency code → units per one unit of the base currency (None while unknown)."""
    rows = await store.all("SELECT code, rate FROM fin_currencies ORDER BY sort_order, code")
    return {row["code"]: money.as_rate(row["rate"]) for row in rows}


async def currency_rows(store: Store) -> list[Mapping[str, Any]]:
    return await store.all("SELECT code, rate, updated_at FROM fin_currencies ORDER BY sort_order, code")


def to_base(minor: int, currency: str, rates: Mapping[str, Decimal | None]) -> int | None:
    rate = rates.get(currency)
    return money.to_base(minor, rate) if rate else None


def convert(minor: int, source: str, target: str, rates: Mapping[str, Decimal | None]) -> int | None:
    if source == target:
        return minor
    rate_from, rate_to = rates.get(source), rates.get(target)
    if not rate_from or not rate_to:
        return None
    return money.convert(minor, rate_from, rate_to)


# ---------------------------------------------------------------- accounts

_ACCOUNT_SELECT = """
SELECT a.*,
       a.opening_balance + COALESCE((SELECT SUM(CASE WHEN t.kind IN ('in', 'move_in') THEN t.amount
                                                      ELSE -t.amount END)
                                     FROM fin_tx t WHERE t.account_id = a.id), 0) AS balance,
       (SELECT COUNT(*) FROM fin_tx t WHERE t.account_id = a.id) AS tx_count
FROM fin_accounts a
"""


async def list_accounts(store: Store, *, include_archived: bool = False) -> list[Account]:
    where = "" if include_archived else "WHERE a.is_archived = 0"
    rows = await store.all(f"{_ACCOUNT_SELECT} {where} ORDER BY a.is_archived, a.sort_order, a.id")
    return [Account.from_row(row) for row in rows]


async def get_account(store: Store, account_id: int | None) -> Account | None:
    if not account_id:
        return None
    row = await store.one(f"{_ACCOUNT_SELECT} WHERE a.id = ?", (account_id,))
    return Account.from_row(row) if row else None


# -------------------------------------------------------------- categories


async def list_categories(store: Store, direction: str | None = None, *,
                          include_archived: bool = False) -> list[Category]:
    sql = "SELECT * FROM fin_categories WHERE 1 = 1"
    params: list[Any] = []
    if direction:
        sql += " AND direction = ?"
        params.append(direction)
    if not include_archived:
        sql += " AND is_archived = 0"
    rows = await store.all(sql + " ORDER BY direction, is_archived, sort_order, id", params)
    return [Category.from_row(row) for row in rows]


async def get_category(store: Store, category_id: int | None) -> Category | None:
    if not category_id:
        return None
    row = await store.one("SELECT * FROM fin_categories WHERE id = ?", (category_id,))
    return Category.from_row(row) if row else None


async def category_by_code(store: Store, code: str) -> Category | None:
    row = await store.one("SELECT * FROM fin_categories WHERE code = ?", (code,))
    return Category.from_row(row) if row else None


# ---------------------------------------------------------------- contacts


async def list_contacts(store: Store, *, kind: str | None = None, query: str = "",
                        include_archived: bool = False, limit: int = 1000) -> list[Contact]:
    sql = "SELECT * FROM contacts WHERE 1 = 1"
    params: list[Any] = []
    if kind:
        sql += " AND kind = ?"
        params.append(kind)
    if not include_archived:
        sql += " AND is_archived = 0"
    if query:
        sql += " AND (name LIKE ? OR phone LIKE ? OR telegram LIKE ? OR note LIKE ?)"
        like = f"%{query}%"
        params += [like, like, like, like]
    rows = await store.all(sql + " ORDER BY is_archived, name COLLATE NOCASE LIMIT ?", (*params, limit))
    return [Contact.from_row(row) for row in rows]


async def get_contact(store: Store, contact_id: int | None) -> Contact | None:
    if not contact_id:
        return None
    row = await store.one("SELECT * FROM contacts WHERE id = ?", (contact_id,))
    return Contact.from_row(row) if row else None


@dataclass
class ContactChoice:
    """A contact picked in a form: an existing one, a new one to create, or nobody."""

    contact_id: int | None = None
    new_name: str = ""
    new_phone: str = ""
    kind: str = "client"

    @property
    def empty(self) -> bool:
        return not self.contact_id and not self.new_name

    async def resolve(self, w: Writer, user_id: int | None) -> int | None:
        if self.contact_id or not self.new_name:
            return self.contact_id
        self.contact_id = await w.execute(
            "INSERT INTO contacts (kind, name, phone) VALUES (?, ?, ?)", (self.kind, self.new_name, self.new_phone)
        )
        await w.audit(user_id, "create", "contact", self.contact_id, self.new_name)
        return self.contact_id


# ------------------------------------------------------------ transactions

TX_SELECT = """
SELECT t.*, a.name AS account_name, c.name AS category_name, c.code AS category_code,
       COALESCE(c.in_pnl, 0) AS in_pnl, k.name AS contact_name, u.name AS author, e.name AS editor,
       pa.name AS pair_account_name, COALESCE(NULLIF(s.name, ''), 'ID ' || s.telegram_id) AS spender
FROM fin_tx t
JOIN fin_accounts a ON a.id = t.account_id
LEFT JOIN fin_categories c ON c.id = t.category_id
LEFT JOIN contacts k ON k.id = t.contact_id
LEFT JOIN web_users u ON u.id = t.created_by
LEFT JOIN web_users e ON e.id = t.updated_by
LEFT JOIN web_users s ON s.id = t.spent_by
LEFT JOIN fin_tx p ON p.id = t.pair_id
LEFT JOIN fin_accounts pa ON pa.id = p.account_id
"""


@dataclass
class TxFilter:
    date_from: date | None = None
    date_to: date | None = None
    account_id: int | None = None
    category_id: int | None = None
    contact_id: int | None = None
    spent_by: int | None = None
    kind: str = ""  # '', 'in', 'out', 'move'
    query: str = ""
    link_type: str | None = None
    link_ids: Sequence[int] = field(default_factory=tuple)

    def where(self) -> tuple[str, list[Any]]:
        parts: list[str] = []
        params: list[Any] = []
        if self.date_from:
            parts.append("t.day >= ?")
            params.append(self.date_from.isoformat())
        if self.date_to:
            parts.append("t.day <= ?")
            params.append(self.date_to.isoformat())
        if self.account_id:
            parts.append("t.account_id = ?")
            params.append(self.account_id)
        if self.category_id:
            parts.append("t.category_id = ?")
            params.append(self.category_id)
        if self.contact_id:
            parts.append("t.contact_id = ?")
            params.append(self.contact_id)
        if self.spent_by:
            parts.append("t.spent_by = ?")
            params.append(self.spent_by)
        if self.kind in ("in", "out"):
            parts.append("t.kind = ?")
            params.append(self.kind)
        elif self.kind == "move":
            parts.append("t.kind IN ('move_in', 'move_out')")
        if self.query:
            parts.append("(t.note LIKE ? OR k.name LIKE ? OR c.name LIKE ?)")
            like = f"%{self.query}%"
            params += [like, like, like]
        if self.link_type:
            parts.append("t.link_type = ?")
            params.append(self.link_type)
            if self.link_ids:
                parts.append(f"t.link_id IN ({','.join('?' * len(self.link_ids))})")
                params += list(self.link_ids)
        return (" WHERE " + " AND ".join(parts)) if parts else "", params


@dataclass
class TxTotals:
    count: int = 0
    income: int = 0  # base currency, counted in profit
    expense: int = 0
    other_in: int = 0  # deposits and the like: money that came in but isn't profit
    other_out: int = 0

    @property
    def profit(self) -> int:
        return self.income - self.expense


async def find_tx(store: Store, flt: TxFilter, *, limit: int = 50, offset: int = 0) -> list[Tx]:
    where, params = flt.where()
    rows = await store.all(f"{TX_SELECT}{where} ORDER BY t.day DESC, t.id DESC LIMIT ? OFFSET ?",
                           (*params, limit, offset))
    return [Tx.from_row(row) for row in rows]


async def tx_totals(store: Store, flt: TxFilter) -> TxTotals:
    where, params = flt.where()
    rows = await store.all(
        f"""SELECT t.kind, COALESCE(c.in_pnl, 0) AS in_pnl, COUNT(*) AS n, SUM(t.amount_base) AS total
            FROM fin_tx t LEFT JOIN fin_categories c ON c.id = t.category_id
            LEFT JOIN contacts k ON k.id = t.contact_id {where} GROUP BY t.kind, in_pnl""",
        params,
    )
    totals = TxTotals()
    for row in rows:
        totals.count += row["n"]
        if row["kind"] == "in":
            if row["in_pnl"]:
                totals.income += row["total"]
            else:
                totals.other_in += row["total"]
        elif row["kind"] == "out":
            if row["in_pnl"]:
                totals.expense += row["total"]
            else:
                totals.other_out += row["total"]
    return totals


async def get_tx(store: Store, tx_id: int) -> Tx | None:
    row = await store.one(f"{TX_SELECT} WHERE t.id = ?", (tx_id,))
    return Tx.from_row(row) if row else None


async def linked_tx(store: Store, link_type: str, link_ids: Iterable[int]) -> dict[int, list[Tx]]:
    """Movements that belong to documents of one kind, grouped by document id."""
    ids = sorted(set(link_ids))
    result: dict[int, list[Tx]] = {link_id: [] for link_id in ids}
    if not ids:
        return result
    for tx in await find_tx(store, TxFilter(link_type=link_type, link_ids=ids), limit=100_000):
        result.setdefault(tx.link_id or 0, []).append(tx)
    return result


@dataclass
class TxInput:
    day: date
    kind: str  # 'in' or 'out'
    account: Account
    amount: int
    rate: Decimal
    category_id: int
    contact: ContactChoice
    note: str = ""
    link_type: str | None = None
    link_id: int | None = None
    link_amount: int | None = None
    spent_by: int | None = None  # expenses: who made it


async def save_tx(w: Writer, data: TxInput, user_id: int | None, tx_id: int | None = None) -> int:
    contact_id = await data.contact.resolve(w, user_id)
    values = (
        data.day.isoformat(), data.kind, data.account.id, data.amount, data.account.currency, float(data.rate),
        money.to_base(data.amount, data.rate), data.category_id, contact_id, data.link_type, data.link_id,
        data.link_amount, data.note, data.spent_by if data.kind == "out" else None,
    )
    if tx_id is None:
        tx_id = await w.execute(
            "INSERT INTO fin_tx (day, kind, account_id, amount, currency, rate, amount_base, category_id,"
            " contact_id, link_type, link_id, link_amount, note, spent_by, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*values, user_id),
        )
        action = "create"
    else:
        await w.execute(
            "UPDATE fin_tx SET day = ?, kind = ?, account_id = ?, amount = ?, currency = ?, rate = ?,"
            " amount_base = ?, category_id = ?, contact_id = ?, link_type = ?, link_id = ?, link_amount = ?,"
            " note = ?, spent_by = ?, updated_by = ?, updated_at = datetime('now') WHERE id = ?",
            (*values, user_id, tx_id),
        )
        action = "update"
    summary = f"{TX_KINDS[data.kind]} {money.fmt_amount(data.amount, data.account.currency)} · {data.account.name}"
    await w.audit(user_id, action, "tx", tx_id, summary)
    return tx_id


@dataclass
class MoveInput:
    day: date
    source: Account
    amount_from: int
    rate_from: Decimal
    target: Account
    amount_to: int
    rate_to: Decimal
    note: str = ""


async def save_move(w: Writer, data: MoveInput, user_id: int | None,
                    legs: tuple[int, int] | None = None) -> tuple[int, int]:
    """Money from one cash desk to another (also currency exchange): two rows joined by pair_id."""
    out_values = (data.day.isoformat(), data.source.id, data.amount_from, data.source.currency,
                  float(data.rate_from), money.to_base(data.amount_from, data.rate_from), data.note)
    in_values = (data.day.isoformat(), data.target.id, data.amount_to, data.target.currency,
                 float(data.rate_to), money.to_base(data.amount_to, data.rate_to), data.note)
    if legs is None:
        insert = (
            "INSERT INTO fin_tx (day, kind, account_id, amount, currency, rate, amount_base, note, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
        )
        out_id = await w.execute(insert, (out_values[0], "move_out", *out_values[1:], user_id))
        in_id = await w.execute(insert, (in_values[0], "move_in", *in_values[1:], user_id))
        await w.execute("UPDATE fin_tx SET pair_id = ? WHERE id = ?", (in_id, out_id))
        await w.execute("UPDATE fin_tx SET pair_id = ? WHERE id = ?", (out_id, in_id))
        action = "create"
    else:
        out_id, in_id = legs
        update = (
            "UPDATE fin_tx SET day = ?, account_id = ?, amount = ?, currency = ?, rate = ?, amount_base = ?,"
            " note = ?, updated_by = ?, updated_at = datetime('now') WHERE id = ?"
        )
        await w.execute(update, (*out_values, user_id, out_id))
        await w.execute(update, (*in_values, user_id, in_id))
        action = "update"
    summary = (f"Ўтказма {money.fmt_amount(data.amount_from, data.source.currency)} {data.source.name} → "
               f"{money.fmt_amount(data.amount_to, data.target.currency)} {data.target.name}")
    await w.audit(user_id, action, "move", out_id, summary)
    return out_id, in_id


async def delete_tx(w: Writer, tx: Tx, user_id: int | None) -> None:
    ids = [tx.id] + ([tx.pair_id] if tx.pair_id else [])
    for tx_id in ids:
        await w.execute("DELETE FROM fin_tx WHERE id = ?", (tx_id,))
    summary = f"{TX_KINDS[tx.kind]} {money.fmt_amount(tx.amount, tx.currency)} · {tx.account_name} · {tx.day}"
    await w.audit(user_id, "delete", "tx", tx.id, summary)


@dataclass
class Person:
    id: int
    name: str


async def list_people(store: Store, *, include: Iterable[int | None] = ()) -> list[Person]:
    """Who can be named as having made an expense: everyone who uses the platform, admins first,
    plus whoever is already named on the expense being edited (even if switched off since)."""
    extra = sorted({person_id for person_id in include if person_id})
    also = f" OR id IN ({','.join('?' * len(extra))})" if extra else ""
    rows = await store.all(
        "SELECT id, COALESCE(NULLIF(name, ''), 'ID ' || telegram_id) AS name FROM web_users"
        f" WHERE is_active = 1{also} ORDER BY is_active DESC, role, name COLLATE NOCASE, id",
        extra,
    )
    return [Person(row["id"], row["name"]) for row in rows]


@dataclass
class PersonSpending:
    person_id: int | None  # None: expenses from before «Ким чиқим қилди» (nobody named)
    name: str
    total: int  # base currency
    count: int
    share: float = 0.0


async def spending_by_person(store: Store, start: date | None, end: date | None) -> list[PersonSpending]:
    """Expenses counted in profit, per person who made them, biggest first."""
    parts, params = ["t.kind = 'out'", "COALESCE(c.in_pnl, 1) = 1"], []
    if start:
        parts.append("t.day >= ?")
        params.append(start.isoformat())
    if end:
        parts.append("t.day <= ?")
        params.append(end.isoformat())
    rows = await store.all(
        f"""SELECT t.spent_by, COALESCE(NULLIF(u.name, ''), 'ID ' || u.telegram_id) AS name,
                   SUM(t.amount_base) AS total, COUNT(*) AS n
            FROM fin_tx t LEFT JOIN fin_categories c ON c.id = t.category_id
            LEFT JOIN web_users u ON u.id = t.spent_by
            WHERE {' AND '.join(parts)} GROUP BY t.spent_by ORDER BY total DESC""",
        params,
    )
    result = [PersonSpending(row["spent_by"], row["name"] or "", row["total"] or 0, row["n"]) for row in rows]
    biggest = max((row.total for row in result), default=0)
    for row in result:
        row.share = round(row.total / biggest * 100, 1) if biggest > 0 else 0
    return result


async def profit_totals(store: Store, start: date, end: date) -> tuple[int, int]:
    """Income and expenses counted in profit, in the base currency, for start ≤ day ≤ end."""
    rows = await store.all(
        "SELECT t.kind, SUM(t.amount_base) AS total FROM fin_tx t JOIN fin_categories c ON c.id = t.category_id"
        " WHERE t.kind IN ('in', 'out') AND c.in_pnl = 1 AND t.day >= ? AND t.day <= ? GROUP BY t.kind",
        (start.isoformat(), end.isoformat()),
    )
    totals = {row["kind"]: row["total"] or 0 for row in rows}
    return totals.get("in", 0), totals.get("out", 0)
