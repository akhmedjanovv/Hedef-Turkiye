"""Houses and apartments read from the business's Telegram channel (web/miniapp/channel.py)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from bot.config import DEFAULT_CHANNEL, _channel
from tests.conftest import ADMIN
from web.miniapp import channel, video
from web.miniapp.channel import Post, clean_name, learn_rate, parse_page, read_listing

CLIENT = 777
JPEG = b"\xff\xd8\xff\xe0" + bytes(200)
MAP = "https://maps.app.goo.gl/{}?g_st=ac"

# Posts as the channel writes them (shortened).
ZEYREK = """Fatih Zeyrek mahallasi

▪3 xonali luks premium uy
▪2-qavat 75m²
▪4-5 kişilik oilalarga mo'ljallangan.
▪Fatih va Zeyrek masjidlariga, Fevzipaşa ko'çasiga yuriş masofasida joylashgan.

Lokatsa

Kunlik 110$

@Barohamim✍
@Aht_0007✍"""
MEVLANAKAPI = """Fatih Mevlanakapi mahallasi

▪3 xonali, Kiriş qavat
▪Aşyoli, Kamunalkalar oçiq kirib yaşaşga tayyor uy.

Lokatsa

Ijara 1000$
Depozit va komisyon to'lovlari bor!
Yillik ijara şartnomasi qilinadi!

@Aht_0007✍"""
ALI_QUSCI = """Fatih Ali Quşçi mahallasi

▪2 xonali  minus 1 qavat
▪Full aşyoli, barça mebel texnikasiga ega.

Lokatsa

Ijara 35.000tl
Depozit va komison bor!

@Aht_0007✍
@Barohamim✍

E'londa uy videosi bor!"""
SIRINEVLER = """Şirinevler Bahçelievler

▪2 xonali kiriş qavat 65m²
▪Uy qisman aşyoli holatda

Lokatsa

Ijara 30.000tl (600$)
Depozit va komisyon bor!

@Barohamim✍

Yillik ijara şartnomasi qilinadi!"""
KARAGUMRUK = """Fatih Karagumruk mahallasi

▪2-qavat, 3 xonali
▪Mehrimah va Kariye masjidlariga yuriş masofasida!

Lokatsa

Kunlik 125$
Eng kami 5 keçaga beriladi!

@Barohamim✍

Transfer xizmatlari faoliyatda!"""
OSMANBEY = """Şişli Osmanbey mahallasi

▪4 xona + 1 zal, 2 ta hammom, kir yuvish mashinasi va katta ekranli Smart TV (YouTube)

Lokatsa

Kunlik 175$"""
SULTANAHMET = """Fatih Sultanahmet mahallasi

▪Studya xona 25m²
▪2-3 kişi qolsa bo'ladi.

Lokatsa

Oylik Ijarasi 1400$ hamma to'lovlari içida"""
NIDAPARK = """Başakşehir Nidapark sitesi

▪3 xonali, 15-qavatda joylashgan
▪Mebelli va texnikali, barcha sharoitga ega
▪ Majmuada barcha sharoitlar mavjud: sauna, hovuz, avtoturargoh.

Lokatsa

Oylik, yillik va qisqa muddatga ham beriladi!

Yillik so'raganlar uçun, Ijara şartnomasi qilinadi!"""
ARMUTLU = """YALOVA, ARMUTLU DAM OLIŞ MASKANI

▪Oilangiz bilan yozda ham, qişda ham maroqli dam oliş uçun 3 xonali şinam uylarimizni taklif qilamiz!
▪Uyda 5-6 kişigaça bemalol joylaşiş mumkin!

Lokatsa

Kunlik 75$ dan boşlagan narxlar"""
FATIH_CYRILLIC = """Расмий "ЛЮКС ОТЕЛ АПАРТАМЕНТ"

БИНОДА 4 ТА ХОНАДОН
3 ХОНАЛИК
ХАММА ШАРОИТГА ЭГА.

Кунлик 90$ дан бошлаб
Энг ками 3 КУНГА берилади

Манзил:ФОТИХ МАСЖИДИ ЁНИДА
ФОТИХ/ИСТАНБУЛ"""
SALE = """Findikzade Sayıt Ömer mahallasi

▪1-qavat, 2 xonali  62m²
▪Kadastir: Kat mülkiyeti.

Lokatsa

Narxi 4.650.000tl (93.000$)

Vatandoşlik uchun foydalansa bo'ladi!"""
TRANSFER = """Istanbulda VIP Transfer –  Tezkor, Lüks va Ishonchli!

✅ 7/24 Aeroport Transfer: Istalgan vaqtda kutib olamiz va manzilingizga yetkazamiz.
✅ Katta Guruhlar: 10+ kishi uchun keng Mercedes Sprinter va shinam Vitolar.

@Aht_0007✍"""
GIVEN = "Бу уй берилди"


