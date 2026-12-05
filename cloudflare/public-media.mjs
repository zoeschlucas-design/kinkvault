// Public media bytes from the R2 binding.
//
// Mirrors backend/server.py download_file for anonymous reads:
//   media.storage_path, then avatars.storage_path, then thumbs.storage_path.
// Private, hidden, deleted, or blocked rows are not served here. The container
// still applies owner and staff checks. Set-asset paths are not indexed, so
// those requests fall through too.
//
// A lookup is used only when EXPLAIN QUERY PLAN is an index search. A table
// scan falls through. Nothing private is written to caches.default.

export const PUBLIC_MEDIA_CACHE = 'public, max-age=3000';
export const IMMUTABLE_MEDIA_CACHE = 'public, max-age=31536000, immutable';
export const PRIVATE_NO_STORE = 'private, no-store';
export const FILES_PREFIX = '/api/files/';
const MAX_KEY = 1024;
const MAX_EDGE_BYTES = 5_000_000;
const PLAN_TTL_MS = 60_000;

const MIME = {
  jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', gif: 'image/gif',
  webp: 'image/webp', avif: 'image/avif', bmp: 'image/bmp',
  mp4: 'video/mp4', webm: 'video/webm', mov: 'video/quicktime', ogg: 'video/ogg',
  m4a: 'audio/mp4', mp3: 'audio/mpeg', wav: 'audio/wav',
};

const ALLOWED = new Set(Object.values(MIME));

const planCache = new Map();

export function resetPlanCache() {
  planCache.clear();
}

export function normalizeKey(raw) {
  if (typeof raw !== 'string') return null;
  let path = raw;
  try {
    path = decodeURIComponent(raw);
  } catch {
    return null;
  }
  path = path.replace(/^\/+/, '');
  if (!path || path.length > MAX_KEY) return null;
  if (path.includes('\0') || path.includes('\\') || path.includes('//')) return null;
  if (path.split('/').some((part) => part === '' || part === '.' || part === '..')) return null;
  if (!/^[A-Za-z0-9._~-]+(?:\/[A-Za-z0-9._~-]+)*$/.test(path)) return null;
  return path;
}

export function imageWidth(url) {
  const raw = url.searchParams.get('w') || url.searchParams.get('width');
  if (!raw || !/^[0-9]{1,4}$/.test(raw)) return 0;
  const width = Number(raw);
  if (width < 16 || width > 1600) return 0;
  return width;
}

export function fileRequest(urlString) {
  let url;
  try {
    url = new URL(urlString);
  } catch {
    return null;
  }
  if (!url.pathname.startsWith(FILES_PREFIX)) return null;
  const path = normalizeKey(url.pathname.slice(FILES_PREFIX.length));
  if (!path) return null;
  return { path, width: imageWidth(url), url };
}

export function isContentAddressed(path) {
  const base = path.split('/').pop().split('.')[0];
  return /^[a-f0-9]{64}$/i.test(base) || /^[a-f0-9]{128}$/i.test(base);
}

export function isThumbKey(path) {
  return path.split('/').includes('thumbs');
}

export function cacheControlFor(path) {
  return isContentAddressed(path) ? IMMUTABLE_MEDIA_CACHE : PUBLIC_MEDIA_CACHE;
}

export function planIsIndexed(detail) {
  const text = String(detail || '');
  if (!/USING INDEX/i.test(text)) return false;
  if (/SCAN\s+(?:recovery_documents|preview_documents)\b/i.test(text)) return false;
  return true;
}

// true = set, false = unset, null = not a plain boolean so the row is unproven.
export function flag(value) {
  if (value === true || value === 1) return true;
  if (value === false || value === 0 || value === null || value === undefined) return false;
  return null;
}

export function isDeleted(doc) {
  return !doc || flag(doc.is_deleted) !== false;
}

export function isPublicMedia(doc) {
  if (!doc || doc.corrupt) return false;
  if (flag(doc.is_deleted) !== false) return false;
  if (flag(doc.is_private) !== false) return false;
  if (flag(doc.hidden) !== false) return false;
  if (flag(doc.blocked) !== false) return false;
  if (flag(doc.is_blocked) !== false) return false;
  return true;
}

export function contentTypeFor(path, doc) {
  const raw = typeof doc?.content_type === 'string'
    ? doc.content_type.split(';')[0].trim().toLowerCase()
    : '';
  if (ALLOWED.has(raw)) return raw;
  const ext = path.includes('.') ? path.slice(path.lastIndexOf('.') + 1).toLowerCase() : '';
  const mapped = MIME[ext];
  return mapped && ALLOWED.has(mapped) ? mapped : null;
}

