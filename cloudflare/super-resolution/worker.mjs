import { Container, getContainer } from "@cloudflare/containers";
import { WorkerEntrypoint } from "cloudflare:workers";
import { createHash, timingSafeEqual } from "node:crypto";

const headers = { "Cache-Control": "no-store", "X-Robots-Tag": "noindex" };
const json = (value, status = 200) => Response.json(value, { status, headers });

function permitted(request, secret) {
  const presented = request.headers.get("Authorization");
  if (!secret || secret.length < 32 || !presented?.startsWith("Bearer ")) return false;
  const hash = (value) => createHash("sha256").update(value).digest();
  return timingSafeEqual(hash(presented.slice(7)), hash(secret));
}

export class BenchmarkContainer extends Container {
  defaultPort = 8080;
  sleepAfter = "1m";
  enableInternet = false;
  pingEndpoint = "127.0.0.1/health";

  async fetch(request) {
    const path = new URL(request.url).pathname;
    if (path === "/infer-photo" && request.method === "POST") return super.fetch(request);
    if (path !== "/control") return json({ error: "not found" }, 404);
    if (request.method === "GET") {
      return json(await this.ctx.storage.get("benchmark") ?? { status: "ready" });
    }
    const accepted = await this.ctx.blockConcurrencyWhile(async () => {
      if (await this.ctx.storage.get("benchmark")) return false;
      await this.ctx.storage.put("benchmark", { status: "running", startedAt: new Date().toISOString() });
      return true;
    });
    if (!accepted) return json({ status: "already submitted" }, 409);

    const task = this.executeBenchmark();
    this.ctx.waitUntil(task);
    return json(await task);
  }

  async executeBenchmark() {
    let result;
    try {
      const response = await super.fetch(new Request("http://benchmark.internal/run", { method: "POST" }));
      result = response.ok
        ? { status: "complete", metrics: await response.json() }
        : { status: "failed", reason: "Container benchmark failed" };
    } catch {
      result = { status: "failed", reason: "Container did not return a result" };
    }
    const completed = { ...result, finishedAt: new Date().toISOString() };
    await this.ctx.storage.put("benchmark", completed);
    return completed;
  }
}

// Named service-binding entrypoint. The public Worker has no route to this.
export class PhotoInference extends WorkerEntrypoint {
  async fetch(request) {
    if (request.method !== "POST" || new URL(request.url).pathname !== "/infer-photo") {
      return json({ error: "not found" }, 404);
    }
    const size = request.headers.get("Content-Length");
    if (!size || !/^\d+$/.test(size) || Number(size) < 1 || Number(size) > 5 * 1024 * 1024) {
      return json({ error: "expected a photo of up to 5 MiB" }, 413);
    }
    if (!request.body) return json({ error: "missing photo" }, 400);
    const reader = request.body.getReader();
    const photo = new Uint8Array(Number(size));
    let offset = 0;
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        if (value.byteLength > photo.length - offset) {
          await reader.cancel();
          return json({ error: "photo exceeds declared length" }, 413);
        }
        photo.set(value, offset);
        offset += value.byteLength;
      }
    } finally {
      reader.releaseLock();
    }
    if (offset !== photo.length) return json({ error: "incomplete photo" }, 400);

    return getContainer(this.env.BENCHMARK, "one-shot").fetch(
      new Request("http://benchmark.internal/infer-photo", {
        method: "POST",
        body: photo,
        headers: { "Content-Length": size, "Content-Type": "application/octet-stream" },
      }),
    );
  }
}

export default {
  fetch(request, env) {
    if (new URL(request.url).pathname !== "/benchmark" || !permitted(request, env.BENCHMARK_TOKEN)) {
      return json({ error: "not found" }, 404);
    }
    if (!["GET", "POST"].includes(request.method)) return json({ error: "method not allowed" }, 405);
    return getContainer(env.BENCHMARK, "one-shot").fetch(
      new Request("http://benchmark.internal/control", { method: request.method }),
    );
  },
};
