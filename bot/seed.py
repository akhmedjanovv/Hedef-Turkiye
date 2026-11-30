"""Demo data, so the bot can be tried right after the first start.

It is inserted only once, into an empty database. Edit or delete it from the
admin panel (⚙️ → 🏨), or set SEED_DEMO_DATA=0 in .env to start empty.
"""

from __future__ import annotations

import logging

from bot.config import Settings
from bot.constants import DEFAULT_TRANSFER_PRICES
from bot.db import Database

logger = logging.getLogger(__name__)

DEMO_PROPERTIES = [
    {
        "kind": "hostel",
        "name": "Hedef Hostel Laleli",
        "district": "Fatih, Laleli",
        "address": "Laleli Mah., Fatih / İstanbul",
        "latitude": 41.0094,
        "longitude": 28.9561,
        "description": {
            "uz_cyrl": (
                "Лалели марказида, трамвай ва метро бекатларига яқин. Бепул Wi-Fi, умумий ошхона, "
                "кир ювиш машинаси, 24/7 қабулхона. Ўзбек, рус ва турк тилларида гаплашамиз."
            ),
            "ru": (
                "В центре Лалели, рядом с остановками трамвая и метро. Бесплатный Wi-Fi, общая кухня, "
                "стиральная машина, круглосуточный ресепшен. Говорим на узбекском, русском и турецком."
            ),
            "en": (
                "In the heart of Laleli, close to tram and metro stops. Free Wi-Fi, shared kitchen, "
                "washing machine, 24/7 reception. We speak Uzbek, Russian and Turkish."
            ),
        },
        "rooms": [
            {
                "name": {"uz_cyrl": "6 кишилик умумий хонада ўрин", "ru": "Место в 6-местном общем номере",
                         "en": "Bed in a 6-bed dorm"},
                "capacity": 1, "quantity": 6, "price": 15,
            },
            {
                "name": {"uz_cyrl": "4 кишилик аёллар хонасида ўрин", "ru": "Место в 4-местном женском номере",
                         "en": "Bed in a 4-bed female dorm"},
                "capacity": 1, "quantity": 4, "price": 17,
            },
            {
                "name": {"uz_cyrl": "2 кишилик алоҳида хона", "ru": "Двухместный отдельный номер",
                         "en": "Private double room"},
                "capacity": 2, "quantity": 2, "price": 45,
            },
        ],
    },
    {
        "kind": "hostel",
        "name": "Hedef Hostel Sultanahmet",
        "district": "Fatih, Sultanahmet",
        "address": "Sultanahmet Mah., Fatih / İstanbul",
        "latitude": 41.0055,
        "longitude": 28.9760,
        "description": {
            "uz_cyrl": (
                "Тарихий марказда — Ая София ва Султон Аҳмад масжидигача пиёда бир неча дақиқа. "
                "Томдаги терассадан денгиз манзараси, нонушта, бепул Wi-Fi."
            ),
            "ru": (
                "В историческом центре — несколько минут пешком до Айя-Софии и Голубой мечети. "
                "Терраса на крыше с видом на море, завтрак, бесплатный Wi-Fi."
            ),
            "en": (
                "In the historic centre — a few minutes' walk to Hagia Sophia and the Blue Mosque. "
                "Rooftop terrace with sea views, breakfast, free Wi-Fi."
            ),
        },
        "rooms": [
            {
                "name": {"uz_cyrl": "8 кишилик умумий хонада ўрин", "ru": "Место в 8-местном общем номере",
                         "en": "Bed in an 8-bed dorm"},
                "capacity": 1, "quantity": 8, "price": 14,
            },
            {
                "name": {"uz_cyrl": "4 кишилик оилавий хона", "ru": "Семейный номер на 4 человек",
                         "en": "Family room for 4"},
                "capacity": 4, "quantity": 1, "price": 70,
            },
        ],
    },
    {
        "kind": "apartment",
        "name": "Aksaray Family Apartment 2+1",
        "district": "Fatih, Aksaray",
        "address": "Aksaray Mah., Fatih / İstanbul",
        "latitude": 41.0105,
        "longitude": 28.9510,
        "description": {
            "uz_cyrl": (
                "2 та ётоқхона ва меҳмонхонали тўлиқ жиҳозланган квартира (2+1). Ошхона, кир ювиш машинаси, "
                "кондиционер, Wi-Fi. Оилалар учун қулай, 5 кишигача."
            ),
            "ru": (
                "Полностью меблированная квартира 2+1: две спальни и гостиная. Кухня, стиральная машина, "
                "кондиционер, Wi-Fi. Удобно для семей, до 5 человек."
            ),
            "en": (
                "Fully furnished 2+1 apartment: two bedrooms and a living room. Kitchen, washing machine, "
                "air conditioning, Wi-Fi. Great for families, up to 5 guests."
            ),
        },
        "rooms": [
            {
                "name": {"uz_cyrl": "Бутун квартира (5 кишигача)", "ru": "Квартира целиком (до 5 человек)",
                         "en": "Entire apartment (up to 5 guests)"},
                "capacity": 5, "quantity": 1, "price": 75,
            },
        ],
    },
    {
        "kind": "apartment",
        "name": "Taksim Studio",
        "district": "Beyoğlu, Taksim",
        "address": "Taksim, Beyoğlu / İstanbul",
        "latitude": 41.0370,
        "longitude": 28.9850,
        "description": {
            "uz_cyrl": "Таксим майдони ва Истиқлол кўчаси яқинидаги шинам студия. Икки киши учун, мини-ошхона, Wi-Fi.",
            "ru": "Уютная студия рядом с площадью Таксим и улицей Истикляль. Для двоих, мини-кухня, Wi-Fi.",
            "en": "Cosy studio near Taksim Square and İstiklal Avenue. For two, kitchenette, Wi-Fi.",
        },
        "rooms": [
            {
                "name": {"uz_cyrl": "Студия (2 кишигача)", "ru": "Студия (до 2 человек)",
                         "en": "Studio (up to 2 guests)"},
                "capacity": 2, "quantity": 2, "price": 55,
            },
        ],
    },
    {
        "kind": "house",
        "name": "Zeytinburnu Garden House",
        "district": "Zeytinburnu",
        "address": "Zeytinburnu / İstanbul",
        "latitude": 40.9940,
        "longitude": 28.9040,
        "description": {
            "uz_cyrl": (
                "Ҳовлили алоҳида уй: 3 та ётоқхона, катта ошхона, мангал жойи ва автомобил учун жой. "
                "Катта оилалар ва гуруҳлар учун, 8 кишигача."
            ),
            "ru": (
                "Отдельный дом с двором: 3 спальни, большая кухня, место для мангала и парковка. "
                "Для больших семей и групп, до 8 человек."
            ),
            "en": (
                "Detached house with a garden: 3 bedrooms, a large kitchen, a barbecue area and parking. "
                "For big families and groups, up to 8 guests."
            ),
        },
        "rooms": [
            {
                "name": {"uz_cyrl": "Бутун уй (8 кишигача)", "ru": "Дом целиком (до 8 человек)",
                         "en": "Entire house (up to 8 guests)"},
                "capacity": 8, "quantity": 1, "price": 120,
            },
        ],
    },
]


async def seed(db: Database, settings: Settings) -> None:
    await db.ensure_transfer_prices(DEFAULT_TRANSFER_PRICES)
    if not settings.seed_demo or await db.has_any_property():
        return
    for order, item in enumerate(DEMO_PROPERTIES):
        prop_id = await db.create_property(
            kind=item["kind"], name=item["name"], district=item["district"], address=item["address"],
            description=item["description"], latitude=item["latitude"], longitude=item["longitude"],
            sort_order=order,
        )
        for room in item["rooms"]:
            await db.create_room(property_id=prop_id, **room)
    logger.info("Demo properties added (%d). Edit them in the admin panel.", len(DEMO_PROPERTIES))
