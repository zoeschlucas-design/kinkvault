import assert from 'node:assert/strict';
import {
  PUBLIC_CACHE_CONTROL,
  requestIsAnonymous,
  publicListKey,
} from '../cloudflare/public-cache.mjs';

function req(url, headers = {}) {
  return new Request(url, { headers });
}

const popular = 'https://kinkvault.online/api/tags/popular?limit=8';

assert.equal(requestIsAnonymous(req(popular)), true);
assert.equal(publicListKey(req(popular)).url, popular);
assert.equal(requestIsAnonymous(req(popular, { Authorization: 'Bearer token' })), false);
assert.equal(publicListKey(req(popular, { Authorization: 'Bearer token' })), null);
assert.equal(requestIsAnonymous(req(popular, { Cookie: 'access_token=abc' })), false);
assert.equal(requestIsAnonymous(req(popular, { Cookie: 'theme=dark; access_token=abc' })), false);
assert.equal(requestIsAnonymous(req(popular, { Cookie: 'theme=dark' })), true);
assert.equal(publicListKey(req('https://kinkvault.online/api/media?limit=24')), null);
assert.equal(publicListKey(new Request('https://kinkvault.online/api/users/suggested?limit=5', { method: 'POST' })), null);
assert.equal(publicListKey(req('https://kinkvault.online/api/site-theme')) !== null, true);
assert.equal(publicListKey(req('https://kinkvault.online/api/announcement')) !== null, true);
assert.equal(publicListKey(req('https://kinkvault.online/api/spotlight/verified?limit=8')) !== null, true);
assert.equal(PUBLIC_CACHE_CONTROL.includes('max-age=60'), true);
assert.equal(PUBLIC_CACHE_CONTROL.includes('stale-while-revalidate=60'), true);
console.log('public cache checks passed');
