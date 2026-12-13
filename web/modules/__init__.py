"""The sections of the platform, in menu order. A new section is one more entry here."""

from __future__ import annotations

from web.module import Module
from web.modules.finance import MODULE as FINANCE
from web.modules.rentals import MODULE as RENTALS
from web.modules.reports import MODULE as REPORTS
from web.modules.settings import MODULE as SETTINGS
from web.modules.transfers import MODULE as TRANSFERS

MODULES: list[Module] = [FINANCE, RENTALS, TRANSFERS, REPORTS, SETTINGS]
