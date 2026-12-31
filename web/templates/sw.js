/* The platform's service worker: makes it an installable app and shows a page when there is no internet.
   Pages are always loaded from the server (money must be current, and nothing private is stored on the
   phone); only the offline page and the static files are kept. The Telegram Mini App (/app) is left alone. */
"use strict";

const VERSION = "hisob-{{ version }}";
const OFFLINE = "/offline";
const KEEP = {{ keep }};

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(VERSION).then((cache) => cache.addAll(KEEP)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((name) => name !== VERSION).map((name) => caches.delete(name))))
      .then(() => self.clients.claim())
  );
});

function isMiniApp(path) {
  return path === "/app" || path.startsWith("/app/");
}

// A page: from the server; without internet, the offline page (it has «Try again» and «Back»).
async function page(request) {
  try {
    return await fetch(request);
  } catch (error) {
    const offline = await caches.match(OFFLINE);
    return offline || Response.error();
  }
}

// A static file: a versioned one (?v=...) never changes, so the kept copy is used;
// others come from the server and the kept copy only helps offline.
async function asset(request, url) {
  const cache = await caches.open(VERSION);
  if (url.searchParams.has("v")) {
    const kept = await cache.match(request);
    if (kept) {
      return kept;
    }
    const fresh = await fetch(request);
    if (fresh.ok) {
      cache.put(request, fresh.clone());
    }
    return fresh;
  }
  try {
    return await fetch(request);
  } catch (error) {
    const kept = await cache.match(request, { ignoreSearch: true });
    if (kept) {
      return kept;
    }
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin || isMiniApp(url.pathname)) {
    return;
  }
  if (request.mode === "navigate") {
    event.respondWith(page(request));
  } else if (request.method === "GET" && url.pathname.startsWith("/static/")) {
    event.respondWith(asset(request, url));
  }
});