def _post(post_id: int, text: str, code: str = "") -> Post:
    links = [(MAP.format(code or f"place{post_id}"), "Lokatsa")] if "Lokatsa" in text else []
    links += [(f"https://t.me/{name}", f"@{name}") for name in ("Barohamim", "Aht_0007") if f"@{name}" in text]
    return Post(id=post_id, date=datetime.now(UTC), text=text, links=links)


# ------------------------------------------------------------------ the page


def _text_html(text: str, map_link: str) -> str:
    """The post's text the way t.me/s shows it: custom emoji, bullet pictures, links, <br/>."""
    lines = []
    for index, line in enumerate(text.split("\n")):
        if line.startswith("▪"):
            line = '<i class="emoji" style="background-image:url(\'//telegram.org/img/emoji/40/E296AA.png\')">' \
                   "<b>▪</b></i>️" + line[1:]
        if line == "Lokatsa":
            line = f'<tg-emoji emoji-id="5"><i class="emoji"><b>📱</b></i></tg-emoji><a href="{map_link}" ' \
                   'target="_blank" rel="noopener">Lokatsa</a>'
        for name in ("Barohamim", "Aht_0007"):
            line = line.replace(f"@{name}", f'<a href="https://t.me/{name}">@{name}</a>')
        if index == 0:
            line = '<tg-emoji emoji-id="1"><i class="emoji"><b>🔠</b></i></tg-emoji>' * 3 + " " + line
        lines.append(line.replace("&", "&amp;"))
    return "<br/>".join(lines)


def _post_html(post_id: int, text: str, *, base: str, when: datetime, code: str = "", photos: int = 0,
               videos: tuple[str, ...] = ()) -> str:
    media = "".join(
        '<a class="tgme_widget_message_photo_wrap grouped_media_wrap blured js-message_photo" '
        f"style=\"left:0px;top:0px;width:225px;height:338px;background-image:url('{base}/file/{post_id}-{n}.jpg')\" "
        f'data-ratio="0.75" href="https://t.me/Hedef_Turkiye/{post_id + n}?single">'
        '<div class="grouped_media_helper"><div class="tgme_widget_message_photo grouped_media"></div></div></a>'
        for n in range(photos)
    )
    for src in videos:
        player = f'<video src="{src}" class="tgme_widget_message_video js-message_video"></video>' if src else ""
        media += (
            '<a class="tgme_widget_message_video_player grouped_media_wrap blured js-message_video_player" '
            f'href="https://t.me/Hedef_Turkiye/{post_id}?single">'
            f"<i class=\"tgme_widget_message_video_thumb\" style=\"background-image:url('{base}/file/thumb.jpg')\"></i>"
            f'<div class="tgme_widget_message_video_wrap grouped_media js-message_video_wrap">{player}</div>'
            '<div class="message_video_play js-message_video_play"></div>'
            '<time class="message_video_duration js-message_video_duration">0:28</time>'
            '<div class="message_media_not_supported_wrap"><div class="message_media_not_supported">'
            '<span class="message_media_view_in_telegram">VIEW IN TELEGRAM</span></div></div></a>'
        )
    map_link = MAP.format(code or f"place{post_id}")
    return (
        '<div class="tgme_widget_message_wrap js-widget_message_wrap">'
        f'<div class="tgme_widget_message text_not_supported_wrap js-widget_message" data-post="Hedef_Turkiye/{post_id}">'
        '<div class="tgme_widget_message_user"><a href="https://t.me/Hedef_Turkiye">'
        f'<i class="tgme_widget_message_user_photo"><img src="{base}/file/me.jpg"></i></a></div>'
        '<div class="tgme_widget_message_bubble"><div class="tgme_widget_message_author accent_color">'
        '<a class="tgme_widget_message_owner_name" href="https://t.me/Hedef_Turkiye"><span dir="auto">'
        "Hedef Global Group</span></a></div>"
        f'<div class="tgme_widget_message_grouped_wrap"><div class="tgme_widget_message_grouped">{media}</div></div>'
        f'<div class="tgme_widget_message_text js-message_text" dir="auto">{_text_html(text, map_link)}</div>'
        '<div class="tgme_widget_message_footer compact js-message_footer"><div class="tgme_widget_message_info">'
        '<span class="tgme_widget_message_views">1.2K</span><span class="tgme_widget_message_meta">'
        f'<a class="tgme_widget_message_date" href="https://t.me/Hedef_Turkiye/{post_id}">'
        f'<time datetime="{when.isoformat()}" class="time">10:00</time></a></span></div></div>'
        "</div></div></div>"
    )


