"""Houses and apartments from the business's Telegram channel.

The channel's public page (t.me/s/<name>) is read every half an hour. A post that offers a place
becomes a hidden draft: «Kunlik 110$» is a house for short stays (the 🛏 section), «Ijara 1000$» or
«Oylik …» an apartment rented by the month. The draft gets the post's text, photos, videos and map
point; the admins look it over in the app and show it to clients. The same place posted again (the
same map link) refreshes its draft instead of making a second one, and a draft the admins deleted
does not come back.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import BufferedInputFile, InlineKeyboardMarkup, InputMediaPhoto
from aiohttp import web

from bot.config import Settings
from bot.constants import DEFAULT_LEASE_MONTHS, DEFAULT_MIN_NIGHTS, HOUSE_AMENITIES, MAX_MIN_NIGHTS, MAX_PHOTOS
from bot.db import Database, Property
from bot.i18n import t
from bot.services import houses
from bot.services.notify import admin_lang, admin_targets, deliver
from web.keys import BOT, DB, SETTINGS
from web.miniapp import video
from web.miniapp.admin import MAX_DESCRIPTION_APP, admin_property, coords_from_link, expand_link
from web.miniapp.common import ApiError, Ctx, body, endpoint, flag, text

logger = logging.getLogger(__name__)

NAME_SETTING = "channel_name"  # the channel the admins chose; without it, CHANNEL from the settings
AUTO_SETTING = "channel_auto"  # «0»: read the channel only when an admin asks
STATUS_SETTING = "channel_status"  # how the last reading went (JSON)
RATE_SETTING = "channel_try_rate"  # liras in a dollar, as the channel's own posts give it

FIRST_DELAY = 90  # seconds after start before the first reading: the bot answers people first
EVERY = 30 * 60
DAYS = 60  # posts older than this are not taken (the places in them are likely gone)
MAX_PAGES = 12  # pages of about 20 messages read at a time
PAGE_PAUSE = 1.0
ALBUM_PAUSE = 3.0  # between the albums of photos sent to be kept: Telegram limits messages to a chat
DEFAULT_TRY_RATE = 50.0
MAX_IMAGE = 9 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; channel-reader/1.0)"
_IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")


# ------------------------------------------------------------------ the page


@dataclass
class Video:
    src: str = ""  # the MP4 the page plays; big videos have none («view in Telegram»)
    thumb: str = ""
    duration: str = ""


@dataclass
class Post:
    id: int
    date: datetime | None = None
    text: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)  # (address, the words it is on)
    photos: list[str] = field(default_factory=list)
    videos: list[Video] = field(default_factory=list)


_BACKGROUND = re.compile(r"background-image:\s*url\(\s*['\"]?([^'\")]+)")


class _Page(HTMLParser):
    """The posts on one page of t.me/s/<channel>, in the order they stand."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.posts: list[Post] = []
        self.before: int | None = None  # where the page of older posts starts
        self._reset()

    def _reset(self) -> None:
        self._post: Post | None = None
        self._divs = 0  # <div>s open inside the post
        self._text_at = 0  # how deep the post's text block is (0: not in it)
        self._parts: list[str] = []
        self._link: list[str] | None = None  # [address, words]
        self._emoji = 0  # inside a custom emoji: a picture whose stand-in letters say nothing
        self._video: Video | None = None
        self._duration = False

    def finish(self) -> None:
        if self._post is not None:
            self._post.text = _tidy("".join(self._parts))
            self.posts.append(self._post)
        self._reset()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = {key: value or "" for key, value in attrs}
        classes = set(attr.get("class", "").split())
        if tag == "link" and attr.get("rel") == "prev":
            match = re.search(r"before=(\d+)", attr.get("href", ""))
            self.before = int(match.group(1)) if match else self.before
            return
        if tag == "div" and "tgme_widget_message" in classes and attr.get("data-post"):
            self.finish()
            match = re.search(r"/(\d+)$", attr["data-post"])
            if match:
                self._post, self._divs = Post(id=int(match.group(1))), 1
            return
        post = self._post
        if post is None:
            return
        if tag == "div":
            self._divs += 1
            if "js-message_text" in classes and not self._text_at:
                self._text_at = self._divs
            return
        if self._text_at:
            if tag == "br":
                self._parts.append("\n")
            elif tag == "tg-emoji":
                self._emoji += 1
            elif tag == "a":
                self._link = [attr.get("href", ""), ""]
            return
        if tag == "a" and "tgme_widget_message_photo_wrap" in classes:
            match = _BACKGROUND.search(attr.get("style", ""))
            if match:
                post.photos.append(match.group(1))
        elif tag == "a" and "tgme_widget_message_video_player" in classes:
            self._video = Video()
        elif self._video is not None:
            if tag == "i" and "tgme_widget_message_video_thumb" in classes:
                match = _BACKGROUND.search(attr.get("style", ""))
                self._video.thumb = match.group(1) if match else ""
            elif tag == "video" and attr.get("src"):
                self._video.src = attr["src"]
            elif tag == "time":
                self._duration = True
        elif tag == "time" and attr.get("datetime") and post.date is None:
            post.date = _when(attr["datetime"])

    def handle_endtag(self, tag: str) -> None:
        post = self._post
        if post is None:
            return
        if tag == "div":
            if self._text_at == self._divs:
                self._text_at = 0
            self._divs -= 1
            if self._divs <= 0:
                self.finish()
        elif self._text_at:
            if tag == "tg-emoji":
                self._emoji = max(self._emoji - 1, 0)
            elif tag == "a" and self._link is not None:
                if self._link[0]:
                    post.links.append((self._link[0], self._link[1].strip()))
                self._link = None
        elif tag == "a" and self._video is not None:
            post.videos.append(self._video)
            self._video = None
        elif tag == "time":
            self._duration = False

    def handle_data(self, data: str) -> None:
        if self._post is None:
            return
        if self._text_at:
            if not self._emoji:
                self._parts.append(data)
                if self._link is not None:
                    self._link[1] += data
        elif self._duration and self._video is not None:
            self._video.duration += data.strip()


