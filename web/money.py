"""Money: amounts are stored as whole numbers of hundredths (cents, kuruş, tiyin).

Exchange rates say how many units of a currency make one unit of the base currency
(base USD: TRY 34.5 means 1 USD = 34.5 TRY). Amounts in different currencies are added up
after converting them to the base currency.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

SYMBOLS = {"USD": "$", "EUR": "€", "TRY": "₺", "UZS": "сўм", "RUB": "₽", "GBP": "£", "KZT": "₸"}
MAX_MINOR = 10**14  # one trillion units — anything bigger is a typo
NBSP = " "
THIN = " "  # thousands separator that never breaks a number across lines

_JUNK = re.compile(r"[\s  '’]|[$€₺£₽₸]|сўм|сум|so[ʻ'‘`’]?m", re.IGNORECASE)
_CURRENCY_CODE = re.compile(r"^[A-Z]{3}$")


def is_currency_code(code: str) -> bool:
    return bool(_CURRENCY_CODE.fullmatch(code or ""))


def symbol(currency: str) -> str:
    return SYMBOLS.get(currency, currency)


def parse_amount(raw: object) -> int | None:
    """'1 250,50' / '1250.5' / '1.250' / '12,500,000' → hundredths; None if it isn't an amount.

    A single separator followed by exactly three digits groups thousands (1,250 = 1250);
    otherwise the last separator marks the decimals (12,5 = 12.50).
    """
    text = _JUNK.sub("", str(raw or "")).lstrip("+")
    if not text or not re.fullmatch(r"\d[\d.,]*", text) or text[-1] in ".,":
        return None
    separators = [i for i, char in enumerate(text) if char in ".,"]
    if not separators:
        whole, cents = text, ""
    else:
        last = separators[-1]
        tail = text[last + 1:]
        one_kind = len({text[i] for i in separators}) == 1
        if one_kind and len(tail) == 3:
            if text.split(text[last])[0] == "0":
                return None  # 0,125 is not an amount of money
            whole, cents = re.sub(r"[.,]", "", text), ""
        else:
            if len(tail) > 2:
                return None
            whole, cents = re.sub(r"[.,]", "", text[:last]), tail
    value = int(whole or "0") * 100 + int((cents + "00")[:2])
    return value if 0 < value <= MAX_MINOR else None


def parse_rate(raw: object) -> Decimal | None:
    """'34,5' / '12 850.25' / '0.92' → Decimal; spaces may group thousands."""
    text = re.sub(r"[\s  ']", "", str(raw or "")).replace(",", ".")
    if not re.fullmatch(r"\d+(\.\d+)?", text):
        return None
    try:
        rate = Decimal(text)
    except InvalidOperation:
        return None
    if not Decimal("0.000001") <= rate <= Decimal(1_000_000_000):
        return None
    return rate.quantize(Decimal("0.000001")).normalize()


def as_rate(value: object) -> Decimal | None:
    """A rate read from the database (REAL) as an exact Decimal."""
    if value is None:
        return None
    rate = Decimal(str(value))
    return rate if rate > 0 else None


def _round(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def to_base(minor: int, rate: Decimal) -> int:
    """An amount in a currency → the same value in the base currency."""
    return _round(Decimal(minor) / rate)


def from_base(minor_base: int, rate: Decimal) -> int:
    return _round(Decimal(minor_base) * rate)


def convert(minor: int, rate_from: Decimal, rate_to: Decimal) -> int:
    """Between two currencies through the base: 1000 TRY at 34.5 → USD at 1 = 28.99."""
    return _round(Decimal(minor) * rate_to / rate_from)


def fmt_amount(minor: int | None, currency: str | None = None, *, signed: bool = False) -> str:
    """12345678 → '123 456,78 $'. Cents are shown only when there are any."""
    if minor is None:
        return "—"
    sign = "−" if minor < 0 else ("+" if signed and minor > 0 else "")
    whole, cents = divmod(abs(minor), 100)
    text = f"{whole:,}".replace(",", THIN)
    if cents:
        text += f",{cents:02d}"
    text = sign + text
    if currency:
        text += NBSP + symbol(currency)
    return text


def plain_amount(minor: int) -> str:
    """For CSV files: 1234.5 → '1234,50' (Excel in Uzbek, Russian and Turkish uses a comma)."""
    sign = "-" if minor < 0 else ""
    whole, cents = divmod(abs(minor), 100)
    return f"{sign}{whole},{cents:02d}"


def amount_input(minor: int | None) -> str:
    """The value to put back into a form field: 1250.5 → '1250,50', 1250 → '1250'."""
    if not minor:
        return ""
    whole, cents = divmod(minor, 100)
    return f"{whole},{cents:02d}" if cents else str(whole)


def rate_input(rate: Decimal | None) -> str:
    if rate is None:
        return ""
    text = format(rate.normalize(), "f")
    return text.replace(".", ",")