def _page(*posts: str, before: int | None = None) -> str:
    prev = f'<link rel="prev" href="/s/Hedef_Turkiye?before={before}">' if before else ""
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8">{prev}</head><body>'
            f'<section class="tgme_channel_history js-message_history">{"".join(posts)}</section></body></html>')


def test_a_page_of_the_channel_is_read():
    when = datetime(2026, 12, 24, 7, 30, tzinfo=UTC)
    html = _page(
        _post_html(2778, ZEYREK, base="https://cdn4.telesco.pe", when=when, code="dzNAMHrQrqDnxkji7", photos=2),
        _post_html(2788, KARAGUMRUK, base="https://cdn4.telesco.pe", when=when,
                   videos=("https://cdn4.telesco.pe/file/clip.mp4", "")),
        before=2773,
    )
    posts, before = parse_page(html)
    assert before == 2773
    assert [post.id for post in posts] == [2778, 2788]
    zeyrek, karagumruk = posts
    assert zeyrek.date == when
    assert zeyrek.photos == ["https://cdn4.telesco.pe/file/2778-0.jpg", "https://cdn4.telesco.pe/file/2778-1.jpg"]
    assert zeyrek.text.split("\n")[0] == "Fatih Zeyrek mahallasi"  # the custom emoji's stand-in letters are dropped
    assert "▪3 xonali luks premium uy" in zeyrek.text and "Kunlik 110$" in zeyrek.text
    assert zeyrek.links[0] == ("https://maps.app.goo.gl/dzNAMHrQrqDnxkji7?g_st=ac", "Lokatsa")
    assert ("https://t.me/Barohamim", "@Barohamim") in zeyrek.links
    assert karagumruk.photos == []
    assert [(item.src, item.duration) for item in karagumruk.videos] == [
        ("https://cdn4.telesco.pe/file/clip.mp4", "0:28"), ("", "0:28")]
    assert karagumruk.videos[0].thumb == "https://cdn4.telesco.pe/file/thumb.jpg"


# ------------------------------------------------------------------ the offer


@pytest.mark.parametrize(("text", "expected"), [
    (ZEYREK, {"kind": "hostel", "price": 110, "district": "Fatih", "name": "Zeyrek, 3 xonali", "bedrooms": 3,
              "area": 75, "floor": "2", "max_guests": 5, "min_nights": 0, "lang": "uz_latn"}),
    (MEVLANAKAPI, {"kind": "apartment", "price": 1000, "district": "Fatih", "name": "Mevlanakapi, 3 xonali",
                   "floor": "0", "min_months": 12, "amenities": ["furnished"]}),
    (ALI_QUSCI, {"kind": "apartment", "price": 700, "price_text": "35 000 TL", "floor": "-1", "bedrooms": 2,
                 "name": "Ali Quşçi, 2 xonali"}),
    (SIRINEVLER, {"kind": "apartment", "price": 600, "price_text": "", "district": "Bahçelievler",
                  "name": "Şirinevler, 2 xonali", "area": 65, "amenities": [], "min_months": 12}),
    (KARAGUMRUK, {"kind": "hostel", "price": 125, "min_nights": 5, "floor": "2"}),
    (OSMANBEY, {"kind": "hostel", "price": 175, "district": "Şişli", "bedrooms": 4, "name": "Osmanbey, 4+1",
                "amenities": ["washer", "tv"]}),
    (SULTANAHMET, {"kind": "apartment", "price": 1400, "layout": "1+0", "bedrooms": 1, "area": 25, "max_guests": 3,
                   "name": "Sultanahmet, studiya"}),
    (NIDAPARK, {"kind": "apartment", "price": 0, "district": "Başakşehir", "floor": "15", "min_months": 0,
                "amenities": ["furnished", "parking"]}),
    (ARMUTLU, {"kind": "hostel", "price": 75, "district": "Yalova", "max_guests": 6, "name": "Armutlu dam oliş maskani, 3 xonali"}),
    (FATIH_CYRILLIC, {"kind": "hostel", "price": 90, "district": "Fatih", "lang": "uz_cyrl", "min_nights": 3,
                      "bedrooms": 3, "address": "Фотих масжиди ёнида"}),
])
def test_an_offer_is_sorted_by_its_price(text, expected):
    listing = read_listing(_post(1, text), districts=("Fatih", "Zeytinburnu"))
    assert listing is not None
    assert {key: getattr(listing, key) for key in expected} == expected


