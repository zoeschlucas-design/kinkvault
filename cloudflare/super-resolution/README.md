# Isolated Cloudflare super-resolution benchmark

This deploys a separate Worker named `kinkvault-sr-benchmark` and one standard-1 Container (½ vCPU, 4 GiB RAM). The benchmark uses generated images and audio, performs one authenticated run, and stores aggregate measurements in its own Durable Object. The container sleeps after one idle minute. There are no production routes, bindings, schedules, member data, or inference charges from Workers AI. Cloudflare Container runtime, build, or storage usage may incur charges under the account plan.

## Deploy and run once

Use an authorized Cloudflare deployment session with Docker and access to the intended Workers account. Run these commands from this directory only after the owner approves provisioning this separate Container.

```sh
npm ci
npm run deploy
npm exec -- wrangler secret put BENCHMARK_TOKEN --config wrangler.jsonc
```

Use a strong random token of at least 32 characters in the secret prompt. Send an authenticated GET to `/benchmark` on the new Worker's reported hostname to confirm readiness, then send one authenticated POST to the same route. Use HTTPS and an Authorization header with the Bearer token. The wrapper passes no token into the container. Repeated POSTs are rejected. A subsequent authenticated GET returns the saved result, even after the Container sleeps. The endpoint returns 404 when credentials are absent or invalid.

Capture model load time, photo and video seconds, inference-process peak RSS, dimensions, frame count/rate, and source/audio checks. The RSS metric excludes FFmpeg subprocesses. If the run is unexpectedly interrupted, a persisted running status prevents a blind retry. Investigate the deployment logs first. Any deletion, reset, or repeat run requires a separate operator decision.

The CLI deploy command passes an explicit config so it cannot pick up the repository's generated production Wrangler redirect. The build context stages only the files needed for this benchmark. Do not merge or redeploy the main site to run it.

## Private photo inference

The named `PhotoInference` service entrypoint is only reachable from a Worker with a Cloudflare service binding to this service and entrypoint. It accepts a single raw JPEG, PNG, or WebP via POST `/infer-photo` and requires Content-Length from 1 byte through 5 MiB. It returns a separately encoded PNG with twice the input dimensions. The container limits inference to one subprocess at a time and uses temporary files. It has no storage bindings and the public benchmark endpoint cannot invoke this entrypoint.

KinkVault does not yet bind to this entrypoint. Keep uploads on the existing path until durable jobs and protected original/enhanced variant storage are implemented. The upload processor must supply bounded input bytes and handle inference failure by retaining the current original.
