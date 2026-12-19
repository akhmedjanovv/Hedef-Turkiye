"""Admin: confirm / decline / cancel orders (works in the admin group and in private chats)."""

from __future__ import annotations

from aiogram import Bot, Router
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Message

from bot.callbacks import ModCB
from bot.config import Settings
from bot.constants import ACTIVE_STATUSES
from bot.db import Database
from bot.i18n import t
from bot.keyboards import moderation_kb
from bot.services.messages import edit_or_send
from bot.services.notify import notify_status_change
from bot.services.render import Order, admin_order_text, status_label
from bot.utils import esc

router = Router(name="admin_moderation")

# act → (new status, statuses it may be applied to)
ACTIONS = {
    "ok": ("confirmed", ("pending",)),
    "no": ("rejected", ("pending",)),
    "cancel": ("cancelled", ACTIVE_STATUSES),
}


async def load_order(db: Database, kind: str, order_id: int) -> Order | None:
    if kind == "b":
        return await db.get_booking(order_id)
    if kind == "t":
        return await db.get_transfer(order_id)
    return None


async def send_order(message: Message, db: Database, lang: str, settings: Settings, kind: str, order_id: int) -> None:
    order = await load_order(db, kind, order_id)
    if order is None:
        await message.answer(t(lang, "adm_not_found"))
        return
    await message.answer(
        admin_order_text(order, lang, settings.currency), reply_markup=moderation_kb(lang, kind, order.id, order.status)
    )


@router.callback_query(ModCB.filter())
async def on_moderate(
    cb: CallbackQuery, callback_data: ModCB, db: Database, bot: Bot, lang: str, settings: Settings, is_admin: bool
) -> None:
    if not is_admin:
        await cb.answer(t(lang, "not_admin", id=cb.from_user.id), show_alert=True)
        return
    # In the shared admin group, keep texts in the bot's default language.
    view_lang = lang if cb.message.chat.type == ChatType.PRIVATE else settings.default_lang
    kind, from_list = callback_data.kind, callback_data.src == "l"
    order = await load_order(db, kind, callback_data.id)
    if order is None:
        await cb.answer(t(lang, "adm_not_found"), show_alert=True)
        return

    if callback_data.act == "view":
        await cb.answer()
        await edit_or_send(
            cb.message, admin_order_text(order, view_lang, settings.currency),
            moderation_kb(view_lang, kind, order.id, order.status, from_list=from_list),
        )
        return

    action = ACTIONS.get(callback_data.act)
    if action is None:
        await cb.answer()
        return
    new_status, allowed_from = action
    setter = db.set_booking_status if kind == "b" else db.set_transfer_status
    changed = await setter(order.id, new_status, allowed_from)
    order = await load_order(db, kind, order.id)

    text = admin_order_text(order, view_lang, settings.currency)
    if changed:
        await cb.answer(t(lang, "adm_done"))
        text += "\n" + t(view_lang, "adm_processed", status=status_label(order, view_lang),
                         admin=esc(cb.from_user.full_name))
        await notify_status_change(bot, db, settings, order)
    else:
        await cb.answer(t(lang, "adm_already", status=status_label(order, lang)), show_alert=True)
    await edit_or_send(cb.message, text, moderation_kb(view_lang, kind, order.id, order.status, from_list=from_list))