def test_the_text_kept_for_the_app_has_no_authors_links_or_ads():
    listing = read_listing(_post(1, ALI_QUSCI))
    assert listing is not None
    assert listing.description == (
        "▪ 2 xonali  minus 1 qavat\n▪ Full aşyoli, barça mebel texnikasiga ega.\n\n"
        "Ijara 35.000tl\nDepozit va komison bor!"
    )
    assert listing.address == "Fatih Ali Quşçi mahallasi" and listing.map_link == "https://maps.app.goo.gl/place1"
    # A price in dollars is left out (the app shows it, and keeps it up to date); a line that says more stays.
    zeyrek, studio = read_listing(_post(1, ZEYREK)), read_listing(_post(1, SULTANAHMET))
    assert zeyrek and studio
    assert "110$" not in zeyrek.description
    assert zeyrek.description.endswith("Fevzipaşa ko'çasiga yuriş masofasida joylashgan.")
    assert studio.description.endswith("Oylik Ijarasi 1400$ hamma to'lovlari içida")


@pytest.mark.parametrize("text", [SALE, TRANSFER, GIVEN, "Berildi", "🎉 Telegram botimiz ishga tushdi!"])
def test_posts_that_offer_no_place_to_rent_are_skipped(text):
    assert read_listing(_post(1, text)) is None


def test_the_lira_rate_is_learned_from_a_price_written_both_ways():
    assert learn_rate(_post(1, SIRINEVLER)) == 50
    assert learn_rate(_post(1, ALI_QUSCI)) is None
    listing = read_listing(_post(1, ALI_QUSCI), rate=40)
    assert listing is not None and listing.price == 880  # 35 000 / 40, rounded to 10


def test_the_same_place_posted_again_has_the_same_key():
    first = read_listing(_post(2585, ZEYREK, "dzNAMHrQrqDnxkji7"))
    again = read_listing(_post(2778, ZEYREK.replace("110$", "120$"), "dzNAMHrQrqDnxkji7"))
    other_flat = read_listing(_post(2779, ZEYREK.replace("3 xonali", "2 xonali"), "dzNAMHrQrqDnxkji7"))
    assert first and again and other_flat
    assert first.key == again.key != other_flat.key


@pytest.mark.parametrize(("raw", "name"), [
    ("https://t.me/Hedef_Turkiye", "Hedef_Turkiye"), ("@Hedef_Turkiye", "Hedef_Turkiye"),
    ("t.me/s/Hedef_Turkiye?before=10", "Hedef_Turkiye"), ("", ""), ("not a channel!", None), ("ab", None),
])
def test_a_channel_is_named_by_its_link_or_name(raw, name):
    assert clean_name(raw) == name


def test_the_setting_reads_the_business_channel_unless_turned_off():
    assert _channel(None) == DEFAULT_CHANNEL == "Hedef_Turkiye"
    assert _channel("off") == _channel("-") == _channel("") == ""
    assert _channel("https://t.me/Other_Channel") == "Other_Channel"
    assert _channel("bad name!") == ""


# ------------------------------------------------------------------ importing


class Channel:
    """A stand-in for t.me/s/<channel> and Telegram's file server."""

    def __init__(self) -> None:
        self.pages: dict[str, str] = {}
        self.files: dict[str, bytes] = {}
        self.asked: list[str] = []
        self.server: TestServer | None = None

    @property
    def base(self) -> str:
        assert self.server is not None
        return str(self.server.make_url("")).rstrip("/")

    async def page(self, request: web.Request) -> web.Response:
        self.asked.append(request.path_qs)
        key = request.query.get("before", "")
        if key not in self.pages:
            return web.Response(status=404)
        return web.Response(text=self.pages[key], content_type="text/html")

    async def file(self, request: web.Request) -> web.Response:
        data = self.files.get(request.match_info["name"], JPEG)
        return web.Response(body=data, content_type="image/jpeg")


