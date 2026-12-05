# KinkVault — project state

Updated: 2026-12-05.

## Current focus
Cloudflare migration and initial loading/feed/media performance. Production: https://kinkvault.online. Working branch: cloudflare-performance; default: main.

## Approved decisions
Preserve existing UI and spinner; no skeleton loaders. Preserve authentication, privacy and access controls. Never cache private/authenticated responses in shared caches. Prefer indexed queries, bounded pagination, reduced redundant requests and safe caching.

## Verified repository progress
- 2bf5c4e4f0386eeb9e1f3ac039df34dc8dde978e: scheduled wrapper also exercises actual public health route, without bypassing auth; adds Node syntax checks before npm build. Health probe may not reach container; runtime verification required.
- 62d7057a377a5d47d8a5ef69fe8e7cf7259fbc66: corrected double escaping in generated Worker cache regex literals.
- a8716abd9328504183cba8c26c72d4d9b7e1c6df: generated Worker wrapper uses existing five-minute cron to probe both D1 bindings with read-only SELECT 1; preserves original handlers and named exports. This is best-effort D1 activity, not guaranteed container or snapshot warmth.
- 36ad389222cc462e5a7967ab3f5cbea776c80ee2: public fingerprinted JS/CSS assets receive immutable browser caching only on successful public-host GET/HEAD responses with matching MIME and no Set-Cookie. HTML, API, media and private preview remain no-store. Original Worker source inspected from native ZIP. Container already has sleepAfter=30m; unchanged.
- a79ac70aabaa2ac8e948b19bceac61d6b05795c4: cloudflare_build.py patches StartupGate.jsx to mount children unless status is offline, removing the normal connection splash while retaining the outage screen. No authentication changes in this diff.
- fbdd7e5b28a12ac369ec608a03a1cab9371bc2a5: branch head before this documentation update; adds AGENTS.md continuity instructions.
- Both handoff documents successfully read from the working branch.

## Tests and deployment
Owner-provided 15:19–15:21 UTC build log: frontend compiled and build command passed; Wrangler deployment failed on worker.mjs line 51 regex syntax. Also CI expected cloud-developer and overrode kinkvault-cloud-preview. Fix committed; rebuild and runtime tests pending. Confirm intended Worker in Cloudflare before retrying; do not rename production Worker automatically.
Keep-warm source readback checks passed; full build and runtime tests not run. Cloudflare deployment unverified; no direct deployment controls.
Eight local Node assertions passed for the new cache predicate (two allowed, six denied). Full archive build and production deployment not verified; no direct Cloudflare deployment access. Expected benefit is repeat loads, not first-visit backend latency.
GitHub returned no push workflow runs or combined status entries for a79ac70. No runtime tests executed in this handoff; Cloudflare deployment and live behavior remain unverified. Historical reports: Cloudflare deployment, R2 media, D1 migration, backend container, earlier commit 9a54b83 and subsequent container upload timeout. These remain unverified. Approximate archive size reported: 56,000 media files.

## Audit follow-up (owner approved all findings)
Owner supplied Cloudflare audit: version 36, ~20k requests, zero reported Worker errors, p99 wall 1.7–3.75s, avatar ~1.96 MB. Remaining: avatar derivatives/backfill, polling/bootstrap, safe media caching, health traffic reduction, query profiling/indexes, queue concurrency testing, www routing, R2 access, TLS, asset compression/code splitting. Do not fake health or cache private data. Account-level changes not applied; source archive inspection needed for application changes. No full build or runtime test performed for latest commit.

## Latest deployment retry
Owner is reconnecting the GitHub build to the intended kinkvault-cloud-preview Worker after a container namespace conflict in the cloud-developer build. Docker build and registry upload were reported successful; deployment failed. This documentation-only commit requests a fresh build without changing application code or infrastructure. Correct Worker connection and successful deployment remain unverified.

## Media performance update — approved scope, implementation pending
- Thumbnail-first galleries; originals only on open; preserve originals.
- Lazy loading, authenticated private media access, safe browser caching without shared private caches.
- Indexed bounded gallery pagination and duplicate request elimination.
- Gradual resumable thumbnail backfill with bounded concurrency and no production overload.
- Proposed tuning (not implemented or benchmarked): 480px WebP, quality 75, 30 records/page, 300px prefetch, 50-file batches, concurrency 2.
- This documentation-only push records the requested scope and may trigger a connected Cloudflare build. No application code changed, no new tests run, deployment not verified.

## Media performance implementation — first patch
- 0ebac8a842872c5de24a91dbab31beb0d0b7e482: build-time source patch removes gallery hover/touch/focus detail and related prefetch, removes speculative original image downloads from API helper, adds asynchronous image decoding. Existing thumbnail preference and lazy loading preserved. Source archive inspected and patch read back; full build and runtime tests not run. Private media cache policy unchanged.
- Remaining: thumbnail generation/backfill, missing-thumbnail fallback, safe caching, further query profiling and request deduplication. Deployment unverified.

## Next actions
1. Verify keep-warm build and scheduled execution, measure cold-start latency; verify Cloudflare build/deployment logs and deployed revision, including reported container upload timeout.
2. Confirm startup splash fix in production and measure initial load and feed/media latency.
3. Inspect and repair remaining bottlenecks, preserving UI/security; test and verify deployment.

## Handoff protocol
Read AGENTS.md and this file at session start. Retrieve only relevant code/logs. Update this file after meaningful changes with commits, tests, deployment evidence, blockers and next steps. Distinguish reported and verified facts. Never record credentials or tokens.
