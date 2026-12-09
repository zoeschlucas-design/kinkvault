import assert from 'node:assert/strict';
import { publicMediaControl } from '../cloudflare/public-media.mjs';

const get = new Request('https://kinkvault.online/api/files/kinkvault/thumbs/a/b.webp');
const PATH = '/api/files/kinkvault/thumbs/a/b.webp';
function res(headers = {}, status = 200) {
  return new Response('x', { status, headers: { 'Content-Type': 'image/webp', ...headers } });
}
const MARKED = { 'X-KV-Public-Media': '1', 'Cache-Control': 'public, max-age=86400, stale-while-revalidate=3600' };

// public thumbnail
assert.equal(publicMediaControl(get, res(MARKED), PATH), MARKED['Cache-Control']);
assert.equal(publicMediaControl(get, res({ ...MARKED, 'Cache-Control': 'public, max-age=3600' }, 206), PATH), 'public, max-age=3600');
assert.equal(publicMediaControl(new Request(get, { method: 'HEAD' }), res(MARKED), PATH), MARKED['Cache-Control']);
// private / followers-only / deleted posts: the backend never sets the marker
assert.equal(publicMediaControl(get, res({ 'Cache-Control': 'private, no-store' }), PATH), null);
assert.equal(publicMediaControl(get, res({ 'Cache-Control': 'public, max-age=86400' }), PATH), null);
// marker alone is not enough
assert.equal(publicMediaControl(get, res({ ...MARKED, 'Set-Cookie': 'a=b' }), PATH), null);
assert.equal(publicMediaControl(get, res(MARKED, 404), PATH), null);
assert.equal(publicMediaControl(get, res(MARKED, 302), PATH), null);
assert.equal(publicMediaControl(get, res({ ...MARKED, 'Content-Type': 'application/json' }), PATH), null);
assert.equal(publicMediaControl(get, res(MARKED), '/api/chat-files/x.jpg'), null);
assert.equal(publicMediaControl(get, res(MARKED), '/api/feed'), null);
assert.equal(publicMediaControl(new Request(get, { method: 'POST', body: 'x' }), res(MARKED), PATH), null);
// only the exact public shapes pass through
for (const bad of ['private, max-age=60', 'public, max-age=99999999', 'public, s-maxage=60', 'public, max-age=60, immutable',
  'public, max-age=60, private', 'no-store, public, max-age=60']) {
  assert.equal(publicMediaControl(get, res({ 'X-KV-Public-Media': '1', 'Cache-Control': bad }), PATH), null, bad);
}
console.log('public-media tests passed');
