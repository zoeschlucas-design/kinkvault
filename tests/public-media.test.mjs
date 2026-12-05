import assert from 'node:assert/strict';
import {
  PRIVATE_NO_STORE,
  PUBLIC_MEDIA_CACHE,
  IMMUTABLE_MEDIA_CACHE,
  cacheControlFor,
  decide,
  etagMatches,
  fileRequest,
  isPublicMedia,
  normalizeKey,
  parseRange,
  planIsIndexed,
  resetPlanCache,
  servePublicFile,
} from '../cloudflare/public-media.mjs';
import { retrySrc, withImageParam } from '../frontend/src/lib/mediaImages.mjs';

const PATH = 'kinkvault/uploads/user/11111111-1111-4111-8111-111111111111.jpg';
const HASH = `kinkvault/uploads/user/${'ab'.repeat(32)}.jpg`;
const THUMB = 'kinkvault/thumbs/user/22222222-2222-4222-8222-222222222222.webp';
const URL = `https://kinkvault.online/api/files/${PATH}`;

function doc(extra = {}) {
  return { is_deleted: false, is_private: false, hidden: false, content_type: 'image/jpeg', storage_path: PATH, ...extra };
}

function database({ indexed = true, recovered = [], preview = [], overlay = [] } = {}) {
  return {
    prepare(sql) {
      return {
        bind(...args) {
          return {
            async all() {
              if (sql.startsWith('EXPLAIN')) {
                const detail = indexed
                  ? 'SEARCH recovery_documents USING INDEX recovery_file_storage_path (collection=? AND json_extract(payload, \'$.storage_path\')=?)'
                  : 'SCAN recovery_documents';
                return { results: [{ detail }] };
              }
              if (sql.includes('document_id = ?') && !sql.includes('json_extract')) {
                const hit = overlay.find((row) => row.collection === args[0] && row.id === args[1]);
                return { results: hit ? [hit] : [] };
              }
              const field = sql.includes('thumb_path') ? 'thumb_path' : 'storage_path';
              const source = sql.includes('preview_documents') ? preview : recovered;
              const found = source.filter((row) => row.collection === args[0] && row.field === field && row.path === args[1]);
              return {
                results: found.map((row) => ({
                  id: row.id,
                  payload: JSON.stringify(row.doc),
                  deleted: row.deleted || 0,
                })),
              };
            },
          };
        },
      };
    },
  };
}

function bucket(objects, calls) {
  return {
    async head(key) {
      calls.push(['head', key]);
      return objects[key] ? { size: objects[key].length, httpEtag: '"etag1"', httpMetadata: { contentType: 'image/jpeg' } } : null;
    },
    async get(key, opts) {
      calls.push(['get', key, opts || null]);
      const bytes = objects[key];
      if (!bytes) return null;
      let slice = bytes;
      if (opts && opts.range) slice = bytes.subarray(opts.range.offset, opts.range.offset + opts.range.length);
      return { body: new Blob([slice]).stream(), size: bytes.length };
    },
  };
}

function memoryCache() {
  const saved = new Map();
  return {
    saved,
    async match(request) {
      const hit = saved.get(request.url);
      return hit ? hit.clone() : undefined;
    },
    async put(request, response) {
      saved.set(request.url, response);
    },
  };
}

function envFor(options) {
  const calls = [];
  const bytes = options.bytes === undefined ? new Uint8Array([1, 2, 3, 4, 5, 6, 7, 8]) : options.bytes;
  const objects = options.missingObject ? {} : { [options.path || PATH]: bytes };
  if (options.extraObjects) Object.assign(objects, options.extraObjects);
  return {
    calls,
    cache: options.cache || memoryCache(),
    env: {
      BUCKET: bucket(objects, calls),
      RECOVERED: database(options),
      PREVIEW: database(options),
      IMAGES: options.images,
    },
  };
}

async function serve(url, options = {}, init = {}) {
  resetPlanCache();
  const built = envFor(options);
  const ctx = { cache: built.cache, waitUntil(promise) { return promise; } };
  const response = await servePublicFile(new Request(url, init), built.env, ctx);
  return { response, ...built };
}

