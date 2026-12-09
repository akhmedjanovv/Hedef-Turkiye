"""Admin handlers. Only users listed in ADMIN_IDS can use them."""

from aiogram import Router

from bot.handlers.admin import broadcast, catalog, leads, moderation, panel, prices

router = Router(name="admin")
router.include_routers(
    moderation.router, panel.router, leads.router, catalog.router, prices.router, broadcast.router
)