@pytest.fixture
async def stand_in(monkeypatch):
    fake = Channel()
    app = web.Application()
    app.router.add_get("/s/Hedef_Turkiye", fake.page)
    app.router.add_get("/file/{name}", fake.file)
    fake.server = TestServer(app)
    await fake.server.start_server()
    monkeypatch.setattr(channel, "PAGE_URL", fake.base + "/s/{name}")
    monkeypatch.setattr(channel, "MEDIA_HOSTS", ("127.0.0.1",))
    monkeypatch.setattr(channel, "PAGE_PAUSE", 0)
    monkeypatch.setattr(channel, "ALBUM_PAUSE", 0)

    async def expand(url: str) -> str | None:  # where maps.app.goo.gl would send the browser
        return "https://www.google.com/maps/place/Zeyrek/@41.019312,28.949735,17z"

    monkeypatch.setattr(channel, "expand_link", expand)
    yield fake
    await fake.server.close()


async def _drafts(app_api) -> dict[str, dict]:
    view = await app_api.ok(ADMIN, "admin/channel")
    return {item["name"]: item for item in view["drafts"]}


async def test_the_channel_s_offers_become_hidden_drafts_that_admins_show(app_api, stand_in):
    app = app_api.client.app
    now = datetime.now(UTC)
    base = stand_in.base
    stand_in.pages[""] = _page(
        _post_html(2770, GIVEN, base=base, when=now - timedelta(days=3)),
        _post_html(2771, TRANSFER, base=base, when=now - timedelta(days=3), photos=1),
        _post_html(2772, SALE, base=base, when=now - timedelta(days=3), photos=2),
        _post_html(2773, MEVLANAKAPI, base=base, when=now - timedelta(days=2), photos=4),
        _post_html(2778, ZEYREK, base=base, when=now - timedelta(days=1), code="dzNAMHrQrqDnxkji7", photos=8),
        before=2770,
    )
    stand_in.pages["2770"] = _page(
        _post_html(2585, ZEYREK.replace("110$", "100$"), base=base, when=now - timedelta(days=40),
                   code="dzNAMHrQrqDnxkji7", photos=3),
        _post_html(2648, ALI_QUSCI, base=base, when=now - timedelta(days=30), photos=2),
        _post_html(2629, NIDAPARK, base=base, when=now - timedelta(days=20), photos=1),
        _post_html(2400, OSMANBEY, base=base, when=now - timedelta(days=90), photos=1),  # too old
        before=2400,
    )
    assert (await app_api.post(CLIENT, "admin/channel")).status == 403
    view = await app_api.ok(ADMIN, "admin/channel", {"name": "https://t.me/Hedef_Turkiye"})
    assert view["name"] == "Hedef_Turkiye" and view["auto"] is True and view["drafts"] == []

    result = await channel.sync(app)

    assert result["ok"] is True and result["error"] == ""
    assert result["pages"] == 2 and result["new"] == 4 and result["updated"] == 0
    assert stand_in.asked == ["/s/Hedef_Turkiye", "/s/Hedef_Turkiye?before=2770"]
    drafts = await _drafts(app_api)
    assert set(drafts) == {"Zeyrek, 3 xonali", "Mevlanakapi, 3 xonali", "Ali Quşçi, 2 xonali", "Nidapark sitesi, 3 xonali"}
    zeyrek = drafts["Zeyrek, 3 xonali"]
    assert zeyrek["kind"] == "hostel" and zeyrek["price"] == 110  # the newer post's price, one draft for both
    assert zeyrek["is_active"] is False and zeyrek["listed"] is False
    assert zeyrek["district"] == "Fatih" and zeyrek["min_nights"] == 3 and zeyrek["max_guests"] == 5
    assert (zeyrek["lat"], zeyrek["lon"]) == (41.019312, 28.949735)
    assert len(zeyrek["photos"]) == 8 and zeyrek["source"]["url"] == "https://t.me/Hedef_Turkiye/2778"
    assert zeyrek["description"]["uz_latn"].startswith("▪ 3 xonali luks premium uy")
    assert drafts["Mevlanakapi, 3 xonali"]["kind"] == "apartment"
    assert drafts["Mevlanakapi, 3 xonali"]["min_months"] == 12
    assert drafts["Ali Quşçi, 2 xonali"]["price"] == 700
    assert drafts["Nidapark sitesi, 3 xonali"]["price"] == 0 and "no_price" in drafts["Nidapark sitesi, 3 xonali"]["warnings"]
    assert (await app_api.db.channel_post("Hedef_Turkiye", 2585))["state"] == "older"
    assert (await app_api.db.channel_post("Hedef_Turkiye", 2772))["state"] == "skipped"
    assert await app_api.db.channel_post("Hedef_Turkiye", 2400) is None
    assert await app_api.db.house_unit(zeyrek["id"]) is not None  # bookable as a whole house once it is shown

    # The admins hear about it once, with a button to the drafts; the photos' album is gone from their chat.
    messages = app_api.session.chat(ADMIN)
    assert len(messages) == 1 and "4" in messages[0].text and "Каналдан" in messages[0].text
    button = messages[0].buttons()[0]
    assert button.web_app is not None and button.web_app.url.endswith("/admin/channel")

    # Clients see nothing yet.
    await app_api.open_app()
    assert (await app_api.ok(CLIENT, "houses"))["items"] == []

    # Nothing new: the first page only, and no second message.
    stand_in.asked.clear()
    result = await channel.sync(app)
    assert result["new"] == 0 and result["posts"] == 0 and stand_in.asked == ["/s/Hedef_Turkiye"]
    assert len(app_api.session.chat(ADMIN)) == 1

    # A newer post of the Zeyrek house with a new price updates its draft; the admins edited Mevlanakapi's
    # price, so the channel's newer post leaves it; a draft they deleted does not come back.
    mevlanakapi, ali = drafts["Mevlanakapi, 3 xonali"], drafts["Ali Quşçi, 2 xonali"]
    await app_api.ok(ADMIN, f"admin/properties/{mevlanakapi['id']}", {"price": 950})
    assert (await app_api.post(ADMIN, f"admin/properties/{ali['id']}/delete")).status == 200
    first_page = stand_in.pages[""]
    stand_in.pages[""] = _page(  # t.me/s shows the newest posts: the ones read before are on it too
        first_page[first_page.index('<div class="tgme_widget_message_wrap'):first_page.index("</section>")],
        _post_html(2800, ZEYREK.replace("110$", "120$"), base=base, when=now, code="dzNAMHrQrqDnxkji7", photos=2),
        _post_html(2801, MEVLANAKAPI.replace("1000$", "1100$"), base=base, when=now, code="place2773", photos=2),
        _post_html(2802, ALI_QUSCI, base=base, when=now, code="place2648", photos=2),
        before=2770,
    )
    result = await channel.sync(app)
    assert result["new"] == 0 and result["updated"] == 1
    drafts = await _drafts(app_api)
    assert drafts["Zeyrek, 3 xonali"]["price"] == 120 and len(drafts["Zeyrek, 3 xonali"]["photos"]) == 8
    assert drafts["Zeyrek, 3 xonali"]["source"]["post"] == 2800
    assert drafts["Mevlanakapi, 3 xonali"]["price"] == 950
    assert (await app_api.db.channel_post("Hedef_Turkiye", 2801))["state"] == "changed"
    assert "Ali Quşçi, 2 xonali" not in drafts
    assert (await app_api.db.channel_post("Hedef_Turkiye", 2802))["state"] == "deleted"

    # Posted once more without a price: the price there is stays.
    stand_in.pages[""] = _page(
        _post_html(2810, ZEYREK.replace("Kunlik 110$", "Kunlik narxini so'rang"), base=base, when=now,
                   code="dzNAMHrQrqDnxkji7", photos=1),
        _post_html(2800, ZEYREK.replace("110$", "120$"), base=base, when=now, code="dzNAMHrQrqDnxkji7", photos=2),
        before=2770,
    )
    assert (await channel.sync(app))["new"] == 0
    assert (await _drafts(app_api))["Zeyrek, 3 xonali"]["price"] == 120

    # «Show all»: the drafts with a price go to clients, the one without stays hidden.
    shown = await app_api.ok(ADMIN, "admin/channel/show", {})
    assert shown["shown"] == 2 and [item["name"] for item in shown["drafts"]] == ["Nidapark sitesi, 3 xonali"]
    houses = (await app_api.ok(CLIENT, "houses"))["items"]
    assert [item["name"] for item in houses] == ["Zeyrek, 3 xonali"]
    status = json.loads(await app_api.db.get_app_setting(channel.STATUS_SETTING))
    assert status["ok"] is True and status["channel"] == "Hedef_Turkiye"

    # Hidden again later (say, it is let): it is not «new from the channel» again.
    await app_api.ok(ADMIN, f"admin/properties/{zeyrek['id']}", {"is_active": False})
    assert [item["name"] for item in (await app_api.ok(ADMIN, "admin/channel"))["drafts"]] == ["Nidapark sitesi, 3 xonali"]
    assert (await app_api.ok(ADMIN, "admin/board"))["channel_new"] == 1