export function parseRange(header, size) {
  if (!header) return null;
  const trimmed = header.trim();
  if (!trimmed.startsWith('bytes=') || trimmed.includes(',')) return { error: 416 };
  const match = /^bytes=(\d+)-(\d*)$/.exec(trimmed);
  if (!match || size < 0) return { error: 416 };
  const start = Number(match[1]);
  const end = match[2] ? Number(match[2]) : size - 1;
  if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end)) return { error: 416 };
  if (size === 0 || start >= size || start > end) return { error: 416 };
  return { start, end: Math.min(end, size - 1) };
}

export function etagMatches(header, etag) {
  if (!header || !etag) return false;
  if (header.trim() === '*') return true;
  const got = etag.replace(/^W\//, '');
  return header.split(',').some((part) => part.trim().replace(/^W\//, '') === got);
}

export function quotedEtag(head) {
  if (!head) return '';
  if (head.httpEtag) return head.httpEtag;
  if (head.etag) return `"${String(head.etag).replaceAll('"', '')}"`;
  return '';
}

// Live rows only. More than one live row, or any non-public row, is unproven.
export function decide(found) {
  const media = found.media || [];
  if (media.some((doc) => doc && doc.corrupt)) return { action: 'fallback', reason: 'corrupt' };
  const liveMedia = media.filter((doc) => doc && flag(doc.is_deleted) === false);
  if (liveMedia.length > 1) return { action: 'fallback', reason: 'ambiguous-media' };
  if (liveMedia.length === 1) {
    if (!isPublicMedia(liveMedia[0])) return { action: 'fallback', reason: 'private-media' };
    return { action: 'serve', kind: 'media', record: liveMedia[0] };
  }
  const avatars = (found.avatars || []).filter((doc) => doc && flag(doc.is_deleted) === false);
  if ((found.avatars || []).some((doc) => doc && doc.corrupt)) return { action: 'fallback', reason: 'corrupt' };
  if (avatars.length > 1) return { action: 'fallback', reason: 'ambiguous-avatar' };
  if (avatars.length === 1) {
    if (!isPublicMedia(avatars[0])) return { action: 'fallback', reason: 'private-avatar' };
    return { action: 'serve', kind: 'avatar', record: avatars[0] };
  }
  const thumbs = (found.thumbs || []).filter((doc) => doc && flag(doc.is_deleted) === false);
  if ((found.thumbs || []).some((doc) => doc && doc.corrupt)) return { action: 'fallback', reason: 'corrupt' };
  if (thumbs.length !== 1) return { action: 'fallback', reason: thumbs.length ? 'ambiguous-thumb' : 'unproven' };
  const parents = (found.parents || []).filter((doc) => doc && flag(doc.is_deleted) === false);
  if ((found.parents || []).some((doc) => doc && doc.corrupt)) return { action: 'fallback', reason: 'corrupt' };
  if (parents.length !== 1 || !isPublicMedia(parents[0])) {
    return { action: 'fallback', reason: 'unproven-parent' };
  }
  return { action: 'serve', kind: 'thumb', record: thumbs[0] };
}

function lookupSql(table, field) {
  const deleted = table === 'preview_documents' ? ', deleted' : '';
  return `SELECT document_id AS id, payload${deleted} FROM ${table} WHERE collection = ? AND json_extract(payload, '$.${field}') = ? LIMIT 6`;
}

function overlaySql() {
  return 'SELECT payload, deleted FROM preview_documents WHERE collection = ? AND document_id = ? LIMIT 1';
}

function parseDoc(payload) {
  if (payload && typeof payload === 'object') return payload;
  if (typeof payload !== 'string' || !payload) return { corrupt: true };
  try {
    const doc = JSON.parse(payload);
    return doc && typeof doc === 'object' ? doc : { corrupt: true };
  } catch {
    return { corrupt: true };
  }
}

function tombstone(row) {
  return row && (row.deleted === 1 || row.deleted === true || row.deleted === '1');
}

async function indexed(db, sql, binds) {
  const now = Date.now();
  const cached = planCache.get(sql);
  let ok = cached && now - cached.at < PLAN_TTL_MS ? cached.ok : undefined;
  if (ok === undefined) {
    let detail = '';
    try {
      const plan = await db.prepare(`EXPLAIN QUERY PLAN ${sql}`).bind(...binds).all();
      detail = (plan.results || []).map((row) => row.detail || '').join('\n');
    } catch {
      detail = '';
    }
    ok = planIsIndexed(detail);
    planCache.set(sql, { ok, at: now });
  }
  if (!ok) return { ok: false, rows: [] };
  const out = await db.prepare(sql).bind(...binds).all();
  return { ok: true, rows: out.results || [] };
}

async function overlayFor(env, collection, id) {
  const sql = overlaySql();
  const got = await indexed(env.PREVIEW, sql, [collection, id]);
  if (!got.ok) return { ok: false };
  return { ok: true, row: got.rows[0] || null };
}

async function docsFor(env, collection, field, path) {
  const recoveredSql = lookupSql('recovery_documents', field);
  const previewSql = lookupSql('preview_documents', field);
  const [recovered, preview] = await Promise.all([
    indexed(env.RECOVERED, recoveredSql, [collection, path]),
    indexed(env.PREVIEW, previewSql, [collection, path]),
  ]);
  if (!recovered.ok || !preview.ok) return { ok: false, docs: [] };
  if (recovered.rows.length >= 6 || preview.rows.length >= 6) return { ok: true, docs: [{ corrupt: true }] };
  const previewIds = new Set(preview.rows.map((row) => row.id));
  const docs = [];
  for (const row of recovered.rows) {
    if (previewIds.has(row.id)) continue;
    const overlay = await overlayFor(env, collection, row.id);
    if (!overlay.ok) return { ok: false, docs: [] };
    if (tombstone(overlay.row)) continue;
    const doc = parseDoc(overlay.row && overlay.row.payload ? overlay.row.payload : row.payload);
    if (doc && doc[field] === path) docs.push(doc);
    else if (doc && doc.corrupt) docs.push(doc);
  }
  for (const row of preview.rows) {
    if (tombstone(row)) continue;
    const doc = parseDoc(row.payload);
    if (doc && doc[field] === path) docs.push(doc);
    else if (doc && doc.corrupt) docs.push(doc);
  }
  return { ok: true, docs };
}

export async function loadVisible(env, path) {
  const media = await docsFor(env, 'media', 'storage_path', path);
  if (!media.ok) return { action: 'fallback', reason: 'unindexed' };
  const decision = decide({ media: media.docs });
  if (decision.action === 'serve' || decision.reason === 'private-media' || decision.reason === 'ambiguous-media' || decision.reason === 'corrupt') {
    return decision;
  }
  const avatars = await docsFor(env, 'avatars', 'storage_path', path);
  if (!avatars.ok) return { action: 'fallback', reason: 'unindexed' };
  const withAvatars = decide({ avatars: avatars.docs });
  if (withAvatars.action === 'serve' || withAvatars.reason === 'private-avatar' || withAvatars.reason === 'ambiguous-avatar' || withAvatars.reason === 'corrupt') {
    return withAvatars;
  }
  const thumbs = await docsFor(env, 'thumbs', 'storage_path', path);
  if (!thumbs.ok) return { action: 'fallback', reason: 'unindexed' };
  const parents = await docsFor(env, 'media', 'thumb_path', path);
  if (!parents.ok) return { action: 'fallback', reason: 'unindexed' };
  return decide({ thumbs: thumbs.docs, parents: parents.docs });
}

function baseHeaders(contentType, cacheControl, etag) {
  const headers = new Headers();
  headers.set('Content-Type', contentType);
  headers.set('Cache-Control', cacheControl);
  headers.set('X-Content-Type-Options', 'nosniff');
  headers.set('Accept-Ranges', 'bytes');
  if (etag) headers.set('ETag', etag);
  return headers;
}

function empty(status, headers) {
  return new Response(null, { status, headers });
}

async function resize(env, key, width) {
  const images = env.IMAGES;
  if (!width || !images || typeof images.input !== 'function') return null;
  const object = await env.BUCKET.get(key);
  if (!object || !object.body) return null;
  try {
    const result = await images.input(object.body)
      .transform({ width, fit: 'scale-down' })
      .output({ format: 'image/webp', quality: 75 });
    const response = typeof result.response === 'function' ? result.response() : result;
    const type = response.headers.get('Content-Type') || response.headers.get('content-type') || '';
    if (!response.ok || !type.toLowerCase().startsWith('image/')) return null;
    return { response, contentType: type.split(';')[0].trim().toLowerCase() };
  } catch {
    return null;
  }
}

async function store(ctx, request, response, size) {
  if (!ctx || !ctx.cache || request.method !== 'GET') return;
  if (size > MAX_EDGE_BYTES) return;
  const url = new URL(request.url);
  url.searchParams.delete('retry');
  const key = new Request(url.toString(), { method: 'GET' });
  const saved = response.clone();
  const write = ctx.cache.put(key, saved);
  if (typeof ctx.waitUntil === 'function') ctx.waitUntil(write);
  else await write;
}

export async function servePublicFile(request, env, ctx) {
  if (!request || !env || !env.BUCKET || !env.RECOVERED || !env.PREVIEW) return null;
  if (request.method !== 'GET' && request.method !== 'HEAD') return null;
  const parsed = fileRequest(request.url);
  if (!parsed) return null;
  let decision;
  try {
    decision = await loadVisible(env, parsed.path);
  } catch {
    return null;
  }
  if (!decision || decision.action !== 'serve') return null;
  const originalType = contentTypeFor(parsed.path, decision.record);
  if (!originalType) return null;
  const wantWidth = originalType.startsWith('image/') && !isThumbKey(parsed.path) ? parsed.width : 0;
  const rangeHeader = request.headers.get('Range') || request.headers.get('range');
  if (wantWidth && !rangeHeader) {
    const resized = await resize(env, parsed.path, wantWidth);
    if (resized) {
      const headers = baseHeaders(resized.contentType, cacheControlFor(parsed.path), '');
      headers.delete('Accept-Ranges');
      const length = Number(resized.response.headers.get('Content-Length') || resized.response.headers.get('content-length') || 0);
      if (Number.isSafeInteger(length) && length > 0) headers.set('Content-Length', String(length));
      const body = request.method === 'HEAD' ? null : resized.response.body;
      const response = new Response(body, { status: 200, headers });
      await store(ctx, request, response, length > 0 ? length : MAX_EDGE_BYTES + 1);
      return response;
    }
  }
  let head;
  try {
    head = await env.BUCKET.head(parsed.path);
  } catch {
    return null;
  }
  if (!head) {
    return new Response(JSON.stringify({ detail: 'File not found' }), {
      status: 404,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': PRIVATE_NO_STORE, 'X-Content-Type-Options': 'nosniff' },
    });
  }
  const etag = quotedEtag(head);
  const cacheControl = cacheControlFor(parsed.path);
  const size = Number(head.size);
  if (!Number.isSafeInteger(size) || size < 0) return null;
  if (etag && etagMatches(request.headers.get('If-None-Match'), etag)) {
    const headers = baseHeaders(originalType, cacheControl, etag);
    headers.delete('Accept-Ranges');
    return empty(304, headers);
  }
  const range = parseRange(rangeHeader, size);
  if (range && range.error) {
    return empty(416, {
      'Content-Range': `bytes */${size}`,
      'Cache-Control': PRIVATE_NO_STORE,
      'X-Content-Type-Options': 'nosniff',
    });
  }
  const headers = baseHeaders(originalType, cacheControl, etag);
  if (request.method === 'HEAD') {
    if (range) {
      headers.set('Content-Range', `bytes ${range.start}-${range.end}/${size}`);
      headers.set('Content-Length', String(range.end - range.start + 1));
      return empty(206, headers);
    }
    headers.set('Content-Length', String(size));
    return empty(200, headers);
  }
  if (!range && ctx && ctx.cache) {
    const url = new URL(request.url);
    url.searchParams.delete('retry');
    try {
      const hit = await ctx.cache.match(new Request(url.toString(), { method: 'GET' }));
      if (hit && hit.status === 200 && !(hit.headers.get('Set-Cookie'))) return hit;
    } catch {
      // Miss the edge cache and read R2.
    }
  }
  let object;
  try {
    object = await env.BUCKET.get(parsed.path, range ? { range: { offset: range.start, length: range.end - range.start + 1 } } : undefined);
  } catch {
    return null;
  }
  if (!object || !object.body) {
    return new Response(JSON.stringify({ detail: 'File not found' }), {
      status: 404,
      headers: { 'Content-Type': 'application/json', 'Cache-Control': PRIVATE_NO_STORE, 'X-Content-Type-Options': 'nosniff' },
    });
  }
  if (range) {
    headers.set('Content-Range', `bytes ${range.start}-${range.end}/${size}`);
    headers.set('Content-Length', String(range.end - range.start + 1));
    return new Response(object.body, { status: 206, headers });
  }
  headers.set('Content-Length', String(size));
  const response = new Response(object.body, { status: 200, headers });
  await store(ctx, request, response, size);
  return response;
}