def _when(raw: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _tidy(raw: str) -> str:
    raw = raw.replace("\xa0", " ").replace("\r", "")
    raw = re.sub("[\ufe0e\ufe0f\u200b]", "", raw)
    lines = [line.strip() for line in raw.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse_page(html: str) -> tuple[list[Post], int | None]:
    """The posts of a t.me/s page and the number to ask for older ones with (?before=…)."""
    page = _Page()
    page.feed(html)
    page.close()
    page.finish()
    return page.posts, page.before


# --------------------------------------------------------------- the offer


@dataclass
class Listing:
    kind: str  # "hostel": by the night; "apartment": by the month
    price: float  # in dollars; 0 when the post names none
    name: str
    district: str
    address: str
    description: str
    lang: str  # the post's script: "uz_latn" or "uz_cyrl"
    price_text: str = ""  # «35.000 TL» when the post gives liras, «» for dollars
    bedrooms: int = 0
    layout: str = ""
    area: int = 0
    floor: str = ""
    max_guests: int = 0
    min_nights: int = 0
    min_months: int = 0
    amenities: list[str] = field(default_factory=list)
    map_link: str = ""
    key: str = ""  # the same place in other posts has the same key


ISTANBUL_DISTRICTS = (
    "Adalar", "Arnavutköy", "Ataşehir", "Avcılar", "Bağcılar", "Bahçelievler", "Bakırköy", "Başakşehir",
    "Bayrampaşa", "Beşiktaş", "Beykoz", "Beylikdüzü", "Beyoğlu", "Büyükçekmece", "Çatalca", "Çekmeköy",
    "Esenler", "Esenyurt", "Eyüpsultan", "Fatih", "Gaziosmanpaşa", "Güngören", "Kadıköy", "Kağıthane",
    "Kartal", "Küçükçekmece", "Maltepe", "Pendik", "Sancaktepe", "Sarıyer", "Silivri", "Sultanbeyli",
    "Sultangazi", "Şile", "Şişli", "Tuzla", "Ümraniye", "Üsküdar", "Zeytinburnu",
)
# Quarters the posts name without their district.
_QUARTERS = {
    "Fatih": (
        "aksaray", "laleli", "beyazit", "sultanahmet", "balat", "fener", "zeyrek", "karagumruk", "molla gurani",
        "vatan", "capa", "findikzade", "topkapi", "yenikapi", "kumkapi", "cerrahpasa", "kocamustafapasa",
        "sehremini", "edirnekapi", "ayvansaray", "aksemsettin", "aksamsettin", "ali kuscu", "ali qusci",
        "atikali", "mevlanakapi", "yavuz selim", "iskender pasa", "iskenderpasa", "haseki", "silivrikapi",
        "eminonu", "suleymaniye", "sarachane", "unkapani", "kucukpazar", "cibali", "fotih", "фотих", "фатих",
    ),
    "Bahçelievler": ("sirinevler", "yenibosna"),
    "Şişli": ("osmanbey", "mecidiyekoy", "nisantasi", "bomonti"),
    "Beyoğlu": ("taksim", "cihangir", "galata", "karakoy", "tarlabasi"),
    "Eyüpsultan": ("eyup",),
}
_FOLD = str.maketrans({
    "ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ç": "c", "Ç": "c", "ğ": "g", "Ğ": "g", "ü": "u", "Ü": "u",
    "ö": "o", "Ö": "o", "â": "a", "Â": "a", "î": "i", "û": "u", "ʻ": "'", "ʼ": "'", "’": "'", "‘": "'", "`": "'",
})


def fold(value: str) -> str:
    """Lower case without Turkish marks: «Şişli» → «sisli», «Eyüpsultan» → «eyupsultan»."""
    return value.translate(_FOLD).lower()


_AMOUNT = r"(\d{1,3}(?:[.,' ]\d{3})+|\d+)(?:[.,]\d{1,2})?"
_CURRENCY = r"(\$|usd\b|dollar\w*|доллар\w*|€|eur\w*|евро|₺|tl\b|try\b|lira\w*|лира\w*|тл\b|сўм|so'?m\b)"
_MONEY = re.compile(rf"{_AMOUNT}\s*{_CURRENCY}|(\$|€|₺)\s*{_AMOUNT}", re.IGNORECASE)
_DAILY = re.compile(
    r"kunlik|кунлик|sutkalik|суткалик|посуточн|gunluk|gecelik|kechalik|кечалик|за\s*ночь|за\s*сутки|"
    r"per\s*night|nightly|/\s*night|/\s*kecha|/\s*кеча"
)
_MONTHLY = re.compile(
    r"oylik|ойлик|aylik|ijara|ижара|аренд|kiralik|\bkira\b|в\s*месяц|месяц|per\s*month|monthly|/\s*month|"
    r"/\s*oy\b|/\s*ой\b|yillik|йиллик|uzoq\s*muddat|узоқ\s*муддат"
)
_SALE = re.compile(
    r"sotiladi|sotuvda|sotamiz|сотилади|сотувда|satilik|продаж|прода[её]тся|for\s*sale|vatandos|ватандош|"
    r"fuqarolik|kadast|кадаст|\btapu\b"
)
_LAYOUT = re.compile(r"(?<![\d+])(\d)\s*\+\s*(\d)(?![\d+%])")
_HALLS = re.compile(r"(\d)\s*xona\s*\+\s*(\d)\s*(?:zal|salon|mehmonxona)")
_ROOMS = re.compile(r"(\d{1,2})\s*[-–]?\s*(?:xonali|xonalik|xona\b|хонали|хоналик|хона\b|комнат|odali|oda\b|rooms?\b)")
_STUDIO = re.compile(r"stud(?:i|y)a|studyo|studio|студия")
_AREA = re.compile(r"(\d{2,4})\s*(?:m²|m2\b|м²|м2\b|кв\.?\s*м|kv\.?\s*m\b|kvadrat|metrekare)")
_FLOOR = re.compile(r"(\d{1,2})\s*[-–]\s*(?:qavat|қават|kat\b|этаж)(?!li|ли)")
_BELOW = re.compile(r"minus\s*(\d)\s*[-–]?\s*(?:qavat|kat|қават|этаж)")
_GROUND = re.compile(r"(?:kiris|kirish|giris|кириш)\s*(?:qavat|kat|қават)")
_FIRST = re.compile(r"(?:birinchi|биринчи)\s*(?:qavat|қават)")
_GUESTS = re.compile(r"(\d{1,2})\s*(?:[-–]\s*(\d{1,2}))?\s*(?:kisi|kishi|киши|people|guests|человек)")
_MIN_NIGHTS = re.compile(
    r"(?:eng\s*kam\w*|kamida|энг\s*ками|камида|минимум|minimum|at\s*least)\s*(\d{1,2})\s*"
    r"(?:kun|kec|кун|кеч|ноч|сут|night|day|gece|gun)"
)
_MIN_MONTHS = re.compile(r"(\d{1,2})\s*[-–]?\s*(?:oy|ой|ay)(?:ga|га|lik|лик|lık|\b)")
_YEARLY = re.compile(r"yillik|йиллик|на\s*год|годов|yearly|annual")
_SHORT = re.compile(r"qisqa\s*muddat|қисқа\s*муддат|краткосроч|short[\s-]*term")
_AMENITIES = (
    ("furnished", re.compile(r"(?<!qisman )(?<!qisman\s)(?:asyoli|ashyoli|jihozlangan|mebelli|mebel|мебел|furnished)")),
    ("elevator", re.compile(r"\blift\b|лифт|asansor")),
    ("parking", re.compile(r"avtoturargoh|otopark|парков|parking|автотураргоҳ")),
    ("washer", re.compile(r"kir\s*yuv|стирал|camasir")),
    ("tv", re.compile(r"\btv\b|televizor|телевизор")),
    ("wifi", re.compile(r"wi-?fi|вай-?фай|internet|интернет")),
    ("balcony", re.compile(r"balkon|балкон|teras|терас")),
    ("ac", re.compile(r"konditsioner|кондиционер|klima")),
)
_MAP_HOSTS = ("maps.app.goo.gl", "goo.gl", "g.co", "share.google", "maps.google.com", "www.google.com",
              "google.com", "yandex.ru", "yandex.com", "yandex.uz", "yandex.com.tr")
_PLACE_WORDS = re.compile(r"\s*\b(?:mahallasi|mahallesi|mahallsi|mahalla|mahalle|mah\.?|маҳалласи|маҳалла)(?=\s|$|,)",
                          re.IGNORECASE)


@dataclass
class _Money:
    amount: float
    currency: str  # USD, EUR or TRY
    line: int


def _amount(raw: str) -> float:
    return float(re.sub(r"[.,' ]", "", raw))


def _currency(raw: str) -> str:
    low = fold(raw)
    if low in ("$",) or low.startswith(("usd", "dollar", "доллар")):
        return "USD"
    if low in ("€",) or low.startswith(("eur", "евро")):
        return "EUR"
    if low.startswith(("сўм", "so")):
        return "UZS"
    return "TRY"


def _money(lines: list[str]) -> list[_Money]:
    found = []
    for index, line in enumerate(lines):
        for match in _MONEY.finditer(line):
            if match.group(1):
                amount, currency = _amount(match.group(1)), _currency(match.group(2))
            else:
                amount, currency = _amount(match.group(4)), _currency(match.group(3))
            if amount > 0:
                found.append(_Money(amount, currency, index))
    return found


def _round_price(usd: float) -> float:
    step = 5 if usd < 200 else 10 if usd < 2000 else 50
    return float(max(round(usd / step) * step, step))


def _lang(value: str) -> str:
    cyrillic = len(re.findall("[\u0400-\u04ff]", value))
    latin = len(re.findall("[A-Za-z]", value))
    return "uz_cyrl" if cyrillic > latin else "uz_latn"


def _sentence(value: str) -> str:
    """«YALOVA, ARMUTLU DAM OLIŞ» → «Yalova, armutlu dam oliş»: posts shout their first line sometimes."""
    letters = [char for char in value if char.isalpha()]
    if letters and sum(char.isupper() for char in letters) > 0.7 * len(letters):
        parts = [part.strip() for part in value.lower().split(",")]
        value = ", ".join(part[:1].upper() + part[1:] for part in parts if part)
    return value


def find_district(value: str, known: tuple[str, ...] = ()) -> str:
    """The district a place line names, by its own name or by a quarter in it («Aksaray» → Fatih)."""
    folded = fold(value)
    for name in (*known, *ISTANBUL_DISTRICTS):
        if re.search(rf"(?<!\w){re.escape(fold(name))}(?!\w)", folded):
            return name
    for district, quarters in _QUARTERS.items():
        if any(re.search(rf"(?<!\w){re.escape(quarter)}", folded) for quarter in quarters):
            return district
    return ""


def _content_lines(post: Post) -> list[str]:
    """The post's lines without decoration (custom-emoji headings, lone emoji)."""
    return [line for line in post.text.split("\n") if re.search(r"[^\W_]", line)]


def _bare(value: str) -> str:
    return re.sub(r"[^\w]+", " ", fold(value)).strip()


_CAPTIONS = {"lokatsa", "lokatsiya", "lokatsya", "lokatsiyasi", "локация", "локатса", "location", "xarita", "харита"}


def _is_noise(line: str, post: Post) -> bool:
    """A line that says nothing about the place: authors, the bot's link, the transfer ad, the map's caption."""
    low = fold(line)
    words = re.sub(r"[^\w@'.:/-]+", " ", low).strip()
    if not words or all(word.startswith("@") for word in words.split()):
        return True
    if re.fullmatch(r"(?:https?://|www\.)\S+|(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?", words):
        return True
    if re.search(r"transfer\s*xizmat|трансфер\s*хизмат|e'londa|эълонда|uy\s*videosi|видеоси\s*бор", low):
        return True
    bare = _bare(line)
    return bare in _CAPTIONS or any(bare == _bare(caption) for _, caption in post.links if caption and len(line) < 30)


_ADDRESS_LINE = re.compile(r"^\W*(?:manzil|манзил|adres|адрес|address)\s*[:\-–]\s*(.+)$", re.IGNORECASE)


def _place(lines: list[str]) -> tuple[str, str, str]:
    """(the address, the words to name the place by, the post's line that only says the address)."""
    first = next((re.sub(r"^[^\w]+", "", line).strip() for line in lines[:3] if re.sub(r"^[^\w]+", "", line).strip()), "")
    quoted = re.search(r"[\"«“]([^\"»”]{3,40})[\"»”]", first)
    title = re.split(r"['’]d[ae]\b|!|\s[-–—]\s|:", quoted.group(1) if quoted else first)[0]
    title = re.sub(r"\s{2,}", " ", title).strip(" ,.")
    headline = bool(quoted) or "!" in first or len(first) > 60
    for line in lines:
        if match := _ADDRESS_LINE.match(line):
            return _sentence(match.group(1).strip()), title, ""
    if headline:
        return title, title, ""
    return re.sub(r"\s{2,}", " ", first), title, first


_PRICE_WORDS = re.compile(
    r"\b(?:narxi?|narxlar|нархи?|нархлар|kunlik|кунлик|oylik|ойлик|ijara\w*|ижара\w*|dan|дан|bos?h?lab|бошлаб|"
    r"bos?h?lagan|бошлаган|kechasi|кечаси|price|per|night|month)\b"
)


def _price_line(line: str) -> bool:
    """«Kunlik 110$», «Ijara narxi 1400$»: the app shows the price itself, and keeps it up to date."""
    found = list(_MONEY.finditer(line))
    if not found or any(_currency(m.group(2) if m.group(1) else m.group(3)) == "TRY" for m in found):
        return False  # a price in liras stays: the app's dollars are only an estimate of it
    rest = _PRICE_WORDS.sub(" ", fold(_MONEY.sub(" ", line)))
    return len(re.findall(r"[^\W\d_]{2,}", rest)) < 2


def _description(post: Post, address_line: str) -> str:
    """The post's text for the app: no authors, links, ads, decoration or dollar price; paragraphs kept."""
    out: list[str] = []
    for raw in post.text.split("\n"):
        line = raw.strip()
        if not line:
            if out and out[-1]:
                out.append("")
            continue
        if not re.search(r"[^\W_]", line) or _is_noise(line, post) or _price_line(line):
            continue
        if address_line and not any(out) and _bare(line) == _bare(address_line):
            continue  # the place line: the app names the place and its district anyway
        out.append(re.sub(r"^([▪■●•▫◾◽▸►])\s*", r"\1 ", line))
    while out and not out[-1]:
        out.pop()
    return "\n".join(out)


def _short_name(name: str, district: str) -> str:
    """«Fatih Zeyrek mahallasi» → «Zeyrek»: the card shows the district under the name anyway."""
    value = re.sub(r"^\s*(?:istanbul|истанбул)\b[\s,/-]*", "", name, flags=re.IGNORECASE)
    if district:  # fold() keeps the length, so a place found in it is the same place in the name
        match = re.search(rf"(?<!\w){re.escape(fold(district))}(?!\w)", fold(value))
        if match:
            value = value[:match.start()] + " " + value[match.end():]
    shorter = _PLACE_WORDS.sub("", value)
    if len(shorter.strip(" ,.-–/")) >= 5:
        value = shorter
    value = re.sub(r"\s*/\s*", " / ", value)
    value = re.sub(r"\s{2,}", " ", value).strip(" ,.-–/")
    words = value.split()
    if len(words) > 6:
        value = " ".join(words[:6])
    return _sentence(value)[:48]


def _rooms(folded: str) -> tuple[int, str]:
    """(bedrooms, layout): «2+1» → (2, «2+1»), «3 xonali» → (3, «»), a studio → (1, «1+0»)."""
    match = _HALLS.search(folded) or _LAYOUT.search(folded)
    if match:
        return int(match.group(1)), f"{match.group(1)}+{match.group(2)}"
    match = _ROOMS.search(folded)
    if match and 0 < int(match.group(1)) <= 12:
        return int(match.group(1)), ""
    if _STUDIO.search(folded):
        return 1, "1+0"
    return 0, ""


def _floor(folded: str) -> str:
    if match := _BELOW.search(folded):
        return f"-{match.group(1)}"
    if match := _FLOOR.search(folded):
        return match.group(1)
    if _GROUND.search(folded):
        return "0"
    if _FIRST.search(folded):
        return "1"
    return ""


def _guests(folded: str) -> int:
    best = 0
    for match in _GUESTS.finditer(folded):
        value = int(match.group(2) or match.group(1))
        if 0 < value <= 20:
            best = max(best, value)
    return best


def map_link(post: Post) -> str:
    """The post's map link without its tracking part (…?g_st=ac)."""
    for href, _ in post.links:
        parts = urlsplit(href)
        host = parts.netloc.lower()
        if host in _MAP_HOSTS and (host not in ("www.google.com", "google.com") or parts.path.startswith("/maps")):
            return f"https://{host}{parts.path}".rstrip("/")
    return ""


def read_listing(post: Post, *, rate: float = DEFAULT_TRY_RATE, districts: tuple[str, ...] = ()) -> Listing | None:
    """What the post offers, or None if it offers no place to live (news, ads, «given»)."""
    lines = _content_lines(post)
    if not lines:
        return None
    folded = fold(post.text)
    if _SALE.search(folded):
        return None
    money = [m for m in _money(lines) if m.currency in ("USD", "EUR", "TRY")]
    bedrooms, layout = _rooms(folded)
    area = next((int(m.group(1)) for m in _AREA.finditer(folded) if 10 <= int(m.group(1)) <= 2000), 0)
    daily, monthly = bool(_DAILY.search(folded)), bool(_MONTHLY.search(folded))
    usd = 0.0
    price_text = ""
    kind = ""
    if money:
        line = money[0].line
        on_line = [m for m in money if m.line == line]
        dollars = next((m for m in on_line if m.currency == "USD"), None)
        euros = next((m for m in on_line if m.currency == "EUR"), None)
        liras = next((m for m in on_line if m.currency == "TRY"), None)
        if dollars:
            usd = dollars.amount
        elif euros:
            usd = euros.amount * 1.1
        elif liras:
            usd = liras.amount / (rate or DEFAULT_TRY_RATE)
            price_text = f"{int(liras.amount):,}".replace(",", " ") + " TL"
        price_line = fold(lines[line])
        if usd >= 20000:
            return None  # a price to buy, not to rent
        if _DAILY.search(price_line):
            kind = "hostel"
        elif _MONTHLY.search(price_line):
            kind = "apartment"
        elif daily != monthly:
            kind = "hostel" if daily else "apartment"
        else:
            kind = "hostel" if usd <= 400 else "apartment"
    elif (daily or monthly) and (bedrooms or area):
        kind = "hostel" if daily and not monthly else "apartment"
    if not kind or not (bedrooms or area or usd):
        return None
    address, title, address_line = _place(lines)
    district = (find_district(address, districts) or find_district(" ".join(lines[:4]), districts)
                or find_district(post.text, districts))
    if not district and "," in address:
        first = address.split(",")[0].strip()
        if 0 < len(first.split()) <= 2:
            district = _sentence(first)
    lang = _lang(post.text)
    name = _short_name(title, district) or district or ("Istanbul" if lang == "uz_latn" else "Истанбул")
    if layout and layout not in name:
        name += f", {layout}" if layout != "1+0" else (", studiya" if lang == "uz_latn" else ", студия")
    elif bedrooms and not re.search(r"\d\s*[-–]?\s*(?:xona|хона)", fold(name)):
        name += f", {bedrooms} xonali" if lang == "uz_latn" else f", {bedrooms} хонали"
    elif not bedrooms and area:
        name += f", {area} m²"
    description = _description(post, address_line)
    amenities = [name_ for name_, pattern in _AMENITIES if pattern.search(folded) and name_ in HOUSE_AMENITIES]
    if "furnished" in amenities and re.search(r"qisman\s*(?:asyoli|mebel)|bo'sh\s*holat|бўш\s*ҳолат", folded):
        amenities.remove("furnished")
    min_nights = min_months = 0
    if kind == "hostel":
        if match := _MIN_NIGHTS.search(folded):
            min_nights = min(max(int(match.group(1)), 1), MAX_MIN_NIGHTS)
    else:
        months = [int(m.group(1)) for m in _MIN_MONTHS.finditer(folded) if 0 < int(m.group(1)) <= 36]
        yearly = _YEARLY.search(folded) and not _SHORT.search(folded)  # «monthly, yearly or short»: not only yearly
        min_months = months[0] if months else (12 if yearly else 0)
    link = map_link(post)
    where = link or "place:" + re.sub(r"\W+", " ", fold(address)).strip()
    return Listing(
        kind=kind, price=_round_price(usd) if usd else 0.0, name=name[:80], district=district,
        address=address[:200], description=description[:MAX_DESCRIPTION_APP], lang=lang, price_text=price_text, bedrooms=bedrooms,
        layout=layout if kind == "apartment" or layout else "", area=area, floor=_floor(folded),
        max_guests=_guests(folded), min_nights=min_nights, min_months=min_months, amenities=amenities,
        map_link=link, key=f"{where}|{kind}|{layout or bedrooms}",
    )


def learn_rate(post: Post) -> float | None:
    """Liras in a dollar from a price written both ways: «30.000tl (600$)» → 50."""
    lines = _content_lines(post)
    by_line: dict[int, dict[str, float]] = {}
    for item in _money(lines):
        by_line.setdefault(item.line, {}).setdefault(item.currency, item.amount)
    for found in by_line.values():
        if "TRY" in found and "USD" in found and found["USD"]:
            rate = found["TRY"] / found["USD"]
            if 10 <= rate <= 500:
                return round(rate, 2)
    return None


# ---------------------------------------------------------------- settings


async def channel_name(db: Database, settings: Settings) -> str:
    """The channel to read: the one the admins set in the app, else CHANNEL from the settings ('': none)."""
    return await db.get_app_setting(NAME_SETTING, settings.channel)


async def auto_on(db: Database) -> bool:
    return await db.get_app_setting(AUTO_SETTING, "1") != "0"


def clean_name(raw: str) -> str | None:
    """«https://t.me/Hedef_Turkiye», «@Hedef_Turkiye», «t.me/s/Hedef_Turkiye» → «Hedef_Turkiye»;
    «» means no channel; None: not a channel's name."""
    value = re.sub(r"^\s*(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(?:s/)?", "", raw.strip(), flags=re.IGNORECASE)
    value = value.strip("@/ ").split("/")[0].split("?")[0]
    if not value:
        return ""
    return value if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", value) else None


# ------------------------------------------------------------------ reading

# Addresses the reading uses; the tests point them at a stand-in server.
PAGE_URL = "https://t.me/s/{name}"
MEDIA_HOSTS = (".telesco.pe", ".cdn-telegram.org", ".telegram.org")


class ChannelError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class Sync:
    """The reading in progress (one at a time) and the admin chat that keeps the photos."""

    running: bool = False
    stage: str = ""  # «reading» the pages, then «importing» the posts
    done: int = 0
    total: int = 0
    chat: int | None = None
    task: asyncio.Task | None = None
    loop: asyncio.Task | None = None


STATE = web.AppKey("channel_sync", Sync)


def start(app: web.Application) -> bool:
    """Read the channel in the background, unless a reading is going on already."""
    state = app[STATE]
    if state.running or (state.task is not None and not state.task.done()):
        return False
    state.task = asyncio.create_task(sync(app))
    return True


async def sync(app: web.Application) -> dict[str, Any]:
    """Read the channel's new posts and turn the offers among them into drafts (or refresh old ones)."""
    state = app[STATE]
    db, bot, settings = app[DB], app[BOT], app[SETTINGS]
    if state.running:
        return {}
    state.running, state.stage, state.done, state.total = True, "reading", 0, 0
    try:
        name = await channel_name(db, settings)
    except BaseException:
        state.running = False
        raise
    if not name:
        state.running = False
        return {}
    result: dict[str, Any] = {"at": _stamp(datetime.now(UTC)), "channel": name, "ok": False,
                              "error": "", "pages": 0, "posts": 0, "listings": 0, "new": 0, "updated": 0}
    made: list[Property] = []
    try:
        if bot is None:
            raise ChannelError("no_bot")
        timeout = aiohttp.ClientTimeout(total=40)
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as http:
            posts = await _read(http, db, name, result)
            state.stage, state.total = "importing", len(posts)
            await _import(app, http, name, posts, result, made)
        result["ok"] = True
    except ChannelError as error:
        result["error"] = error.code
    except (aiohttp.ClientError, TimeoutError) as error:
        logger.warning("Cannot read the channel %s: %s", name, error)
        result["error"] = "network"
    except Exception:
        logger.exception("Reading the channel %s failed", name)
        result["error"] = "failed"
    finally:
        try:  # the result first: whoever sees «not running» finds how it went
            await db.set_app_setting(STATUS_SETTING, json.dumps(result))
        finally:
            state.running, state.stage = False, ""
    if made:
        await _tell_admins(bot, db, settings, made)
    return result


async def _read(http: aiohttp.ClientSession, db: Database, name: str, result: dict[str, Any]) -> list[Post]:
    """The posts newer than the ones read before (and not older than DAYS), oldest first."""
    known = await db.channel_last_post(name)
    since = datetime.now(UTC) - timedelta(days=DAYS)
    posts: dict[int, Post] = {}
    before: int | None = None
    for page in range(MAX_PAGES):
        url = PAGE_URL.format(name=name) + (f"?before={before}" if before else "")
        async with http.get(url) as response:
            if response.status != 200:
                raise ChannelError("not_found" if response.status == 404 else "blocked")
            found, older = parse_page(await response.text())
        result["pages"] += 1
        if not found:
            if page == 0:
                raise ChannelError("not_found")  # no such public channel, or its page has changed
            break
        posts.update((post.id, post) for post in found)
        oldest = min(found, key=lambda post: post.id)
        if not older or older >= (before or older + 1) or oldest.id <= known or (oldest.date and oldest.date < since):
            break
        before = older
        await asyncio.sleep(PAGE_PAUSE)
    fresh = [post for post in posts.values() if post.id > known and not (post.date and post.date < since)]
    result["posts"] = len(fresh)
    return sorted(fresh, key=lambda post: post.id)


async def _import(app: web.Application, http: aiohttp.ClientSession, name: str, posts: list[Post],
                  result: dict[str, Any], made: list[Property]) -> None:
    db, settings, state = app[DB], app[SETTINGS], app[STATE]
    if posts and not _chats(app):
        raise ChannelError("no_admin_chat")  # ADMIN_IDS is empty: no chat to keep the photos in
    rate = _float(await db.get_app_setting(RATE_SETTING), DEFAULT_TRY_RATE)
    readings: list[tuple[Post, Listing | None]] = []
    for post in posts:
        learned = learn_rate(post)
        if learned:
            rate = learned
            await db.set_app_setting(RATE_SETTING, str(learned))
        readings.append((post, read_listing(post, rate=rate, districts=settings.districts)))
    newest = {listing.key: post.id for post, listing in readings if listing}
    for post, listing in readings:
        when = _stamp(post.date) if post.date else None
        if listing is None:
            await db.save_channel_post(name, post.id, state="skipped", posted_at=when)
        elif newest[listing.key] != post.id:  # the place was posted again later: that post counts
            await db.save_channel_post(name, post.id, state="older", posted_at=when, place=listing.key,
                                       kind=listing.kind)
        else:
            result["listings"] += 1
            try:
                prop = await _take(app, http, name, post, listing, when, result)
            except ChannelError:
                raise  # nothing would work for the next posts either: they are read again next time
            except (TelegramAPIError, aiohttp.ClientError, TimeoutError, OSError, ValueError):
                logger.exception("Cannot take post %s of the channel %s", post.id, name)
                await db.save_channel_post(name, post.id, state="failed", posted_at=when, place=listing.key,
                                           kind=listing.kind)
                result["failed"] = result.get("failed", 0) + 1
                prop = None
            if prop is not None:
                made.append(prop)
        state.done += 1


def _stamp(moment: datetime) -> str:
    """UTC the way the database writes times: «2026-12-24 07:30:00»."""
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S")


def _float(raw: str, default: float) -> float:
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


_UZBEK = ("uz_latn", "uz_cyrl")


def _digest(prop: Property) -> str:
    """What the importer last wrote into the place (its Uzbek text), to see whether the admins changed it."""
    texts = [prop.description.get(lang, "") for lang in _UZBEK]
    return hashlib.sha1("\n\x00".join(texts).encode()).hexdigest()[:16]


async def _take(app: web.Application, http: aiohttp.ClientSession, name: str, post: Post, listing: Listing,
                when: str | None, result: dict[str, Any]) -> Property | None:
    """A new draft for a new place (returned), or the newer post put into the place's draft."""
    db = app[DB]
    seen = await db.channel_place(name, listing.key)
    mark = {"posted_at": when, "place": listing.key, "kind": listing.kind}
    if seen is not None:
        prop = None if seen["deleted"] else await db.get_property(seen["property_id"])
        if prop is None:
            await db.save_channel_post(name, post.id, state="deleted", property_id=seen["property_id"], **mark)
            return None
        if prop.price != seen["price"] or _digest(prop) != seen["digest"]:
            # The admins edited the price or the text: theirs stays, the post's price is noted.
            await db.save_channel_post(name, post.id, state="changed", property_id=prop.id, price=seen["price"],
                                       digest=seen["digest"], note=f"{listing.price:g}", **mark)
            return None
        description = dict(prop.description)
        if listing.description:  # the admins' translations stay; the Uzbek text is the new post's
            description = {lang: value for lang, value in description.items() if lang not in _UZBEK}
            description[listing.lang] = listing.description
        fields: dict[str, Any] = {"source": f"{name}/{post.id}", "description": description}
        if listing.price > 0:  # a post that names no price leaves the one there is
            fields["price"] = listing.price
        if listing.kind == "hostel" and listing.min_nights:
            fields["min_nights"] = listing.min_nights
        if listing.kind == "apartment" and listing.min_months:
            fields["min_months"] = listing.min_months
        await db.update_property(prop.id, **fields)
        updated = await db.get_property(prop.id)
        assert updated is not None
        if not updated.photos and not updated.videos:  # the earlier post had none: this one's go in
            media = await _media(app, http, post, video.MAX_VIDEOS - video.busy_count(app, prop.id))
            try:
                if media.photos:
                    await db.update_property(prop.id, photos=media.photos, thumbs=media.thumbs)
                _queue_videos(app, prop.id, media)
            finally:
                media.drop()
            updated = await db.get_property(prop.id) or updated
        if updated.kind == "hostel":
            await db.sync_house_unit(updated)
        changed = updated.price != prop.price or updated.description != prop.description
        result["updated"] += int(changed)
        await db.save_channel_post(name, post.id, state="updated" if changed else "same", property_id=prop.id,
                                   price=updated.price, digest=_digest(updated), **mark)
        return None
    prop = await _create(app, http, post, listing, f"{name}/{post.id}")
    await db.save_channel_post(name, post.id, state="new", property_id=prop.id, price=prop.price,
                               digest=_digest(prop), note=listing.price_text, **mark)
    result["new"] += 1
    return prop


async def _create(app: web.Application, http: aiohttp.ClientSession, post: Post, listing: Listing,
                  source: str) -> Property:
    db = app[DB]
    media = await _media(app, http, post, video.MAX_VIDEOS)  # first: if the photos can't be kept, nothing is made
    try:
        fields: dict[str, Any] = {"price": listing.price, "bedrooms": listing.bedrooms, "area": listing.area,
                                  "floor": listing.floor, "max_guests": listing.max_guests,
                                  "amenities": listing.amenities, "source": source, "thumbs": media.thumbs}
        if listing.kind == "hostel":
            fields["min_nights"] = listing.min_nights or DEFAULT_MIN_NIGHTS
        else:
            fields["layout"] = listing.layout
            fields["min_months"] = listing.min_months or DEFAULT_LEASE_MONTHS
        coords = await _coords(listing.map_link)
        if coords:
            fields["latitude"], fields["longitude"] = round(coords[0], 6), round(coords[1], 6)
        prop_id = await db.create_property(
            kind=listing.kind, name=listing.name, district=listing.district, address=listing.address,
            description={listing.lang: listing.description} if listing.description else {}, photos=media.photos,
            is_active=False,
        )
        await db.update_property(prop_id, **fields)
        prop = await db.get_property(prop_id)
        assert prop is not None
        if prop.kind == "hostel":
            await db.sync_house_unit(prop)
        _queue_videos(app, prop_id, media)
    finally:
        media.drop()  # whatever did not reach the queue
    return prop


async def _coords(link: str) -> tuple[float, float] | None:
    if not link:
        return None
    found = coords_from_link(link)
    if found is None:
        try:
            expanded = await expand_link(link)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            expanded = None
        found = coords_from_link(expanded) if expanded else None
    return found


# ------------------------------------------------------------- photos, videos


def _media_url(url: str) -> str | None:
    """Only Telegram's own file servers: the page could in principle hold any address."""
    if url.startswith("//"):
        url = "https:" + url
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in ("https", "http") or not any(host.endswith(end) or host == end.lstrip(".")
                                                         for end in MEDIA_HOSTS):
        return None
    return url


async def _download(http: aiohttp.ClientSession, url: str, limit: int, path: Path | None = None) -> bytes | bool | None:
    """The file's bytes (or, with ``path``, True once it is written there); None if it didn't come."""
    address = _media_url(url)
    if address is None:
        return None
    data = bytearray()
    try:
        async with http.get(address, timeout=aiohttp.ClientTimeout(total=300 if path else 60)) as response:
            if response.status != 200:
                return None
            with (path.open("wb") if path else contextlib.nullcontext()) as out:
                size = 0
                async for chunk in response.content.iter_chunked(256 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise ValueError("too big")
                    if out is not None:
                        out.write(chunk)
                    else:
                        data += chunk
    except (aiohttp.ClientError, TimeoutError, ValueError, OSError):
        if path:
            path.unlink(missing_ok=True)
        return None
    return True if path else bytes(data)


@dataclass
class Media:
    photos: list[str] = field(default_factory=list)  # Telegram's file ids
    thumbs: list[str] = field(default_factory=list)
    clips: list[tuple[Path, Any]] = field(default_factory=list)  # downloaded videos for the queue, with their probe

    def drop(self) -> None:
        for path, _ in self.clips:
            path.unlink(missing_ok=True)
        self.clips = []


async def _media(app: web.Application, http: aiohttp.ClientSession, post: Post, videos: int) -> Media:
    """The post's photos kept in Telegram (pictures from its video when it has none) and up to ``videos`` of
    its videos downloaded. Raises ChannelError when no admin's chat can keep photos."""
    images = []
    for url in post.photos[:MAX_PHOTOS]:
        data = await _download(http, url, MAX_IMAGE)
        if isinstance(data, bytes) and (data.startswith(_IMAGE_MAGIC) or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
            images.append(data)
    media = Media()
    try:
        if video.ffmpeg() is not None:
            for item in post.videos:
                if len(media.clips) >= videos:
                    break
                if not item.src:
                    continue
                path = video.new_upload_path(app)
                if await _download(http, item.src, video.MAX_UPLOAD, path):
                    info = await video.probe(path)
                    if video.problem(info) is None:
                        media.clips.append((path, info))
                        continue
                path.unlink(missing_ok=True)
        if not images and media.clips:
            images = await _frames(media.clips[0][0], media.clips[0][1].duration)
        if images:
            stored = await _keep_photos(app, app[BOT], images)
            media.photos = [full for full, _ in stored][:MAX_PHOTOS]
            media.thumbs = [thumb for _, thumb in stored][:MAX_PHOTOS]
    except BaseException:
        media.drop()
        raise
    return media


def _queue_videos(app: web.Application, prop_id: int, media: Media) -> None:
    """The downloaded videos go the way an admin's upload goes: squeezed, kept in Telegram, added to the place."""
    if not media.clips:
        return
    chat = _storage_chat(app)
    for path, info in media.clips:
        video.start(app, db=app[DB], bot=app[BOT], prop_id=prop_id, user_id=chat, source=path, info=info)
    media.clips = []


async def _frames(path: Path, duration: float) -> list[bytes]:
    """Four pictures from a video, for a post that has no photos."""
    program = video.ffmpeg()
    if program is None:
        return []
    pictures = []
    for share in (0.12, 0.38, 0.62, 0.88):
        out = path.with_name(f"{path.stem}-{int(share * 100)}.jpg")
        process = await asyncio.create_subprocess_exec(
            program, "-hide_banner", "-nostdin", "-y", "-ss", f"{max(duration, 0) * share:.2f}", "-i", str(path),
            "-frames:v", "1", "-q:v", "3", str(out),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(process.wait(), 30)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
        if out.exists():
            pictures.append(out.read_bytes())
            out.unlink(missing_ok=True)
    return [picture for picture in pictures if picture.startswith(_IMAGE_MAGIC)]


def _chats(app: web.Application) -> list[int]:
    """Admins' own chats with the bot, where the photos and videos are sent to be kept (and deleted)."""
    state, settings = app[STATE], app[SETTINGS]
    chats = [state.chat] if state.chat else []
    return chats + [chat for chat in sorted(settings.admin_ids) if chat not in chats]


def _storage_chat(app: web.Application) -> int:
    chats = _chats(app)
    if not chats:
        raise ChannelError("no_admin_chat")
    return chats[0]


async def _retrying(call: Any, attempts: int = 4) -> Any:
    for attempt in range(attempts):
        try:
            return await call()
        except TelegramRetryAfter as error:  # too many photos at once: Telegram says how long to wait
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(min(error.retry_after, 120) + 1)
    return None


async def _keep_photos(app: web.Application, bot: Any, images: list[bytes]) -> list[tuple[str, str]]:
    """Telegram keeps the photos: one album to an admin's chat, its file ids kept, the album deleted."""
    if bot is None:
        raise ChannelError("no_bot")
    for chat in _chats(app):
        files = [BufferedInputFile(data, filename=f"photo{index}.jpg") for index, data in enumerate(images)]
        try:
            if len(files) == 1:
                messages = [await _retrying(partial(bot.send_photo, chat, files[0], disable_notification=True))]
            else:
                album = [InputMediaPhoto(media=item) for item in files]
                messages = await _retrying(partial(bot.send_media_group, chat, album, disable_notification=True))
        except TelegramForbiddenError:
            continue  # this admin has not started the bot (or blocked it)
        except TelegramRetryAfter:
            raise ChannelError("busy") from None  # Telegram still asks to wait: the rest are taken next time
        except TelegramAPIError as error:
            logger.warning("Cannot keep the channel's photos in Telegram: %s", error)
            return []
        app[STATE].chat = chat
        stored = []
        for message in messages:
            sizes = sorted(message.photo or [], key=lambda size: size.width * size.height)
            if sizes:
                full = sizes[-1].file_id
                stored.append((full, next((s.file_id for s in sizes if max(s.width, s.height) >= 600), full)))
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_messages(chat, [message.message_id for message in messages])
        await asyncio.sleep(ALBUM_PAUSE)  # Telegram counts the photos of an album as messages
        return stored
    raise ChannelError("no_admin_chat")


# ------------------------------------------------------------------ admins


async def _tell_admins(bot: Any, db: Database, settings: Settings, made: list[Property]) -> None:
    flats = sum(1 for prop in made if prop.kind == "apartment")
    for chat_id in await admin_targets(db, settings):
        lang = await admin_lang(db, settings, chat_id)
        text_ = t(lang, "adm_channel_new", n=len(made), houses=len(made) - flats, flats=flats)
        markup = None
        if chat_id > 0:  # Mini App buttons work only in private chats
            button = houses.app_button(settings, lang, "/admin/channel", "btn_channel_review")
            markup = InlineKeyboardMarkup(inline_keyboard=[[button]]) if button else None
        try:
            await deliver(bot, db, settings, chat_id, partial(bot.send_message, text=text_, reply_markup=markup))
        except TelegramAPIError as error:
            logger.warning("Cannot tell admin chat %s about the channel's new posts: %s", chat_id, error)


async def _view(ctx: Ctx) -> dict[str, Any]:
    state = ctx.app[STATE]
    name = await channel_name(ctx.db, ctx.settings)
    try:
        last = json.loads(await ctx.db.get_app_setting(STATUS_SETTING) or "null")
    except ValueError:
        last = None
    drafts = []
    for prop in await ctx.db.channel_drafts():
        item = admin_property(prop, ctx)
        if item["source"]:  # when the post was written, for the list
            row = await ctx.db.channel_post(item["source"]["channel"], item["source"]["post"])
            item["source"]["date"] = row["posted_at"] if row else None
        drafts.append(item)
    return {
        "name": name, "url": f"https://t.me/{name}" if name else None, "auto": await auto_on(ctx.db),
        "every": EVERY // 60, "days": DAYS, "running": state.running, "stage": state.stage, "done": state.done,
        "total": state.total, "last": last, "rate": _float(await ctx.db.get_app_setting(RATE_SETTING),
                                                           DEFAULT_TRY_RATE),
        "drafts": drafts,
    }


@endpoint(admin=True)
async def get_channel(ctx: Ctx) -> dict[str, Any]:
    return await _view(ctx)


@endpoint(admin=True)
async def save_channel(ctx: Ctx) -> dict[str, Any]:
    data = await body(ctx)
    if "name" in data:
        name = clean_name(text(data["name"], "name", max_len=120))
        if name is None:
            raise ApiError(400, "bad_channel")
        await ctx.db.set_app_setting(NAME_SETTING, name)
    if "auto" in data:
        await ctx.db.set_app_setting(AUTO_SETTING, "1" if flag(data["auto"]) else "0")
    return await _view(ctx)


@endpoint(admin=True)
async def check_channel(ctx: Ctx) -> dict[str, Any]:
    if not await channel_name(ctx.db, ctx.settings):
        raise ApiError(409, "no_channel")
    start(ctx.app)
    await asyncio.sleep(0)  # let it begin, so the answer already says «reading»
    return await _view(ctx)


@endpoint(admin=True)
async def show_drafts(ctx: Ctx) -> dict[str, Any]:
    """Show the channel's drafts to clients: the ones named in «ids», or all that have a price."""
    data = await body(ctx)
    ids = data.get("ids")
    chosen = [prop for prop in await ctx.db.channel_drafts()
              if prop.price > 0 and (not isinstance(ids, list) or prop.id in ids)]
    for prop in chosen:
        await ctx.db.update_property(prop.id, is_active=True)
        if prop.kind == "hostel":
            shown = await ctx.db.get_property(prop.id)
            if shown is not None:
                await ctx.db.sync_house_unit(shown)
    return {**await _view(ctx), "shown": len(chosen)}


# ------------------------------------------------------------------- set-up


async def _loop(app: web.Application) -> None:
    await asyncio.sleep(FIRST_DELAY)
    while True:
        try:
            if await auto_on(app[DB]):
                await sync(app)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("The channel check failed")
        await asyncio.sleep(EVERY)


async def _start_loop(app: web.Application) -> None:
    app[STATE].loop = asyncio.create_task(_loop(app))


async def _stop(app: web.Application) -> None:
    state = app[STATE]
    for task in (state.loop, state.task):
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task


def setup(app: web.Application) -> None:
    app[STATE] = Sync()
    app.router.add_get("/app/api/admin/channel", get_channel)
    app.router.add_post("/app/api/admin/channel", save_channel)
    app.router.add_post("/app/api/admin/channel/check", check_channel)
    app.router.add_post("/app/api/admin/channel/show", show_drafts)
    if app[BOT] is not None:
        app.on_startup.append(_start_loop)
    app.on_cleanup.append(_stop)
