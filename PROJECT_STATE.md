# KinkVault — project state

Updated: 2026-12-05.

## Current focus
Public `/api/files` bytes from the R2 binding, for files an indexed lookup can prove are public. Branch: cursor/public-r2-media-dd91, based on cloudflare-performance. Do not merge until Lucas has a D1 Time Travel bookmark and has applied `migrations/d1/003_recovered_file_lookup.sql` and `004_preview_file_lookup.sql`. Until those indexes exist the Worker keeps sending `/api/files` to the container. This change does not run migrations and does not deploy. Merging into cloudflare-performance deploys kinkvault-cloud-preview.

## Public media from R2 (not yet deployed)
Anonymous image and video requests were proxied through the container, and the Worker then replaced Cache-Control with `private, no-store`. A container restart (image pull plus boot) made every thumb, avatar, cover, and original fail.

`servePublicFile` handles GET and HEAD `/api/files/...` after the preview gate:
- Recovered and preview rows are merged. A tombstone or a newer preview payload wins.
- The lookup runs only when `EXPLAIN QUERY PLAN` is an index search. A scan, a set-asset path, an unknown type, or more than one live row falls through to the container.
- Private, hidden, deleted, or blocked media is not served and is not written to `caches.default`. Owner and staff access stays on the container.
- A thumb is served only when its parent media row is public. Avatars and covers follow the avatar record, same as `download_file`.
- Content-Type comes from the record, limited to image, video, and audio types the backend already maps. ETag and `If-None-Match` return 304. `Range` returns 206 for video. Invalid ranges return 416 and are not cached.
- UUID paths use `public, max-age=3000` (the backend's public redirect lifetime). A 64- or 128-character hex filename uses `public, max-age=31536000, immutable`. Live uploads are UUIDs, so they are not immutable.
- Feed tiles already request `/thumbs/` objects. Those stored thumbs are served as-is. `?w=` resizes other images only when the `IMAGES` binding exists (`KV_IMAGE_RESIZE=1` at build time). That binding is off by default because transformations are a separate Images charge. If it is missing or the transform fails, the original bytes are served.
- The browser lazy-loads images that sit below the fold and retries a failed `/api/files` image once. No skeleton loader.

Files: `cloudflare/public-media.mjs`, `frontend/src/lib/mediaImages.mjs`, `migrations/d1/003_recovered_file_lookup.sql`, `004_preview_file_lookup.sql`. Rollback of the indexes is `migrations/d1/rollback_public_file_indexes.sql` (`DROP INDEX` only).

### Tests for this change
`node tests/public-media.test.mjs` passed. `python3 -m unittest tests.test_public_file_index` passed (3 tests). The node tests cover a public file, a private file (including with Authorization), hidden, blocked, deleted, an unknown path, a missing R2 object, an unindexed plan, a preview row that turns a file private, range, 304, and resize fallback. The python test checks `EXPLAIN QUERY PLAN` uses `recovery_file_storage_path` and scans when that index is absent, and that `config()` does not add an Images binding unless `KV_IMAGE_RESIZE=1`. `python3 cloudflare_build.py --prepare-only` passed, then `node --check` on `worker.mjs`, `warm-worker.mjs`, `public-media.mjs`, `bridge.mjs`, and `public-cache.mjs`. `node tests/public-cache.test.mjs` passed.

Not run: a remote D1 execute, a production deploy, or a live image timing pass. Expected gain once the indexes exist: public media no longer waits on the container. Repeat views within 50 minutes come from the browser cache. Private media is unchanged.

## Previous focus
Index-friendly reads for the Mongo-to-D1 adapter, plus a 60s anonymous edge cache for five public GETs. Production: https://kinkvault.online. Branch: cursor/public-list-indexes-a43f, based on cloudflare-performance. Do not merge until Lucas has a D1 Time Travel bookmark and has applied the index files. Merging into cloudflare-performance deploys kinkvault-cloud-preview. This change does not run migrations and does not deploy.

## Indexed reads (not yet deployed)
Live v41 (909824b), container warm: `/api/tags/popular?limit=8` median 9.5s, `/api/spotlight/verified?limit=8` 6.8s, `/api/users/suggested?limit=5` 7.4s, `/api/media?sort=recent&limit=24` 1.24s, `/api/feed?limit=8` 0.77s. Worker CPU p50 was about 3ms. D1 was reading about 70,809 `recovery_documents` rows per `json_extract(payload, ?)=?` (the notification user filter; `notifications` is 70,808 of the recovered documents) and paging whole collections with `collection = ? AND (? IS NULL OR document_id > ?)`, which cannot range-scan. The container then parsed those payloads and aggregated in Python.

The adapter now:
- Pages `recovery_documents`, `recovery_chunks` lookups, `preview_documents`, and the notification user read as a `(collection, document_id)` keyset. Same rows and order.
- Pushes filters, sorts, limits, counts, distinct, and simple `$group`/`$unwind` aggregates into SQL on the local snapshot when the shape matches Python exactly (missing fields, bools, plain strings, string ranges). Regex, numbers, ObjectId values, dotted paths, `$substrBytes`, `$ifNull`, and `$push` stay on the old scanner.
- Leaves inserts, updates, deletes, unique checks, preview commits, R2, and Vectorize writes on the old code.

Indexes are `CREATE INDEX IF NOT EXISTS` only, in `migrations/d1/`. They are not applied by the build. The read SQL is valid without them.

Anonymous GET cache, 60s plus 60s stale-while-revalidate, keyed by URL: `/api/tags/popular`, `/api/spotlight/verified`, `/api/users/suggested`, `/api/site-theme`, `/api/announcement`. Skipped when `Authorization` or an `access_token` cookie is present. `/api/users/suggested` drops the viewer and people they already follow when a session exists, so only the anonymous list is cached. Every other response stays `private, no-store`.

### Dependency map
| Path | Touches | This change |
| --- | --- | --- |
| `bridge` `base` | `recovery_documents` page, then `recovery_chunks` for that page | Keyset page. Chunk SQL unchanged. Same documents. |
| `bridge` `overlay` | `preview_documents` page | Keyset page. Same rows. |
| `bridge` `notification-user` | `recovery_documents` `json_extract(payload,'$.user_id')` | Keyset plus the existing literal path. Same rows. |
| `bridge` `revision`, `health` | `preview_revision`, `recovery_collections`, distinct preview collections | Unchanged. |
| `bridge` `commit` | preview documents, operations, receipts, revision | Unchanged write. |
| `bridge` `object` | R2 `kinkvault` | Unchanged. |
| `bridge` `vector-upsert` / `query` / `delete` | Vectorize `kinkvault-ksi-bge-v1` | Unchanged. |
| `bridge` `ai` / `ai-license` | Workers AI | Unchanged. |
| Worker `/__preview/status` | `GROUP BY` counts on both D1 databases | Unchanged. Preview gate only. |
| `ensure()` | base + overlay + chunk reassembly into the disposable snapshot | Same rows. Each D1 page is a range read instead of a full scan. |
| `find` / `find_one` / cursor sort, skip, limit | snapshot read | SQL when the filter and sort are provably the same, else the old scan. |
| `count_documents` / `distinct` / `aggregate` | snapshot read | `COUNT`, scalar distinct, or `$sum: 1` groups when expressible, else the old scan. |
| `insert` / `update` / `delete` / unique check | snapshot, then `commit` to PREVIEW | Still use the old scan (`legacy=True`). No payload or SQL change. |
| HTTP API, including feed, media, tags, spotlight, suggested, search, admin | calls the methods above | Same responses. Popular tags, public recent media, spotlight, and suggested are the shapes that now stay in SQL. |
| Cron `*/5` | `SELECT 1` on RECOVERED and PREVIEW, then `/api/health`, then the original scheduled handler | Unchanged. Does not bypass auth. |
| Queue `kinkvault-native-jobs` | POSTs `/api/cron/native-tick` | Unchanged transport. The tick still publishes due drafts, runs the disk janitor, and refreshes legacy `ksi_embeddings` plus Vectorize upserts. Those reads use the shared adapter; those writes do not. |
| Startup `ksi.ensure_ontology` | KSI collection reads/writes through the adapter | Reads follow the new path when the filter compiles. Writes unchanged. |

### Tests and deployment for the index change
`python3 -m pytest tests/test_indexed_reads.py`: 8 passed. Covers filter, sort, skip/limit boundaries, missing fields, string vs number, ObjectId vs string, tag aggregate order, aggregate fallback, keyset paging versus the old `OR` form, and `EXPLAIN QUERY PLAN` using `recovery_notifications_user` and `recovery_documents_collection_document`. `node tests/public-cache.test.mjs` passed. `python3 cloudflare_build.py --prepare-only` passed (`verify()`), then `node --check` on `worker.mjs`, `warm-worker.mjs`, `bridge.mjs`, and `public-cache.mjs`. A local script against the prepared `sql_compat.py` matched the old scanner for a featured/date page, tag aggregate, numeric-tag fallback, likes sort, update, and delete.

Not run: `wrangler d1 execute` against remote or local D1, a production deploy, or a live timing pass. Indexes do not exist in production until Lucas runs the files below.

```sh
npx wrangler d1 time-travel info kinkvault-recovery-dec02
npx wrangler d1 time-travel info kinkvault-preview-edits-dec04
npx wrangler d1 execute kinkvault-recovery-dec02 --remote --file=migrations/d1/001_recovered_hot_indexes.sql
npx wrangler d1 execute kinkvault-preview-edits-dec04 --remote --file=migrations/d1/002_preview_hot_indexes.sql
```

Rollback: `git revert` this change, and `migrations/d1/rollback_hot_indexes.sql` (`DROP INDEX IF EXISTS` only). Time Travel restore of the bookmarks above is the emergency rewind and also drops later preview writes.

## Cold start and revision stamp
Previous focus. Build-time patches in cloudflare_build.py, applied to the native ZIP:
- Production image no longer runs `playwright install --with-deps chromium`. Health, sign-in, feed, and media do not launch a browser. The native container does not prewarm one. The Playwright Python package stays, so imports still load. Live Browser and the page crawler install Chromium on first use, including system libraries, and only after a member opens those features.
- `/api` waits up to 90s for container port 8080, retrying start failures, then returns the existing 503 body. Readiness pings the real `/api/health` route. `/api/cron/` stays a public 404.
- The five-minute cron still probes both D1 bindings, then calls the same boot helper and reads `/api/health`. It does not bypass auth. The queue job still runs afterward.
- StartupGate keeps the Loader2 spinner and retries `/health` (20s timeout, 2s/4s/8s backoff) for 90s before the existing outage screen. No skeleton loaders.
- `GIT_SHA` comes from `WORKERS_CI_COMMIT_SHA` or `git rev-parse HEAD`. `NATIVE_RELEASE` stays `"1"`. Responses, including the 503 path, set `X-KinkVault-Revision`. `.cloud-native/deploy.sh` passes that SHA to `wrangler deploy --message`.

## Tests and deployment for this change
Local `python3 cloudflare_build.py` with placeholder overlay id `00000000-0000-4000-8000-000000000001` (no Cloudflare call and no deploy): pass, exit 0. Frontend compiled (`main.7f0ed32f.js`). `node --check` passed for `worker.mjs` and `warm-worker.mjs`. `verify()` passed (no Chromium install in the image, cron path still 404, 90s spinner window, `NATIVE_RELEASE` still `1`, Worker name unchanged). In that copy the stamp was `unknown` because the copy has no `.git` directory. `revision()` in this repo returns the current HEAD, and `WORKERS_CI_COMMIT_SHA` overrides it.

Not verified here: a live cold start, Live Browser's first-use Chromium download, or the Workers Builds deploy. Merging into cloudflare-performance triggers a production deploy of kinkvault-cloud-preview.

Manual step before relying on the version message: set the Builds deploy command to `sh .cloud-native/deploy.sh`. The existing `cd .cloud-native && npx wrangler deploy --keep-vars` still publishes `GIT_SHA` and the header, and omits the version message.

Still open: retire the stray cloud-developer Worker, and put www on the Worker (grey-cloud CNAME, TLS does not complete).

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