const publicRow = { id: 'm1', collection: 'media', field: 'storage_path', path: PATH, doc: doc() };

assert.equal(planIsIndexed('SEARCH recovery_documents USING INDEX recovery_file_storage_path'), true);
assert.equal(planIsIndexed('SCAN recovery_documents'), false);
assert.equal(planIsIndexed('SEARCH preview_documents USING INDEX sqlite_autoindex_preview_documents_1\nSCAN other'), true);
assert.equal(normalizeKey('../secret'), null);
assert.equal(normalizeKey(PATH), PATH);
assert.equal(fileRequest('https://kinkvault.online/api/chat-files/secret.jpg'), null);
assert.equal(isPublicMedia(doc()), true);
assert.equal(isPublicMedia(doc({ is_private: true })), false);
assert.equal(isPublicMedia(doc({ hidden: true })), false);
assert.equal(isPublicMedia(doc({ blocked: true })), false);
assert.equal(isPublicMedia(doc({ is_deleted: true })), false);
assert.equal(decide({ media: [doc({ is_private: true })] }).action, 'fallback');
assert.equal(decide({ media: [doc()] }).action, 'serve');
assert.equal(decide({ media: [] }).reason, 'unproven');
assert.equal(cacheControlFor(PATH).includes('immutable'), false);
assert.equal(cacheControlFor(HASH), IMMUTABLE_MEDIA_CACHE);
assert.deepEqual(parseRange('bytes=0-3', 8), { start: 0, end: 3 });
assert.equal(parseRange('bytes=0-1,2-3', 8).error, 416);
assert.equal(etagMatches('"etag1"', '"etag1"'), true);

{
  const { response, calls, cache } = await serve(URL, { recovered: [publicRow] });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Content-Type'), 'image/jpeg');
  assert.equal(response.headers.get('Cache-Control'), PUBLIC_MEDIA_CACHE);
  assert.equal(response.headers.get('ETag'), '"etag1"');
  assert.equal(response.headers.get('Cache-Control').includes('no-store'), false);
  assert.equal((await response.arrayBuffer()).byteLength, 8);
  assert.equal(cache.saved.size, 1);
  assert.ok(calls.some((call) => call[0] === 'get'));
}

{
  const { response, calls, cache } = await serve(URL, {
    recovered: [{ ...publicRow, doc: doc({ is_private: true }) }],
  }, { headers: { Authorization: 'Bearer token', Cookie: 'access_token=abc' } });
  assert.equal(response, null);
  assert.equal(calls.length, 0);
  assert.equal(cache.saved.size, 0);
}

{
  const hidden = await serve(URL, { recovered: [{ ...publicRow, doc: doc({ hidden: true }) }] });
  assert.equal(hidden.response, null);
  assert.equal(hidden.cache.saved.size, 0);
  const blocked = await serve(URL, { recovered: [{ ...publicRow, doc: doc({ blocked: true }) }] });
  assert.equal(blocked.response, null);
  const deleted = await serve(URL, { recovered: [{ ...publicRow, doc: doc({ is_deleted: true }) }] });
  assert.equal(deleted.response, null);
}

{
  const { response, calls, cache } = await serve(URL, { recovered: [], preview: [] });
  assert.equal(response, null);
  assert.equal(calls.length, 0);
  assert.equal(cache.saved.size, 0);
}

{
  const { response, cache } = await serve(URL, { recovered: [publicRow], missingObject: true });
  assert.equal(response.status, 404);
  assert.equal(response.headers.get('Cache-Control'), PRIVATE_NO_STORE);
  assert.equal(cache.saved.size, 0);
}

{
  const { response } = await serve(URL, { recovered: [publicRow], indexed: false });
  assert.equal(response, null);
}

{
  const { response } = await serve(`https://kinkvault.online/api/files/${HASH}`, {
    path: HASH,
    recovered: [{ id: 'h1', collection: 'media', field: 'storage_path', path: HASH, doc: doc({ storage_path: HASH }) }],
  });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Cache-Control'), IMMUTABLE_MEDIA_CACHE);
}

