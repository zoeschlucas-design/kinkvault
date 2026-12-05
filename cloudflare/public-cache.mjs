// Anonymous public list cache. Shared caches must never store a response
// that was produced for a member session. /api/users/suggested drops the
// viewer and people they already follow when a session exists, so only the
// anonymous variant is cacheable.

export const PUBLIC_LIST_PATHS = new Set([
  '/api/tags/popular',
  '/api/spotlight/verified',
  '/api/users/suggested',
  '/api/site-theme',
  '/api/announcement',
]);

export const PUBLIC_CACHE_CONTROL = 'public, max-age=60, stale-while-revalidate=60';
export const FRESH_SECONDS = 60;
export const STALE_SECONDS = 120;
export const MAX_CACHE_BYTES = 262144;

const refreshing = new Set();

export function requestIsAnonymous(req) {
  if (!req || req.method !== 'GET') return false;
  if (req.headers.has('Authorization')) return false;
  const cookie = req.headers.get('Cookie') || '';
  return !/(?:^|;\s*)access_token=/.test(cookie);
}

export function publicListKey(req) {
  if (!requestIsAnonymous(req)) return null;
  let url;
  try {
    url = new URL(req.url);
  } catch {
    return null;
  }
  if (!PUBLIC_LIST_PATHS.has(url.pathname)) return null;
  return new Request(`${url.origin}${url.pathname}${url.search}`, { method: 'GET' });
}

export function cacheAgeSeconds(response, now = Date.now()) {
  const stamped = Number(response.headers.get('X-KV-Cached-At') || 0);
  if (stamped > 0) return Math.max(0, (now - stamped) / 1000);
  const age = Number(response.headers.get('Age') || 0);
  return Number.isFinite(age) && age > 0 ? age : 0;
}

function cacheableList(response, body) {
  if (!response || response.status !== 200) return false;
  if (response.headers.has('Set-Cookie')) return false;
  const type = response.headers.get('Content-Type') || '';
  if (!/json/i.test(type)) return false;
  return body.byteLength > 0 && body.byteLength <= MAX_CACHE_BYTES;
}

export function listResponse(response, body, now = Date.now()) {
  const headers = new Headers(response.headers);
  headers.set('Cache-Control', PUBLIC_CACHE_CONTROL);
  headers.set('Vary', 'Authorization, Cookie');
  headers.set('X-KV-Cached-At', String(now));
  headers.delete('Set-Cookie');
  return new Response(body, { status: 200, statusText: response.statusText, headers });
}

export async function readCachedList(cache, key, now = Date.now()) {
  const hit = await cache.match(key);
  if (!hit) return null;
  const age = cacheAgeSeconds(hit, now);
  if (age >= STALE_SECONDS) return null;
  return { response: hit, age, stale: age >= FRESH_SECONDS };
}

export async function storeCachedList(cache, key, response, now = Date.now()) {
  const body = await response.arrayBuffer();
  if (!cacheableList(response, body)) {
    return new Response(body, {
      status: response.status,
      statusText: response.statusText,
      headers: response.headers,
    });
  }
  const stored = listResponse(response, body, now);
  await cache.put(key, stored.clone());
  return stored;
}

export function revalidateList(ctx, cache, key, req, fetchOrigin) {
  const id = key.url;
  if (refreshing.has(id)) return;
  refreshing.add(id);
  ctx.waitUntil((async () => {
    try {
      const response = await fetchOrigin(req.clone());
      const body = await response.arrayBuffer();
      if (!cacheableList(response, body)) return;
      await cache.put(key, listResponse(response, body));
    } catch (error) {
      console.warn('public list revalidate failed', String(error));
    } finally {
      refreshing.delete(id);
    }
  })());
}
