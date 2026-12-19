"""Constants shared across the bot."""

from datetime import timedelta, timezone

# Interface languages. Uzbek Latin is generated from Uzbek Cyrillic automatically.
LANGS = ("uz_cyrl", "uz_latn", "ru", "en")
LANG_TITLES = {
    "uz_cyrl": "🇺🇿 Ўзбекча",
    "uz_latn": "🇺🇿 Oʻzbekcha",
    "ru": "🇷🇺 Русский",
    "en": "🇬🇧 English",
}
LANG_SHORT = {"uz_cyrl": "Ўз", "uz_latn": "Oʻz", "ru": "Ру", "en": "En"}

# Turkey uses UTC+3 all year round (no daylight saving time since 2016).
TZ = timezone(timedelta(hours=3))

# Accommodation: hostels and long-term (6–12 month) apartments
PROPERTY_KINDS = ("hostel", "apartment")
KIND_EMOJI = {"hostel": "🛏", "apartment": "🏢"}
# Districts shown to clients (in this order) unless DISTRICTS is set in .env.
DEFAULT_DISTRICTS = (
    "Fatih", "Zeytinburnu", "Bayrampaşa", "Eyüpsultan",
    "Beyoğlu", "Şişli", "Beşiktaş", "Kağıthane",
    "Bahçelievler", "Güngören", "Bağcılar", "Esenyurt",
    "Esenler", "Gaziosmanpaşa", "Başakşehir",
)
MAX_OTHER_TEXT = 200
# Hostel check-in and check-out until the admin sets their own (⚙️ Админ панел → 🕑).
DEFAULT_HOSTEL_CHECK_IN = "14:00"
DEFAULT_HOSTEL_CHECK_OUT = "12:00"
# Who the place is for: clients pick one, each property lists the ones it suits.
AUDIENCES = ("student", "family", "other")
AUDIENCE_EMOJI = {"student": "🎓", "family": "👨‍👩‍👧", "other": "✍️"}
# A client asking the same question again within this time doesn't re-notify admins.
PRICE_REQUEST_COOLDOWN = 5 * 60
# Admin «📊 Сўровлар»: periods of the summary (days back, None = everything) and list page size.
LEAD_PERIODS = {"today": 1, "7": 7, "30": 30, "all": None}
LEADS_PAGE_SIZE = 10

# Transfers
AIRPORTS = {
    "IST": "Istanbul Airport (IST)",
    "SAW": "Sabiha Gökçen (SAW)",
}
DIRECTIONS = ("arrival", "departure", "city")
VEHICLES = {
    "sedan": {"emoji": "🚗", "seats": 3},
    "minivan": {"emoji": "🚐", "seats": 6},
    "minibus": {"emoji": "🚌", "seats": 13},
}
# Starting prices (editable from the admin panel).
DEFAULT_TRANSFER_PRICES = {
    ("sedan", "IST"): 45,
    ("sedan", "SAW"): 50,
    ("minivan", "IST"): 60,
    ("minivan", "SAW"): 65,
    ("minibus", "IST"): 100,
    ("minibus", "SAW"): 110,
}

# Order statuses
STATUS_EMOJI = {
    "pending": "🕓",
    "confirmed": "✅",
    "rejected": "🚫",
    "cancelled": "❌",
    "completed": "🏁",
}
ACTIVE_STATUSES = ("pending", "confirmed")

# Limits
BOOKING_HORIZON_DAYS = 365
MAX_NIGHTS = 90
MAX_GUESTS = 20
MAX_PHOTOS = 10
MAX_DESCRIPTION = 900
MAX_COMMENT = 500
