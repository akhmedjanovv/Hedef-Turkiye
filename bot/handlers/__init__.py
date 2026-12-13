"""All handlers, assembled in the order they must be checked."""

from aiogram import Router

from bot.handlers import admin, checkout, fallback, info, menu, orders, panel, stays, support, transfer

router = Router(name="root")
router.include_routers(
    support.reply_router,  # admin answers to client messages
    panel.router,          # /panel and /start panel: sign-in link to the accounting platform
    menu.router,           # /start and main-menu buttons work from anywhere
    admin.router,
    stays.router,
    transfer.router,
    checkout.router,
    orders.router,
    info.router,
    support.router,
    fallback.router,       # must stay last
)