async def test_a_missing_channel_or_no_admin_chat_is_reported(app_api, stand_in):
    app = app_api.client.app
    await app_api.ok(ADMIN, "admin/channel", {"name": "Hedef_Turkiye"})
    result = await channel.sync(app)  # the stand-in has no pages yet: like a channel that is not public
    assert result["ok"] is False and result["error"] == "not_found"
    view = await app_api.ok(ADMIN, "admin/channel")
    assert view["last"]["error"] == "not_found" and view["running"] is False

    assert (await app_api.post(ADMIN, "admin/channel", {"name": "no such channel!"})).status == 400
    off = await app_api.ok(ADMIN, "admin/channel", {"name": "", "auto": False})
    assert off["name"] == "" and off["auto"] is False
    reply = await app_api.post(ADMIN, "admin/channel/check")
    assert reply.status == 409 and reply.error == "no_channel"

    await app_api.ok(ADMIN, "admin/channel", {"name": "Hedef_Turkiye"})
    stand_in.pages[""] = _page(_post_html(2778, ZEYREK, base=stand_in.base, when=datetime.now(UTC), photos=2))
    app_api.session.blocked.add(ADMIN)  # the only admin has not started the bot: nowhere to keep the photos
    result = await channel.sync(app)
    assert result["ok"] is False and result["error"] == "no_admin_chat"
    assert await app_api.db.channel_drafts() == []  # nothing half made, and the post is read again next time
    assert await app_api.db.channel_post("Hedef_Turkiye", 2778) is None
    app_api.session.blocked.clear()
    result = await channel.sync(app)
    assert result["ok"] is True and result["new"] == 1


