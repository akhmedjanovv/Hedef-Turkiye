"""Bot settings, read from environment variables or the ``.env`` file."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from bot.constants import DEFAULT_DISTRICTS, LANGS

BASE_DIR = Path(__file__).resolve().parent.parent
# The business's Telegram channel: its posts about houses and apartments become drafts in the app.
DEFAULT_CHANNEL = "Hedef_Turkiye"


def _ids(raw: str) -> frozenset[int]:
    return frozenset(int(part) for part in re.split(r"[,;\s]+", raw or "") if re.fullmatch(r"-?\d+", part))


def _optional_int(raw: str) -> int | None:
    raw = (raw or "").strip()
    return int(raw) if re.fullmatch(r"-?\d+", raw) else None


def _optional_float(raw: str) -> float | None:
    raw = (raw or "").strip().replace(",", ".")
    try:
        return float(raw) if raw else None
    except ValueError:
        return None


def _bool(raw: str, default: bool) -> bool:
    raw = (raw or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _districts(raw: str) -> tuple[str, ...]:
    """'Fatih, Zeytinburnu' → ('Fatih', 'Zeytinburnu'); duplicates are dropped."""
    names: dict[str, str] = {}
    for part in (raw or "").split(","):
        name = " ".join(part.split())
        if name:
            names.setdefault(name.casefold(), name)
    return tuple(names.values()) or DEFAULT_DISTRICTS


def _handle(raw: str) -> str:
    """Turn '@name' or 'https://t.me/name' into 'name'."""
    value = (raw or "").strip()
    value = re.sub(r"^(https?://)?(www\.)?(t\.me|telegram\.me|instagram\.com)/", "", value)
    return value.strip("@/ ")


def _channel(raw: str | None) -> str:
    """CHANNEL: a link or @name; not set at all → the business's channel; «off» or «-» → none."""
    if raw is None:
        return DEFAULT_CHANNEL
    value = (raw or "").strip()
    if value.lower() in {"", "-", "0", "off", "no", "none"}:
        return ""
    value = re.sub(r"^(https?://)?(www\.)?(t\.me|telegram\.me)/(s/)?", "", value, flags=re.IGNORECASE)
    value = value.strip("@/ ").split("/")[0]
    return value if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{3,31}", value) else ""


def _cloudflare_account(raw: str) -> str:
    """CLOUDFLARE_ACCOUNT_ID: 32 hex characters, only needed when the token sees several accounts."""
    value = (raw or "").strip().lower()
    return value if re.fullmatch(r"[0-9a-f]{32}", value) else ""


def _base_url(raw: str, railway_domain: str) -> str:
    """WEB_BASE_URL, or the domain Railway generated for the service."""
    value = (raw or "").strip().rstrip("/")
    if value and not re.match(r"^https?://", value):
        value = "https://" + value
    domain = (railway_domain or "").strip().strip("/")
    return value or (f"https://{domain}" if domain else "")


@dataclass(frozen=True)
class Settings:
    bot_token: str = ""
    admin_ids: frozenset[int] = frozenset()
    admin_chat_id: int | None = None
    default_lang: str = "uz_cyrl"
    db_path: Path = BASE_DIR / "data" / "bot.db"
    brand_name: str = "Hedef Türkiye"
    currency: str = "$"
    contact_phone: str = ""
    contact_telegram: str = ""
    contact_whatsapp: str = ""
    contact_instagram: str = ""
    office_address: str = ""
    office_lat: float | None = None
    office_lon: float | None = None
    working_hours: str = "24/7"
    seed_demo: bool = True
    # Off: clients browse places and ask the admin for prices. On: prices and booking in the bot.
    booking_enabled: bool = False
    districts: tuple[str, ...] = DEFAULT_DISTRICTS
    # The accounting web platform runs in the same process as the bot (see web/).
    web_enabled: bool = True
    web_port: int = 8080
    web_base_url: str = ""  # e.g. https://name.up.railway.app — the /panel links point here
    channel: str = ""  # the Telegram channel whose posts about places become drafts in the app
    # With a Cloudflare API token the server puts the platform on its own workers.dev address (web/cloudflare).
    cloudflare_token: str = field(default="", repr=False)
    cloudflare_account: str = ""

    @property
    def telegram_url(self) -> str | None:
        return f"https://t.me/{self.contact_telegram}" if self.contact_telegram else None

    @property
    def whatsapp_url(self) -> str | None:
        digits = re.sub(r"\D", "", self.contact_whatsapp)
        return f"https://wa.me/{digits}" if digits else None

    @property
    def instagram_url(self) -> str | None:
        return f"https://instagram.com/{self.contact_instagram}" if self.contact_instagram else None

    @property
    def has_office_location(self) -> bool:
        return self.office_lat is not None and self.office_lon is not None

    def notification_targets(self) -> list[int]:
        """Where new orders and client messages go: the admin group, or every admin."""
        if self.admin_chat_id:
            return [self.admin_chat_id]
        return sorted(self.admin_ids)

    @classmethod
    def from_env(cls, env_file: Path | None = BASE_DIR / ".env") -> Settings:
        if env_file is not None and env_file.exists():
            load_dotenv(env_file)
        env = os.environ.get
        lang = env("DEFAULT_LANG", "").strip()
        db_path = Path(env("DB_PATH", "").strip() or BASE_DIR / "data" / "bot.db")
        if not db_path.is_absolute():
            db_path = BASE_DIR / db_path
        return cls(
            bot_token=env("BOT_TOKEN", "").strip(),
            admin_ids=_ids(env("ADMIN_IDS", "")),
            admin_chat_id=_optional_int(env("ADMIN_CHAT_ID", "")),
            default_lang=lang if lang in LANGS else "uz_cyrl",
            db_path=db_path,
            brand_name=env("BRAND_NAME", "").strip() or "Hedef Türkiye",
            currency=env("CURRENCY", "").strip() or "$",
            contact_phone=env("CONTACT_PHONE", "").strip(),
            contact_telegram=_handle(env("CONTACT_TELEGRAM", "")),
            contact_whatsapp=env("CONTACT_WHATSAPP", "").strip(),
            contact_instagram=_handle(env("CONTACT_INSTAGRAM", "")),
            office_address=env("OFFICE_ADDRESS", "").strip(),
            office_lat=_optional_float(env("OFFICE_LAT", "")),
            office_lon=_optional_float(env("OFFICE_LON", "")),
            working_hours=env("WORKING_HOURS", "").strip() or "24/7",
            seed_demo=_bool(env("SEED_DEMO_DATA", ""), True),
            booking_enabled=_bool(env("BOOKING_ENABLED", ""), False),
            districts=_districts(env("DISTRICTS", "")),
            web_enabled=_bool(env("WEB_ENABLED", ""), True),
            web_port=_optional_int(env("PORT", "")) or _optional_int(env("WEB_PORT", "")) or 8080,
            web_base_url=_base_url(env("WEB_BASE_URL", ""), env("RAILWAY_PUBLIC_DOMAIN", "")),
            channel=_channel(env("CHANNEL")),
            cloudflare_token=env("CLOUDFLARE_API_TOKEN", "").strip(),
            cloudflare_account=_cloudflare_account(env("CLOUDFLARE_ACCOUNT_ID", "")),
        )
