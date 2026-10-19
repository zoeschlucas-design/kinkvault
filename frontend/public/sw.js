/* KinkVault service worker — lightweight offline app-shell + media cache.
   Strategy:
   - navigations & same-origin scripts/styles: network-first (fresh when online, cached shell when offline)
   - images & fonts: cache-first
   - /api/files/ media: cache-first with a capped "recently viewed" cache (200-only; skips 206 range)
   - all other /api/ and POST: untouched (always network)
*/
const VERSION = "kv-v3";
const SHELL_CACHE = `kv-shell-${VERSION}`;
const MEDIA_CACHE = `kv-media-${VERSION}`;
const MEDIA_MAX = 140;
const SHELL_ASSETS = [
  "/", "/index.html", "/manifest.json",
  "/favicon-32.png", "/icon-192.png", "/icon-512.png", "/apple-touch-icon.png",
];

self.addEventListener("install", (e) => {
  self.skipWaiting();
  e.waitUntil(caches.open(SHELL_CACHE).then((c) => c.addAll(SHELL_ASSETS).catch(() => {})));
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((k) => !k.endsWith(VERSION)).map((k) => caches.delete(k)));
    await self.clients.claim();
  })());
});

async function trim(cacheName, max) {
  const c = await caches.open(cacheName);
  const keys = await c.keys();
  if (keys.length > max) {
    for (let i = 0; i < keys.length - max; i++) await c.delete(keys[i]);
  }
}

async function networkFirst(req, cacheName) {
  const cache = await caches.open(cacheName);
  try {
    const res = await fetch(req);
    if (res && res.status === 200 && req.url.startsWith(self.location.origin)) cache.put(req, res.clone());
    return res;
  } catch {
    return (await cache.match(req)) || (await cache.match("/index.html")) || Response.error();
  }
}

async function cacheFirst(req, cacheName) {
  const cache = await caches.open(cacheName);
  const cached = await cache.match(req);
  if (cached) return cached;
  try {
    const res = await fetch(req);
    if (res && res.status === 200) cache.put(req, res.clone());
    return res;
  } catch {
    return cached || Response.error();
  }
}

async function cacheFirstMedia(req) {
  const cache = await caches.open(MEDIA_CACHE);
  const cached = await cache.match(req);
  if (cached) return cached;
  try {
    const res = await fetch(req);
    if (res && res.status === 200) { cache.put(req, res.clone()); trim(MEDIA_CACHE, MEDIA_MAX); }
    return res;
  } catch {
    return cached || Response.error();
  }
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  let url;
  try { url = new URL(req.url); } catch { return; }

  if (url.pathname.startsWith("/api/")) {
    if (url.pathname.startsWith("/api/files/")) e.respondWith(cacheFirstMedia(req));
    return; // other API calls: always network, never cached
  }

  if (url.origin !== self.location.origin) {
    if (url.hostname.includes("fonts.g") || url.hostname.includes("gstatic")) {
      e.respondWith(cacheFirst(req, SHELL_CACHE));
    }
    return; // other cross-origin (ads/analytics): untouched
  }

  if (req.mode === "navigate") { e.respondWith(networkFirst(req, SHELL_CACHE)); return; }
  if (req.destination === "image" || req.destination === "font") { e.respondWith(cacheFirst(req, SHELL_CACHE)); return; }
  e.respondWith(networkFirst(req, SHELL_CACHE));
});
