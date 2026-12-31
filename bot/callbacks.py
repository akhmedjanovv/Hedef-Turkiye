"""Callback data for inline buttons (packed into ≤ 64 bytes by aiogram)."""

from aiogram.filters.callback_data import CallbackData

# Buttons that do nothing (calendar headers, empty cells, page counters).
NOOP = "noop"


class LangCB(CallbackData, prefix="lang"):
    code: str


class AppLoginCB(CallbackData, prefix="alog"):
    """«Confirm / cancel» a sign-in asked from the installed app; ``code`` is the one from the app's link."""

    act: str  # yes / no
    code: str


class FlowCB(CallbackData, prefix="flow"):
    """Generic flow controls: back / cancel / confirm."""

    act: str


class KindCB(CallbackData, prefix="kind"):
    kind: str


class DistrictCB(CallbackData, prefix="dist"):
    kind: str
    d: str  # short stable key of the district name (see services/catalog.py)


class AudienceCB(CallbackData, prefix="aud"):
    """Who the place is for (student / family / other), chosen after the district."""

    kind: str
    d: str
    a: str


class CardCB(CallbackData, prefix="card"):
    """Property carousel position inside one district, for one audience."""

    kind: str
    d: str
    a: str
    i: int


class PriceCB(CallbackData, prefix="price"):
    """«💰 Нархини билиш» on a property card."""

    pid: int
    a: str


class PlaceReqCB(CallbackData, prefix="preq"):
    """«📩 Сўров юбориш» when a district has no suitable place."""

    kind: str
    d: str
    a: str


class PropActCB(CallbackData, prefix="pact"):
    act: str  # price / book / photos / map / districts / kinds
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


class TicketCB(CallbackData, prefix="tk"):
    """«🙋 Мен жавоб бераман» under a client's request in the admin chat."""

    id: int


class ReqCB(CallbackData, prefix="rq"):
    """Admin answer to a client's request for an apartment (from the Mini App)."""

    id: int
    act: str  # ok / no
