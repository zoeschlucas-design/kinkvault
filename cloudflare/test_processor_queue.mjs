import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {test} from 'node:test';
import vm from 'node:vm';

const source = readFileSync('.cloud-native/warm-worker.mjs', 'utf8');
const start = source.indexOf('async function dispatchProcessor(');
const end = source.indexOf('\nexport *', start);
assert.ok(start >= 0 && end > start, 'Generated consumer function not found');
function harness(response) {
  const calls = [];
  const ctx = {Request, AbortSignal, console: {warn() {}}, getContainer(binding, role) {
    return {async fetch(request) {
      calls.push({binding, role, request});
      const path = new URL(request.url).pathname;
      if (path.endsWith('/metrics-report')) return Response.json({ok:true});
      if (path.endsWith('/metrics')) return Response.json({role, available:true});
      return response();
    }};
  }};
  vm.createContext(ctx);
  vm.runInContext(source.slice(start, end).replace(/import .*;\n/g, ""), ctx);
  const env = {AI_BACKEND: 'ai-binding', MEDIA_BACKEND: 'media-binding', BACKEND: 'web-binding', BRIDGE_TOKEN: 'test-only'};
  const counts = {ack: 0, retry: 0};
  const batch = {messages: [{ack(){counts.ack++}, retry(){counts.retry++}}]};
  return {run: role => ctx.consumeProcessor(batch, env, role), calls, counts, env};
}
for (const role of ['ai','media']) {
  test(role + ' queue invokes correct authenticated container and acknowledges success', async () => {
    const h = harness(() => Response.json({ok:true, accepted:true, stage:"processing"}));
    await h.run(role);
    assert.ok(h.calls.findIndex(c => c.request.url.endsWith("/metrics")) < h.calls.findIndex(c => c.request.url.endsWith("/take")));
    const take = h.calls.find(c => c.request.url.endsWith("/take"));
    assert.equal(take.binding, role + '-binding');
    assert.equal(take.role, role);
    assert.equal(take.request.method, 'POST');
    assert.equal(take.request.headers.get('authorization'), 'Bearer test-only');
    assert.equal(new URL(take.request.url).pathname, '/api/internal/processor/take');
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
  delete h.env.BRIDGE_TOKEN;
  await h.run('ai');
  assert.deepEqual(h.counts, {ack:0,retry:1});
  assert.equal(h.calls.length, 0);
});

test('a policy hold is acknowledged and makes no queue retry', async () => {
  const h = harness(() => Response.json({ok:true, accepted:false, stage:'waiting_for_resources', reason:'Outside configured KRI quiet hours'}));
  await h.run('ai');
  assert.deepEqual(h.counts, {ack:1,retry:0});
  const diagnostic = await h.calls.at(-1).request.json();
  assert.equal(diagnostic.stage, 'waiting_for_resources');
});