async def test_check_now_reads_in_the_background(app_api, stand_in):
    stand_in.pages[""] = _page(_post_html(2778, ZEYREK, base=stand_in.base, when=datetime.now(UTC), photos=1))
    await app_api.ok(ADMIN, "admin/channel", {"name": "Hedef_Turkiye"})
    view = await app_api.ok(ADMIN, "admin/channel/check", {})
    assert view["running"] is True
    for _ in range(300):
        view = await app_api.ok(ADMIN, "admin/channel")
        if not view["running"]:
            break
        await asyncio.sleep(0.05)
    assert view["running"] is False and view["last"]["ok"] is True and [item["name"] for item in view["drafts"]] == ["Zeyrek, 3 xonali"]


async def test_a_post_with_only_a_video_gets_pictures_from_it(app_api, stand_in, tmp_path):
    program = video.ffmpeg()
    if program is None:
        pytest.skip("no ffmpeg here")
    clip = tmp_path / "clip.mp4"
    made = await asyncio.create_subprocess_exec(
        program, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25",
        "-t", "2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(clip))
    assert await made.wait() == 0
    stand_in.files["clip.mp4"] = clip.read_bytes()
    stand_in.pages[""] = _page(_post_html(2743, ALI_QUSCI, base=stand_in.base, when=datetime.now(UTC),
                                          videos=(stand_in.base + "/file/clip.mp4", "")))
    await app_api.ok(ADMIN, "admin/channel", {"name": "Hedef_Turkiye"})
    result = await channel.sync(app_api.client.app)
    assert result["new"] == 1
    draft = (await _drafts(app_api))["Ali Quşçi, 2 xonali"]
    assert len(draft["photos"]) == 4  # pictures from the video, as the post has no photos
    for _ in range(300):
        draft = await app_api.ok(ADMIN, f"admin/properties/{draft['id']}")
        if not draft["video_jobs"]:
            break
        await asyncio.sleep(0.1)
    assert len(draft["videos"]) == 1  # the video that has no address on the page is not taken
    assert next(message.text for message in app_api.session.chat(ADMIN)).startswith("📣")