{
  const { response } = await serve(URL, { recovered: [publicRow] }, { method: 'GET', headers: { 'If-None-Match': '"etag1"' } });
  assert.equal(response.status, 304);
  assert.equal(response.headers.get('Cache-Control'), PUBLIC_MEDIA_CACHE);
  assert.equal(await response.arrayBuffer().then((b) => b.byteLength), 0);
}

{
  const { response } = await serve(URL, { recovered: [publicRow] }, { headers: { Range: 'bytes=0-2' } });
  assert.equal(response.status, 206);
  assert.equal(response.headers.get('Content-Range'), 'bytes 0-2/8');
  assert.equal(response.headers.get('Cache-Control'), PUBLIC_MEDIA_CACHE);
  assert.equal((await response.arrayBuffer()).byteLength, 3);
}

{
  const { response, cache } = await serve(URL, { recovered: [publicRow] }, { headers: { Range: 'bytes=9-9' } });
  assert.equal(response.status, 416);
  assert.equal(response.headers.get('Cache-Control'), PRIVATE_NO_STORE);
  assert.equal(cache.saved.size, 0);
}

{
  let resized = 0;
  const images = {
    input() {
      resized += 1;
      return {
        transform() { return this; },
        output() { return this; },
        response() {
          return new Response(new Uint8Array([9, 9]), { headers: { 'content-type': 'image/webp', 'content-length': '2' } });
        },
      };
    },
  };
  const tile = await serve(`${URL}?w=480`, { recovered: [publicRow], images });
  assert.equal(resized, 1);
  assert.equal(tile.response.headers.get('Content-Type'), 'image/webp');
  assert.equal((await tile.response.arrayBuffer()).byteLength, 2);
  const original = await serve(`${URL}?w=480`, { recovered: [publicRow] });
  assert.equal(original.response.headers.get('Content-Type'), 'image/jpeg');
  const thumb = await serve(`https://kinkvault.online/api/files/${THUMB}?w=120`, {
    path: THUMB,
    recovered: [{ id: 't1', collection: 'thumbs', field: 'storage_path', path: THUMB, doc: { is_deleted: false, content_type: 'image/webp', storage_path: THUMB } }],
    preview: [{ id: 'p1', collection: 'media', field: 'thumb_path', path: THUMB, doc: doc({ thumb_path: THUMB, storage_path: PATH }) }],
    extraObjects: { [THUMB]: new Uint8Array([4, 5, 6, 7]) },
    images,
  });
  assert.equal(thumb.response.status, 200);
  assert.equal(thumb.response.headers.get('Content-Type'), 'image/webp');
  assert.equal(resized, 1);
}

{
  const { response } = await serve(URL, {
    recovered: [{ id: 'm1', collection: 'media', field: 'storage_path', path: PATH, doc: doc({ is_private: false }) }],
    preview: [{ id: 'm1', collection: 'media', field: 'storage_path', path: PATH, doc: doc({ is_private: true }), deleted: 0 }],
  });
  assert.equal(response, null);
}

{
  const avatar = 'kinkvault/avatars/user/33333333-3333-4333-8333-333333333333.png';
  const { response } = await serve(`https://kinkvault.online/api/files/${avatar}`, {
    path: avatar,
    recovered: [{ id: 'a1', collection: 'avatars', field: 'storage_path', path: avatar, doc: { is_deleted: false, content_type: 'image/png', storage_path: avatar } }],
  });
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Content-Type'), 'image/png');
  assert.equal(response.headers.get('Cache-Control').includes('private'), false);
}

assert.equal(retrySrc(''), '');
assert.equal(retrySrc('/api/files/a.jpg'), '/api/files/a.jpg?retry=1');
assert.equal(retrySrc('/api/files/a.jpg?retry=1'), '');
assert.equal(withImageParam('/api/files/a.jpg', 'w', 480), '/api/files/a.jpg?w=480');
assert.equal(cacheControlFor(PATH), PUBLIC_MEDIA_CACHE);
assert.equal(PRIVATE_NO_STORE.includes('no-store'), true);

console.log('public media checks passed');
