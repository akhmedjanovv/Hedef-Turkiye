"""Airport transfers: each ride with its client, driver, price and the driver's cost.

Payments are ordinary money movements linked to the ride (``link_type = 'transfer'``): the
client's payment ('transfer_in') and the driver's pay ('transfer_out'). Orders made in the bot
can be taken over as rides with one click.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from web import money
from web.module import Debt
from web.store import Store, Writer

LINK = "transfer"
SCHEMA = """
CREATE TABLE IF NOT EXISTS transfer_jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    day           TEXT NOT NULL,
    time          TEXT NOT NULL DEFAULT '',
    route         TEXT NOT NULL,
    vehicle       TEXT NOT NULL DEFAULT '',
    passengers    INTEGER NOT NULL DEFAULT 1,
    flight        TEXT NOT NULL DEFAULT '',
    client_id     INTEGER REFERENCES contacts(id),
    driver_id     INTEGER REFERENCES contacts(id),
    currency      TEXT NOT NULL,
    price         INTEGER NOT NULL DEFAULT 0,
    driver_cost   INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'planned',
    bot_order_id  INTEGER UNIQUE,
    note          TEXT NOT NULL DEFAULT '',
    created_by    INTEGER REFERENCES web_users(id),
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_transfer_jobs_day ON transfer_jobs(day);
CREATE INDEX IF NOT EXISTS idx_transfer_jobs_client ON transfer_jobs(client_id);
CREATE INDEX IF NOT EXISTS idx_transfer_jobs_driver ON transfer_jobs(driver_id);
"""

STATUSES = {"planned": "Режада", "done": "Бажарилди", "cancelled": "Бекор қилинди"}
VEHICLES = {"sedan": "Седан", "minivan": "Минивэн", "minibus": "Микроавтобус", "other": "Бошқа"}
AIRPORTS = {"IST": "IST аэропорти", "SAW": "SAW аэропорти"}
# what the bot's CURRENCY setting may look like → currency code
_CURRENCY_SIGNS = {"$": "USD", "€": "EUR", "₺": "TRY", "TL": "TRY", "£": "GBP", "₽": "RUB", "СЎМ": "UZS",
                   "СУМ": "UZS", "SO'M": "UZS", "SUM": "UZS"}


@dataclass
class Paid:
    client: int = 0  # 'transfer_in', in the ride's currency
    driver: int = 0  # 'transfer_out'
    income: int = 0  # counted in profit
    expense: int = 0

    @property
    def profit(self) -> int:
        return self.income - self.expense


@dataclass
class Job:
    id: int
    day: date
    time: str
    route: str
    vehicle: str
    passengers: int
    flight: str
    client_id: int | None
    client_name: str | None
    client_phone: str | None
    driver_id: int | None
    driver_name: str | None
    currency: str
    price: int
    driver_cost: int
    status: str
    bot_order_id: int | None
    note: str
    created_at: str
    paid: Paid = field(default_factory=Paid)

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> Job:
        return cls(
            id=row["id"], day=date.fromisoformat(row["day"]), time=row["time"], route=row["route"],
            vehicle=row["vehicle"], passengers=row["passengers"], flight=row["flight"], client_id=row["client_id"],
            client_name=row["client_name"], client_phone=row["client_phone"], driver_id=row["driver_id"],
            driver_name=row["driver_name"], currency=row["currency"], price=row["price"],
            driver_cost=row["driver_cost"], status=row["status"], bot_order_id=row["bot_order_id"],
            note=row["note"], created_at=row["created_at"],
        )

    @property
    def title(self) -> str:
        return f"Трансфер №{self.id} · {self.day:%d.%m} · {self.route}"

    @property
    def client_left(self) -> int:
        return max(self.price - self.paid.client, 0)

    @property
    def driver_left(self) -> int:
        return max(self.driver_cost - self.paid.driver, 0)

    @property
    def expected_profit(self) -> int:
        return self.price - self.driver_cost

    def suggestions(self) -> dict[str, tuple[int, int | None]]:
        result: dict[str, tuple[int, int | None]] = {}
        if self.client_left:
            result["transfer_in"] = (self.client_left, self.client_id)
        if self.driver_left:
            result["transfer_out"] = (self.driver_left, self.driver_id)
        return result


_SELECT = """
SELECT j.*, c.name AS client_name, c.phone AS client_phone, d.name AS driver_name
FROM transfer_jobs j
LEFT JOIN contacts c ON c.id = j.client_id
LEFT JOIN contacts d ON d.id = j.driver_id
"""


async def _attach_paid(store: Store, jobs: Sequence[Job]) -> None:
    if not jobs:
        return
    by_id = {job.id: job for job in jobs}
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
        paid = by_id[row["link_id"]].paid
        total = row["total"] or 0
        if row["code"] == "transfer_in":
            paid.client += total
        elif row["code"] == "transfer_out":
            paid.driver += total
        if row["in_pnl"]:
            if row["kind"] == "in":
                paid.income += total
            elif row["kind"] == "out":
                paid.expense += total


async def list_jobs(store: Store, *, status: str | None = None, date_from: date | None = None,
                    date_to: date | None = None, contact_id: int | None = None, query: str = "",
                    newest_first: bool = False, limit: int = 1000) -> list[Job]:
    sql, params = _SELECT + " WHERE 1 = 1", []
    if status:
        sql += " AND j.status = ?"
        params.append(status)
    if date_from:
        sql += " AND j.day >= ?"
        params.append(date_from.isoformat())
    if date_to:
        sql += " AND j.day <= ?"
        params.append(date_to.isoformat())
    if contact_id:
        sql += " AND (j.client_id = ? OR j.driver_id = ?)"
        params += [contact_id, contact_id]
    if query:
        like = f"%{query}%"
        sql += " AND (j.route LIKE ? OR j.flight LIKE ? OR c.name LIKE ? OR d.name LIKE ? OR c.phone LIKE ?)"
        params += [like] * 5
    order = "DESC" if newest_first else "ASC"
    sql += f" ORDER BY j.day {order}, j.time {order}, j.id {order} LIMIT ?"
    jobs = [Job.from_row(row) for row in await store.all(sql, (*params, limit))]
    await _attach_paid(store, jobs)
    return jobs


async def get_job(store: Store, job_id: int) -> Job | None:
    row = await store.one(_SELECT + " WHERE j.id = ?", (job_id,))
    if row is None:
        return None
    job = Job.from_row(row)
    await _attach_paid(store, [job])
    return job


async def linked_count(store: Store, job_id: int) -> int:
    return await store.scalar("SELECT COUNT(*) FROM fin_tx WHERE link_type = ? AND link_id = ?", (LINK, job_id), 0)


@dataclass
class JobInput:
    day: date
    time: str
    route: str
    vehicle: str
    passengers: int
    flight: str
    client_id: int | None
    driver_id: int | None
    currency: str
    price: int
    driver_cost: int
    status: str
    note: str
    bot_order_id: int | None = None


async def save_job(w: Writer, data: JobInput, user_id: int | None, job_id: int | None = None) -> int:
    values = (data.day.isoformat(), data.time, data.route, data.vehicle, data.passengers, data.flight,
              data.client_id, data.driver_id, data.currency, data.price, data.driver_cost, data.status, data.note)
    if job_id is None:
        job_id = await w.execute(
            "INSERT INTO transfer_jobs (day, time, route, vehicle, passengers, flight, client_id, driver_id,"
            " currency, price, driver_cost, status, note, bot_order_id, created_by)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (*values, data.bot_order_id, user_id),
        )
        action = "create"
    else:
        await w.execute(
            "UPDATE transfer_jobs SET day = ?, time = ?, route = ?, vehicle = ?, passengers = ?, flight = ?,"
            " client_id = ?, driver_id = ?, currency = ?, price = ?, driver_cost = ?, status = ?, note = ?,"
            " updated_at = datetime('now') WHERE id = ?",
            (*values, job_id),
        )
        action = "update"
    await w.audit(user_id, action, "transfer", job_id, f"{data.day:%d.%m.%Y} {data.route}")
    return job_id


async def set_status(w: Writer, job: Job, status: str, user_id: int | None) -> None:
    await w.execute("UPDATE transfer_jobs SET status = ?, updated_at = datetime('now') WHERE id = ?",
                    (status, job.id))
    await w.audit(user_id, f"status:{status}", "transfer", job.id, job.title)


def debts(jobs: Iterable[Job]) -> list[Debt]:
    found: list[Debt] = []
    for job in jobs:
        if job.status != "done":
            continue
        url = f"/transfers/{job.id}"
        if job.client_left:
            found.append(Debt("in", job.title, url, job.client_left, job.currency, job.client_id,
                              job.client_name or "", job.day))
        if job.driver_left:
            found.append(Debt("out", job.title, url, job.driver_left, job.currency, job.driver_id,
                              job.driver_name or "", job.day))
    return found


# ------------------------------------------------------------- bot orders


@dataclass
class BotOrder:
    id: int
    user_id: int
    username: str
    direction: str
    airport: str | None
    vehicle: str
    day: date
    time: str
    flight: str
    passengers: int
    address: str
    price: float | None
    contact_name: str
    phone: str
    comment: str
    status: str

    @property
    def route(self) -> str:
        airport = self.airport or ""
        address = self.address or "—"
        if self.direction == "arrival":
            return f"{airport} → {address}"
        if self.direction == "departure":
            return f"{address} → {airport}"
        return address


async def bot_orders(store: Store) -> list[BotOrder]:
    """Transfer orders from the bot that haven't been taken over yet (newest rides last)."""
    if not await store.scalar("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'transfers'"):
        return []
    rows = await store.all(
        """SELECT tr.*, u.username FROM transfers tr LEFT JOIN users u ON u.id = tr.user_id
           WHERE tr.status IN ('pending', 'confirmed', 'completed')
             AND NOT EXISTS (SELECT 1 FROM transfer_jobs j WHERE j.bot_order_id = tr.id)
           ORDER BY tr.ride_date, tr.ride_time, tr.id"""
    )
    return [
        BotOrder(
            id=row["id"], user_id=row["user_id"], username=row["username"] or "", direction=row["direction"],
            airport=row["airport"], vehicle=row["vehicle"], day=date.fromisoformat(row["ride_date"]),
            time=row["ride_time"] or "", flight=row["flight"] or "", passengers=row["passengers"],
            address=row["address"] or "", price=row["price"], contact_name=row["contact_name"] or "",
            phone=row["phone"] or "", comment=row["comment"] or "", status=row["status"],
        )
        for row in rows
    ]


def currency_code(sign: str, default: str) -> str:
    """The bot's CURRENCY setting ('$', '₺', 'USD') as a currency code."""
    text = (sign or "").strip().upper()
    if money.is_currency_code(text):
        return text
    return _CURRENCY_SIGNS.get(text, default)


async def client_for_order(w: Writer, order: BotOrder, user_id: int | None) -> int:
    """The contact of the person who ordered in the bot: found by Telegram ID, or created."""
    row = await w.one("SELECT id FROM contacts WHERE tg_user_id = ? ORDER BY is_archived, id LIMIT 1",
                      (order.user_id,))
    if row is not None:
        return row["id"]
    contact_id = await w.execute(
        "INSERT INTO contacts (kind, name, phone, telegram, tg_user_id, note) VALUES ('client', ?, ?, ?, ?, ?)",
        (order.contact_name or f"Telegram {order.user_id}", order.phone, order.username, order.user_id,
         "Ботдан"),
    )
    await w.audit(user_id, "create", "contact", contact_id, order.contact_name)
    return contact_id

