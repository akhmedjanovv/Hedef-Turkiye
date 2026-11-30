"""Callback data for inline buttons (packed into ≤ 64 bytes by aiogram)."""

from aiogram.filters.callback_data import CallbackData

# Buttons that do nothing (calendar headers, empty cells, page counters).
NOOP = "noop"


class LangCB(CallbackData, prefix="lang"):
    code: str


class FlowCB(CallbackData, prefix="flow"):
    """Generic flow controls: back / cancel / confirm."""

    act: str


class KindCB(CallbackData, prefix="kind"):
    kind: str


class PropCB(CallbackData, prefix="prop"):
    """Property carousel position: kind ('all' or a property kind) + index."""

    kind: str
    i: int


class PropActCB(CallbackData, prefix="pact"):
    act: str  # book / photos / map / kinds
    pid: int


class RoomCB(CallbackData, prefix="room"):
    rid: int


class CalCB(CallbackData, prefix="cal"):
    act: str  # day / nav
    y: int
    m: int
    d: int = 0


class NumCB(CallbackData, prefix="num"):
    n: int


class TrCB(CallbackData, prefix="tr"):
    step: str  # dir / apt / veh / h / m
    val: str


class OrderCB(CallbackData, prefix="ord"):
    act: str  # list / view / cancel / cancel_yes
    kind: str  # b = booking, t = transfer
    id: int


class InfoCB(CallbackData, prefix="info"):
    topic: str


class SupportCB(CallbackData, prefix="sup"):
    act: str


class ModCB(CallbackData, prefix="mod"):
    """Admin moderation of an order."""

    kind: str  # b / t
    id: int
    act: str  # view / ok / no / cancel
    src: str = "n"  # n = notification message, l = opened from the admin list


class AdmCB(CallbackData, prefix="adm"):
    act: str
    id: int = 0
    val: str = ""
