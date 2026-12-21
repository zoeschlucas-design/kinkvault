// Edge component health for GET /api/health. Merges Worker-side probes into the
// backend's components object. Every value is true, false, "degraded" or null.
// Results are cached per isolate for 60 s; each probe has a tight timeout.
import {getContainer} from '@cloudflare/containers';

const KEYS = ["edge","ai_processor","media_processor","mongodb","r2","ksi","workers_ai","vectors","vectors_v2","native_queue","ai_queue","media_queue","native_dead","ai_dead","media_dead","cron","cache","delivery","uploads","ffmpeg","thumbnails","compression","upscale","duplicates","imports","reindex","vision","search","auth","messaging"];
const TTL_MS = 60000;
let cached = null;
let cachedAt = 0;
let inflight = null;

function clean(v) {
  return v === true || v === false || v === null || v === 'degraded' ? v : null;
}

function withTimeout(promise, ms) {
  let timer;
  const timeout = new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('timeout')), ms); });
  return Promise.race([Promise.resolve(promise), timeout]).finally(() => clearTimeout(timer));
}

async function probe(fn, ms = 3000) {
  try { return clean(await withTimeout(fn(), ms)); } catch { return false; }
}

async function containerState(binding, name) {
  if (!binding) return false;
  try {
    const state = await withTimeout(getContainer(binding, name).getState(), 3000);
    const status = state && state.status;
    if (status === 'healthy' || status === 'running' || status === 'stopped' || status === 'stopped_with_code') return true;
    if (status === 'stopping') return 'degraded';
    return 'degraded';
  } catch {
    return 'degraded';
  }
}

async function vectorIndex(index) {
  if (!index) return false;
  return probe(async () => {
    if (typeof index.describe === 'function') { await index.describe(); return true; }
    await index.getByIds(['__kv_health_probe__']);
    return true;
  });
}

async function edgeProbes(env, origin) {
  const [r2, v1, v2, aiProc, mediaProc, delivery] = await Promise.all([
    env.BUCKET ? probe(async () => { await env.BUCKET.head('__kv_health_probe__'); return true; }) : Promise.resolve(false),
    vectorIndex(env.VECTORS),
    vectorIndex(env.VECTORS_V2),
    containerState(env.AI_BACKEND, 'ai'),
    containerState(env.MEDIA_BACKEND, 'media'),
    probe(async () => {
      const response = await origin(new Request(new URL('/api/media?limit=1', originUrl).toString(), {method: 'GET'}));
      await response.arrayBuffer();
      return response.status === 200 ? true : (response.status >= 500 ? false : 'degraded');
    }, 6000),
  ]);
  return {
    edge: true,
    r2,
    vectors: v1,
    vectors_v2: v2,
    ai_processor: aiProc,
    media_processor: mediaProc,
    delivery,
    workers_ai: env.AI ? true : false,
    native_queue: env.JOBS ? true : false,
    ai_queue: env.AI_JOBS ? true : false,
    media_queue: env.MEDIA_JOBS ? true : false,
    // Dead-letter queues are not bound to the Worker, so their depth cannot be read.
    native_dead: null,
    ai_dead: null,
    media_dead: null,
  };
}
let originUrl = 'https://kinkvault.online';

async function build(req, env, origin) {
  originUrl = new URL(req.url).origin;
  const backendResponse = await origin(new Request(req.url, {method: 'GET', headers: req.headers}));
  const headers = new Headers(backendResponse.headers);
  if (backendResponse.status !== 200) {
    return new Response(req.method === 'HEAD' ? null : backendResponse.body, {status: backendResponse.status, headers});
  }
  let body;
  try { body = await backendResponse.json(); } catch { body = null; }
  if (!body || typeof body !== 'object') {
    return new Response(JSON.stringify({ok: false}), {status: 503, headers});
  }
  const now = Date.now();
  if (!cached || now - cachedAt >= TTL_MS) {
    if (!inflight) {
      inflight = edgeProbes(env, origin).then(result => { cached = result; cachedAt = Date.now(); })
        .catch(() => {}).finally(() => { inflight = null; });
    }
    await Promise.race([inflight, new Promise(resolve => setTimeout(resolve, 8000))]);
  }
  const edge = cached || {};
  const backend = body.components && typeof body.components === 'object' ? body.components : {};
  const components = {};
  for (const key of KEYS) {
    let value = key in backend ? backend[key] : null;
    if (key in edge) {
      if (key === 'r2' && value === false) value = false; // backend S3 check failed
      else value = edge[key];
    }
    components[key] = clean(value);
  }
  // Uploads need working storage and a healthy backend.
  if (components.uploads === null) {
    components.uploads = components.r2 === false ? false : (components.r2 === true ? (body.ok === true) : null);
  }
  if (components.vision !== null && edge.workers_ai === false) components.vision = false;
  if (edge.workers_ai === false) components.workers_ai = false;
  headers.set('Content-Type', 'application/json');
  headers.set('Cache-Control', 'no-store');
  headers.delete('Content-Length');
  headers.delete('Content-Encoding');
  const payload = {...body, components};
  return new Response(req.method === 'HEAD' ? null : JSON.stringify(payload), {status: 200, headers});
}

export async function statusHealth(req, env, origin) {
  try {
    return await build(req, env, origin);
  } catch {
    return origin(req);
  }
}
