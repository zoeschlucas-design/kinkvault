import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {test} from 'node:test';
import vm from 'node:vm';

const source = readFileSync('.cloud-native/warm-worker.mjs', 'utf8');
const start = source.indexOf('async function consumeProcessor(');
const end = source.indexOf('\n}', start) + 2;
assert.ok(start >= 0 && end > start, 'Generated consumer function not found');
function harness(response) {
  const calls = [];
  const ctx = {Request, console: {warn() {}}, getContainer(binding, role) {
    return {async fetch(request) {
      calls.push({binding, role, request});
      return response();
    }};
  }};
  vm.createContext(ctx);
  vm.runInContext(source.slice(start, end), ctx);
  const env = {AI_BACKEND: 'ai-binding', MEDIA_BACKEND: 'media-binding', KV_BRIDGE_TOKEN: 'test-only'};
  const counts = {ack: 0, retry: 0};
  const batch = {messages: [{ack(){counts.ack++}, retry(){counts.retry++}}]};
  return {run: role => ctx.consumeProcessor(batch, env, role), calls, counts, env};
}
for (const role of ['ai','media']) {
  test(role + ' queue invokes correct authenticated container and acknowledges success', async () => {
    const h = harness(() => Response.json({ok:true, accepted:true}));
    await h.run(role);
    assert.equal(h.calls[0].binding, role + '-binding');
    assert.equal(h.calls[0].role, role);
    assert.equal(h.calls[0].request.method, 'POST');
    assert.equal(h.calls[0].request.headers.get('authorization'), 'Bearer test-only');
    assert.equal(new URL(h.calls[0].request.url).pathname, '/api/internal/processor/take');
    assert.deepEqual(h.counts, {ack:1,retry:0});
  });
}
test('HTTP failure retries', async () => {
  const h = harness(() => new Response('', {status:503}));
  await h.run('ai');
  assert.deepEqual(h.counts, {ack:0,retry:1});
});
test('network failure retries', async () => {
  const h = harness(() => {throw Error('network')});
  await h.run('media');
  assert.deepEqual(h.counts, {ack:0,retry:1});
});
test('missing credentials fail closed', async () => {
  const h = harness(() => Response.json({ok:true}));
  delete h.env.KV_BRIDGE_TOKEN;
  await assert.rejects(h.run('ai'));
  assert.equal(h.calls.length, 0);
});
