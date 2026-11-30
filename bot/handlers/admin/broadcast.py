"""Admin: send one message to every user of the bot."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.callbacks import AdmCB
from bot.db import Database
from bot.i18n import t
from bot.keyboards import cancel_kb, main_menu_kb
from bot.middlewares import IsAdmin
from bot.services.messages import edit_or_send
from bot.states import AdminStates

logger = logging.getLogger(__name__)

router = Router(name="admin_broadcast")
router.message.filter(F.chat.type == ChatType.PRIVATE, IsAdmin())
router.callback_query.filter(IsAdmin())

# Telegram allows about 30 messages per second; stay well below that.
SEND_DELAY = 0.05
running_tasks: set[asyncio.Task] = set()


@router.callback_query(AdmCB.filter(F.act == "broadcast"))
async def on_broadcast(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await cb.answer()
    await state.set_state(AdminStates.broadcast)
    await cb.message.answer(t(lang, "adm_bc_ask"), reply_markup=cancel_kb(lang))


@router.message(AdminStates.broadcast)
async def on_broadcast_message(message: Message, state: FSMContext, db: Database, lang: str) -> None:
    await state.update_data(from_chat_id=message.chat.id, message_id=message.message_id)
    await state.set_state(AdminStates.broadcast_confirm)
    builder = InlineKeyboardBuilder()
    builder.button(text=t(lang, "adm_btn_send"), callback_data=AdmCB(act="bc_send"))
    builder.button(text=t(lang, "btn_cancel"), callback_data=AdmCB(act="bc_cancel"))
    builder.adjust(2)
    count = len(await db.active_user_ids())
    await message.answer(t(lang, "adm_bc_confirm", n=count), reply_markup=builder.as_markup())


@router.callback_query(AdminStates.broadcast_confirm, AdmCB.filter(F.act == "bc_send"))
async def on_broadcast_send(cb: CallbackQuery, state: FSMContext, db: Database, lang: str, bot: Bot) -> None:
    data = await state.get_data()
    await state.clear()
    await cb.answer()
    await edit_or_send(cb.message, t(lang, "adm_bc_started"))
    await cb.message.answer(t(lang, "main_menu"), reply_markup=main_menu_kb(lang, True))
    task = asyncio.create_task(
        run_broadcast(bot, db, data["from_chat_id"], data["message_id"], report_to=cb.from_user.id, lang=lang)
    )
    running_tasks.add(task)
    task.add_done_callback(running_tasks.discard)


@router.callback_query(AdmCB.filter(F.act == "bc_cancel"))
async def on_broadcast_cancel(cb: CallbackQuery, state: FSMContext, lang: str) -> None:
    await state.clear()
    await cb.answer()
    await edit_or_send(cb.message, t(lang, "adm_bc_cancelled"))
    await cb.message.answer(t(lang, "main_menu"), reply_markup=main_menu_kb(lang, True))


async def run_broadcast(
    bot: Bot, db: Database, from_chat_id: int, message_id: int, *, report_to: int, lang: str
) -> tuple[int, int]:
    delivered = failed = 0
    for user_id in await db.active_user_ids():
        for _attempt in range(2):
            try:
                await bot.copy_message(chat_id=user_id, from_chat_id=from_chat_id, message_id=message_id)
                delivered += 1
                break
            except TelegramRetryAfter as error:
                await asyncio.sleep(error.retry_after)
            except TelegramForbiddenError:
                await db.set_user_active(user_id, False)
                failed += 1
                break
            except TelegramAPIError as error:
                logger.info("Broadcast to %s failed: %s", user_id, error)
                failed += 1
                break
        else:
            failed += 1
        await asyncio.sleep(SEND_DELAY)
    try:
        await bot.send_message(report_to, t(lang, "adm_bc_done", ok=delivered, fail=failed))
    except TelegramAPIError as error:
        logger.warning("Cannot report broadcast result: %s", error)
    return delivered, failed
