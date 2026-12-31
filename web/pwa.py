"""The platform as an app on the phone: the manifest, the service worker and the page shown offline.

Chrome (Android, computers) offers to install it by itself; on an iPhone it is added from Safari's
«Share» menu. The banner that tells people how sits on the home and sign-in pages (static/app.js).

The service worker never touches the Telegram Mini App (/app/...): it only answers the platform's
page visits (from the network, or with the offline page when there is none) and its static files.
Pages with money in them are never stored on the phone.
"""

from __future__ import annotations

import hashlib
import json
from functools import partial

from aiohttp import web

from web.auth import SESSION_COOKIE, load_session
from web.i18n import SCRIPTS, translator
from web.keys import JINJA, STORE
from web.render import COMPANY_NAME, WEB_DIR, render

PUBLIC_PATHS = ("/manifest.webmanifest", "/sw.js", "/offline")
THEME_COLOR = "#0F1B2D"  # the dark top bar: the phone's status bar takes it
BACKGROUND_COLOR = "#F3F5F4"
ICONS = (
    ("/static/icons/icon-192.png", 192, "any"),
    ("/static/icons/icon-512.png", 512, "any"),
    ("/static/icons/maskable-192.png", 192, "maskable"),
    ("/static/icons/maskable-512.png", 512, "maskable"),
)
# Long-pressing the app's icon offers these.
SHORTCUTS = (("Кирим", "/tx/new?kind=in"), ("Чиқим", "/tx/new?kind=out"), ("Ҳисоботлар", "/reports"))


def setup(app: web.Application) -> None:
    app.router.add_get("/manifest.webmanifest", manifest)
    app.router.add_get("/sw.js", service_worker)
    app.router.add_get("/offline", offline_page)


async def _script(request: web.Request) -> str:
    """Cyrillic or Latin: asked for in the link, or the signed-in person's choice."""
    asked = request.query.get("s", "")
    if asked in SCRIPTS:
        return asked
    session = await load_session(request.app[STORE], request.cookies.get(SESSION_COOKIE))
    return session.user.script if session else SCRIPTS[0]


async def manifest(request: web.Request) -> web.Response:
    gettext = translator(await _script(request))
    data = {
        "id": "/",
        "name": COMPANY_NAME,
        "short_name": COMPANY_NAME,  # a phone cuts it to fit under the icon
        "description": gettext("Кирим-чиқим, кассалар, ижара, трансферлар ва ҳисоботлар"),
        "lang": "uz",
        "dir": "ltr",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": BACKGROUND_COLOR,
        "theme_color": THEME_COLOR,
        "icons": [{"src": src, "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
                  for src, size, purpose in ICONS],
        "shortcuts": [{"name": gettext(name), "url": url,
                       "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png"}]}
                      for name, url in SHORTCUTS],
    }
    return web.json_response(data, content_type="application/manifest+json",
                             dumps=partial(json.dumps, ensure_ascii=False))


def _version(jinja_version: str) -> str:
    """Changes whenever something the service worker keeps changes, so phones fetch it again."""
    digest = hashlib.sha256(jinja_version.encode())
    for path in (WEB_DIR / "templates" / "sw.js", WEB_DIR / "templates" / "offline.html",
                 WEB_DIR / "templates" / "base.html", *sorted((WEB_DIR / "static" / "icons").glob("*.png"))):
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


async def service_worker(request: web.Request) -> web.Response:
    env = request.app[JINJA]
    static = env.globals["static_version"]
    version = _version(static)
    keep = ["/offline", f"/static/app.css?v={static}", f"/static/app.js?v={static}", "/static/favicon.svg",
            "/static/icons/icon-192.png"]
    text = env.get_template("sw.js").render(version=version, keep=json.dumps(keep))
    # «no-cache»: the phone asks every time whether the worker changed (a new version after a deploy).
    return web.Response(text=text, content_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


async def offline_page(request: web.Request) -> web.Response:
    """Kept by the service worker and shown when a page cannot be loaded (no internet)."""
    return await render(request, "offline.html", {"_": translator(await _script(request))})
