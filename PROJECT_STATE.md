# KinkVault — project state

## Stripe community support (Dec 29)

- New one-time, authenticated Stripe Checkout with $1–$1,000 custom contributions on /support. Uses only KINKVAULT_STRIPE_SECRET_KEY, KINKVAULT_STRIPE_ACCOUNT_ID and KINKVAULT_STRIPE_WEBHOOK_SECRET; old donation routes no longer registered. Cloudflare passes the new bindings only to web containers (removed from AI and Media subprocess environments). The account ID and charges-enabled status are checked through Stripe before checkout; sandbox checkout is admin-only and never updates public totals.
- POST /api/community-funding/stripe/webhook verifies timestamped raw-body signatures and confirms live payment data against the intended account. Only payment intents tagged by this integration are counted; charge snapshots use compare-and-set writes so retries and out-of-order events cannot double-credit. Confirmed USD net balance, successful/pending refunds and dispute balance impacts reconcile by original Central Time calendar month. Manual support remains separately editable; no payment credentials or donor identity are stored in the ledger or UI.
- Admin connection check verifies the account and charges-enabled state even before the signing secret is entered, without creating a charge. Webhook secret presence does not prove delivery. Owner must register a snapshot event destination for payment_intent.succeeded, charge.refunded, refund.updated, refund.failed, and charge.dispute.{created,updated,closed,funds_withdrawn,funds_reinstated}; add its secret to Cloudflare. Live processor access and webhook delivery still need confirmation. The website uses Stripe's hosted payment page, not embedded card collection. Recurring contributions and legacy supporter badge credits are not re-enabled by this release.
- Implementation: backend/community_stripe.py, community_support.py, frontend/src/pages/Support.jsx, Cloudflare build and private-mode webhook exception. Based on 4a4b7c02. 14 isolated regression tests and Python compilation passed. PR #123 merged as f67b1114; all PR and push audits passed. Owner reports the Stripe webhook is created. Production rollout uses the existing processor deployment workflow, now with Stripe binding-name/type and unsigned webhook rejection checks. Release 9c6898b deployed successfully in workflow 52464105989; live health and revision checks passed. The Stripe readiness check failed: none of the three expected Stripe runtime bindings was visible on the production kinkvault-cloud-preview Worker (missing or wrong type). The unsigned webhook check was skipped. Owner must configure the exact runtime bindings in that Worker, not Build variables, then verify the live account and signed delivery. No real payment or provider-side mutation performed.

- Follow-up: owner added all three runtime bindings to the correct production Worker. Read-only Cloudflare access check 52467119355 confirmed both encrypted secrets and the plain-text account ID; unsigned public probe returned HTTP 403 (source not established). Backend had still shown disabled. Added admin-only missing/invalid binding diagnosis (no values), safe live/test/disabled mode header on real backend health, and rollout verification of that header. 15 funding/Stripe tests and workflow syntax validation passed locally. A fresh container image will load the new environment; Stripe account and signed webhook delivery are not yet verified.

## Community funding (Dec 28)

- Added /support and /donate alias in the active Cloudflare build and an updated Support KinkVault navigation item. Default monthly goal is $80 USD. The public tracker displays recorded net support, remaining target and calendar days until the next month (America/Chicago). The goal and optional public contribution link persist; monthly recorded amounts are stored by YYYY-MM and do not carry into the next month.
- Only admins may change the goal, reconcile received net contributions, or set an HTTPS hosted checkout link. No payment processor is activated and no payment is collected or credited automatically. A provider must explicitly approve KinkVault and its voluntary funding use case before a link is configured. No external contribution link is shown in the native iPhone app.
- Implementation: backend/community_support.py, frontend/src/pages/Support.jsx, native build/router wiring, and tests/test_community_support.py. Based on 369aeb98; six isolated FastAPI tests passed, including permissions, validation, rollover, leap years and DST. Production build and deployment verification pending. No production settings or payment records changed.

## iCloud Shared Album imports

- Added an iCloud tab to Import Media for public Apple Shared Album website links. It previews up to 500 items with thumbnails for the first 50, then imports selected photos and videos through the existing background job. Private drafts are the default. Apple ID credentials are unnecessary.
- Only Apple album and media hosts are accepted. The server resolves signed media URLs from Apple, refreshes an expired URL once, and leaves the shared link and signed download URLs out of database records. Files are limited to 1 GiB each.
- Changed `backend/icloud_shared.py`, `cloudflare/icloud_import.py`, `cloudflare_build.py`, `frontend/src/pages/ImportUrl.jsx`, and `cloudflare/test_icloud_import.py`. Generated backend and JSX checks passed, and 13 importer tests passed. Commit `c071c7c` deployed to production in workflow run `52012425690`. Verified the live importer bundle and the preview endpoint’s authentication requirement. A signed-in import with an album remains unverified.

- Added support for Apple’s newer public `photos.icloud.com/shared/album/` links using anonymous CloudKit lookup and signed asset URLs. Legacy links keep their existing path. The album browser supports up to 5,000 entries with on-demand pagination and per-page import jobs. Apple can repeat entries across pages, so the browser deduplicates against earlier pages in the current scan. Verified anonymous pagination and JPEG and MP4 downloads against a real public album. All 14 importer tests and generated backend compilation passed. Commit `1f5ab8a` deployed in workflow `52015062514`. Production health checks passed and the live bundle includes the 5,000-item page controls. A full album import into the archive remains unverified.

- Added a one-click whole-album import for up to 5,000 photos and videos. A single background job reads and deduplicates Apple pages, reports progress and honours cancellation. Per-page selection remains available. All 15 importer tests passed. Verified two automatic, distinct batches against a public album. Commit `07c25ca` deployed in workflow `52016715927`. Production health checks passed and the live bundle includes the whole-album button. A full archive import remains unverified.

- Fixed generic binary iCloud downloads by recognizing PNG and other supported photo signatures. Added a photos-only whole-album job so users can recover missed photos after importing videos. All 17 importer tests passed. Verified real PNG and JPEG downloads. Commit `31ef446` deployed in workflow `52018932375`. Production health checks passed. A full import into an authenticated archive remains unverified.

## iPhone photo picker titles

- New uploads use Photo or Video when the title is a picker temporary filename. Existing unlocked picker titles qualify for AI naming, and temporary filenames are ignored as AI title hints. Verified 23 metadata tests and generated backend compilation. Production revision `369aeb9` deployed with health checks passing in workflow `52255378066`. No archive backfill was started.

## Original filename placeholders

- Ignore bare or numbered Original placeholders as AI naming hints and classify existing unlocked placeholders for the untitled naming job. New uploads use Photo or Video until naming runs. Existing titles and any running backfill are untouched. Production deployment pending.

## Shared chat and native Messages

Builds on bfb58c4. Web chat remains for browsers. KinkVaultNative/1 hands chat routes to SwiftUI. Presence uses a six-second typing timestamp on conv_reads, with activity and incognito checks for typing and read receipts. Private media is queued on demand when messages are retrieved by iPhone. The authenticated attachment route rechecks membership, block status and clearance. PDF, TXT and ZIP are download-only and are not malware-scanned. The native attachment limit is 25 MiB. Generated integration, Vite build, iPhone adapter tests and synthetic browser checks for inbox and direct handoff passed. TestFlight device verification pending.

## Shared iPhone frontend

Based on b825240 (verified live via /api/health). The signed app uses the website after native authentication. Generated frontend activates the mobile response adapter only with the KinkVaultNative/1 user agent and WebKit bridge. POST /api/mobile/screen projects batches of up to 100 IDs. GET /api/mobile/visual/{id} independently checks permission and approval before serving private no-store bytes. Keep these endpoints and bridge compatible with deployed builds. External profile photos and unscreened chat media are unavailable on iPhone.

Generated integration, tests/iphone.mjs, Vite production build and a synthetic Chromium profile/settings smoke test passed. Apple SDK and device tests remain pending. Verify production revision and test a signed build before release.

## Native profile photos

Based on d3ec2dd. GET /api/mobile/profile-images/{id} queues registered current avatars and covers on demand. Only clear owned files return paths. External photos fall back to initials. Generated server integration passed with mocked classification, including blocked viewers. Deployment verification pending.

## Private media scanning for iPhone

- Based on production 99a784a and the local verification notes at 057e4c7. Scanner 98de421 approved for gradual archive and new post rollout. Production d3ec2dd deployed successfully. Both audits passed. Live /api/health returned 200 with matching revision and recent scanner activity at 12:41 UTC on Dec 22. Backfill completion is not yet established. The health response carries X-KinkVault-Scan-Activity set to recent only after a successful scan in the last ten minutes. The Cloudflare build packages NudeNet 3.4.2 weights and uses the existing ONNX CPU runtime. The wheel declares MIT and the embedded model metadata declares AGPL-3.0. Confirm license obligations before distribution.
- Backend only. Existing TestFlight display states work without client changes. Private mobile_scans stores revision-specific clear, explicit, and review results. The admin-only /api/mobile/admin/scans endpoint reports counts by state including older revisions. Web tags and original media are unchanged.
- KV_MOBILE_SCAN=0 in the Python container pauses workers. KV_SCAN_ARCHIVE=0 skips historical backfill. Defaults enable scanning with a slow archive cursor. Set these in the container environment, as Worker variables alone are not automatically forwarded. Private, hidden and deleted posts are excluded. Unknown, failed and borderline scans with no prior manual approval stay pending. Manual blocks and positive scans win. Keep object keys immutable or change file_hash when replacing bytes.
- Verification passed against generated server with tests/mobile_integration.py and tests/mobile_scan_checks.py. Neutral synthetic frames exercised the pinned model. Positive and uncertain outputs were simulated. No member files were manually inspected. Check latency, CPU, storage reads, and review a representative sample for detection errors before relying on this filter.

## Shared mobile API

- Production baseline d91ec0e. Cloudflare's Mongo build now installs the iPhone routes before router registration. Uses existing account roles and member privacy. Media approvals and restrictions bind to reviewed revisions. Unknown posts stay pending.
- Generated backend passed tests/mobile_integration.py with mock Mongo and storage, including account safeguards, hidden authors, sessions, moderation and upload retry. Startup audit passed. Released 99a784a on Cloudflare. Production Worker build and both GitHub audits passed. The live revision matched, /api/health returned 200 and anonymous /api/mobile/me, /api/mobile/library and /api/mobile/admin/users returned 401. Separate benchmark and kinkvault Worker jobs failed as on d91ec0e. iOS branch b0a6d64 needs device verification. Check authenticated matching ID, review a test image and monitor maintenance logs. No device or production account tests performed.

## Media processor upgrade and MP4 skip (Dec 16, owner approved 6:06 AM CT)

- Uploads that already play in browsers (H.264 Baseline/Main/High yuv420p in an MP4/MOV container, AAC-LC/MP3 or no audio) are no longer re-encoded. Files without faststart get a stream-copy remux. HEVC, 10-bit/4:4:4, WMV/AVI and other formats still go through the existing compression/transcode.
- The single-item AI Data Config button always forces an AI re-run; automatic analysis keeps the complete/locked skip.
- MediaBackend container instance type is standard-4 (4 vCPU, 12 GiB); web and AI stay standard-2. libx264 encodes without an explicit thread count use half the CPUs (2 on standard-4), so the two parallel FFmpeg slots share the cores.

## Media pipeline performance (Dec 16)

- New build-time module cloudflare/media_perf.py (installed last by cloudflare_build.py) replaces upload processing, poster selection, the thumbnail job worker and the automatic AI entry point in the generated server.
- Uploads make the thumbnail or poster before compression/transcoding; a missing one is retried once on the final file, then marked thumb_status="failed" (serialized; videos stop showing as processing).
- Posters: one duration probe, at most three input seeks, stop at the first acceptable frame (score >= KV_POSTER_MIN_SCORE, default 35), fitted inside 640x640. Local timing on 1 CPU: 0.2-0.5 s and 2 FFmpeg launches vs 0.7-2.8 s and 8 launches before.
- Thumbnail jobs cap retries at KV_THUMB_MAX_ATTEMPTS (default 2), then fail permanently; the thumbnail backfill skips failed items.
- Remote (over-cache) video reads use bounded ffprobe/seek timeouts, stop after a stalled read and cap at 60 s; upload processing FFmpeg runs share a KV_MEDIA_JOB_TIMEOUT deadline (default 3600 s).
- Automatic vision calls are skipped when metadata is complete (analyzed, tagged, non-generic title) or title+studio locked and tagged; refresh, archive, retag and forced backfill still run.
- scripts/thumbnail_backfill.py: dry run by default, resumable state file, conditional writes, --time-local timing mode. Not run against production.
- Tests: tests/test_media_perf.py (17). Suite 150 -> 167 with the new module. Local build passed. Branch media-perf, not deployed.


## iPhone Messages composer

- The mobile thread follows Safari’s visual viewport without resetting document scroll during keyboard changes. Removed delayed message-list scrolls and kept resize-based bottom anchoring for members reading the latest messages.
- Changed `frontend/src/pages/Chat.jsx` and `frontend/src/components/community.css`. JSX parsing and generated frontend wiring passed locally. Physical iPhone verification and deployment are pending.

## Facebook configuration check

- Account linking and the public Meta pages are deployed at `efbd4fd` (release 49784929645). A read-only check in `c7802a9` reported that the production `kinkvault-cloud-preview` Worker's secret list has no `FACEBOOK_CLIENT_ID`, `FACEBOOK_CLIENT_SECRET`, or `SOCIAL_LINK_ENCRYPTION_KEY` (run 49787719803). Secret values were not retrieved. Facebook linking is pending configuration and a signed-in test.

## Meta app submission assets

- Added public privacy and linked social account deletion pages at `/privacy.html` and `/data-deletion.html`. The deletion instructions describe the existing owner-only Disconnect control. The existing 1024 × 1024 logo is `frontend/public/icon_src.png`.
- Native build copies both pages and their stylesheet. Meta dashboard entry, category selection, and review remain pending.

## Private social account linking

- Added Facebook, Instagram, TikTok, and Vimeo OAuth linking and disconnect in Social Media import. Each connection belongs to its signed-in KinkVault member. Provider-specific callbacks use owner-scoped, single-use OAuth state with ten-minute expiry. Tokens are encrypted and excluded from browser responses.
- Enable each provider with its `FACEBOOK`, `INSTAGRAM`, `TIKTOK`, or `VIMEO` `_CLIENT_ID` and `_CLIENT_SECRET` secrets and a shared Fernet `SOCIAL_LINK_ENCRYPTION_KEY`. Register `https://kinkvault.online/api/social-accounts/{provider}/callback` separately with each provider. For TikTok use the Login Kit client key as the client ID. Instagram linking uses the Business and Creator account API.
- The current scopes support account identity. Connected-library browsing and import require additional API capabilities and remain pending.
- Changed `backend/server.py`, `cloudflare_build.py`, and `frontend/src/pages/ImportUrl.jsx`. Generated server compilation, Worker syntax, JSX parsing, and simulated owner scoping and provider redirects passed. Provider setup, live sign-in, and deployment remain pending.

## Social media import

- Import URL now includes a Social media tab for YouTube, Instagram, TikTok, Facebook, X, Reddit, Threads, Bluesky, Snapchat, Pinterest, Twitch, and Vimeo. It uses the existing preview, selection, private draft, and import job flows. Providers that block extraction can be handled through their download features and KinkVault’s file upload.
- Social links use credential-free requests. For account-only media, users can sign in on the provider’s website, download or export media where supported, and use KinkVault’s file uploader. Direct account linking requires separate provider integrations.
- Changed `frontend/src/pages/ImportUrl.jsx`. JSX parsing and URL validation checks passed locally. Production deployment remains pending.

## RapidSeedbox stale cancellation recovery

- The import detail poll and recent-job list now finalize RapidSeedbox cancellations after five minutes without progress. The MongoDB update checks the observed status and timestamp to avoid overwriting a fresh heartbeat. Completed files, duplicate counts, and stored media remain intact.
- Worker status updates and completion are guarded by active state and the run identifier. Repeated cancellation requests preserve the original inactivity window.
- Changed `cloudflare/remote_import.py` and `cloudflare/test_remote_import.py`. Generated backend compilation and 24 remote-import and processor-routing tests passed. Implementation commit `5e3766a` deployed in [Cloudflare run 49520393106](https://github.com/zoeschlucas-design/kinkvault/actions/runs/49520393106). Build, rollout, live revision and health checks passed. The generated status endpoint also settled a synthetic three-day-old cancellation in isolated MongoDB. The signed-in production job was unavailable for verification.

## Studio Collections overhaul

- Studios show collection covers, descriptions, and photo/video totals above All Media. Collection pages have a studio link, search, separate photo and video views, file order, alphabetical sort, and numbered pages. Original filenames and part numbers control automatic grouping and default order. Media cards keep their display titles.
- Admins can create, edit, reorder, merge, delete, and move collections. Bulk actions add, move, and remove memberships. Covers use existing thumbnails and fall back to another visible thumbnail. AI/KSI suggestions use existing indexed metadata and require explicit application.
- MongoDB stores collection membership, order, cover selection, redirects, and manual locks in the new `studio_collections` registry, keyed by studio slug. Revision-checked writes guard against concurrent edits and stale suggestions. Cross-studio moves use transactions. No media migration or full reindex is needed. Collection responses are private and bypass the shared cache. A studio watermark index supports scoped reads.
- Implementation files are `cloudflare/studio_directory.py`, `cloudflare/studio_collections.py`, `frontend/src/pages/StudioPage.jsx`, and `frontend/src/pages/StudioCollectionControls.jsx`. Regression files are `tests/test_studios.py`, `tests/test_studio_collections.py`, and `tests/test_studio_collection_browser.py`.
- Validation includes 34 studio tests against isolated MongoDB, two Chromium tests using the built frontend at desktop and mobile widths, and a successful optimized frontend compile. The initial clean dependency install exhausted local disk space. Production verification uses the branch deployment and the Worker health revision header.
- Implementation commit `8399590` deployed in [Cloudflare release run 49517654130](https://github.com/zoeschlucas-design/kinkvault/actions/runs/49517654130). The clean CI build, container rollout, revision and health checks, and concurrent health smoke test passed. Live anonymous checks verified the studio overview, dedicated collection API, photo and video filters, and private/no-store headers at the deployed revision. Admin writes were exercised locally with synthetic data. No production collection was modified for testing.

## Studio name cleanup and photo/video filter (Dec 13)

Owner requests: "It should remove the .com and stuff from the studio collection names" and "should be able to sort via photos and videos in each studio collection".

- cloudflare/studio_directory.py: clean_studio_name drops a leading http(s):// or www. and trailing .com/.net/.org/.tv/.xxx/.club/.live/.info/.biz/.online/.site; studio_key applies the same to slugs, so /api/studios/straightupguys, straightupguys-com and straightupguyscom all open one studio. Short endings (.io, .co, .me, .us, .uk, .to, .gg) are not stripped because names like "Bound Studio" end in them and production data only had .com and www. Spellings are merged before naming, so StraightUpGuys.com (2,642) + StraightUpGuys (25) become StraightUpGuys, 2,667. Stored MongoDB values are unchanged; ai_metadata.py untouched.
- MediaDetail.jsx shows the cleaned studio name and links with the cleaned slug.
- GET /api/studios/{slug}?media_type=all|photo|image|video (also ?type=) filters a studio's public posts; response adds media_type, total and filtered_total, and has_more uses the filtered count. StudioPage.jsx adds All / Photos / Videos pills next to the sort buttons.
- Tests: tests/test_studios.py gained suffix stripping, the StraightUpGuys merge, old-slug lookups and the photos/videos/all filter. With test_metadata_locks and test_ai_metadata: 57/57 passed. python3 cloudflare_build.py passed.

## Studios directory and studio pages (Dec 13)

Owner request (the reason studio metadata and locks were built): a Studios page. Studios come from studio_watermark on MongoDB media documents (AI watermark reading or a manual edit); D1 untouched, no new infrastructure.

- Code: cloudflare/studio_directory.py (helpers plus the build-time patch: copies itself to backend/, adds the routes before /api/feed in backend/server.py, adds the /studios and /studios/:slug routes to App.js; installed right after metadata_locks and before perf_routes, so the pages are lazy chunks). New pages frontend/src/pages/Studios.jsx and StudioPage.jsx are registered in the cloudflare_build.py copy list. Layout.jsx gains a Studios sidebar entry (Library section, after Concepts); the studio name on MediaDetail.jsx links to its studio page.
- API: GET /api/studios?q=&sort=popular|name|recent&limit<=500&skip returns {total, studios:[{slug, name, count, latest, cover}]}. GET /api/studios/{slug}?sort=recent|popular|oldest&limit<=100&skip returns {studio, items (same serialization as /api/media via _attach_liked), has_more}; unknown or private-only studios answer 404.
- Normalization: the slug is the studio_key (lowercase letters and digits), so "Frat X", "FratX" and "frat-x" are one studio named by its most used spelling. Records with no, null, empty or punctuation-only studio_watermark are left out.
- Privacy: counts, covers and post lists all use is_deleted/is_private/hidden != true plus the viewer's hidden and undiscoverable authors (member_privacy). Covers are re-fetched with the public filter.
- Tests: tests/test_studios.py (16 tests, kv-feed-venv Python, mongomock): slug normalization, spelling merge, search/sort/paging, private/hidden/deleted excluded from counts, covers and lists, legacy records omitted, hidden authors, 404s, and the generated routes plus App.js routes from the built output. With test_metadata_locks and test_ai_metadata: 53/53 passed. python3 cloudflare_build.py passed (frontend compiled with the Studios chunks, node --check, compileall).
- Remaining: studio follow, admin merge/rename of studio spellings, a bulk backfill of studio_watermark for older posts (directory only lists posts that already carry a studio), and no edge cache for /api/studios yet (one aggregate per request).

## Persistent metadata locks (Dec 13)

title_locked and studio_locked are optional booleans on the MongoDB media document (D1 untouched). Missing, null, false and any non-boolean value mean unlocked, so older records need no migration; only a real true locks. Code: cloudflare/metadata_locks.py (helpers plus the build-time patch of backend/server.py, installed last in cloudflare_build.py after the media cache), cloudflare/ai_metadata.py, frontend/src/pages/MediaDetail.jsx. Foundation commit was 2f1ded7 (metadata_update already reads the lock fields from the record it was given).

- Write paths inspected: the AI analysis worker analyze_media_ai (used by uploads, reanalyze, the job runner, KRI processors, untitled backfill and scene backfill) is the only automated writer of title, description, studio_watermark and studio_key. Manual writers: PUT /api/media/{id} (edit_media). Not lock related and unchanged: POST /media/{id}/ai-describe (description only), the diagnose route (no write), category resort, duplicate cleanup, imports (insert only). worker.mjs and bridge.mjs never write titles.
- Atomic enforcement: apply_metadata_update replaces the old inline writes. Each lockable field is written by its own update_one whose filter carries the lock test, evaluated by MongoDB with the write as one single-document atomic operation: title needs title_locked != true (and the title the job read); studio_watermark and studio_key need studio_locked != true; the description (it holds the studio watermark line) needs studio_locked != true, or, when the studio was already locked, the same locked studio value. A lock set after the job read the record makes that filter match nothing, so the manual value stays. The remaining fields (ai_caption, ai_title, ai_tags, tags, category, status, provenance) still update. No transaction or new infrastructure.
- Manual edits lock automatically: PUT /api/media/{id} sets title_locked when the title actually changed and studio_locked when the new optional studio field changed, in the same update_one as the value. Saving an unchanged title does not lock. An explicit title_locked or studio_locked in the same request wins. Studio is validated and normalized with watermark_studio (invalid name: 400); an empty studio clears studio_watermark and studio_key and locks the empty value.
- Lock and unlock: PUT /api/media/{id}/locks {title_locked?, studio_locked?}. Same authorization as editing: the post owner, admin or moderator. 401 signed out, 403 for other members, 404 for a missing post and for private, hidden or deleted posts the caller cannot see. GET responses (serialize_media) now include studio, title_locked and studio_locked.
- UI (MediaDetail edit form, mobile first): studio field (16px text on phones to avoid Safari zoom), two 44px lock toggles (Title, Studio) with Lock/Unlock icons, a one-line explanation, and a locked-studio marker next to the studio name on the post. Only a toggle the member touched is sent, so an edited title still locks itself.
- Tests: tests/test_metadata_locks.py (30 tests, run with the kv-feed-venv Python because mongomock is needed): locked, unlocked, unlock-then-update, missing/null/non-boolean lock fields, a lock set after the job's read, a threaded race, manual-edit rules, the authorization matrix, and the generated edit_media and /locks routes run against a fake database (401, 403, 404, 400, owner, admin). A mutation check (guards removed) made the stale-read test fail. They run on mongomock; a real mongod could not be started on this box (pymongo_inmemory only provided MongoDB 4.0, which the installed pymongo rejects), so the filter-plus-update atomicity itself is MongoDB's documented single-document guarantee and was not exercised against a live server.
- Deployment (Dec 13): commit 6a44816 pushed to cloudflare-performance. Processor startup audit 49105197287 succeeded. Cloudflare shows kinkvault-cloud-preview deployed at 100 percent at 11:44 UTC (5:44 AM CT); live X-KinkVault-Revision on /, /api/health, /api/feed and /api/media equals 6a44816dc7ffc4169ce84bfc6bc3b8d702d8ed70 and all four returned 200 about 142 s after the push. Full local build (python3 cloudflare_build.py: frontend compiled, node --check, compileall) passed. The full Python suite shows the same 24 failures with and without this change (missing numpy and PIL on the box, a Request NameError in test_job_reliability, and one admin-route assertion in test_job_reliability). Not tested: the lock UI on a real iPhone, and signed-in lock and unlock calls against production (no test session; signed-out PUTs answer 403 on both the new and the existing edit route).
- Not covered: the studio-prefixed title could mix an AI studio with a manual one only if a studio lock lands between the job's title write and its studio write (milliseconds; both manual values are still protected). The studio directory shipped Dec 13 (section above); bulk migration, follow and admin views for studios remain outstanding.

## Scene backfill and smart collections (Dec 9): #79, #82, #86

- #79 (781d2ca) KV-014 scene backfill for existing videos. Admin > KSI > Video scene analysis has "Caption existing videos" (confirms the estimate first), a progress bar, Stop and Resume, all on the shared job runner: one video every 3 s, one at a time, retries, dead letter and the job cost cap (one call per video, not the 3x video factor). Already-captioned or deleted videos are skipped, so a resume never pays twice. POST /api/admin/ai/scenes/backfill is admin only; ?dry_run=true returns the count and estimate. Nothing starts on deploy and the backfill has not been started. Estimate: 1,978 public videos x about $0.00055 per call (Mistral Small 3.1) = about $1.09, plus any private or hidden videos; Admin shows the exact figure. Needs Lucas's yes.
- #82 (4688991) Smart collections on Explore (All, no search): up to 3 "New this week in <concept>" and 3 "Trending <concept>" rows. Live it returned {"collections":[]} because rows came only from KSI concept links, and the posts of the last 30 days (about 2,900 imported on Dec 1) have tags but almost no KSI concept links.
- #86 fixes that: when fewer than half of the candidate public posts have KSI concept links, tags that equal an active concept key also count; the New rows widen to 30 days ("New this month in ...") when fewer than 150 public posts are from the last 7 days; generic concepts and object/environment kinds are skipped; the date window is applied in Python on parsed dates; empty results are not cached. Privacy unchanged: public, non-deleted, non-hidden posts by non-banned authors; per-request re-hydration through _media_by_ids; viewer blocks and undiscoverable authors removed; the shared cache holds ids and labels only. Replayed on the public media list: "New this month in Solo", "Trending Boots", "New this month in workwear", "Trending overalls", "New this month in bearded", "Trending Denim".

## KSI search latency (Dec 9): #74, #76, #77

Live and verified for each merge: the live revision matched the merge SHA, the four smoke checks returned 200, and a live search worked. Measured with scripts/ksi_live_probe.py --passes 2 (16 queries, signed out). Pass 1 is the first time each query is seen after a fresh container; pass 2 repeats them.
- Before (#73): p50 995 ms, p95 1112 ms.
- #74 (592d9ac): POST /api/ksi/search sends a Server-Timing header with per-step durations (embed, vector, keyword, concept, rerank, ksi, hydrate, fallback, attach, stories, app, and the cache flags). It carries no text and no ids. Query embeddings are cached in memory for 15 minutes. The keyword index is built at startup and refreshed in the background. Profile: rerank p50 312 ms against a 350 ms timeout, vector 149 ms, uncached embed about 260 to 510 ms. Probe after: pass 1 p50 880 / p95 1040, pass 2 p50 809 / p95 843.
- #76 (b844d88): the reranker runs off the request path with a 2 s timeout, and its order is cached for the same query, filters and candidates for 15 minutes. Repeat searches get the reranked order at no cost, and the number of rerank calls is unchanged. KSI_RERANK_SYNC=1 restores the inline rerank. Stories search now runs beside retrieval. Probe: pass 1 p50 624 / p95 899, pass 2 p50 435 / p95 518.
- #77 (20b4e6f): a search waits at most 450 ms (KSI_SEMANTIC_BUDGET_MS) for embed plus vector. A slower leg answers with keyword and concept results and finishes in the background, caching the embedding and the vector neighbours. Up to 150 concept labels are warmed at startup (about 750 tokens per boot). Probe on a fresh container: pass 1 p50 542 / p95 701, pass 2 p50 318 / p95 344. Offline eval is unchanged: core nDCG@10 0.994, NL 0.988, privacy leaks 0. Trade-off: a brand-new query whose embed plus vector takes longer than 450 ms gets keyword and concept results the first time. The lexical proxy went from 0.994 to 0.981 on pass 1.

### bge-m3 v2 index: not rolled out
The account has a single Vectorize index, kinkvault-ksi-bge-v1, created 2026-12-05. v2 needs a new Vectorize index (kinkvault-ksi-bge-m3-v2) plus 3 metadata indexes, which is a new resource on usage-billed Vectorize, so it waits for Lucas. Estimated cost: the embedding backfill is about $0.06 for lead passages only, or about $0.23 for four passages (bge-m3 list price; the free daily neurons may cover it). Storage is about 12,300 to 49,000 vectors × 1024 dimensions, roughly 13M to 50M stored dimensions, which is pennies a month above the included allowance. The live v1 index holds only 859 vectors, so most of the library has no vector. A full v1 re-embed with bge-large is about $1.00 and still truncates at 512 tokens, so v2 is the better use of that money.

## Admin AI and dashboard (Dec 9): #68 to #70

All three are live. For each, the live revision matched the merge SHA, the four smoke checks returned 200, and the new admin routes answered 401 when signed out. Before #68 those routes returned 404. Code: cloudflare/admin_ops.py, applied after the security patch; the UI is frontend/src/components/AdminOps.jsx.
- #68 (aa30b0b) KV-021 model compare and rollback. Each AI analysis stores media.ai_provenance: the model that actually answered (Mistral Small 3.1, or the Llama 3.2 Vision fallback), prompt vision-v1, and the time. Admin > KSI > Vision model switches between the two licensed models and back; the setting is stored in settings vision_model along with the previous value. Compare runs both models on 3 recent public photos, saves nothing to posts, and costs about $0.001 per photo. Not tested signed in.
- #69 (0f4d3bd) KV-014 video scene analysis. Off by default. When on, each new video sends one vision call on a sheet of 4 of the frames the tagger already pulled. The scene captions go to media.video_scenes and into KSI keyword search. Admin shows a backfill cost estimate. There is no backfill route, and nothing was started.
- #70 (84f3365) KV-020 dashboard. Admin > Overview has four tiles: jobs, estimated AI cost, KSI p50/p95 (the last 200 searches, held in memory) and integrity counts. They use /admin/jobs, /admin/ai-usage, /admin/ksi/stats, and the new staff-only /admin/ksi/latency and /admin/integrity-summary.
Final live KSI probe, signed out and warm: p50 995 ms, p95 1112 ms.

## Fast home feed on Atlas, the "SQL feed switch" (KV-002, Dec 9)

Which database the feed reads: production is MongoDB Atlas only (live /api/health answers X-KinkVault-Database: mongo). The mongo-only build (cloudflare/mongo_runtime.py) deletes sql_feed.py, sql-feed.mjs and the D1 adapters from the artifact, so SQL_FEED_DIRECT and SQL_READ_COLLECTIONS have no effect on the live site. The Dec 7 notes below about media reads from kinkvault-sql describe the retired D1 line. D1 (kinkvault-sql) stays as a historical resource and backup and was not touched.

What changed (cloudflare/fast_feed.py, installed by cloudflare/fast_feed_runtime.py after the job runtime): _feed_rank keeps the same query, 1500 cap, scoring formula, T=3 weighted sampling and author diversify. Only its inputs got cheaper:
- Candidate pool: same query and created_at sort, but projects only the eight fields the scorer and diversify read (created_at, views, likes_count, comments_count, tags, category, featured, author_id). The public pool is kept 20 s in this container's memory, keyed by the full visibility query (including the per-viewer hidden and undiscoverable author exclusions), and it holds 300 extra posts so the scroll exclusion list is applied exactly. Over 300 excluded ids falls back to a direct projected query.
- Viewer signals: likes, liked posts' tags and category, and the last 400 watch events load with projections and are kept 30 s in memory per viewer id. A like or unlike clears that viewer's entry. Nothing goes to a shared cache or a log.
- Only the final page (8 to 20 posts) loads full documents, re-applying the visibility query, so a post hidden, deleted or made private after the pool was cached is dropped.
- Indexes (additive, created in a background thread at startup, skipped when an index with the same keys exists): media created_at; media_type+created_at; tags+created_at; author_id+created_at; likes user_id; watch_events viewer_id+updated_at; follows follower_id. Atlas builds these online. Set KV_FAST_FEED_INDEXES=0 to skip them. No data is deleted or rewritten.
- Flag: KV_FAST_FEED (default 1). Turn the fast path off by setting KV_FAST_FEED=0 as a Workers Builds variable and redeploying; the legacy loads are kept verbatim in fast_feed.legacy_signals and _candidate_pool.

Tests: tests/test_fast_feed.py (needs mongomock) compares the legacy and fast candidate sets, order, fields, viewer signals and the built scorer's scores on a 2,200-post fixture with deleted, hidden and private posts, author exclusions, Following, tag and type filters and 0, 40, 299 and 450 excluded ids; checks hydrate order and visibility recheck, cache reuse, per-viewer signals, the flag and index idempotence; and checks the built _feed_rank still has the formula, sampling and diversify.

Latency. Local (scripts/feed_bench.py, local MongoDB 7.0, 12,000 synthetic posts, 40 runs; p50/p95 ms): signed out legacy 36/48 without indexes, 19.5/24 with indexes; fast 11.7/13.6 cold, 3.7/5.0 warm. Signed in legacy 64.6/76.1 without indexes, 30.7/43.2 with; fast 19.4/22.2 cold, 3.6/5.1 warm. Pool data per request fell from about 4 MB to 0.4 MB (0 on a warm cache); that transfer is what costs most between the container and Atlas. Live before (signed out /api/feed, 30 requests, time to first byte from the box): p50 436 ms, p95 701 ms on aa30b0b. Shipped in #71 (merge 7d7ff0f); live revision 5d3734f (#72 docs on top) returned 200 for /, /api/health, /api/feed and /api/media. Live after, same method, two runs of 30: p50 270 and 282 ms, p95 449 and 357 ms (the box's own connection setup is about 230 ms of that). Signed-in timing was not measured live (no test session).

## KSI upgrade (Dec 9): #62 to #65

All four parts are live and were each checked on the live site: the X-KinkVault-Revision header matched the merge SHA and /, /api/health, /api/feed and /api/media returned 200.
- #62 (fcd1ee0) Measured relevance and tuning. Run python3 scripts/ksi_eval.py --scale 340 for offline nDCG@10, recall@20, MRR and p50/p95. It runs the same ksi_rank and ksi_nl code as production over a synthetic fixture (tests/fixtures/ksi_eval.json, invented titles only), and its privacy-leak count must stay 0. The tuning folds plurals, drops filler words from keyword matching, gives a bonus when more of the query is covered, and ranks media that match more of the query's concepts first. The embed and vector call now runs in parallel with the keyword and concept legs, the ontology vocabulary is cached for 5 minutes, and concept rows are capped. Offline core (16 queries): nDCG@10 went from 0.868 to 0.994, recall@20 from 0.906 to 1.0 and MRR from 0.833 to 1.0. The fixture was written for this work, so treat it as a regression gate, not a production relevance number. Live signed-out latency (scripts/ksi_live_probe.py, 16 queries) was p50 896 ms and p95 1416 ms before, and p50 979 ms and p95 1608 ms after, warm. The reranker now runs more often because the request gets to it sooner. The first queries after a deploy timed out while the container warmed.
- #63 (2645fa5) Natural-language search. cloudflare/ksi_nl.py is a deterministic parser that never calls a model. It reads dates (today, yesterday, this or last week, month or year, last N days, month names, years), videos or photos, and newest or popular. The remaining words go through hybrid retrieval, and the filters run after the privacy check. A query that is only filters uses the keyword fallback with those filters. Parsed filters show as chips in the existing "Reading as" row. Offline NL queries: nDCG@10 went from 0.675 to 0.988. A live check of "leather videos from last month" returned only November videos.
- #64 (6683c09) Recommendation controls. The ksi_prefs collection is keyed by member id. GET and PUT /api/ksi/prefs handle paused and reset, and POST /api/ksi/less hides an item and counts its top 3 concepts. A concept marked "less" twice leaves For You; marked once, it is demoted. While paused, For You shows recent public posts and does not use likes. The fallback list now also drops blocked and banned authors. For You has a Pause/Resume pill and an eye-off button on each card. Signed out, all three routes return 401.
- #65 (1263d13) Concept relationships. GET /api/c/{key} returns related concepts: broader, narrower, and co-occurring with at least 2 shared posts, ranked by shared posts divided by the square root of the concept's size. Only the public media the page already shows are counted, and results are cached 10 minutes. The concept page shows them as link chips. On the live site, leather and harness both return 8 related concepts.

## Security review (Dec 9): #66

All 264 routes were scanned. Every /admin route has a staff or admin guard, and the only unauthenticated write is /auth/forgot-password. /files and /media/{id}/download already block private and hidden posts for non-owners. These live routes send private, no-store: feed, media, foryou, auth/me, ksi/prefs, media/{id} and ksi/search. No credentials were found in tracked files. Two fixes are in cloudflare/security_patch.py, which the build applies after the member privacy patch. First, GET /api/media/{id} now limits moderation-hidden posts to the owner and staff. Second, /api/media/{id}/related answers 404 for a private or hidden source unless the viewer is the owner or staff.

## KV-019 backup and restore rehearsal

scripts/mongo_backup_rehearsal.py has three modes. export copies every collection, read-only, to gzipped canonical Extended JSON with a manifest of counts and sha256 values; the folder is 0700 and the files 0600. restore loads an export into a new local database and compares counts and checksums. rehearse does both in one run. It reads the source URL from MONGO_URL or --url-file and never prints it. It refuses any restore target that is not localhost or that uses mongodb+srv, and it will not reuse an existing database name. Rehearsed on the box against a local MongoDB 7.0 (pymongo_inmemory in /workspace/kv-backup-test) with a synthetic 3-collection, 5,640-document database: the export passed, the restore verified, and an Atlas-style target was refused. The production export has not run because the box has no Atlas connection string. It needs a read-only Atlas user stored in box secret storage (not pasted in chat), then: MONGO_URL=... python3 scripts/mongo_backup_rehearsal.py rehearse --db <name> --local mongodb://127.0.0.1:<port>.

## Compact profile privacy and Admin Content & AI (Dec 9)

Cosmetic only (owner request t236u). On the profile, the "Your privacy" card is now a disclosure row (shield icon, "Privacy", a one-line summary such as "Activity on · Alerts on", chevron), collapsed by default, with aria-expanded. The existing ActivityToggle and PushToggle are rendered unchanged inside it; PushToggle gained an optional onStatus callback so the summary can show the alerts state. In Admin → Content & AI the wrappers around Test Workers AI vision, Name untitled posts and the Enhance blurry/pixelated media controls use display: contents so those buttons share one wrapping row of smaller 32px pills; the super-resolution checkboxes are inline and 14px, status text is 11px, and enhanced-item rows are shorter (24px thumbnails, 26px Revert). Other buttons and the duplicates select in that section are tightened the same way. No functional, auth, privacy-logic or caching changes. Verified locally at 390px with mock data.

## Outage after #56, fixed by #58 (Dec 9)

#56 (KV-018, job reliability) registered its startup sweep with app.add_event_handler, which Starlette 1.x removed, so the backend crashed on boot. The API was down from about 12:50 UTC (6:50 AM CT) until the #58 hotfix (89d91123) was live at about 13:08 UTC (7:08 AM CT). #58 registers the hook with app.on_event and runs the sweep in a background thread so it cannot hold up boot. #57, KV-008 generative detail (0f0e3c2), is live; it was not the cause.

## Outage screen copy

The "Backend temporarily unavailable" screen (StartupGate, supplied by the native archive and patched by cloudflare_build.py) now reads: heading "We're a little TIED up right now", body "Give us a few moments to work out the KINKS. This page will retry automatically." The KINKVAULT / CLOUD label, layout, styling, Try again button and auto-retry are unchanged.

## KV-013 duplicate detection

Released in PR #54 (merge ff72cec12856d2ea6ce6e99b8ba6d7c195108add). The live X-KinkVault-Revision matched that SHA, and /, /api/health, /api/feed, /api/media and a thumbnail file returned 200. The new admin routes answer 401 without a session.

- Admin → Content & AI → Hash media for duplicates, then Find duplicates (strength Strict 3, Normal 6, Loose 10 bits of pHash). Exact copies share a SHA-256 of the file (the existing file_hash field). Near copies share a pHash (DCT, 64 bits) within the Hamming threshold and a dHash that roughly agrees. Videos hash frames at 20, 50 and 80 percent with FFmpeg and must have lengths within 15 percent. Photo and video sets, and images versus videos, are never compared.
- Hashing is a registered background job (kind dupehash): one file at a time, low priority, idempotent, stoppable with the shared Stop control, no AI cost. New uploads are hashed after their thumbnail and AI pass by one low-priority thread. Hashes live on the media document (dup, file_hash, file_size).
- Review shows thumbnails, uploader, date, size, similarity and a suggested keeper (highest resolution, then oldest). The admin picks the copy to keep and confirms. Removal is a soft delete (is_deleted, deleted_at, deleted_by_cleanup) with a dup_cleanup_audit record and a Restore button; stored files are kept. The server recomputes groups first, so only true copies of the kept post can be removed and the keeper is never removed. A group can be hidden as not duplicates (dup_dismissed).
- All routes use require_admin and answer Cache-Control private, no-store. Tests are in tests/test_duplicate_detection.py. Sanity check on 300 live public thumbnails: 16 near-identical pairs at thresholds 3, 6 and 10 alike. Grouping 12,500 items took about 3 seconds.

## KV-018 background job reliability

Released in PR #56 (merge 31a61725a5395d5387615f5e30a434aca69ab2ab). That release called app.add_event_handler, which Starlette 1.x does not have, so the backend crashed on boot and the site was unreachable for a short window until hotfix PR #58 (merge 89d91123e9f3b44ec76da9f75956aa3bf082999b) registered the startup sweep with app.on_event in a thread. The live X-KinkVault-Revision is now 89d9112, which contains the KV-018 merge; /, /api/health, /api/feed and /api/media return 200 and the new job routes answer 401 without a session. tests/test_job_reliability.py now stubs the app with only on_event and checks that add_event_handler is never generated. The restart behavior itself (stale job marked stopped, Resume) is covered by unit tests on a Mongo mock and has not been exercised against the live database; Lucas can confirm it by pressing Stop on any job left stuck at Stopping.

The shared runner _run_backfill (same signature, so every existing job benefits) is replaced at build time by cloudflare/job_runtime.py. Jobs: AI data config, ai and retag, titles, thumbnails, untitled, pixel scan and delete, super-resolution, duplicate hashing. The category re-sort has its own loop and only gets the stale-job handling. Super-resolution (kind enhance) keeps its own durable state and self-resume from PR #50, so this runner leaves its jobs alone.

- Retries: transient failures are retried in rounds with exponential backoff (30 s doubling to 10 min, or the provider's retry-after hint), up to Max attempts (default 8; jobs that never asked for auto-retry stop at 3). Permanent failures (PERM:) are not retried. Items that use up their attempts stay in the failed list (dead letter).
- Idempotency: every item is stored in backfill_job_items (30 day TTL) with its status. Resume and Retry failed run only unfinished or failed items, and the workers still skip posts they already finished (sr.status, dup.v, ai_analyzed).
- Restart bug: Stop only set cancel and waited for the worker thread to write stopped, so a job whose container restarted stayed running and the panel stuck on Stopping. Each running job now writes a heartbeat (updated_at every 10 s). The stop, active, status and jobs endpoints mark a job stopped and interrupted when its heartbeat is stale (2 minutes, 45 seconds once Stop was pressed, 10 minutes for the category re-sort) and no worker in this process owns it. The container also does this at startup. The old panels see an ordinary stopped job. Interrupted jobs show a Resume button; free jobs (duplicate hashing, pixel scan) restart on their own one minute after a restart. Jobs that spend AI credits, super-resolution and deletes wait for the admin.
- Limits: Items at once (default 4) applies across all jobs. Cost cap per job (default 10 USD, estimated at 0.0004 per image and 3x per video for AI kinds) pauses the job; Resume asks how much more to allow.
- Admin → Content & AI → Background jobs lists the last 25 jobs with state, progress, failures, estimated cost and the settings; Retry failed and View failures are there. Routes are admin-only (require_admin), the three existing job routes keep require_staff. Tests: tests/test_job_reliability.py (needs mongomock).

## Retired text model replaced (stories, search, chat)

Cloudflare retired @cf/meta/llama-3.1-8b-instruct-fp8 on 2026-11-20, and the REST API now answers HTTP 410 "Model has been deprecated" for it. Every shared text call went through the bridge's "text" kind, which used that model: story title, summary, tags and category (story_ai), natural-language search expansion (ai_features.expand_search_query), and AI chat (ai_features). The bridge's "text" kind and the workers_ai TEXT_MODEL label now use @cf/meta/llama-3.1-8b-instruct-fp8-fast, the same cheap model the category re-sort uses. It answered HTTP 200 from the box with a valid JSON search expansion. Vision tagging (Mistral Small 3.1, Llama 3.2 vision fallback) is unchanged.

## KV-009 Category list expanded to 48, with an admin re-sort

The AI tagger's single category field now picks from 48 categories instead of 24. All 24 original categories stay, and Uniforms & Roleplay stays the catch-all. The 24 added: Work Gear & Hi-Vis, Firefighter & Turnout Gear, Military & Tactical, Police & Security, Sports Kits & Jerseys, Lycra & Spandex, Suits & Formalwear, Denim & Western, Rainwear & PVC, Motorcycle & Biker, Hoods & Masks, Medical & Clinical, Toys & Electro, Sneakers & Trainers, Swimwear & Speedos, Hairy & Natural, Tattoos & Piercings, Locker Room & Showers, Wet & Messy, Sensory Play & Blindfolds, Cosplay & Superheroes, Selfies & Mirror Shots, Kissing & Intimacy, Oral & Deepthroat.

- One source: cloudflare/category_sort.py (CATEGORIES and match_category). The build copies it into the backend and points the production ai_engine at it, so the tagger, the search expansion in ai_features and the re-sort all use the same list. Stories keep their own STORY_CATEGORIES. No frontend list was hard-coded.
- Off-list answers are matched by whole phrases, singular or plural. The old substring match filed an empty or null answer under Leather & Gear, and "suit" under Neoprene & Wetsuit. Now an empty answer gives no category, and when two different specific categories are named ("bondage and rope") the answer is left unmatched. "Uniforms" still maps to Uniforms & Roleplay, while "Work Gear", "Work uniform" and "Uniforms & Work Gear" map to Work Gear & Hi-Vis.
- The vision prompt asks for the single most specific category and says to use Uniforms & Roleplay only when no more specific category fits.
- Admin → Content & AI → "Re-sort categories" (admin only). The preview shows how many public and private posts have text to re-sort and an estimated cost. The job runs as a registered backfill job (kind categoryresort) in batches of 20 posts per call, with its own progress and Stop. It uses a cheap text model, @cf/meta/llama-3.1-8b-instruct-fp8-fast, through a new bridge kind text_fast, and makes no image calls. The previous text model, @cf/meta/llama-3.1-8b-instruct-fp8, is deprecated (HTTP 410 on 2026-12-09). Only the category changes, and the category a post had before its first re-sort is kept in category_previous. "Revert re-sort" puts those back. Posts with no usable text are skipped. Endpoints: POST /api/admin/category-resort (dry_run=true for the preview), POST /api/admin/category-resort/revert, GET /api/admin/category-resort/breakdown.
- Sample check, read-only, on public posts' existing text with the fp8-fast model, 20 posts in one call: "Military Uniform" and "Two Men in Camouflage Military Uniforms" moved from Uniforms & Roleplay to Military & Tactical. A football uniform went to Sports Kits & Jerseys, and a gym mirror selfie went to Selfies & Mirror Shots. Bondage posts stayed BDSM & Bondage. Misses: a leather motorcycle suit stayed Leather & Gear, a Nike sneaker post went to Sportswear & Gym, and an underwater figure was called Watersports.
- Cost: that 20-post call used 1,543 input and 357 output tokens, about $0.0002. Scaled to 12,500 posts, that is about $0.13, well under $1.

## KV-007 pixelated scrape-image cleanup

Tumblr scrapes left tiny or blown-up pixelated PNGs in the library (for example 16x16 emoji icons). Admin → Content & AI → Find pixelated scrape images scans PNG posts and lists the likely junk. Nothing is deleted until the admin ticks posts and confirms Delete.

- Detection is generic, in cloudflare/pixel_scan.py, and judges each file by its own pixels, never by a known image. Candidates are non-video, non-set posts that are PNG by extension or content type. Scoring: native short side 64 px or less scores 0.98, 65-128 px scores 0.75, 129-256 px scores 0.5. Separately, hard square pixel blocks of 4 px or more (a nearest-neighbour enlargement) score 0.97, and a picture that is rebuilt within a mean error of 3 from a grid of 64 px or less through smooth interpolation scores 0.9 at 5x or more (0.65 at 3x; grids of 96 or 128 px score 0.6). Flat graphics, solid fills and plain gradients are excluded by a cell-detail check. Few colours add 0.04. High confidence is 0.85 or more and is the only tier pre-selected, medium is 0.6 or more, and anything under 0.5 is not shown. Titles and AI tags such as pixelated, low resolution, emoji or icon are shown as a hint and never change the score.
- Endpoints, all admin-only (require_admin): POST /api/admin/pixel-scan (dry_run=true returns the candidate count; otherwise a read-only registered job of kind pixelscan), GET /api/admin/pixel-scan/{job_id} (matches sorted by score, scraped sources first on ties), and POST /api/admin/pixel-delete (only IDs found by that scan; writes a pixel_cleanup_audit record, then a registered pixeldelete job). Both jobs use the shared backfill job record and Stop endpoint. The component shows its own progress and Stop control (Loader2, #0066FF, 30 px) and resumes a running job after a reload.
- Delete is a soft delete like the existing admin delete, with deleted_by_cleanup and deleted_at set. Unlike the old path it keeps the stored file, so a post is restored by clearing is_deleted for the IDs in the pixel_cleanup_audit record (ids, deleted_ids, items with titles and storage paths).
- Calibration on the public library (12,463 posts, 81 PNG-extension images): 42 scored high, all 16x16 or 32x32 originals (several are JPEG data under a .png name). The other 39 are real photos at 400-2,000 px and none was flagged. A random sample of 200 non-PNG posts produced no high-confidence matches; 44 of them are 103-206 px thumbnails that score medium, so they would be flagged for review only if they were PNG.
- Unit tests in tests/test_pixel_scan.py use synthetic images and fake collections. The full production build passed locally. Next, the owner runs the scan, reviews the grid and decides what to delete.

## KV-008 Generative detail: Real-ESRGAN + GFPGAN (default on)

Owner decision (Lucas, Dec 9): enhanced photos should get invented, plausible detail, faces included, "full send": no AI-enhanced label, no uploader opt-out, on by default for every file the detector qualifies, on new uploads and in the backfill. The original object, media.sr, admin per-item revert, thumbnail refresh and privacy are unchanged.

- Pipeline (cloudflare/generative_enhance.py, ONNX Runtime CPU, one thread, inside the existing niced one-at-a-time super-resolution subprocess): YuNet finds faces on the source, Real-ESRGAN realesr-general-x4v3 upscales the whole photo in 192 px tiles (16 px overlap) with each tile reduced to 2x straight away, then GFPGAN v1.4 restores up to 8 faces on a 512x512 FFHQ-aligned crop of the upscaled photo and pastes them back through a feathered oval mask. Output is exactly 2x, with the same 2048 px input cap, alpha and ICC handling and JPEG/PNG output as FSRCNN. Peak RSS about 1.8 GB.
- Fallback: scripts/super_resolution.py takes --generative and --strength. Any failure (model missing, checksum, download, or a 210 s time budget) leaves no output and FSRCNN runs instead, so a file never fails because of the generative models. media.sr.model records "Real-ESRGAN + GFPGAN 2x" or "FSRCNN x2".
- Video stays on FSRCNN. Real-ESRGAN + GFPGAN took 9.1 s per 640x480 frame on one core, about 68 minutes for a 15 s 30 fps clip, over the 30 minute video timeout.
- Settings: sr_settings fields generative (default true) and generative_strength (GFPGAN blend with the upscaled face, 0 to 1, default 0.8). Admin, Content & AI, under the enhance button: "Generative detail (faces + textures)" and a Face strength slider. Endpoints GET/POST /api/admin/enhance-media/generative (admin only).
- Install: cloudflare/generative_runtime.py runs after install_super_resolution. It patches only the subprocess arguments and the record's model field in the SR runtime, adds onnxruntime==1.32.0 (plus flatbuffers and protobuf), and ships the Real-ESRGAN ONNX (4.9 MB, exported from the official v0.2.5.0 realesr-general-x4v3.pth by scripts/models/realesrgan/convert_realesrgan.py, max difference 1e-6 from PyTorch) and YuNet 2023mar (0.2 MB). Image grows by about 80 MB uncompressed (onnxruntime 74 MB, about 28 MB compressed). GFPGAN v1.4 (340 MB ONNX of the official TencentARC weights, from github.com/facefusion/facefusion-assets release models-3.0.0, SHA-256 accc4757b26bdb89b32b4d3500d4f79c9dff97c1dd7c7104bf9dcb95e3311385) is fetched on first use into /tmp/kv-models and verified, so it is not in git or the image. A container restart fetches it again on the next enhancement.
- Licenses accepted under Lucas's standing approval (t221u): Real-ESRGAN BSD-3-Clause, GFPGAN Apache-2.0, YuNet MIT (OpenCV Zoo). CodeFormer is not used (non-commercial license). No paid provisioning; it runs in the existing backend container.
- Timing on the development box pinned to one core, whole subprocess including model load (FSRCNN in brackets): 188 px 4.5 s with a face, 1.5 s without (0.2 s); 400 px 6.9 s / 4.6 s (0.4 s); 640 px 12.2 s / 9.9 s (0.8 s); 1080 px 29.2 s / 27.1 s (2.5 s).
- Backfill estimate: about 4,100 qualifying photos (about 3,900 small, median long side under 200 px, and about 200 blurry larger ones) need roughly 3,900 x 5 s + 200 x 25 s, about 7 CPU hours on this box, likely 7 to 10 hours on the container. At Cloudflare Containers rates ($0.000020 per vCPU-second) that is about $0.50 of CPU, plus memory time for a container that is already running.
- Before/after crops from public samples (NASA public-domain astronaut portrait, a synthetic image) are in /workspace/kinkvault-notes/generative-shots on the bot's box. Tests: tests/test_generative_enhance.py.

## KV-008 Super-resolution for pixelated or blurry media

The owner's rule: enhance only photos and videos detected as pixelated or blurry. PR #33's FSRCNN 2x network now runs inside the existing standard-2 backend container (1 vCPU, 6 GiB), with no new Cloudflare resources and no Workers AI charges. ffmpeg (apt) and opencv-contrib-python-headless are added to the backend image, and the FSRCNN model and its license ship in the image.

Detector (cloudflare/media_quality.py, thresholds overridable in the sr_settings document): skip anything with a short side under 96 px or a long side over 2048 px. Pixelated means a long side of 640 px or less, nearest-neighbour blocks of 4 px or more, or a pixel_scan score of 0.60 or more when the Tumblr cleanup module is present. Blurry means Laplacian variance under 120 and strong-edge density under 0.03, measured on a greyscale copy scaled to 512 px. Videos: at most 15 seconds and 640x480, 5 sampled frames, low resolution at a short side of 360 px or less. On a public sample of 270 photos and 150 videos, 96 photos (36%) qualified, almost all for low resolution (median long side 188 px). One was blurry only. 52 photos were over 2048 px. No sampled video qualified, because only 7 were 15 seconds or shorter.

Pipeline: after a new upload's thumbnail and AI pass, the post is queued for one background thread. The admin button "Enhance blurry/pixelated media" previews how many unchecked files exist and runs the shared sequential backfill job, which shows in Processing in background with Stop. Each file is downloaded, checked, and only if eligible enhanced by a niced subprocess (one at a time). The enhanced file is a new object under the same author's uploads prefix. The post's storage_path switches to it only if the post did not change meanwhile, so permissions and privacy follow the post. The original path, content type, size and thumbnail are kept in media.sr, the thumbnail is regenerated, and sharp or unsupported files are marked skipped so they are not checked twice. A failure or timeout leaves the original in place. Admins can revert any item from the recent list, which restores the original and its thumbnail and keeps the enhanced file. Switches: Super-resolution on, and Auto-enhance new uploads, both on by default. Photo sets are not enhanced yet.

Timing on this development box pinned to one core, as a proxy for the 1 vCPU container: a 332x480 photo took 0.5 s including process start, 498x720 took 1.0 s, 708x1024 took 3.6 s, and 1417x2048 took 14.2 s. Video took about 5.1 s per second of 360p clip and 10.3 s per second of 480p clip, so a 15 second 480p clip needs about 2.5 minutes.

The separate kinkvault-sr-benchmark Worker (PR #34) is a benchmark only: one standard-1 container (0.5 vCPU, 4 GiB) behind a Durable Object, no routes, no AI binding, and no BENCHMARK_TOKEN secret, so its endpoint returns 404 and the benchmark never ran. PR #35's private inference entrypoint was never deployed to it. Its Workers Builds trigger now only builds when cloudflare/super-resolution changes, which stops the failing check on unrelated PRs. The Worker is kept unchanged.

Detector update (owner decision, Dec 9): a file qualifies when it is small, truly blocky, or blurry. Small means a long side of 640 px or less (small_long_side for photos, video_small_long_side for clips), because small images look pixelated when blown up on screen. Files with a short side under 96 px stay skipped as icon and scrape junk, and photos over 2048 px stay skipped. Blocky means a nearest-neighbour grid of 4 to 32 px blocks, detected across the whole frame by comparing the step at grid boundaries with the step inside blocks on both axes (block_ratio 3.0, block_energy 2.0). The old corner-only block check was dropped because it flagged 10 sharp photos in the sample. It also means a pixel_scan score of 0.85 or more, counting only pixel_scan reasons about enlargement, never its small-size score. Blurry is unchanged: Laplacian variance under 120 and strong-edge density under 0.03. Video uses the same three labels on up to 5 sampled frames and still only clips of 15 seconds or less and 640x480 or less. Each enhanced item stores labels (small, pixelated, blurry) in media.sr.labels, and the admin recent list shows them per item. All thresholds stay overridable in sr_settings.

Calibration on a fresh public sample of 303 photos and 7 videos: 104 photos qualified (34%). By label, 99 were small and 5 blurry, with no overlap. None were blocky. The 5 blurry ones were checked by eye: one is clearly blurry, one mildly soft, and three are smooth-skin close-ups that are in focus. No small photo (long side 640 px or less) fell under the blur thresholds; the lowest Laplacian variance among them was 134. No sampled video qualified: the short clips were 720 px on the long side and sharp. Scaled to about 12,460 posts, roughly 4,100 photos would be enhanced (about 3,900 small, about 200 blurry, about 0 blocky) and close to 0 videos.

Release: PR #47 merged at 51882d9d4daae628ab14c793b16bce01e12acef0.

Backfill job (after Lucas pressed the button at about 6:13 CT on the #47 version and saw 0 progress): the enhance backfill now keeps its state in MongoDB (backfill_jobs, kind enhance) instead of an in-memory list. It picks the next post that has no media.sr record, so a container restart only pauses it, and the backend startup hook resumes it. Each item updates the checked count (processed), enhanced, skipped, failed and per-label counts, plus a heartbeat. The admin panel under the button polls /api/admin/enhance-media/job every 10 seconds and shows checked/total, enhanced with label counts, skipped and failed. A running job with no heartbeat for 10 minutes is shown as stale, with a note to press the button again. Pressing the button while an earlier job is running, stale or paused continues that job instead of creating a second one. Posts that error are marked failed so the job always moves on. PR #55 fixed pymongo Database truth-testing in the settings lookup.

## KV-010 Blue Vault theme (phase 2)

Phase 2 replaces the leftover hard-coded cyan accents (#00E5FF, hover #00c9e0, #7fe9ff) on the older pages with the Blue Vault tokens from phase 1. It is visual only: no handlers, copy, routes, backend, AI or privacy logic changed.

- Cyan text, icons and accent colours now use the link token (var(--kv-link), #6AA8FF). Focus borders use var(--kv-focus). Solid cyan fills such as progress bars and toggles use #0066FF. Cyan buttons that had black text are now #0066FF with white text (hover #0052D6). Translucent cyan tints and borders and cyan glows became blue equivalents.
- Chart series, status colours, the donor "Patron" tier and concept-kind colours that were cyan use #6AA8FF so they stay distinct from neighbouring #0066FF series.
- Spinners: every Loader2 that was cyan now uses the approved #0066FF, including the sign-in confirmation spinner and the "Connecting to KinkVault" startup spinner.
- Build shipping: the production build starts from the stored native archive and copies only a listed set of repo frontend files. 18 recoloured files (Chat, Upload, Stories, Story pages, About, Concepts, SeedrImport and several components) were missing from that list, so the list now includes them. Admin.jsx and StartupGate.jsx still come from the archive, so blue_vault_cyan_cleanup() in cloudflare_build.py recolours them at build time with the same mapping. The phase 1 sign-in swaps now live in the Auth.jsx source, and blue_vault_shell() accepts either version.
- Justified cyan exceptions kept: the admin-selectable glow colour presets and defaults (ThemeEditor, SiteTheme), the holiday confetti palettes (holidays.js and the New Year / July 4 confetti in index.css), and the announcement colour presets in Admin. The configurable --kv-glow default stays cyan.
- Guardrail: tests/test_blue_vault_theme.py now fails if any other cyan hex remains in the frontend source, and checks the spinners and the upload button.
- Bottom pill clearance (owner report from his iPhone): a new --kv-bottom-nav-space variable = pill height 64px + bottom gap 10px + env(safe-area-inset-bottom). Below 1024px, where the pill shows, the main content gets padding-bottom of that space + 16px, so the last row (including the admin media grid's star, eye, lock and trash controls) ends above the pill. The "Processing in background" panel, push prompt, profile song button, install banner and bottom Sonner toasts sit at that space + 12px. The pill keeps its floating look. The pill element ignores taps (pointer-events: none) and its tab links take them (pointer-events: auto), so taps beside the pill reach the page.

Follow-up, dedicated nav area (owner: "The nav bar still doesn't have its own space"): below 1024px an opaque, full-width strip (page background #0A1020, height var(--kv-bottom-nav-space)) is fixed at the bottom of the screen, directly under the floating pill, on every page that uses the shared Layout. The pill keeps its floating look inside the strip. Because the strip is fixed and sits above page content (z-index 49 vs content), content scrolling mid-page is hidden behind it instead of showing around or under the pill; the strip also takes taps in the margins beside the pill. The pill is 66px tall including its border, so --kv-bottom-nav-height is now 66px (was 64px), which makes the strip exactly reach the top of the pill. Inner full-height panes also end above the strip: the swipe feed on Explore and the chat pane are sized by useFitHeight from their own top edge to the top of the strip, and the hook re-measures with ResizeObserver, MutationObserver, and resize / visualViewport events, so a banner that appears or hides (or the Explore filter rows above the swipe feed) no longer leaves the pane running under the strip. The sticky story action bar and the fixed bottom panels sit above the strip. Sign-in pages have no bottom pill and are unchanged. The build now also copies frontend/src/lib/useFitHeight.js from the repo.

## KV-010 Blue Vault theme (phase 1)

The owner approved PRISM's blue direction and asked for it to be built and released. The Blue Vault theme re-skins the site shell, Home, Explore, Members, profiles, sign-in and the 18+ age gate: deep navy surfaces (#0A1020 page, #111B30 cards), #0066FF primary buttons with white text, ice and link blues for text, Instrument Serif display headings and Plus Jakarta Sans for the UI, and the blue aurora background. The remaining copper colours from the PR #32 design are gone from community.css, and the leather backgrounds are no longer used. Home gains a serif hero, four shortcut tiles (Members, Explore, For You, Stories) and the approved "Privacy by Design" card listing four true statements. A "Your privacy" panel re-uses the existing activity-status and phone-notification switches (same handlers and endpoints) and links to /settings. The mobile bottom bar is a floating glass pill: five tabs under 390px and six (adds Profile) from 390px up. Live backdrop blur is limited to the header, bottom bar and overlays; cards stay opaque at .92.

No logic changed: auth, Google sign-in, the age-gate storage key, privacy, access controls, routes and API calls are unchanged. The approved Loader2 spinner (#0066FF, 30px) is unchanged and there are no skeleton loaders. Local production build compiled; the new tests/test_blue_vault_theme.py passed (7 tests) and all JavaScript tests passed. Local Chromium screenshots at 360, 390 and 1440 px covered Home, Explore, a post, a profile, Members, sign-in, the age gate and the signed-out redirects.

Follow-up (phase 2, separate PR): about 178 hardcoded cyan uses in older pages (Chat, Upload, Stories, Admin, Settings), and PRISM's glass styling for the newer Settings pages. Lucas's iPhone Safari check (blurred bars, header flicker, tap sizes, serif rendering) is still pending.

## KV-022 member privacy controls

The owner asked for real privacy controls from his mockups. Settings → Privacy & Visibility (route /settings, linked from your own profile) stores them on the member's MongoDB user document through the existing PUT /api/auth/profile path, under users.privacy plus the existing show_activity flag. The server rejects unknown keys and wrong types with 400. Missing fields keep today's behavior, so nothing changes until a member opts in.

- Profile visibility (public, members only, followers only). Enforced in /users/{username} (non-allowed viewers get a restricted card with no bio, cover, song or post count), connections, reblogs, /media lists including search and gallery, /feed, the shared list serializer, and /media/{id}. The owner and staff always see everything. Follows need no approval, so followers only means anyone who follows. Blocking removes a follower.
- Activity status. /presence and /members hide the online dot and last-seen from others and still show them to the member and staff.
- Discoverability. Opted-out members are dropped from member search, the members directory, suggestions, /recommendations, related posts, For You, KSI and AI search, concept pages, home collections, the All posts feed ranking, and /media search or For You sorting. Their followers, staff and they themselves still find them. Browsing lists such as Explore recent are unchanged.
- Incognito browsing. Saved and validated, and the helper identified_view_allowed is the gate for viewer lists. The app has no profile-view lists, who-viewed lists or view notifications today. watch_events are private to the viewer, so there is nothing else to suppress. Aggregate view counts still count.
- Blur previews. A per-viewer display preference that blurs feed, grid and swipe-feed media until tapped. It changes no one's data.

Production responses already carry Cache-Control private, no-store. The MongoDB package has no shared edge cache for /api/feed, /api/media or profiles. A generated-backend test checks that and each route's enforcement call. Media files on their unguessable storage URLs are not re-checked, and stories are not covered.

Unit tests cover a stranger, a member, a follower, the owner and staff for every setting, plus defaults-unchanged and input validation. The full production build passed locally. Next, Lucas tests signed in with a second account.

## KV-001 Mistral Small 3.1 vision tagging

Upload and backfill analysis now use `@cf/mistralai/mistral-small-3.1-24b-instruct` through the bridge (new `vision2` kind). It needs no license acceptance. A refusal, unusable reply or provider failure falls back to the already licensed Llama 3.2 vision model inside the same job, and the existing retries and failure categories are unchanged. The admin vision test calls the new model without fallback so it reports the new model's own failure. Spend reporting uses the new model label and list price ($0.351 per million input tokens, $0.555 per million output tokens) with a per-model token estimate.

The prompt is explicit-allowed for this 18+ library. The model lists what is visible (body parts, underwear, socks and footwear, gear, setting), names the act, then writes the caption, a title about the main act or subject, and tags. Tags, titles and categories must be supported by what the model itself listed as visible, by its act field or by its caption. Prefix matches no longer count, so "bare" does not support "bareback". Unseen acts such as gloryhole, bareback and breeding, and category filler, are still dropped. Custom titles and member-entered tags are untouched. Unit tests cover both reported posts. An internal run on the Santa post through the generated bridge gave spanking, over the knee, bare butt, underwear, socks and the title "Santa Claus Spanking Man Over His Knee" in five of five runs. The shirtless outdoor post produced no harness, gloryhole or bareback. Per image the estimated cost is roughly $0.0003 to $0.0004, up from about $0.0002. No backfill was started. Next, re-run AI Data Config on the Santa post.

## KV-001 releases and untitled-post backfill

PR #39 is live at `7d3b2de8975381900b93e93a195fbe70d6ff1c36`. It adds automatic upload analysis and caption-grounded metadata. The production build and container rollout succeeded, the live revision matched, and homepage, health, feed and media returned 200. PR #37, the graphite and copper theme, was merged by the release script moments before the owner decided not to ship it. PR #40 reverted it to the identical tree of PR #39 and is live at `29e0561757c36a2b767e6cce30db6f7bd694e394`. The same smoke checks passed. A blue-forward redesign is being handled separately.

The owner approved a backfill only for posts without proper names. Admin → Content & AI → Name untitled posts first previews how many posts match, then runs the shared sequential backfill job with auto-retry and stop controls. Posts with member-written titles are skipped entirely, including their tags. Matching titles are empty, camera or app defaults, screenshots, UUID or hash slugs, bare file names with extensions, and existing placeholder patterns. A public listing scan matched 1,912 of 12,461 public posts, 161 of them videos. The estimated Workers AI cost is under $1. Next, the owner presses the button and confirms progress.

## KV-001 Workers AI license, automatic analysis and grounded metadata

PR #38 is live at `afca69f9b9df353ca11a453af7533007037ac409`. Its first production build deployed the Worker, but the container image push failed with a registry upload error. A manual rebuild of the same commit succeeded and the backend container rolled out as version 39. The live revision matched, and homepage, MongoDB health, feed and media returned 200.

A direct synthetic probe showed the real vision failure: Workers AI error 5016, because the account had not accepted the `@cf/meta/llama-3.2-11b-vision-instruct` license. With owner approval, the one-time agreement was sent for that model only, covering the Llama 3.2 Community License and Acceptable Use Policy. A synthetic image then returned a correct description, and the owner confirmed the admin vision test passes.

Uploads already queued analysis in the background job after compression and thumbnailing, but earlier jobs failed on the license and the post page only followed results after a manual AI Data Config press. Uploads now record a queued status. The post page follows the queued job automatically for the owner and staff. Transient provider failures retry twice in the same job. The prompt no longer offers the kink vocabulary as a menu. Tags naming acts, roles, dynamics, settings or specific gear must be supported by the model's own caption, and title words must appear in the caption or kept tags. Categories need visible evidence. Custom titles are kept. Member-entered tags are never removed. Re-analysis removes only unsupported tags the AI itself added, which are now tracked separately. Unit tests cover the reported shirtless outdoor post. The production build, Python and JavaScript tests passed locally.

Not run: the 12,530-post batch backfill, which is an owner cost decision estimated at about $2.50 to $10 of Workers AI usage. Next, upload one new photo while signed in and confirm the title, description and tags appear without pressing a button.

## KV-001 distinguish Workers AI failures

After PR #36 went live, a member-authorized metadata request queued and failed. The Worker bridge previously flattened every inference exception into a generic 503. This patch passes only documented, allowlisted failure categories to the container and adds an admin vision test under Content & AI. It sends a synthetic image and does not expose provider error text or member data. Live bridge routing was reachable and rejected unauthenticated calls. Generated bridge and Python-client tests passed with simulated provider replies. The provider's live reason, including whether its model terms were accepted, remains unverified. Next, deploy the diagnostic and run one signed-in synthetic probe before changing models or settings.

## Released UI and KV-001 metadata diagnostics

PR #32 is live at `5a3920a42ec867af022863fe322c31460fc9460d`. The production Worker build succeeded, and homepage, MongoDB health, feed and media all returned 200 with the matching revision. The separate benchmark Worker check on the production branch failed as expected for a different Worker and branch.

The proposed AI patch distinguishes queued, completed, unreadable, empty and failed results. It preserves custom titles and appends generated tags without replacing manually entered tags. An administrator can explicitly POST /api/admin/ai/diagnose for a synthetic Workers AI probe without member data. The generated backend compiled, unit tests passed, and a mock production handler verified title and tag update behavior. A standalone local MongoDB test was blocked by the workspace disk limit. Actual Workers AI inference and production metadata persistence still need authenticated verification.

## KV-010 editorial redesign and Workers AI inventory

PR #32 adds a graphite and copper palette, serif page headings, an original compressed WebP masthead, redesigned profile covers and identity panels, and gallery captions visible on touch screens. Gallery links and bookmark controls are separate keyboard targets. Scope includes Home, Explore, shared navigation, profiles, and shared cards. The generated MongoDB production frontend builds locally. Chromium layout and flow checks use synthetic data at 320, 390, 768 and 1440 px. An owner-only preview uses synthetic data. Production deployment remains pending.

The MongoDB release package already routes metadata vision, story analysis, search assistance, AI chat, image generation, KSI embeddings and reranking through Workers AI. The admin AI health method checks bridge configuration only. Next, use a bounded synthetic inference check and an upload metadata check from the deployed Worker before changing provider settings. The current upscalers use Pillow and FFmpeg resizing in the Cloudflare container. True super-resolution still needs a suitable model and separate validation. Keep the existing embedding model and index until a compatible migration has been measured.

## KV-010 and KV-022 community UI and discovery privacy

Redesigned Home, Explore and shared navigation. Home offers All posts and Following through the existing MongoDB feed scorer, plus explicit error recovery and pagination. Desktop discovery is separate from the feed, and mobile has labeled tabs, an accessible drawer, and direct access to search. Removed duplicate navigation, duplicate trending requests, and speculative detail requests on feed and gallery interactions. Search filters are shareable through the URL. Media detail distinguishes unavailable posts from retryable errors.

Feed results no longer persist across sessions. Detail requests are canceled on navigation and account changes. Search suggestions and trending tags exclude private, hidden and deleted media. Search treats input literally and bounds query and result sizes.

Local Chromium flows at 390 px and 1440 px passed, including keyboard navigation, feed retries, Following, search, and unavailable media. Synthetic MongoDB tests passed for discovery visibility and the health, feed, media and password sign-in flows. The existing JavaScript test suites passed. Before this batch the public site reported revision `f2cfc75`; homepage, health, feed and media returned 200 in a single warm sample (315–493 ms). GitHub reported failed Cloudflare checks for the subsequent merged revision `8cc7633`. Next, check the new PR’s Cloudflare build and capture its failure log if applicable. After release approval, verify the live revision and rerun the smoke checks.

## KV-004 profile stabilization

Profile details render as soon as the profile request succeeds, with a separate gallery loading and retry state. Only a 404 on profile lookup displays “User not found”. Navigation or session changes cancel in-flight profile and gallery requests. The MongoDB profile route loads independent counts concurrently and omits email and email-verification fields from other members’ and anonymous views. The member’s own response keeps both fields.

## KV-002, KV-005, KV-016 and KV-022 frontend stabilization

Explore cancels stale requests on filter or account changes, fetches only the active view, and prevents duplicate pagination requests. Its offset advances by the number of records returned before deduplication. Explore and the swipe feed offer retries for initial and pagination failures. The swipe feed waits for its first page before paginating, loads the active image eagerly, and prevents browser preloading on inactive videos. Ranking and the API response shape are unchanged. The browser’s Explore, Saved, For You, Discover and concept caches are scoped to the viewer. Profile retains only its scoped scroll position in the feed cache.

## KV-003 seasonal overlays

The theme starts with overlays disabled while the saved settings load. A failed settings request leaves overlays off. Confirmed automatic and explicit seasonal selections still use the existing rendering logic. A theme editor event cancels the initial request so an older response cannot overwrite the newer theme. The generated Worker build copies the tracked theme component into the production frontend.

## Atlas migration timeout investigation

The homepage returned 200 while MongoDB-backed health and feed timed out. Lucas confirmed the Atlas network entry is still active. Cloudflare showed one active container, and a health request was canceled after roughly three minutes. The root cause is unverified.

The proposed build gives Cloudflare a process-only liveness path and keeps public health dependent on a real MongoDB media read with a seven-second deadline. It logs only the exception class on readiness failures. Generated syntax checks and local MongoDB feed, media, auth and health tests passed. With MongoDB unavailable, the liveness route returned 204 and public health returned 503. No production deployment was made.

## MongoDB-only production package

Production builds now package MongoDB clients exclusively. The generated backend, Worker, monitoring routes, and Wrangler configuration have no D1 bindings, fallback, or database bridge actions. The build keeps the Cloudflare domain, auth, R2 media, Workers AI and Vectorize routes. This change creates a new container image so the active backend must start with the MongoDB connection. It preserves the three databases and the historical migration fixtures. Restoring the December 2 app source is a separate change.

Local tests exercised the MongoDB package against synthetic data, including health, feed, media visibility, password login, and the authenticated R2 and AI bridge.

## Production MongoDB activation after connectivity verification

Both the Python container and the JavaScript Worker reported Atlas ready after Lucas changed the Atlas access list. Each check pinged Atlas and read the users and media collections. Lucas authorized moving production traffic to MongoDB with his current Atlas access rule. This build selects MongoDB and turns off the Worker diagnostic by default. It changes no Atlas or D1 schema or data directly. Verify the production build result, live revision, database header, and public smoke routes. The D1 fallback can be selected by setting `KV_DATABASE_BACKEND=d1` in Workers Builds and redeploying. Reconcile any writes before returning to D1.

The Atlas diagnostics refresh in the background after one minute when health is requested. This lets operators recheck a changed Atlas access rule without restarting the container or switching the live database. The health endpoint continues to ping the active database and reports the diagnostic status separately.

## Atlas Worker-side probe

A read-only diagnostic runs from the JavaScript Worker while D1 serves production. The probe uses the existing `MONGO_URL` secret and checks the same database ping and collection reads as the Python container probe. It reports a fixed status in `X-KinkVault-Atlas-Worker` and Observability. The backend's Durable Object runs the probe on demand and stores one status for 15 minutes. This uses the internal fetch interface so the Worker can read the result without a dashboard session. Set `KV_ATLAS_WORKER_PROBE=0` in Workers Builds to disable the diagnostic. The diagnostic writes no data to Atlas or D1.

## MongoDB production cutover

The first Atlas revision deployed, but its health, feed, and media requests timed out. The D1 rollback keeps MongoDB support and the restored data intact. While D1 serves traffic, the new background check pings Atlas and checks that the users and media collections can be read. Health exposes a fixed readiness category in `X-KinkVault-Atlas`. The probe writes no data and logs no URI, members, or document IDs.

Lucas authorized the switch to the restored Atlas database and confirmed the Worker secret was created. This build sets the production database backend to MongoDB. The health response includes the backend name after a successful database ping. The cutover is complete only when the live revision matches and health, homepage, feed, and media checks pass. Google sign-in and R2 delivery still need live verification.

To roll back through Workers Builds, set `KV_DATABASE_BACKEND=d1` in the build environment and redeploy. A rollback commit must explicitly set the generated runtime variable to `d1` because Wrangler preserves existing vars. Reconcile any live MongoDB writes before returning to D1.

## MongoDB rollback preview

The generated Cloudflare backend supports `KV_DATABASE_BACKEND=mongo` and defaults to `d1`. The MongoDB path reuses the original application's Motor and PyMongo clients for async requests and background work. It requires a Worker secret named `MONGO_URL` and a runtime variable named `DB_NAME`. The health endpoint pings the selected database. The SQL feed path, D1 warming, and legacy embedding refresh are skipped in MongoDB mode. The preview host and MongoDB mode bypass the shared list cache.

Lucas confirmed the Atlas restore. The local rehearsal used synthetic records in MongoDB and checked the actual FastAPI health, feed, media, tags, theme, announcement, and password-session routes. The feed and media list excluded private, deleted, and hidden test posts. Cloudflare-to-Atlas connectivity, Google sign-in, and R2 media delivery still need an isolated preview check. Compare live D1 edits and tombstones against the restored snapshot before production cutover. No production configuration or database was changed by this patch.

Before enabling the flag on a private preview, configure its own database and restricted credentials and verify Atlas network access from the container. Keep production on D1 during preview. A production rollback requires switching `KV_DATABASE_BACKEND` back to `d1` and restarting containers. After any live MongoDB writes, reconcile those changes before returning to D1.

## Stage 5 site settings shadow comparison

The feed direct SQL release is live at `ac3f0ec`. Three signed-out feed requests returned eight posts each in 0.74–0.90 seconds. Homepage, health, media and announcement smoke checks returned 200.

This change prepares shadow comparisons for `site_settings` on an independent branch. The Worker reads `body_json` from `kinkvault-sql` for the comparison. The app continues to serve theme and announcement from the existing recovered catalog plus live edits by default. A paged relational reader is wired and can be selected with `SQL_READ_COLLECTIONS=media,site_settings` in Workers Builds after successful live comparisons. To roll back the site settings read, restore `SQL_READ_COLLECTIONS=media` and redeploy. The comparison runs in the background at most once a minute per container, after an existing site settings read, and logs only the collection and the checked, mismatched, and failed counts. Explicit nulls, BSON number types, missing keys, missing rows, and any comparison failure remain distinguishable.

Worker Observability reports the counts under `KinkVault SQL shadow`. The health response also reports a coarse comparison status in its `Server-Timing` header without changing its body or health logic. Require successful checks with zero mismatches before a separate read cutover. A failed check is not a clean result. Set `SQL_SHADOW_COLLECTIONS=off` in Workers Builds and redeploy to disable the comparison. No migration SQL is needed for this step. The live edit store, archive, and staging database remain in place.


## Home feed direct SQL read

This change is prepared for review. The production release and index migration are pending Lucas’s approval.

`GET /api/feed` can select up to 600 recent, 300 popular, and 300 taste-matching public posts from `kinkvault-sql`. The existing scorer, weighted sampling, author diversification, and response serializer are shared by both paths. The new candidate mix can surface a different set of posts. Likes and watch history keep their existing collection readers. Explore and the KSI recommendation route are outside this change.

After ranking, the feed loads at most 20 complete documents. `PREVIEW` is the live write store and its edits and tombstones take priority over the immutable `RECOVERED` catalog. The feed reapplies visibility and request filters to these documents because the relational mirror can lag. Existing member block filtering still runs during response assembly.

The Worker build defaults `SQL_FEED_DIRECT` to `1`. It only takes effect while `SQL_READ_COLLECTIONS` includes `media`. A failed direct read falls back to the existing feed. For rollback, set `SQL_FEED_DIRECT=off` as a Workers Builds environment variable and redeploy, or roll back the Worker version.

Before merging, apply [005_feed_read_indexes.sql](migrations/sql/005_feed_read_indexes.sql) once to `kinkvault-sql` after Lucas approves. It creates three idempotent indexes on public recent media, public popular media, and media taste tags. After the merge, check the Workers Builds result and the live `X-KinkVault-Revision`, then smoke-test `/`, `/api/health`, `/api/feed`, and `/api/media`. Measure warm and cold feed requests for a guest and a signed-in member.

Local verification covered SQLite index usage, feed filters, rollback configuration, overlay edits and tombstones, and matching seeded rankings for identical ordered candidates. On a synthetic catalog of 14,000 posts, candidate selection took roughly 4 ms with the direct query and 10–13 ms with indexed snapshot payload reads. The comparison excludes Cloudflare network calls, auth, and full request latency.

The [conversion plan](https://github.com/zoeschlucas-design/kinkvault/pull/5) still governs the remaining collection cutovers. Start with shadow comparisons of public reads and serve the existing results while measuring mismatches. Keep the live write store, immutable catalog, and staging database in place.

## Backend read recovery

The live diagnostics identified an `AttributeError` at `RemoteStore._ensure_from_sql`. A fresh native adapter reproduced that failure for media and a `TypeError` for JSON-backed settings. `SQLStore.__getattr__` interprets unknown names as collections, so the lazy `hasattr` check treated the missing `load_mode` attribute as already initialized. The build now initializes that map in `RemoteStore.__init__`. Regression coverage exercises cold SQL media and JSON settings reads through the generated adapter. Deployment is pending approval.

## Production read diagnostics

The live revision `bbbac209` returned 500 for feed, media, popular tags, theme, and announcement while health returned 200. A diagnostics-only draft adds a single Worker error line for an unhandled failure on those five GET routes. It records the fixed route, exception class, up to three application stack locations, and the fixed bridge operation and status if available. The client receives the same generic 500 without the internal diagnostic header. The patch logs no exception messages, request headers, query strings, document IDs, or payloads.

The draft is separate from the feed work. Production rollout requires Lucas’s approval. Once deployed, reproduce one failure and find `KinkVault backend read failed` in Worker Observability. Set the Worker variable `KV_READ_DIAGNOSTICS=off` or roll back the Worker revision to silence these events.


Updated: 2026-12-07.

## Stage 1 SQL read cutover (media)

Media documents are loaded from relational D1 `kinkvault-sql` when `SQL_READ_COLLECTIONS` is `media`. That value is in the generated Wrangler `vars`, so a deploy of this branch turns it on. The container reads the same variable (`SQL_READ_COLLECTIONS`, default empty). Every other collection still loads the JSON snapshot (recovery plus preview). `SQL_DUAL_WRITE` is not in `vars` and this change does not turn it off. The owner reported dual-write already on for all 51 collections, with matching row counts (224,114 = 224,114). This session did not re-count production.

Media is keyed by `id` (not `doc_id`). The read rebuilds each document from the `media` row, `media_tags`, `media_assets`, `media_people`, the `extras` column, and `job_blobs` when the payload was stored in parts. Those documents go into the same snapshot the existing filters, sorts, skip/limit, and the application privacy and block checks already use. Private responses stay out of the shared public cache. The internal `sql-read` route is bearer-gated and `Cache-Control: no-store`.

Rollback: set `SQL_READ_COLLECTIONS` to `off` (also empty, `0`, `false`, `none`, or any list that does not include `media`). The next container start loads media from JSON again. A running container keeps the environment it started with until it starts again. This config sets the var to `media`, so the next deploy from it turns media SQL reads back on. To leave them off, set the var to `off` before that deploy. Dual-write keeps running either way.

`migrations/sql/004_suggestion_item_count.sql` adds `item_count INTEGER` on `ksi_concept_suggestions` (the mirror stores document field `count` there). Production already has the column. Do not run 004 on a database that already has it; a second run errors and does not rewrite rows.

`scripts/sql_backfill.py` now matches the operator run that finished the catalog: quote-aware placeholder binding, D1 HTTP when `CLOUDFLARE_API_TOKEN` is set (the token is read from the environment and is not logged), batched parameterized writes, and `fetchall` so verify can read checksum rows.

### Tests
`python3 -m pytest tests/test_sql_mirror.py tests/test_sql_backfill.py tests/test_sql_read.py tests/test_indexed_reads.py tests/test_extended_json.py tests/test_ksi_rank.py`: 62 passed. `node tests/sql-mirror.test.mjs`, `node tests/sql-read.test.mjs`, and `node tests/public-cache.test.mjs` passed. `KV_OVERLAY_D1_ID` set to the existing preview database, `python3 cloudflare_build.py` passed (`verify()`, `node --check`, frontend `main.7f0ed32f.js`). No production deploy and no live D1 read from this session. Merging into `cloudflare-performance` deploys `kinkvault-cloud-preview`. This branch does not merge.

## Stage 3 binding (previous)

Stage 3 merge is on `cloudflare-performance`. Generated Wrangler config adds D1 binding `SQL` → `kinkvault-sql` (`c31d8612-6372-4762-a14d-39aa6abd3d38`). `SQL_DUAL_WRITE` stays out of `vars`. Production dual-write was enabled after that merge; see the stage 1 section. No secret is recorded here.

## Stage 4 backfill (operator only, not run)

PR branch `cursor/sql-backfill-d251` on `cloudflare-performance` (`0592a41`). Paged JSON→SQL merge: recovery first, preview overlay replaces or tombstones the same id. Code: `cloudflare/sql_backfill.py`, `scripts/sql_backfill.py`, checkpoint `migrations/sql/003_backfill_checkpoint.sql`. Row encoding reuses `sql_mirror`. Checksums and `sql_migration_audit` / `sql_migration_mismatch` (ids and field names only). Not cron, not HTTP, no live D1 backfill in agent runs. Runbook: `docs/sql-backfill-runbook.md`.

`PATH="$HOME/.local/bin:$PATH" python3 -m pytest tests/test_sql_backfill.py tests/test_sql_mirror.py tests/test_extended_json.py`: 26 passed.

## Current focus
Hybrid KSI retrieval on top of `0b930b1` (adapter indexed reads, PR #2). Branch: `cursor/ksi-hybrid-retrieval-ea25`. Production Worker remains `kinkvault-cloud-preview`. Do not merge and do not deploy until Lucas reviews the audit and the rollout. This change does not create a Vectorize index, does not run the embedding backfill, and does not call Workers AI.

The KSI code lives in `KinkVault-Cloud-Native-Production.zip` (`backend/ksi.py`, `backend/workers_ai.py`, `bridge.mjs`). `cloudflare_build.py` patches that archive at build time. New pure helpers are `cloudflare/ksi_rank.py` and `cloudflare/ksi_query.py`, copied into the container. The adapter read path (`sql_compat.py`, `remote_store.py`, `indexed_read.py`, `hot_sql.py`, and the D1 keyset pages) is unchanged.

### Audit (read-only, 2026-12-05)
Live Vectorize index `kinkvault-ksi-bge-v1`: 859 vectors, 1024 dimensions, cosine, created 2026-12-05, no metadata indexes. Recovered D1 `kinkvault-recovery-dec02`: media 14,114 (1,641 deleted, 163 private, 1 hidden), `ksi_embeddings` 3,258 (every payload is chunked, `chunk_count` 14), `ksi_content` 6,316, `ksi_content_concept` 40,231, users 53 (5 banned, no `is_deleted` flag), `blocks` 0 in that snapshot. Preview may hold newer blocks; this count is the recovered catalog only.

What gets embedded: one vector per media item. Model `@cf/baai/bge-large-en-v1.5` (1024-d, 512-token input, $0.204 per million input tokens). The text is title, description, vision notes, concept labels, and tags, space-joined, cut at 12,000 characters before the call and stored at 600 characters. Tags are last, so the 512-token window drops gear names. No chunking. Filename is used as concept evidence and is not in the embedding. `ai_caption` and category are not in the embedding. Vectorize stores only the id and the vector.

When it is indexed: the admin reindex job (skips deleted media, so private and hidden rows are indexed) and the `*/5` cron, which re-embeds up to 12 legacy rows per tick and upserts Vectorize. A normal media write does not embed unless that reindex runs.

How search works: embed the query, cosine the in-process matrix of every current-model vector, then overwrite a score with the Vectorize top 100 only when that id is already in the matrix. Ontology synonym hits add a concept boost. Score threshold 0.15.

Endpoints: `POST /api/ksi/search` is the search page. `GET /api/foryou` calls `ksi.recommend`. `GET /api/media/:id/related` uses vector neighbors. `GET /api/c/:key` and `GET /api/home/collections` use concept links, not the vector query. `POST /api/admin/ksi/search` is staff-only. `GET /api/recommendations` does not call the vector index. `POST /api/ai/search` is the older tag-overlap path. Member profiles are not embedded. `GET /api/search/users` is a separate query.

Privacy, before this change. This was a must-fix:
- Vectorize cannot filter visibility. The query returns neighbors with no metadata.
- `/api/ksi/search` dropped deleted and private media at hydration and did not drop hidden media. Its keyword fallback had the same hole. Blocked authors were removed only for a signed-in viewer, after ranking. Banned authors were not checked. The recovered snapshot has 5 banned members.
- `/api/foryou`, concept pages, and home collections use `_media_by_ids`, which dropped deleted and private media and did not drop hidden media or banned authors.
- `/api/media/:id/related` dropped deleted, private, and hidden media, then still returned blocked and banned authors.
- `/api/recommendations` does not use KSI vectors. It dropped deleted, private, and hidden media, and still returned blocked and banned authors.
- Staff `POST /api/admin/ksi/search` could show private, hidden, and deleted rows. That route stays staff-only.
- A row that is embedded and later deleted or hidden stays in the index and can occupy a top-K slot.

### What this change does
- Hybrid search: Vectorize neighbors, an in-memory exact token index (titles, tags, categories, a short caption, including hyphenated gear names), and ontology concepts. Reciprocal rank fusion, k=60.
- Rerank the top 20 with `@cf/baai/bge-reranker-base`. The call times out at 350ms, and it is skipped once the request has already used 450ms. Timeout, error, or an empty payload keeps the fused order. The reranker cannot add an id.
- Public results fail closed. Deleted, private, hidden, missing, blocked-author, and banned-author rows are removed before rerank and checked again when the rows are loaded. Related results keep a deeper pool so a filtered author does not empty the row. Staff search can still see private and hidden rows. Deleted rows stay out.
- Lead passage for future embeddings puts title, category, tags, and gear names first, then chunks a long caption (1,200 characters, 200 overlap, at most 4 passages). v1 still stores one vector, the lead. The cron's legacy refresh is unchanged and was not run.
- v2 is `@cf/baai/bge-m3` (multilingual, 60,000-token window, $0.0118 per million input tokens, about 1,073 neurons per million tokens). Index name `kinkvault-ksi-bge-m3-v2`, 1024 dimensions. It is not in `wrangler.json`, because a missing index would fail the next deploy. Serving stays on v1 until `KSI_INDEX=v2` and the `VECTORS_V2` binding exist. If v2 returns nothing, search uses v1.
- Backfill: `POST /api/admin/ksi/embed-backfill`, staff-only, 404 unless `KSI_EMBED_BACKFILL=1`. Eight visible documents per call, at most one call every 2 seconds, cursor on `ksi_backfill` id `bge-m3-v2`. Not called from the cron. Not run.
- Image understanding is a stub behind `KSI_IMAGE_UNDERSTANDING` (default off). It does not read image bytes. The account catalog has no image-embedding model. The proposed later step is caption-then-embed, still not wired to a model call.
- One log line per search: millisecond timings and counts only. No query text and no ids. KSI routes are not in the anonymous public cache. Responses stay `private, no-store`.

### Backfill cost (not executed)
Planning count is the recovered public library, about 12,300 documents (14,114 media minus 1,641 deleted, 163 private, and 1 hidden; overlap would make the public count slightly higher). At about 400 input tokens for the lead passage: 4.9 million tokens, about 5,300 neurons, about $0.06 at the bge-m3 rate. At four passages and about 1,600 tokens: 19.7 million tokens, about 21,000 neurons, about $0.23. Workers AI includes 10,000 neurons a day, then $0.011 per 1,000. Spread across two days the four-passage run stays inside the free allocation if nothing else is spending it. The same lead text on the current bge-large model would be about $1.00 and about 91,000 neurons, and that model still truncates at 512 tokens. bge-m3 is the model to move to. A rerank of 20 short passages is under one neuron. These are list prices from the model pages on 2026-12-05, not a bill.

Cloudflare's bge-m3 page does not print the vector dimension. The BAAI model is 1024, matching v1's size. The vectors are not interchangeable. The backfill aborts if a vector is not 1024 long.

### Rollout, when Lucas approves
```sh
npx wrangler vectorize create kinkvault-ksi-bge-m3-v2 --dimensions=1024 --metric=cosine
npx wrangler vectorize create-metadata-index kinkvault-ksi-bge-m3-v2 --property-name=vis --type=string
npx wrangler vectorize create-metadata-index kinkvault-ksi-bge-m3-v2 --property-name=deleted --type=number
npx wrangler vectorize create-metadata-index kinkvault-ksi-bge-m3-v2 --property-name=author --type=string
```
Add `{"binding":"VECTORS_V2","index_name":"kinkvault-ksi-bge-m3-v2"}` next to the v1 binding, set `KSI_EMBED_BACKFILL=1`, and call the staff backfill route until `embedded` stops increasing. Then set `KSI_INDEX=v2`. Rollback: set `KSI_INDEX=v1` (the code default) and `KSI_EMBED_BACKFILL=0`. Set `KSI_RERANK=0` to skip the reranker. v1 is left in place. Optional metadata on v1, only after its metadata indexes exist: `KSI_VECTOR_METADATA=1`. A filtered query that matches nothing is retried without the filter, and the row check still applies, so turning that flag on early does not blank search and also does not start filtering inside Vectorize until vectors carry metadata.

### Tests
`python3 -m unittest tests.test_ksi_rank` — 18 passed (fusion, privacy, rerank fallback, passages, backfill cursor, image stub). `python3 cloudflare_build.py --prepare-only` passed, including `verify()`. `node --check` passed for `worker.mjs`, `warm-worker.mjs`, and `bridge.mjs`. `py_compile` passed for the patched backend modules. No live search timing. Warm p95 under 800ms is a target, not a measurement. The first search after a container boot builds the keyword index from public media and can be slower.

Workers Builds on this branch runs `npx wrangler preview` from the repo root, not `wrangler deploy` inside `.cloud-native`. The first run compiled the archive, then failed because the config Wrangler found had no `previews` block. The generated config and `frontend/wrangler.jsonc` now include an empty `previews` object. It does not copy routes, cron, or production D1, R2, or Vectorize bindings. The build also writes `.wrangler/deploy/config.json` so the root `wrangler preview` command reads `.cloud-native/wrangler.json`. Wrangler walks parent directories for that file, and a parent redirect alone makes `cd .cloud-native && npx wrangler deploy` stop with a base-path error. The build also writes `.cloud-native/.wrangler/deploy/config.json` pointing at the same `wrangler.json`. Wrangler 4.171.0 `deploy --dry-run --keep-vars` from `.cloud-native` then uses that local file. Aside from the redirect banner, the output matches a run with no redirect. Both stop at the same missing-Docker container build error. With `--containers-rollout=none` (no image build, no upload), both runs list the same bindings and the container `kinkvault-cloud-preview-backend` from `.cloud-native/backend/Dockerfile`. The dry-run does not print routes or cron. The file both runs resolve has route `kinkvault.online`, cron `*/5 * * * *`, name `kinkvault-cloud-preview`, and an empty `previews` object. This local file used placeholder overlay id `00000000-0000-4000-8000-000000000001`. No deploy was uploaded. The separate `kinkvault` frontend build failed ESLint under `CI=true` on the unmount effect in `FeedFYP.jsx`. That line now has the same exhaustive-deps exception as the effect above it. The archive build already sets `DISABLE_ESLINT_PLUGIN`.

### Risks
- Rerank can add up to 350ms. It drops off when the request is already past 450ms.
- Concept counts still include non-public rows, so a count can be higher than the visible row. The rows are filtered.
- `/api/ai/search` and the chronological feed are unchanged. They already drop hidden, private, and deleted media. Banned authors can still appear there.
- Merging into `cloudflare-performance` deploys `kinkvault-cloud-preview`. This branch does not merge and does not deploy.

## Previous focus — indexed adapter reads
Index-friendly reads for the Mongo-to-D1 adapter, plus a 60s anonymous edge cache for five public GETs. Production: https://kinkvault.online. Those reads landed on `cloudflare-performance` as `0b930b1`. The KSI branch does not change that read path. Do not treat the D1 index files as applied until Lucas runs them.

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
1. Review the KSI audit and rollout above. Do not create `kinkvault-ksi-bge-m3-v2` or set `KSI_EMBED_BACKFILL` until that review. v1 keeps serving.
2. Verify keep-warm build and scheduled execution, measure cold-start latency; verify Cloudflare build/deployment logs and deployed revision, including reported container upload timeout.
2. Confirm startup splash fix in production and measure initial load and feed/media latency.
3. Inspect and repair remaining bottlenecks, preserving UI/security; test and verify deployment.

## Handoff protocol
Read AGENTS.md and this file at session start. Retrieve only relevant code/logs. Update this file after meaningful changes with commits, tests, deployment evidence, blockers and next steps. Distinguish reported and verified facts. Never record credentials or tokens.


## KV-002 mobile performance (Dec 9, 2026)
- #75 (4a00f18): the floating bottom nav hides while a text field is focused or the keyboard is open (html[data-kv-typing]); the Messages composer is pinned to the visual viewport.
- #78 (d6ca4d5): route-level code splitting (App.js patched last in cloudflare_build.py prepare), self-hosted fonts under /static/fonts with immutable cache for hashed files only, PostHog deferred, early /api/health probe used by StartupGate's first check, layout-shift reservations. Spinner, auth, age gate and privacy unchanged.
- Live mobile Lighthouse medians: gate score 0.47 -> 0.68, LCP 7.0 -> 4.7 s, CLS 0.29 -> 0; main page score 0.69 -> 0.85, CLS 0.36 -> 0.
- Open decisions: PostHog session recording is on; public media is served private, no-store; avatars are served at full size. PRs #11 (feed) is already covered and #4 (R2 media) is D1-based, so neither was merged.


## KSI v2 (bge-m3) rollout — 2026-12-09
Lucas approved creating and filling the v2 index (t264s1194).
- Index `kinkvault-ksi-bge-m3-v2` (1024-d cosine) with metadata indexes vis (string), deleted (number), author (string). Binding VECTORS_V2 (PR #85). v1 index and binding are untouched and remain the fallback.
- Fill: scripts/ksi_v2_fill.py from the box (resumable, rate limited, hard cap $1). It reads public /api/media, builds up to four passages per post with ksi_rank.prepare_passages, embeds with Workers AI bge-m3, upserts ids mediaId#n with vis/deleted/author metadata. Result: 23,420 vectors for 12,483 public posts (v1 has 859). Spend: 1,997 neurons, about $0.022. Private and hidden posts are not in v2.
- New uploads: index_vectors also writes every passage to v2 (KSI_V2_WRITE=0 turns it off).
- Serving: KSI_INDEX (a Worker var, default v1 until PR #89 merges). Queries are embedded with the model matching the active index; v2 filters public/not-deleted/blocked-author in Vectorize; if v2 returns nothing search falls back to v1 with a v1 embedding. Rollback: set the KSI_INDEX default back to v1.
- Compare (scripts/ksi_v2_compare.py, semantic leg, 32 queries, lexical proxy): v1 nDCG@10 0.823, v2 0.841. REST embed p50/p95 from the box: v1 358/533 ms, v2 583/725 ms. bge-m3 embeds slower, so first-seen queries may miss the 450 ms semantic budget.
- Live v1 baseline (probe, signed out): core first pass p50/p95 593/763 ms, repeat 347/433; unwarmed set first 634/764, repeat 336/369.
- Status: v2 filled and ready; serving switch (PR #89) not yet merged pending a live v2 probe against the 800 ms p95 target.


## Remote import feature branch (2026-12-11)
RapidSeedbox SFTP adapter, private import UI, admin-only route/navigation and native build installer committed on feature/remote-import. Reuses Seedr ingestion worker and Mongo import jobs. Not deployed or tested. Remaining: build validation, secret propagation and known-host provisioning, durable resume/retry, parallel transfer, deduplication, integration tests and production verification. No secrets committed.

## Remote import performance (Dec 11)
- 3fda9b0: persist media processing state on insert and run existing image/video pipeline in a separate bounded background worker with retries. Transfer completion no longer waits for media processing. Owner approved interrupting active import for deployment. No tests run; deployment unverified. Direct R2 streaming, separate KSI queue, adaptive concurrency and detailed UI progress remain pending. Existing interrupted-job recovery retained; prior imported media without processing state is not automatically backfilled.

## Remote import bulk publication (Dec 11)
- ed9b952 / 3ff3a36: new imports public, private checkbox absent. f06ea42: admin-only count and bulk publish for own non-hidden, non-deleted RapidSeedbox videos. UI confirms count before POST. KSI reindex not implemented; no tests or deployment verification. No database mutation performed by development session.

## Enhancement history UI (Dec 11)
Collapsed by default, recent list fetched on demand, displayed in groups of ten; individual revert retained. No tests run or deployment verified.

## Aurora overhaul (Dec 11)
Owner approved full redesign and discovery roadmap. Isolated feature/aurora-overhaul branch. Initial shared palette, sans display typography, restrained motion and focus styles implemented. Next: Feature Lab, navigation and responsive shell, Vault Pulse, Roulette, Flow, visual discovery, KSI interactions, collections, profiles, achievements, Wrapped, Theme Studio, Mission Control and changelog. Preserve auth, permissions, private data and existing functionality; no new production deployment or tests. Full redesign not yet implemented.

Aurora navigation styling implemented (9a238a8, a6fda83); owner prefers plain descriptive labels rather than branded names. Use Home, Explore, For You, AI Search, Library, Saved, Admin; keep Aurora internal. New feature functionality pending. No tests or deployment.

Owner supplied six visual references; AURORA_DESIGN.md supersedes prior visual direction. Design specification committed; implementation pending, no tests/deployment.

Mockup implementation: 79d0281 / 12a853f K lettermark, six mobile nav controls, More drawer, central K links existing AI Search, black/cyan palette; 9c75a80 / 12c99dc home tabs, featured carousel and horizontal shelf sourced from existing feed, save endpoint, existing posts retained. Featured section currently follows composer/feed heading; no watch history or new recommendation algorithm. Profile, Explore, Messages, Archive redesigns pending. No tests or deployment; verify CSS cascade and build integration before merge.

Page styling pass: b48d67e Profile grid and stats labels; bcbccb0 Explore grid; 172362a Archive heading/toolbar/grid; 3b11b1a Chat conversation cards; shared community.css responsive layouts and cyan accents. Existing data and controls retained. This is a visual pass, not full mockup feature parity: category/collection shelves, watch history, profile tab additions, new messaging tabs, growth metrics and remaining roadmap still pending. No tests/deployment.

Home layout follow-up: move featured media and shelf above composer and community filters; add shuffle among loaded featured items. Existing feed controls retained including empty feed. No tests or deployment. Full random archive discovery, history and remaining features pending.

Discovery follow-up: ef252aa popular tag category cards using existing counts, existing SmartCollections and fullscreen feed retained; 35f111b archive total/active months/selected period from existing months endpoint; 40f10c1 media viewer typography and rim; ba19827 adds Archive.jsx to Cloudflare source overlay (previously omitted). Shared CSS updated. Category cards use icons rather than photographic covers; no new backend, tests or deployment. Remaining: history, personal collections, new features, settings/admin and final build/cascade verification.

Random discovery: Explore now selects a month weighted by existing archive counts, then fetches one random offset using existing authorized archive endpoint; rejects private items, handles empty/error, aborts on unmount. Two on-demand requests; large offset performance and count consistency unverified. Added fullscreen and existing concept collection shortcuts. No tests or deployment. Personal collections, history, settings/admin, remaining roadmap pending.

History foundation: 34c142d records up to 100 public media IDs and visit timestamps in account-scoped browser storage only after explicit opt-in. Owner-only Profile History tab offers enable/disable, clear and links that recheck access through normal media route. No thumbnails, titles or server sync; shared browser storage caveat disclosed. Continue watching, server-side collections and other roadmap items pending. Both files already in build overlay. No tests or deployment.

Continue watching: opt-in browser history preserves video position, throttled writes, resumes on metadata, removes automatic looping to allow completion. Home shelf revalidates up to six unfinished media IDs through authorized detail API before rendering, excludes private items. Existing history clear removes progress. Device-local only; no tests/deployment. Both source files in overlay. Remaining personal collections and roadmap.

Personal collections: media viewer supports creating named collections and toggling public media membership; owner profile Collections tab lists, opens, removes items and deletes collections. Browser-local account-scoped storage, 30 collections/200 IDs each; detail requests revalidate access in batches of six, no private media displayed. No server sync, rename or tests/deployment. Existing overlay files. Remaining roadmap pending.

Discovery batch: 3d68724a490a3e1a94167473aaf6bbbd7e9c4e52 sampled hidden gems using lowest views_count among up to 12 archive items (requires numeric views_count; not global ranking); 6b032864926de308d267758dc9ba8a844d799487 related-media discovery copy using existing KSI endpoint, not a new visual embedding algorithm; 8fc5a467c2411e952e680c02c1e1d180eb7bb5b3 For You media-type display filters and feedback error handling. No tests/deployment. Remaining roadmap pending.

Batch: c9074bfe3899647c6e64da6d66f2089cc08a3855 session-only follow-up search combines up to five turns into existing KSI search query (not a separate chat model); 8278d83cb67e734c7d7de4e022d19b7286fde508 interest mixes filter loaded personalized recommendations by existing why.matched metadata, no new ranking engine; b36034bfce07c5fa8e947fb8f619970280d8f6c9 private upload milestones based on current media_count, not permanent awards. Existing overlay paths. No tests/deployment. Recaps, appearance, experimental controls and remaining roadmap pending.

Batch: b9d5272f47ec12df8115c25aef8248129bfb2db1 owner-only current month/year archive contribution recap and browser-local personal preferences; a099a6ed2e1f2717af18035bddcb9951e46b083a Layout applies preference classes; c90d5bac732c57bf338872875f4a31c73a7bcd48 compact grid, reduced motion and minimal featured homepage CSS. Recaps use archive month counts, not full historical activity; experimental control is a single local layout toggle, not global feature flags. Existing overlay paths. No tests/deployment. Admin monitoring, throttling, changelog and final integration remain.

Admin batch: 643bef65a035098fd90ad8db3125f739b5aecd3b native build patches System resource verdict to use maximum CPU/memory/disk/cache, stale indicator, hidden-tab polling slowdown, adaptive FFmpeg gate 1 admission at >=80% host memory or unknown metrics, otherwise 2. Existing work is not interrupted; per-process only, not global queue throttling. 641e1580339546f5036f3a3c8d718ef8d7bc03c7 generates internal BUILD_CHANGELOG.txt with up to 30 revision IDs/dates, no public announcement or commit messages. Native patch anchors and runtime behavior not tested; no deployment. Next trending/sync/global flags and remaining UI/integration.

Discovery batch: ed629d4c29697a7cd0c634b24236bfc145e6c3a2 native build endpoints for authenticated display settings and admin minimal-home flag, recent 7-day popularity filter; 77bb2421e54f0cdb2610e740175a2332b580f7b8 Explore sorting; 30742f652a167fac3ee7f2270efa76e1a30326fb profile display sync; 0e79271bc644ab0c1a07299ab22852e45c7157a3 layout fetch and global gate. History and collections remain local, no silent upload. Trending counts lifetime likes on recent uploads, not recent engagement events. Native anchors and date representation unverified; no tests/deployment. Remaining sync, UI and integration.

Remaining UI batch: 91bdc690128beec0b71c9b60a0294cce416257f3 native build wrappers for Admin/Auth/ImportUrl and K mark; a15ce33edbae8dd3a832d5000f19377ea42c488f upload workspace; ab7fd382ce4b0e38cd8f8e980a0578d8b5569ad8 Seedr import wrapper; 752f51272a2314d79ed104bf2239b0b6998de3c7 shared navy/blue forms, admin stats and account settings styling. No auth or import logic changed. Native wrapper matches and rendered appearance unverified; remote import UI not separately redesigned. No tests/deployment. Final visual polish, remaining sync and production integration pending.

Collection sync batch: 72a47e4b29634571c02facbad30fd419da88e0df account-private collection GET/PUT with bounded validation and optimistic revision conflicts; 0454de1d8e6bd00143e389269d41d7db39ea2478 profile reload and explicit local import at revision zero; 741fa46d5e61b616aa5a48888199906bdaaf3c53 media picker uses server collections; 22551eed3548b74202e508472ba068a3353355f0 mobile gallery and collection styling. Existing local data retained, not silently uploaded. History sync still pending. Media ID ObjectId assumption, native build anchor and CSS selectors unverified. No tests/deployment. Remaining history, remote import styling, integration review.

History sync batch: 92b3c2ae9c976b0eacf7fde2385d22108cc4dd02 opt-in private account endpoints, atomic capped 100 entries, disable/clear deletes and disables; 74cbd8ba50b79da38eef338ae5f8172dafbfa9fc profile controls; 23f198f733ec7a7ea01896e3ff15581413521f8a media visit and progress recording at 15-second intervals; d9d107aca92914ae915ad20e8159d217a20a66ba synced continue watching. No automatic local import. Resume may miss metadata event if server response is slow; visibility filter and native build integration need review. No tests/deployment. Remote import styling and obsolete UI cleanup remain.

Refinement batch: 69520a20b298f2cffe59f2e76805e1be135a5e1c RapidSeedbox connection/job styling wrappers (existing installer copies source); 598804575ca68825d824b4aff1730aa083fecc66 video resume on metadata or delayed history response, avoids late seek after 3 seconds and resets per load; removes obsolete local collection reader; 890131b14676de23a6507884bf1dbb3db481cbfd remote import and continue watching CSS. No tests/deployment. Remaining obsolete UI audit, final visual and build/security review. Resume still intentionally skips late jumps after playback advances.

Integration cleanup: 058cfc8d711c8267eaf311109208153c3bb061aa monitoring retry uses per-request failure rather than stale React closure; stale health verdict explicitly labeled. No tests/deployment. Trending native conditional anchor remains to verify; recommendation pagination and privacy review pending.

Merge preparation: 8ca72665bb6b07fc62aa176dee9736121aaa28ed improves visible gear vocabulary and editorial titles in active Mongo vision prompt; existing grounding retained. c056d561b6ef95aa46d844cb61931a1cc66d397e keeps hidden recommendation IDs separate from loaded pagination rows. No tests/deployment. Native build anchors, account privacy serialization, final visual review and actual build remain unverified; do not represent branch as merge-ready yet.

Final reference alignment pass: 391abc5f4a539a55d00ab0f2da2bd0860c48ce08 hero description, media-aware action, active tab, featured/continue shelves and minimal-home selector; cbcad4681a4f516316b5d0b13db480aad7b854e5 Explore section controls; c7c854d80e61810d83c437c53dc706001be1874f reference proportions, compact galleries, horizontal categories, segmented controls, archive panel and conversation styling. Uses actual data, no mockup assets or fabricated counts. No rendered comparison, tests or deployment; trending backend and privacy/build verification remain blockers. Reference-specific category imagery and message request tabs not implemented.

Owner requires individual redesign of every page. Secondary workspace first pass commits: 657741da90f23505f4873377924dd327e4439bee, 7eccccdbf9c6b0a8a81da90a0484e8c38aa156f5, 0275970603369319f450d4fa5bb573d38564e44f, 504d5ba018117758dca221de5ea0dffaf0291eef, fb99a5dd9054cd7015a8d774a6d39394fbfe5b35, cae1e487592d0746235d454818fddc72e165f12d, 95de0f383ec7ef8d9151ed665e936e7e2aa2d9bf, ed8ad02ed35088c956c34feb297cc9392f06a1d5; shared CSS adds distinct search, member directory, concept directory, stories, recommendations, about, story submission and review layouts. Not complete: saved, concept detail, story reader, remaining auth/admin/create/settings, overlays, errors and route inventory. No tests or deployment.

Remaining interface batch: dd561aec Saved, 556bff3 concept detail, 23f8eaa story reader, dff7c73 support, 2464636 age gate, 7fc80ea connection guard, 8f63a1b notifications, 81a831b global portal styling, 674acb6 workspace CSS, c97561e Donate build overlay. Auth/admin/create receive further styling; individual subpage inventory and rendered/build verification remain outstanding. No tests or deployment.

Route inventory checked against authored App.js: all named routes have a styling pass except donation success and native-only routes not yet verified. c59c8a94aaa75b7def58d74c0b4d853fdc029ea3 build admin section wrapper, overlay additions, trending if-anchor corrected against authored backend; 75d5f7d43dd879413c82769475ced9196eb4fbc8 admin navigation; ced7859f8015cc70dfc1f9fd8f78f70138db83e6 OAuth callback; 0c4f85d555b3c748a42ea3cb02952bf229f3f15d account settings; f089953707454f6ac55e12067cf6e6f0e71858ca, db0a7ac6f27e744101d56e28a6228dbb13e12c20 auth/admin/settings styling. No tests/deployment. Native ZIP exact anchors, privacy serialization, donation success and browser verification still outstanding.

Production PR #98 merged c180715. Cloudflare build failed at native trending patch (owner log). Hotfix 9ea28d3 makes optional ranking patch conditional on unique exact block; otherwise retains native ranking and logs skip. No runtime verification; monitor next build. Trending may fall back to existing ranking.

Owner reported frontend error boundary after merge. Source inspection confirmed CommunityLayout references personal and allowMinimal outside their scope, causing ReferenceError for signed-in users. Hotfix fccede0 passes both props with defaults and normalizes null preference data. No browser/deployment verification yet.

Owner screenshot showed hidden center K (legacy span clipping), truncated profile tabs and four-column text-heavy media cards. fe084aa33ee56d67628a79765ffe121f4cdf7337: restore K, nonshrinking scrollable tabs, three mobile columns, uniform portrait thumbnails and hover/focus metadata overlays; draft indicator retained. 6c686155f326b944ca0660817c862120c6515320: accessible media link label. No runtime verification; production branch pushed.

Owner approved Archive as seventh bottom navigation shortcut. d5676753f41cbbcf2679cd3314b7778773f77b2e adds Archive before AI Search; 15eaf5a926611cb5a601c7fcd208800c2aebf99e uses seven equal slots and compact labels to center K. Production branch pushed; mobile rendering/deployment not verified.

Owner reports freezes and failure to load. Archive shortcut present in Layout. fe0bf855c8ef12838ede48ee6c149b0651cdf654 removes gallery video elements in favor of lazy poster images (missing posters show empty art); c8afbb17a061420e5648dcbaead7219d9aa1c33c disables mobile chrome blur and sweep and sets seven equal navigation slots. These are targeted performance mitigations, not verified outage diagnosis. No runtime tests or deployment confirmation.

Owner requested automatic featured carousel and horizontal swipe. fcda401 adds 6.5-second rotation, touch direction threshold, keyboard arrows, previous/next/pause controls, interaction and reduced-motion guards. Uses existing loaded picks, no new API polling. No runtime verification.

Performance first pass: existing build already has route splitting, so preserved it. 11ae06a5f62d6e47b3cb0a2041bcfba73267c5b3 conversation polling 45s, visibility guard, abort, stable user dependency; 9d07bde2898698e4c8bdb0526931be729329f998 notification polling 45s and overlap guard; 0c66ab94bd2a92598efe1fbba6de943759e63686 memoized media cards; 198663806e24856de9d3a389682db5a74a6f0842 content-visibility offscreen rendering optimization (not true virtualization). Production branch changes pushed; no runtime verification. Remaining actual profiling, bounded DOM virtualization, thumbnail variants, database and worker workload optimization.

Performance continuation 63cc7e198cb2969bda97b29d235823c7b35da3c4: Explore mounts only viewport rows plus four-row overscan using fixed portrait tile geometry, keeps scroll space with padding, bounds filter cache to four entries and clears it on viewer change. No runtime verification; row sizing and scroll restoration need mobile/desktop validation. Thumbnail variants, cursor pagination, backend indexing, deduplication and workload monitoring remain pending.

Batch performance continuation: 6d048089a82066a5a5a61995f20bd8b6f682274d archive prefetch reduced; 9c750e8bf56123113143878328a391bbb6172bd7 recommendations prefetch reduced; 57e098beff2c510f1c33edcb88f28678006d340d offscreen rendering for archive/recommendations; 4d26158c071b77d2f26cb68e642a87213c8829f1 adaptive process-local job slots under CPU/memory pressure. Existing media_cache installer already enforces public-only caching and fast_feed installer already creates feed indexes; existing job reliability provides concurrency limits. No tests/deployment verification. Remaining true virtualization outside Explore, thumbnail variants, cursor pagination, request deduplication and measured telemetry.

Performance follow-up 65f7a864fec56c6e3d93cc6f3152bd9a643cb8f7: in-flight deduplication limited to public popular-tag GET requests without custom headers or cancellation; no completed response cache. 9fadc4e1307b3d3652c6503a21ef3b21c64907f8: measured Explore tile height and row gap for windowing. No tests/deployment confirmation. Remaining broader deduplication, other gallery virtualization, thumbnail variants, cursor pagination and telemetry. Do not label overhaul complete.

0f789127c861ba7996a751eb8d400b75639f52e4, 197d3362737fc56b46c8cac34948d79a5ba6a401: reuse Explore windowed grid for profile media tabs. 73aafe5b57fa518e5ff20b51451fb77602f95efe: session-local API timing/error counters, long tasks and LCP via window.kvPerformance(); no telemetry transmission, no admin aggregation yet. Untested and deployment unverified. Remaining thumbnail variants, cursor pagination, Archive/Saved/ForYou true virtualization and admin monitoring.

Messages rework 4fbcb8a441328c37b076b958c7b49ffb281e3f22, a51a49a3ae12385f9816694f7fdb54cb99e34c92: normal-flow mobile inbox uses existing fit-height below global header; fixed visual viewport retained for active thread only. Compact divider rows, search, All/Unread/Groups filters from existing conversation data, lazy avatars, visibility-aware non-overlapping 15s list polling. No backend messaging changes. Untested, deployment unverified; validate iOS header and keyboard.

Stability hotfix dfb7732e03e7e29e086715a709f763c368ee767a, 078e8c237430c83895781aa1bac87096c361f046, 8b10fcfce3864511beb5157f9424671a6e263bda, 5a7be535cadb1df457fe2f7fdff8e96c77e54e0b: feed video cards now poster-only (playback on detail), compact album video decoders removed and distant slides unloaded, memoized PostCard, reverted content-visibility paint containment, reduced mobile effects, hero autoplay gated by viewport, automatic pagination stops at 24 loaded posts with manual continuation. Suspected iOS rendering/memory pressure, not confirmed. No runtime tests or deployment verification.

34f0613276adfe3c31d84bb8ce878852c64d7c3d: owner confirms progressive slowdown predates carousel and began with UI overhaul. Mobile CSS stability patch removes nested backdrop filters, forced layer promotion on chrome, card shadows/filters and decorative sweeps, preserving layout/colors/carousel. Root cause not established; no runtime or deployment verification.

Watermark attribution acbc8446e09df01f184da9615d0e6be127ad0ac5, 5d92791391edf6aa89e611eb72759efc1b37f997: existing vision prompt requests readable studio watermark; normalization and frame merge carry field, conflicting readings abstain. Metadata prefixes existing display title, appends description attribution, stores studio_watermark, preserves stored filename; conditional description/title writes protect concurrent edits. Existing bulk reanalysis path uses metadata_update. No runtime tests/deployment verification; recognition accuracy and build anchors require validation. No bulk job started.

4fb18ad0d4b8a0aa231172e717e91be8c1ebfa15: general display-title extension cleanup during successful AI retag, case-insensitive known image/video suffixes only, preserves meaningful existing title and stored filename; studio prefix remains supported. No runtime tests/deployment verification or bulk job started.

deb0e5b6f858d9fa1492df4bf2ca45aa9a9bccdb: owner created four processor queues. Build now supports opt-in KV_PROVISION_PROCESSORS=1 for separate AIBackend and MediaBackend container classes, durable object migration and producer bindings. Default remains off; no consumers, job dispatch or workload isolation yet. Do not enable until role-specific startup, atomic claims, recovery and internal routing are implemented; retain migration after first deployment. No tests or deployment verification.

bffb070ba02940bd3e6839d6828cb7621f6d1b53: shared backfill runner now atomically claims each running job before execution and releases claim on normal exit. Resume rejects outstanding claims. Claims deliberately do not expire automatically to avoid duplicate side effects; crash recovery needs verified executor termination and explicit claim release before activation. Self-managed jobs not covered. No tests/deployment verification. Processor routing remains disabled.

fb56140af75b610d0a294513f5fc2996391c8154, 0ef0a18e172d947bd8eaab6d5f6e110d3476cf31: explicit AI/media job-kind classification with unknown/self-managed jobs defaulting to web, persist intended and actual executor on claim, expose nonsecret executor/claim status in admin jobs API, reject lost resume CAS. Classification only; execution remains local, no queue dispatch or consumers. No tests or deployment verification. Next: durable outbox, role-aware container startup and authenticated consumer execution; crash claim recovery still required.

a5dcbdb81a126da65e129d05c39890776d021d0c: admin-only /api/admin/processors endpoint reports active job ownership and local CPU/memory when psutil is available; explicitly reports remote metrics unavailable. No remote execution or activation, no tests/deployment verification. Remaining dispatch, consumers, startup isolation and crash recovery.

b4e07ab5465dce432912d69b30c805823e997ac6: role-aware persisted dispatch consumer helper added to shared runner; remote executor requires ready dispatch state and matching job classification; local executor cannot claim ready remote jobs. No producer or invocation wiring yet, so feature remains inactive. No tests/deployment verification. Access-check workflow c280cef passed per owner screenshot (read access only). Next wire durable producer and role-isolated invocation.

a05f2b25c2440aaa38675cabf6ab67884543b73d: opt-in KV_DISTRIBUTED_JOBS=1 persists fresh supported jobs and their item lists before atomically releasing execution ownership into ready state; incomplete persistence stops job, ready jobs excluded from stale sweep. Resume/carry remain local. Flag not wired or enabled; no queue notification, invocation, startup isolation or recovery yet. No tests/deployment verification.

9f0290d21c6d761c5f43ee07d42069f599dbbb2d, 2f0de9ad7ab2cdc25a52383e1bfcf1c106a87706: authenticated internal processor endpoint checks bridge token and local role; Worker queue handler routes AI/media messages to dedicated namespaces, retries failed invocation, preserves native handler. Consumer config gated by KV_PROVISION_PROCESSORS and KV_ATTACH_PROCESSOR_CONSUMERS. Do not enable yet: container role env propagation, startup isolation, durable notification and long-job timeout handling still missing. No tests/deployment verification.

0d7dc382452918cdb5dfa2e9d4d2371dd7af4a02: AIBackend and MediaBackend constructors preserve inherited container envVars and set explicit processor role, disable recursive dispatch; public Worker rejects internal processor path. Runtime compatibility not verified. Startup isolation, notification, long-job handling and recovery remain activation blockers; flags remain off. No tests/deployment verification.

a02f6ed6c0fa5e1a1cd979ca724e816f1933372c, 641bc4abde40400f9e9783a127eb3c7064554cb8: guard native startup and job startup maintenance by processor role; stale startup sweep excludes outstanding execution claims. Other native startup hooks not yet audited; no tests/deployment verification. Notification, long-job handling and crash recovery remain blockers. Activation flags remain off.

ae9649c8bbcf79e91fd32c00ef675109c2b48f5d, ea931767e2f5636267b77ea24fe73ef5c602a26d: authenticated web-only pending-role discovery and existing five-minute cron sends role wakeups for durable ready jobs. Repeated wakeups are intentional and exclusive claims prevent duplicate execution. No immediate notification yet; pending records remain eligible on subsequent sweeps. Long-running invocation, crash recovery, startup audit and activation remain unresolved. No tests/deployment verification.

9e199c22598e87d1735064bc6135a79e541255fc: processor endpoint starts one background job per process, waits up to ten seconds for durable Mongo claim or completion, returns acceptance independently of job duration. Pending records remain eligible for cron wakeups; claims remain fail-closed after process loss. Container idle lifetime and crash recovery still need handling before activation; no tests/deployment verification.

678febd6612326ba0bcf27bd7aa7b7b27adf9145, 50aa3226756596a5d7f015637440b2a99bd4b7a3: pending discovery also reports processor roles with outstanding claims and recent heartbeat (10 minutes); five-minute cron requests health on corresponding container to refresh activity against existing 30-minute idle timeout. Idle processors not deliberately warmed. Keepalive semantics not verified in Cloudflare and cannot prevent eviction/restarts. Crash recovery, startup audit, remote metrics and activation remain. No tests/deployment verification.

51b471983f657ee124966bd6ffe3fc0753dd60bc: admin-only recover-claim endpoint requires explicit executor termination confirmation, resumable records, unchanged claim and heartbeat older than 15 minutes; atomically stops job and releases claim for existing resume path. Manual operator verification required, not automatic crash recovery; in-flight side effects may be repeated on resume. No tests/deployment verification. Startup audit, remote metrics and activation remain.

0eb411a91290e3d667b3b6ca44755454e0290c9d: build-time AST inventory of generated backend server.py startup handlers prints names/line numbers only; consumer attachment requires explicit KV_STARTUP_AUDIT_APPROVED=1 after review. Audit output not yet retrieved, imported modules/lifespan hooks still require review. No tests/deployment verification; remote metrics and activation remain.


aaf03ce96055603226d2d484ba221d7ff7e5acd5: generated native startup now loads AI overrides and initializes storage for non-web roles before returning, retaining web-only maintenance guard. Both processor roles load overrides because media jobs may use AI configuration. Unique source anchor verified; generated build, runtime initialization compatibility, other startup hooks and deployment not verified. Activation flags remain off. Next audit remaining hooks and ensure web recovery preserves remote claims.


a38971a3145f24bedbcbe6127fa7e8fd567a31f6: shared job startup sweep now explicitly excludes any outstanding execution claim, in addition to ready dispatch records; removed redundant duplicate key in stale sweep. Unique source anchor checked. No tests or deployment verification. Native generated startup and other recovery paths still require audit; activation remains off.


c4f4ac241c480614e3ca585b0c5b66f416eacceb: added read-only GitHub Actions processor startup audit workflow, prepares Mongo-only generated backend with processor flags off, lists lifecycle registrations and compiles generated server without importing it. No deployment or DB access intended. Workflow execution and results not yet verified; inspect logs before approval. Activation remains off.


Startup audit run 48814994075 passed generated Mongo backend compilation at c4f4ac2; identified seven startup handlers. Subsequent 94e4c1d and 4eb9309 guard feed index creation and remote import recovery/media loops to web role; e77473a adds guarded generated KSI keyword warmup patch. Vision and scene settings remain role-local. New changes require generated audit rerun and runtime verification; no activation approval or deployment verification. Next verify audit and native startup behavior before remote metrics.


Audit run 48815177355 succeeded for e77473a (generated syntax, not runtime). fed7c16 adds bridge-token-authenticated AI/media metrics endpoint with role, timestamp, process CPU sample, RSS and system memory percent; not yet wired to admin endpoint or cron. Process CPU may exceed 100% on multiple cores; RSS excludes child processes; system memory not container-limit utilization. No runtime tests/deployment; flags remain off. Next collect samples from active processors without waking idle ones.


eb8f825 and 4ea28f0 wire authenticated active-role cron metrics collection to web-only report endpoint, upsert latest sample per role in Mongo processor_metrics and expose samples plus 10-minute freshness availability via admin API. No extra idle polling. Existing keepalive now uses metrics request. UI not yet wired; stale samples retained with received_at. Build/runtime tests and deployment unverified; activation flags off. Next add admin UI and test generated worker syntax and role paths.


c1422e0: JobsPanel now displays web/AI/media resource samples, freshness, unavailable/error states, reported running jobs and per-job executor/target. Admin-only polling every 30s while panel open, no direct processor wakeups; existing UI style retained. Counts bounded by API limit; metrics are process/system measurements, not container quotas. No frontend build or runtime verification yet. Next integration tests, including generated worker syntax and frontend compilation; activation off.


0237af0 expands processor audit CI to full production build (no deploy), Node syntax, frontend compilation, backend compileall and opt-in/off namespace and consumer configuration assertions. Test-only approval flag scoped to isolated config generation, not production. Await workflow results; live routing and runtime integration remain unverified. Activation remains off.


Run 48815674938 passed full frontend build, backend compileall, Worker syntax and enabled/disabled configuration assertions; nonfatal dependency/ESLint warnings. Main gzip JS 176.28 kB. Routing regression test file verified present; 35fcbad adds six pure-rule tests to CI. Await results; these do not exercise live queue or Mongo claims. No production activation.


Run 48817515676 routing regression step passed all six tests. 0105b7e adds generated _run_backfill concurrency test with lock-protected simulated Mongo collection, rejects web and wrong-role claims, holds first AI claim while second attempts, verifies release. No actual Mongo/Cloudflare execution tested; await CI. Activation remains off.


99cee94/82300bb add five generated queue consumer tests and CI integration. ede5bd1 fixes extraction boundary; run 48817921807 still failed because Mongo runtime stripped processor classes and consumer. d488617 narrows removal to obsolete public-cache import, preserving processor exports and consumer. Run 48818009512 passed generated backend preparation, all seven Python tests and five Node queue tests; full build running. No live queue/container verification. Activation off. Next: verify full build, provision only with distributed dispatch and consumer attachment off, verify deployment before staged activation.


Run 48818009512 all build, regression and config steps passed. a516d0b adds guarded provisioning workflow using existing GitHub Cloudflare secrets, provisioning=1, consumers=0, distributed=0, full build/tests and health check. Deployment not yet verified; future builds must retain provisioning after migration; avoid competing deployment workflows.

73e985d7 and 14acd953: owner deployment log reports migration error 10074 after v2-processors provisioning. Preserve v1 and v2-processors migrations, all three container bindings and producer queues unconditionally; consumer attachment remains opt-in. CI assertions now require permanent infrastructure with consumers independently toggled. Pushed, CI and live deployment not yet verified. Do not delete Durable Objects or queues. Verify Cloudflare build and health before enabling dispatch.

Audit 48820080198 succeeded after updating assertions (previous 48820061249 failed). Original provisioning run 48818479043 completed successfully including public health check. e973251d triggers new provisioning-only deployment of permanent migration repair, with explicit migration/container assertions; consumers and dispatch remain off. New deployment not yet verified. Next inspect deployment and live health before activation.

9cf0ef56 stages consumer attachment using same serialized provisioning workflow, startup audit approval, both queue assertions and pre-deployment public health gate; distributed dispatch remains disabled. Prior run 48821361176 deploy step passed, health pending; owner screenshot shows active b00fc567. Automatic Cloudflare builds still need matching consumer flags to prevent configuration drift; live attachment not yet verified.

Run 48822462759 attempt 1 partially deployed all containers and media consumer; AI failed jurisdiction mismatch 11026. Attempt 2 job 150121729965 completed all steps including consumer attachment and public health. c6ce7170 persists consumer attachment by default with explicit off override, forwards KV_DISTRIBUTED_JOBS Worker var to web container (remote roles override to 0). 454f5f8b enables routing in serialized deployment workflow with generated worker/config assertions and pre/post health gates. Await deployment and live workload verification; ordinary builds still default routing off until verified. No actual job smoke test yet.

Run 48825595785 completed routing activation and public health successfully; real job execution remains unverified. 341c20dc adds InfrastructureHealth cards; 7a2a10f4 integrates into generated Admin System panel and adds per-role claimed/ready/completed counts. Remote telemetry remains active-only; missing samples explicitly unavailable; no synthetic metrics or aggregate CPU. c41a409c preserves distributed routing default on across builds after successful activation, explicit off override remains. Dashboard build and live verification pending; original main host health gauges retained. No authenticated owner session for live job tests.

Audit run 48827478341 passed all compilation, routing, queue and configuration checks. 4a2952e7 triggers production deployment using existing serialized workflow with additional generated Admin dashboard assertion and pre/post public health gates. Await workflow registration and deployment; live authenticated dashboard and workload execution not yet verified.

Dashboard deployment 48828141485 passed all steps; owner screenshot confirms cards visible, host CPU 97.3%, no claimed/ready jobs. 980374af adds admin-only bounded process-tree CPU/RSS sampling (250ms in threadpool); 5b3f70ae adds opt-in visible-only 15s polling and rolling history. No unrelated host process enumeration or request instrumentation. c52c25fb triggers deployment with generated endpoint assertion. Await build and live diagnosis; CPU cause unknown.

Owner CPU diagnostics screenshot showed FFmpeg 61.4%, uvicorn 38.4%; stopping stuck KSI indexing reduced host CPU to 12%. 8b6089b5 patches generated bulk KSI reindex endpoint to persist ready state, AI cron discovery and exclusive processor claim; original indexing routine guarded AI-only. Queued cancel clears state, executing cancel cooperative; crash claims fail closed and need explicit recovery design. Other KSI paths unchanged; no live execution verified. 9b745819 triggers deployment with generated assertions; await build. KSI counts not yet integrated into job counts.

KSI deployment 48833596872 failed before deployment due to escaped newline syntax in generated role guard. 859bbdce repairs escaping, adds KSI ready/active counts and failed outcome. 06edc9f8 triggers corrected deployment. Crash recovery and full runtime tests remain pending; no unattended automatic claim release.

95fd6c66 adds best-effort immediate queue notification after durable ready state for fresh distributed backfills and KSI bulk indexing. 73511d12 adds authenticated role-allowlisted Worker notification route, retaining 5-minute cron fallback. 2ac498f3 triggers deployment with generated assertions. Busy processor notifications can still be acknowledged without claiming; cron handles backlog. Resume paths and non-distributed jobs unchanged. Live notification latency and bridge URL routing unverified.

JavaScript security remediation: uploaded audit refers to main Yarn tree (25 high advisory IDs), while Cloudflare generates distinct archive frontend and Worker npm trees. 31a39f4c adds read-only CI audit of both generated npm dependency trees, reporting high/critical IDs, paths and suggested fixes. No dependency changes or deployment yet; await scan before remediation.

Baseline JS audit run 48839729760 passed: Worker npm reports 3 high, 0 critical package entries; frontend 19 high, 1 critical, 62 total. Counts are package entries not unique advisory IDs. 744f3b5f tests candidate Axios, React Router, Wrangler, PostCSS, websocket-driver, underscore, nth-check and serialize-javascript upgrades/overrides in ephemeral CI only, rescans and compiles frontend. Zod major upgrade and CRA legacy tooling need separate compatibility review. No production dependency changes yet.

de4f2de0 adds isolated Zod 4.6.7 compatibility trial with source usage inventory, build and audit. First batch run 48842768177 still in progress at audit step. No production changes; Zod runtime validation semantics still require regression tests even if compile passes.

KRI foundation: 87b7cf52 adds comparable host CPU/memory telemetry and local per-backfill 10s cached pressure hysteresis (85% CPU/80% RAM enter, below 70% both exit); d220b7cb adds shared segmented CPU/RAM bars with role colors and missing/stale readings. Equal visual lanes are per-host utilization, not aggregate capacity; container quota verification required before weighted total. 6d5c862a triggers build/test/deployment. AI reasoning, shared DB pressure, cross-container control, KSI throttle and FFmpeg controls remain unimplemented. Existing remote active-only 5min telemetry unchanged; no runtime verification yet.

KRI second phase 4551e35d adds cached 15s per-process CPU/RAM/database ping pressure gate for new remote claims and active backfill concurrency; ping uses pymongo.timeout(2), failures conservatively limit work. UI displays main policy and latency. Pending build/runtime validation; driver timeout compatibility must be verified. Deferred jobs remain durable and cron retries. No query-targeting metrics, AI analysis, predictive scheduling, dynamic FFmpeg or in-flight KSI controls yet. No new deployment workflow triggered in this phase.

KRI third phase: 2ea613a4 inserts pressure-based two-second pacing into generated KSI cursor loop via AST; adaptive FFmpeg gate limits new invocations to one under local pressure, retains existing semaphore. Both require generated build validation; exact FFmpeg anchor and cursor loop may differ from archive. AI analysis, prediction and shared coordination remain pending.

KRI fourth phase bb1c5349 shares fresh main pressure through Mongo kri_policy (90s freshness, 15s local cache), adds admin-only persisted pause_bulk override for new remote claims, active backfills limited rather than stopped. Main policy is refreshed by existing dashboard/backfill sampling only; no always-on sampler yet. Dashboard adds pause/resume controls. No deployment or runtime validation yet.

KRI fifth phase 4740366e samples main policy on existing scheduler pending endpoint, retains last 288 successful samples, separates ping timing from policy reads. 4acf1e10 adds deterministic history recommendations and observed UTC quiet-hour groups (minimum six samples); dashboard displays on demand. Scheduler cadence remains five minutes, so 90s shared freshness leaves gaps when dashboard/backfill inactive. No model inference, actual predictive scheduling, Atlas targeting, quota-weighted totals or spending automation yet. Build validation pending.

Verified foundation deployment run 49023774004 succeeded. Latest audit 49024822020 (4acf1e10) generated backend syntax, processor routing and queue regression steps passed; full production build still running. Shared pressure expiry adjusted to 330 seconds to match five-minute scheduler, trading slower recovery for continuous coverage. Latest changes not deployed. AI inference, predictive scheduling, Atlas metrics and verified quota totals still outstanding.

cb25724f and ae59bf6c add opt-in quiet-hour admission scheduling and UI, default off; historical statistical scheduling, not AI. Added reported-host capacity-weighted totals only with complete fresh telemetry; not verified container quotas. No Atlas API credentials or model integration verified. Latest build/deployment pending.

AI recommendations: fcfc78cc adds authenticated Workers AI bridge using llama-3.1-8b-instruct, numeric-only telemetry, max 48 samples/500 output tokens; 4828e0cb adds admin endpoint with atomic global 15-minute cooldown and six-sample minimum, stores result. Dashboard on-demand button; no autonomous changes or recurring inference. Model availability, bridge URL routing, runtime and latest build not verified; provider inference charges possible. Atlas and actual cost metrics outstanding.

411c5f22 adds admin-only bounded serverStatus query executor counters, UI shows cumulative counters and unavailable state. This is not Atlas interval query targeting; permissions and server support unverified. Cost controls remain bounded inference and idle remote telemetry, not billing optimization. Triggering gated production build; no index or paid infrastructure changes.

Performance update da876bcb consolidates nine dashboard count queries into three grouped aggregations (3s maxTimeMS each), fixes duplicate CPU sampling via threadpool and single memory snapshot. JobsPanel skips hidden-tab periodic refresh and changes job list polling 5s to 10s. Build and query plans unverified; aggregation may scan more than indexed counts, benchmark before claiming latency improvement. Member/feed sorting, broader dedup, job recovery and stress tests remain pending.

Fast feed cache now coalesces concurrent identical candidate pool misses using 32 striped async locks and canonical BSON query keys (preserves ObjectId vs string distinctions). Existing projection, ranking and final visibility hydration unchanged. Single event loop per process assumed; no benchmark/build verification yet. Member sorting and remaining performance work pending.

1661dab6 adds five opt-in additive backfill_jobs index candidates for dispatch, status/executor counts, stale heartbeat, recent jobs and job ID lookup; skips existing usable prefix indexes, no drops or uniqueness changes. KV_JOB_QUERY_INDEXES defaults off pending explain/Atlas review. No production indexes created or measured; media/member query plans still outstanding.

Member directory authored source inspected: newest/active sorts, follows pair lookups and visible media counts. Added opt-in KV_MEMBER_QUERY_INDEXES candidates in fast_feed.py and forwarded setting; generated archive query parity and execution plans unverified. No production index creation. Popular sort still loads up to 20k records; unanchored regex search not fixed by ordinary indexes.

Popular member directory generated-source patch projects only IDs for existing 20k candidate cap, preserves Python stable follower-count sort, hydrates only requested page with full original privacy query reapplied. Strict source anchor; generated build not yet verified. Still scans/sorts up to 20k IDs; full indexed popularity ranking requires maintained counts and consistency design. Gallery/search/messaging remain pending.

054592f3 and 32f892af add ten opt-in gallery, conversation, message, read and engagement index candidates via KV_BROWSE_QUERY_INDEXES. Member search projection conditional on generated source shape. No regex search rewrite, unread N+1 rewrite, maintained popularity counts or live explain yet. All new index flags remain off. Build validation requested via existing workflow.

04583a32 batches unread total from up to 601 reads to three, preserving membership cap and per-conversation cutoff; duplicate read records need parity test. 2524e97f projects keyword scoring fields and hydrates final page, full query constraints retained in fast_feed.hydrate. Strict archive anchors require CI validation. No live index explain, popularity materialization, memory profiling or safe stale-claim recovery completed.

Claim CAS now rejects cancelled jobs and remote target mismatch; executor exceptions mark claimed job stopped/interrupted before releasing claim. Existing manual stale recovery requires confirmed terminated executor and 15-minute stale heartbeat; automatic claim stealing deliberately not added. Tests and deployment pending. Consolidated run 49027148546 pending at check.

Run 49026989776 build/validation and predeploy health passed, deployment still running at check. 9e03fff5 extends generated claim test with target and cancellation cases and UUID namespace. CPU diagnostic adds app/child RSS, host memory and uptime for leak investigation; no leak proven or fixed. Live Atlas plans and automatic crash fencing still outstanding.

Added admin-only GET /admin/kri/index-plans with five representative gallery/member/job queryPlanner explains, 2s per shape, only stage/index names returned, no executionStats or index writes. Deployment run 49026989776 still deploying; 49027148546 has no jobs yet. Live results require authenticated admin access after deployment; index activation remains gated.

Verified run 49027148546 (0732c23c) completed successfully including build, deploy and public health; supersedes failed 49026989776. Later claim fixes, memory diagnostics and planner endpoint not included in that release. Added on-demand KRI planner dashboard UI; latest release still needs validation. Index flags remain off; no authenticated live plans or stress test yet.

7e4a6c69 expands generated claim concurrency test to 32 contenders and verifies exception marks stopped/interrupted and releases claim. CI not yet verified. Indexed popularity requires complete snapshot publication and follow mutation reconciliation; no incomplete reader shipped. Automatic crash reclaim still requires fencing/idempotency; manual recovery retained. Production load test not run. Run 49028413038 in progress at check.

Added postdeploy public health smoke test: 20 requests, maximum four concurrent, 10s timeout, reports median/max latency. This is not full authenticated workload stress testing. Automatic crash fencing and indexed popularity remain incomplete; no unsafe claim stealing or incomplete count publisher introduced.

Owner accepted infrastructure feature scope as sufficient; shift to admin UX. dd1f1d43 separates KRI/processors, background jobs and site settings into admin-only tabs via generated Admin patch, retaining original handlers. AdminNav redesigned searchable desktop sidebar and mobile expandable menu. Build validation pending; check generated archive anchors and moderator settings permissions before release. No backend changes.

Run 49029110316 deployed successfully (version 0b1edb57-92b5-49a9-9119-fec592c8742a), all three containers updated and curl health returned ok:true; only Python concurrency smoke test failed HTTP403. Updated optional probe to use existing curl client, validate JSON ok, report HTTP codes and warn on failures without mislabeling successful deployment. Required health gate unchanged; no WAF changes. Next workflow includes pending admin redesign; validation pending.

Run 49030932008 failed before deployment: generated ThemeEditor has ExperimentalDisplayControl appended by build script. ba9a5670 handles both forms, preserves experimental control when relocating. Triggered corrected build; not verified yet.

Owner screenshot shows AI data-config 0/1730, AI ready=1 claimed=0 no telemetry, web CPU0 RAM8.3%. 5407d572 extends scheduled remote metrics/wakeup to ready roles as well as active roles, preserving queue dispatch and KRI gates. Triggered deployment; actual startup/claim failure not established and job progress not verified. No job reset or duplicate submission.

## Distributed processor dispatch incident (Dec 12)

- Repair a6eb515. Generated container configuration forwarded the Worker secret `BRIDGE_TOKEN` as `KV_BRIDGE_TOKEN`. The queue consumer, immediate producer endpoint, and scheduled discovery incorrectly read `KV_BRIDGE_TOKEN` from the Worker itself. Fixed the boundary to use `BRIDGE_TOKEN` on the Worker and retain `KV_BRIDGE_TOKEN` inside containers.
- Queue delivery and scheduled reconciliation share the same wake, authenticated telemetry, then claim sequence. Ready jobs survive producer or delivery failures. Cloudflare delivery retries remain capped, and scheduled dispatch stops retrying a failing role after the failure budget until an admin retries dispatch from KRI. KRI pressure and quiet-hour limits remain in force and report the reason. No capacity, queue, secret, or privacy changes.
- The floating panel shows dispatch phases and the KRI panel shows the last processor outcome and HTTP status where available. Recovery retains the existing job ID and atomically routes resumable work back to its assigned processor. Existing claims are never stolen. Paid work with an uncertain result is held out of automatic replay. A confirmed dead executor still requires the existing explicit recovery check.
- Seven routing and claim tests and six Worker queue tests passed locally. Disposable MongoDB verified that the AI and media roles each accepted and completed a durable job exactly once using stub workers. A resource hold left the job unclaimed and an uncertain paid item was not retried. No AI provider call was made locally. Production health returned 200 on prior revision `3252bd2` with MongoDB. The deployment workflow now checks both public health and the deployed revision. The live job requires authenticated verification after deployment.

- Full generated Cloudflare build passed locally, including frontend compilation, Worker syntax and backend compilation. The first attempt exhausted disposable build disk space; the clean retry completed. Deployment and the existing production job had yet to be verified when this entry was recorded.

- Deployment follow-up: pushed repair a6eb515 in branch head d8a8a38. GitHub Actions startup audit 49033660097 and production workflow 49033660104 both succeeded, including deployment, exact production revision and health gates, and the bounded public health smoke test. No extra job was submitted. Production job-count verification still requires an authenticated admin view. This follow-up is kept locally to avoid a documentation-only production restart during the recovered workload.

- Independent live check returned `ok: true`, MongoDB, and revision `d8a8a38` after the initial short request timed out. The public internal processor metrics URL returned 404.

## Resource admission follow-up (Dec 12)

The owner’s screenshot confirms authenticated AI processor dispatch reached KRI admission, with the existing job still at 0/1730 and the generic resource-pressure message. The screenshot does not identify the limiting signal. KRI now applies hysteresis independently for host CPU, host memory, and MongoDB latency. It confirms a slow first ping on the warm connection within the existing two-second database probe budget, and reports the limiting metric or database error class. The admission thresholds, quiet-hours rules, administrator pause, and fail-closed database handling are retained. Generated backend compilation, nine Python tests and six queue tests passed. Production deployment and the original job’s progress remain pending verification. No new job or AI request was issued during testing.

- KRI repair e34c7d8 deployed successfully in workflow 49036538450. Startup audit 49036538414 passed. Independent public health returned `ok: true` on e34c7d8. The owner’s second screenshot confirms the original job reached item processing and listed five skipped results; no successful-item count or post-deploy claim has been verified. No duplicate job was submitted.
- A separate local patch distinguishes a missing decoded frame from an empty model result and a changed media record. The generated skipped-files dialog routes ambiguous AI skips to review and removes their bulk-delete action; individual manual media removal is preserved. Ten Python tests, six queue tests and generated Python compilation passed. This follow-up remains local to avoid another processor restart during the active job. It has not been deployed.

## AI media decode follow-up (Dec 12)

AI video tagging uses 15, 20 and 30 seconds when those seeks fit the clip. A shorter clip uses its midpoint when none of the preferred positions fit. Frame zero is a fallback if the requested frames do not decode. Explicit frame counts for other callers are preserved. AI image decoding tries Pillow first and then a bounded local FFmpeg fallback with an input demuxer and protocol allowlist. The earlier review patch distinguishes decode failure from empty AI metadata and removes bulk deletion for AI skips. Existing skipped records are retained and are not replayed by this change. Verified 11 Python processor tests, six Worker queue tests, generated syntax, and real local decoding of a short H.264 clip and a JPEG whose primary decode was forced to fail. Invalid bytes remained unreadable. No paid inference or live media mutations were used in validation. Production deployment pending at push.

- Deployment workflow 49037347639 and startup audit 49037347601 completed successfully. Independent public health confirmed revision 579b133 and a healthy response. No existing skipped items were replayed by the deployment. This deployment note is kept local to avoid a documentation-only restart.

## Oversized video frame extraction (Dec 12)

An affected public video was confirmed unreadable by the AI status API but delivered valid HTTP 206 ranges. The original is 1,572,323,629 bytes. The 500 MiB full-file cache evicted oversized downloads before its caller opened them. The shared thumbnail and AI decoder now uses server-only short-lived TLS-verified R2 range URLs when the source is larger than the cache budget. Smaller files retain local caching. FFmpeg pipes each frame separately with bounded threads and timeout. Tests passed for routing, trusted range source selection and bounded decode arguments (13 Python, six Worker tests). The generated decoder successfully extracted 640×360 frames from the exact public clip at 15, 20 and 30 seconds over its playback endpoint. No inference, job replay or original mutation was performed. Production rollout pending at push.

- Oversized-video release 1e88905 deployed in run 49038537605. Startup audit 49038537588 and live revision and health checks passed. The exact clip decoded over its public range URL during testing; authenticated AI reanalysis was not run. This follow-up stays local to avoid a documentation-only container restart.

## RapidSeedbox recursive folder import (Dec 12)

The generic ValueError can be reproduced when recursive selection exceeds 1,000 files or the HTTPS scan exceeds 1,000 folders. The actual owner folder was not scanned in this session. HTTPS and SFTP now share the same bounded traversal. The import endpoint returns an actionable 400 before creating a job when selection is too large, including when multiple selections exceed the cap together. It no longer silently truncates selected files. Folder buttons are disabled while submission is in progress. Generated backend compiled, 16 Python tests and six Worker tests passed. No production import was started. Deployment pending at push.

RapidSeedbox follow-up: c8334e7c raises file/folder caps to 10,000; 769868b0 adds 8 MiB initial BSON manifest guard, 100-item submission batches with existing 10 transfer threads, single-item resume projection. Updated limit regression tests. Not unlimited; listing byte cap, full manifest/polling and resume updates remain bounded by existing architecture. CI and deployment not yet verified; no private import run.

WMV discovery: owner screenshot confirmed .wmv files excluded by RapidSeedbox VIDEO allowlist. 5787d9e6 adds WMV; existing backend MIME and NEEDS_TRANSCODE_EXTS already cover WMV. Added case-insensitive extension regression test. Actual private listing, conversion and deployment unverified.

Nested import follow-up: 732226cb accepts direct-child HTTPS links in relative, root-relative and same-origin absolute forms, preserves decoded paths and rejects outside-folder/origin links. a826e5ea adds three-level mixed-link regression including encoded spaces and WMV. Existing traversal and 10k caps retained; private tree not inspected, CI/deployment unverified. Large synchronous scans may still time out.

Studio Intelligence foundation 2f1ded7b: metadata_update adds studio_key and normalized studio tag, cleans filename markers when title replacement allowed, respects optional title_locked/studio_locked. Added regression tests; not run yet. Lock UI/write integration, bulk migration, studio directory/detail/follow/admin and deployment remain outstanding.


## RapidSeedbox import upgrades (Dec 13, 2026)

Implemented in cloudflare/remote_import.py (build-time patch of the generated RapidSeedbox routes/worker) and frontend/src/pages/RemoteImport.jsx (already copied into the bundle by remote_import.install). MongoDB Atlas only; D1 untouched; all routes stay behind require_admin.

- **Cancel jobs:** new POST /api/rapidseedbox/jobs/{job_id}/cancel (401 signed out, 403 non-admin, 404 invalid/unknown/non-RapidSeedbox job). Running jobs become cancelling with cancel_requested=true; queued, interrupted or stale (>5 min without updates) jobs become cancelled directly; completed/failed/cancelled jobs are returned unchanged. The worker checks cancel_requested before each file, every 5 s during download progress, after hashing and right before the R2 upload; a cancelled file is marked cancelled, its temp dir and hash claim are cleaned up, and the job finishes as cancelled with accurate done/failed counts. Mobile Cancel buttons (44px) on active jobs in the history list and the live job panel.
- **Hash duplicate detection:** the SHA-256 (file_hash, same field and algorithm KinkVault already stores) is computed after download and before upload. Any non-deleted media document with that hash (any author) skips the upload and insert; the item is marked done + duplicate=true with the existing media_id and the job's skipped_duplicates counter increments. Hash claims are now keyed sha256:<digest> so concurrent jobs cannot upload the same bytes twice. New imports keep saving file_hash. A sparse file_hash_lookup index is created on startup (web role). Resume/recovery recompute skipped_duplicates from item flags.
- **File/folder in jobs:** jobs store target_name (selected folder/file name, or "N items in <folder>"), source_paths, and current_file while running. GET /api/rapidseedbox/jobs returns target_name, source_paths, current_file (active jobs only), skipped_duplicates, cancel_requested, updated_at; older jobs fall back to the first remote item's folder, then the first item title. /api/import-jobs/{id} also returns these fields for the live panel.
- **Tests:** tests/test_seedbox_import.py (12 tests: mid-batch cancel, pre-start cancel, cancel endpoint states, 404s, admin-only auth, duplicate skip, deleted doc re-import, saved-hash rerun detection, target/summary + legacy fallback, current_file tracking, built bundle checks). Run with tests.test_studios and tests.test_metadata_locks: 62/62 passed. python3 cloudflare_build.py passed.
- **Remaining:** not exercised against a live RapidSeedbox server or real iPhone yet; cancel during an in-flight R2 upload takes effect after that file finishes.


## Studio typo merging, admin Rename / Merge, filename-aware titles (Dec 13 2026)
- cloudflare/studio_directory.py: after domain/punctuation canonicalization, small studio keys fold into a close spelling with strictly more posts (Damerau-Levenshtein <= 2 when the shorter key has 8+ chars, <= 1 for 6-7, never under 6; same first letter and same digits). GET /api/studios/{slug} resolves typo slugs (e.g. staightupguys) to the merged studio.
- POST /api/admin/studios/merge (require_admin: 401 signed out, 403 non-admin; 400 blank names; 404 unknown studio) rewrites studio_watermark/studio_key on every raw spelling in MongoDB only (D1 untouched), sets studio_locked=true on updated posts, skips already-locked posts unless include_locked=true, returns matched/modified/skipped_locked. Field name is studio_watermark (there is no separate studio field).
- frontend/src/pages/StudioPage.jsx: admin-only Rename / Merge button and inline mobile panel (16px input, 44px targets, include-locked checkbox), navigates to the target slug.
- cloudflare/ai_metadata.py: extract_title_hint_from_filename (strips series prefix like wkv_120_, dates, _pt1/_part2, trailing (309); expands cntryclub/cntry/bldg/apt/univ/coll/wrstlg) and is_raw_filename_title. Raw filename titles are replaceable and the hint becomes the title (studio prefix still applied); title_locked always wins. cloudflare/mongo_runtime.py passes the hint into the vision prompt (contextvar) and treats raw filenames as replaceable in analysis/backfill.
- Tests: tests.test_studios, tests.test_ai_metadata, tests.test_metadata_locks, tests.test_seedbox_import = 79 tests OK (mongomock; no live MongoDB). cloudflare_build.py passed.
- Remaining: titles are only retitled on the next AI analysis/backfill run; studios with equal post counts do not auto-merge (use admin Rename / Merge); legacy untitled-lock manual titles containing underscores are treated as raw filenames; abbreviation list is intentionally small.

## Admin-only Private mode (Dec 13 2026)
- cloudflare/private_mode.py (installed last into the generated backend/server.py by cloudflare_build.py): flag stored in MongoDB site_settings {_id:"site", private_mode, updated_at, updated_by}; missing = OFF. Cached in-process for 12s; the toggle updates that instance's cache immediately.
- GET/PUT /api/admin/site-mode (require_admin) and public GET /api/site-mode -> {private_mode}.
- While ON, non-admin /api/* requests get 503 {"detail":"KinkVault is Currently Unavailable as we Untangle some ropes","private_mode":true}. Always allowed: /api/health, /api/site-mode, /api/auth/*, /api/cron/*, /api/internal/*, /api/internal-native/*, requests with the cron/bridge secret, and signed-in admins (cookie or Bearer JWT, role admin). Media /api/files/* goes through the backend and is gated too.
- Frontend: frontend/src/components/PrivateModeGate.jsx. Non-admins see the private screen with a Log in link; admins see an orange "Private mode is ON" banner. Admin toggle lives in Admin > Settings (top of the tab), with confirm and ON/OFF state.
- Tests: tests.test_private_mode (12) plus studios/metadata_locks/seedbox_import/ai_metadata = 91 OK. Needs fastapi, httpx, pyjwt on the test path (installed in /workspace/kv-private-testdeps).

## Admin studio bulk assignment (Dec 13)

Admin → Studios uses the existing studio directory names and aliases. Browse unassigned media or posts already in that studio, filter photos/videos, and select up to 200 across pages. Assignment writes and locks the canonical studio metadata, preserves visibility, and skips deleted, previously assigned or studio-locked posts. The release retains upstream RapidSeedbox changes including the 10,000-file and folder caps, deduplication and cancellation. Studio release 24b328d passed deployment workflow 49156845403 and startup audit 49156845378, including the exact production revision and health gate. Local generated-route checks and 19 processor/import tests passed. No live studio assignment or private import was submitted.

## Batch Backfill metadata refresh (Dec 13)

Batch Backfill explicitly selects a refresh worker for already analyzed and new media. It can refresh unlocked display titles and replace obsolete tags recorded as AI-added. Manually added and legacy tags without provenance are retained. Empty replacement tag results keep existing public tags, and concurrent tag changes win. Older queued backfills keep their existing worker and policy. The refresh writes display metadata and leaves object keys intact. Generated backend compilation and 33 AI metadata, processor and import tests passed. No paid backfill was started for verification. Deployment pending at push.

- The initial Backfill release build omitted the worker and button from the generated artifact. Build validation 49157407508 caught the missing worker before its deploy step. 015222d applies both changes during Cloudflare generation. A disposable MongoDB test verified studio assignment and retention of visibility, title locks and concurrent manual tag edits. A generated endpoint test verified durable worker selection and inclusion of analyzed records.

## AI metadata video sampling at 30, 45, and 60 seconds (Dec 13)

The earlier source-only commit 3d783c2 appended timestamps to explicit frame-count calls but the Cloudflare AI auto path still sampled 15, 20, and 30 seconds. The authored and generated metadata samplers now prefer 30, 45, and 60 seconds, keep one midpoint fallback for short local clips and use the existing frame-zero fallback when no requested frame decodes. Explicit frame-count calls and poster settings retain their existing production behavior. Real FFmpeg validated a 64-second clip and a two-second clip. The generated AI merger consumed each decoded frame in a stubbed check for tags, caption, title and watermark. No AI calls or production media writes were made. Production deployment pending.

- Deployment verified: Studios and expanded imports 24b328d passed workflow 49156845403. Backfill refresh 015222d passed workflow 49157744287 and startup audit 49157744278, including a direct production health check at that revision. The frame sampling fix 5d4d82f passed workflow 49158300459 and startup audit 49158300497, including the exact public revision gate and 20/20 HTTP 200 health probes. Production private mode reported enabled and signed-out Studio requests returned the expected 503. No authenticated live assignment, private import or paid batch was run.
- Backfill speed review: the full retag route requests one worker and a two-second delay. The delay contributes about 11.1 hours per 20,000 items before decoding, cover generation, AI inference and retries. The existing Items at once setting only caps concurrency and cannot raise this route's worker count. No scheduling or capacity changes were made during this review.

## Faster Batch Backfill (Dec 13)

New Batch Backfill runs request four workers with zero fixed delay on the first pass. The existing Items at once setting and resource admission still bound concurrency, and retries retain sequential pacing and backoff. Existing video covers are reused. For items that lacked a cover when queued, a fresh lookup prevents rebuilding a cover that appeared before a retry. Admin starts from Content explicitly opt out of the per-job spending cap, while cost telemetry and moderator defaults remain in effect. Already queued jobs retain their saved pacing. Generated backend compilation, 33 Python tests, six queue checks and a generated route/worker smoke test passed. No paid backfill was started. Production d3ec2dd deployed successfully. Both audits passed. Live /api/health returned 200 with matching revision and recent scanner activity at 12:41 UTC on Dec 22. Backfill completion is not yet established.

- Faster Batch Backfill 65fa861 deployed successfully in workflow 49159135405. Startup audit 49159135421, the exact production revision check, and all 20 HTTP health probes passed. A generated runner smoke test confirmed four concurrent items, the three-item setting, and a one-item limit under simulated resource pressure. No production backfill was submitted and live throughput remains unmeasured.

## Intermittent freeze after faster Batch Backfill (Dec 13)

Owner reported freezes after 65fa861. A bounded public probe returned HTTP 200 for health and homepage in 0.35 s and 0.14 s. The symptom was not reproduced from the unsigned public probes. The Cloudflare repository build overlapped GitHub provisioning and reported APPLICATION_NOT_FOUND during its AI container rollout, but the GitHub rollout updated all three applications and a later independent health check served the correct revision. Causality for the freezes is unverified.

Mitigation restores the previous sequential two-second pacing for ai-retag jobs, including queued jobs when claimed or resumed by the new image. Cover reuse, uncapped admin opt-in and durable paid-item safeguards remain. No job submitted or reset. Generated backend compilation and 33 tests passed. Deployment pending.

- Mitigation 62cc0a1 deployed in workflow 49161403127. Startup audit 49161403108 and production health checks passed. Independent public health served 62cc0a1 with ok=true. A generated runner smoke test verified that saved four-worker jobs restore one worker and a two-second pace on execution. Signed-in freeze recovery and the underlying cause remain unverified.

## Faster Batch Backfill restored (Dec 13)

The owner requested restoring the previous behavior after the site recovered. Restored the exact application and workflow files from 65fa861, including four workers on the first pass with zero fixed delay, existing cover reuse, resource checks, retry backoff and the admin spending-cap opt-out. Existing jobs use saved parameters. No paid batch was submitted. Production d3ec2dd deployed successfully. Both audits passed. Live /api/health returned 200 with matching revision and recent scanner activity at 12:41 UTC on Dec 22. Backfill completion is not yet established.

- Restored release 7bce798 passed deployment workflow 49165476556 and startup audit 49165476699, including the exact live revision and health checks. Only documentation differs from 65fa861. Live paid throughput was not tested.

## AI and Media workload split (Dec 13)

The owner’s CPU sample showed FFmpeg at 95.9% of a logical core on Main and Uvicorn at 4%. The sample lacked a task identifier. Main now authorizes AI Data Config and Batch Backfill and persists a small dispatch record. The AI processor claims the same job ID before querying MongoDB and persisting its work list. Interrupted selection can retry under the existing claim rules without replaying paid items. The Media processor receives a separate missing-cover job, plus upload and import postprocessing for compression, transcoding and covers. Finished Media upload work hands analysis to AI with a stable dispatch ID. Single-post AI Data Config queues cover generation and inference on their respective processors. The Main replica change remains on hold. Legacy queued manifests and separate admin tools such as manual compression and video upscaling retain their existing paths.

Generated backend compilation, 33 Python and six Worker regression checks passed. Disposable MongoDB verified queue persistence, duplicate claim handling, cover selection, and upload-to-analysis handoff with stub workers. No paid job, production upload or capacity change was initiated. Production d3ec2dd deployed successfully. Both audits passed. Live /api/health returned 200 with matching revision and recent scanner activity at 12:41 UTC on Dec 22. Backfill completion is not yet established.

- Workload split 45a39db passed production workflow 49167677939 and startup audit 49167677950, including the exact live revision and public health gates. No production media processing was initiated, and the change in Main CPU under the owner’s workload remains unmeasured.

## Studio watermark detection (Dec 13)

AI frame merge previously discarded all studio readings if their text differed across frames, including an equivalent domain and display name, and the validator rejected complete studio URLs. The model prompt now requests the watermark first and points to frame corners and edges. The merger normalizes equivalent studio names and known domain suffixes, ignores absent/placeholder readings, and leaves conflicting names unresolved. Existing studio locks and frame counts still apply. Sixteen metadata tests and a generated merger smoke test passed. No paid calls or production record changes were made during validation. Deployment pending.

## Studio-prefixed filename titles (Dec 13)

The owner’s example showed a correctly detected studio with a caption-derived title and clarified the desired title is Studio Name: Cleaned File Name. Studio titles now prefer a readable saved original filename. New direct/chunked uploads and RapidSeedbox imports preserve the source filename separately from the display title. Legacy titles that still resemble filenames are captured when replaced, including filenames with spaces. Existing title locks are enforced by the guarded write. If the source name is unavailable or generic, the existing title fallback remains. Generated backend compilation and 37 Python checks passed. No paid reanalysis was started. Deployment pending.

- Watermark normalization a08a033 deployed successfully through workflow 49169099346 and startup audit 49169099587, including the live revision and health gates.

## Detect Studio in Admin Content (Dec 13)

Added a studio-only AI processor job to Admin → Content. It checks unassigned media for a readable studio watermark, adds the studio and public tag, and uses the cleaned original filename or a still-raw title. Filename cleanup for posts with an existing studio uses no inference. A readable wkv_120_cntryclub_120913_pt1.mp4 becomes Straight Men In Trouble: Country Club when that mark is detected. Locked titles are retained. Absent marks are recorded to avoid repeated paid scanning, and files without a recoverable filename retain their title. Generated compile, 38 Python checks and a generated worker test with stub inference passed. No paid job or production record edit was started. Deployment pending.

- Detect Studio 297c3dd passed production workflow 49169759517 and startup audit 49169759551 before the owner revised the naming rule.

## Filename-only studio titles and admin title unlock (Dec 13)

Detect Studio restores clean filenames as display titles, keeps studio names as separate metadata and tags, and removes a matching old studio prefix from unlocked titles. Explicit filename part markers such as pt1, part2 and (Part3) survive cleanup; unmarked filenames get no part number. Known studios with a saved original filename can restore titles without inference. Active post title locks can be cleared in Admin → Content with an administrator confirmation. The operation only updates title_locked and reports the changed count. It was not executed on production because this session has no authenticated admin access. Generated backend compilation, Python regressions and an admin authorization smoke test passed. Deployment pending.

- Filename-only title release 7cc2843 deployed successfully in workflow 49170398282. Startup audit 49170398120 and exact production revision and health gates passed. The bulk title unlock and paid Detect Studio scan were not started in production.

## Content job progress labels (Dec 13)

Owner screenshot showed Detect Studio queued while the floating panel used the shared AI Data Config label and displayed 0/0. Content now tracks the label of the job it starts or restores, hides item totals until a work list exists, and avoids overlapping status requests. Existing jobs are not modified. Generated frontend wiring verified locally. Deployment pending.

- Content progress fix c906d8a deployed in workflow 49172241619. Startup audit 49172241689, exact live revision and public health checks passed. The active signed-in job was not inspected or restarted.

## Queued upload job repair (Dec 14)

- AI and Media select ready jobs ahead of automatic per-upload processing and analysis. A processor requests another queue wakeup after completing claimed work when more work is ready.
- Background Jobs displays unclaimed dispatches as queued. Admins can stop all currently queued upload-processing jobs together, preserving files, active claims, and other job types. Stopped jobs can be resumed even if media selection never started.
- Generated Mongo backend and Worker syntax checks, processor routing tests, and queue tests passed locally. Two broader job structure checks use pre-existing stale fixtures. Live queue cleanup requires the updated deployment and an authenticated admin action.
- Follow-up: d95f4be deployed in run 49215729068. Owner still saw AI Data Config unclaimed despite fresh metrics. Scheduled dispatch now retries after a 15-minute cooldown instead of suppressing a processor indefinitely after six failures. Jobs displays dispatch reasons and the existing manual processor retry action. Generated backend and 13 routing tests passed. Live cause and job progress still require verification.

## Thumbnail lookup index repair (Dec 14)

- Atlas profiled a thumbnail privacy lookup scanning 20,850 documents for one match. Native web startup now checks for indexes covering `thumb_path` and `assets.thumb_path` and creates missing indexes in the background. The file handler continues to enforce the same access checks.
- Local MongoDB explain on 20,850 synthetic posts went from 20,850 documents examined to one for either thumbnail field and zero for a missing path. Generated backend compiles and 19 media-cache tests passed. Live Atlas index creation and execution stats require verification.

## Processor execution slot diagnostics (Dec 14)

- The authenticated processor metrics now report the process-local slot holder and acquisition time. Admin shows the job ID, progress, last job update and last initial item result where available. KSI reindex is identified by name. MongoDB claims and recovery behavior are unchanged.
- Mongo backend generation and compilation, 13 processor routing tests, and diff checks passed. Production confirmation requires a post-deploy processor sample.

## Release processor slots during retry delays (Dec 14)

- AI and Media jobs persist their retry deadline and round, then atomically return the job to the queue and release its execution claim. The scheduled dispatcher picks up eligible retries and restores durable failed-item attempt counts. Stop applies to deferred retries, including a concurrent handoff. Web jobs retain their local retry path.
- Generated backend and processor tests passed, including the production claim code's defer, future-deadline rejection, and due-round reacquisition. Live confirmation requires a post-deploy retry. The separately audited KSI precedence and invalid queue-head behavior are outside this change.

## Three AI processor job slots (Dec 14)

- AI admits up to three jobs in its container. Media retains one slot. MongoDB still claims each job once, and AI backfills and KSI reindex share the process-wide item concurrency setting. The Worker requests another dispatch after AI accepts a job while capacity is available.
- Admin lists all observed execution slots and their job progress. Generated backend and Worker syntax checks, 14 routing tests including slot saturation and release, and queue tests passed.

## Share overlapping AI video frame extraction (Dec 14)

- Detect Studio and general video metadata analysis join a single in-flight automatic frame extraction for the same storage path and extension within a processor process. Each caller receives its own image copies. The in-flight entry is removed after success or failure, and neither frames nor model responses are stored for later calls.
- Generated backend compiled and 15 processor tests passed, including concurrent frame reuse, independent image copies, and retry after an extraction error. Production savings depend on the jobs overlapping on the same video.

## Archive Processing (Dec 14)

- Content & Media exposes one Process Archive action for a resumable scan of photos and videos. The AI metadata pass handles names, studio detection, tags and missing descriptions. The existing Media processor handles missing covers as a linked subtask with cover progress in the main panel. Existing job endpoints remain available for old job records.
- Descriptive original filenames take precedence. Opaque names use the model title or reuse an existing AI title when usable. Only explicit source part markers are appended. Existing title and studio locks and manually added tags are respected. Metadata already present can be applied without another vision call, and deterministic-only items do not consume the estimated AI job cap.
- Generated Mongo backend compiled. 37 processor and metadata tests passed, including new title, part, description and tag cases. No live archive processing job was started.
- Added admin-only Stop other jobs. It stops currently queued background jobs, requests cancellation of running jobs and KSI Reindex, and excludes Archive Processing and its linked Media cover work. It preserves job records and media. Generated backend and 37 processor/metadata tests passed. No live cancellations were performed from this session.

## Video conversion for browser playback

- Admin can check a single standalone video from its post or queue unchecked videos from Content & Media. The resumable Media job probes streams, skips compatible MP4s, copies compatible H.264/AAC streams, and transcodes other streams to fast-start H.264/AAC MP4 at CRF 18. It retains the source and only switches a post to a verified output if the source path still matches.
- Generated backend and 37 routing/metadata tests passed. Local FFmpeg tests produced playable-format fast-start MP4 files from WMV and MKV. The remuxed MKV had identical decoded frame hashes. The supplied production post returned HTTP 403 to this session. No conversion was started in production.

## Studio A–Z sort and numbered pages

- Studio pages add A–Z title sorting in MongoDB before applying page offsets. Sorting ignores case, orders numeric parts naturally, and breaks ties with the post ID.
- Previous, Next, and page numbers replace Load more. Sort, media filter, and page are stored in the URL. The page count uses the filtered total.
- Local MongoDB integration verified the generated API returns two distinct alphabetical video pages, excludes private posts, and preserves existing date sorting and photo/video filtering.

## Studio collections and browsing

- Studio pages group matching normalized series titles and explicit parts from recorded filenames. Collections separate photos from videos, keep numeric part order before pagination, and use the same public visibility rules as the studio list.
- Studio browsing now supports title/tag search, photo and video counts, grid/list views, and restoring the last scroll position when returning to a post list. Filters, collection, and page remain in the URL.
- Generated backend compiled. Four real local MongoDB route tests passed, covering mixed collections, part order, studio and privacy boundaries, search, pagination and media filters.

## Audit fixes: tests, ESLint warnings and dependency security (Dec 16)

- RapidSeedbox: a job cancelled before its worker started stayed "cancelling" forever, because the worker (changed in 5e3766a) only picked up "running" jobs. The worker now closes such a job as "cancelled" without transferring anything. The seedbox test harness now loads the `_remote_cancel_is_stale` and `_remote_settle_cancellation` helpers added in 5e3766a.
- Metadata locks test: updated `test_locked_studio_is_kept_and_title_follows_it` to the filename-only studio title rule from 7cc2843. A locked studio is kept as metadata and a tag, and the unlocked title has no studio prefix. The test had been missed when that rule changed.
- ESLint warnings in the frontend went from 29 to 0 with no behavior change: removed unused imports, variables and stale disable comments, passed non-standard DOM attributes through a spread, and added justified exhaustive-deps comments in Layout and Explore.
- Frontend dependencies: axios 1.22.0, react-router-dom 7.18.7, postcss 8.5.35. Added npm `overrides` (npm ignores the yarn `resolutions`), including websocket-driver 0.8.3, serialize-javascript 7.1.5 and patched transitive pins. npm audit of production dependencies went from 60 (1 critical, 19 high) to 44 (0 critical, 8 high). Remaining: zod 3 (fix is zod 4) and the react-scripts/CRA chain.
- Backend: `backend/requirements.txt` pins moved to patched releases, including fastapi 0.168.1, starlette 1.10.0, pillow 13.0.0 and PyJWT 2.15.1. pip-audit went from 209 findings in 22 packages to 6 in 2 (oauthlib 3.x, whose fix is 4.x, and ecdsa, which has no fix). The container installs loose ranges; `cloudflare_build.py` now sets Pillow>=13.0.0,<14 and security floors, leaving only paramiko 4.x (fix is 5.x).
- Verified locally: `cloudflare_build.py` compiled, all 7 Python suites passed, and ESLint reported 0 errors and 0 warnings.

## Phase 2: Vite frontend, paramiko 5 and dependency cleanup (Dec 16)

- The production frontend now builds with Vite 8 and @vitejs/plugin-react instead of CRA/craco. `cloudflare_build.py` copies `frontend/vite.config.mjs` into the generated frontend, writes a root `index.html` from `public/index.html` (replacing `%PUBLIC_URL%` and adding the module entry), and switches the generated package.json to Vite. The output stays in `build/`, with JS under `static/js` and CSS under `static/css`. The `@/` alias, Tailwind/PostCSS, public assets and `process.env.REACT_APP_BACKEND_URL` (defined at build time) are kept, and JSX inside `.js` files is still supported.
- Removed react-scripts, craco, cra-template, @emergentbase/visual-edits, the CRA babel plugin, and the npm overrides/resolutions. Also removed zod, which nothing imported, instead of migrating it to v4. npm audit of production frontend dependencies: 0 vulnerabilities, both in `frontend/` and in the generated production frontend (axios 1.22.0 and react-router-dom 7.18.7 are pinned there).
- paramiko requirement raised to >=5.0.0,<6 in the container requirements. The seedbox SFTP code uses only APIs that still exist in paramiko 5, so no code change was needed.
- Knip: removed only dependencies with no references in src, public or configs: @hookform/resolvers, date-fns, dayjs, lodash, swr, @types/lodash, dotenv, eslint-plugin-import, eslint-plugin-jsx-a11y. No source files were deleted.

## Removed unused vulnerable Python pins (Dec 16)

- Removed `ecdsa`, `python-jose`, `oauthlib` and `requests-oauthlib` from `backend/requirements.txt`. Nothing in `backend/` or `cloudflare/` imports them, and no other pinned package requires them except through each other (`requests-oauthlib` needs oauthlib, `python-jose` needs ecdsa). They are not in the container requirements. pip-audit on `backend/requirements.txt` now reports no known vulnerabilities. `emergentintegrations` and `litellm` still can't be audited by pip-audit.

## 2026-12-16: Public media caching on cloud preview + hashed asset caching
- Cause of live `Cache-Control: private, no-store` on public thumbnails (decision header said `public`): with `KV_CLOUD_PREVIEW=1`, `serve_cached_file` returns early through `preview_media.stream_media`, which always set `private, no-store` and never set `X-KV-Public-Media`, so the Worker's `publicMediaControl` never saw a marked response. The bridge itself only serves authenticated `/__internal/object` calls.
- Fix (via `cloudflare/media_cache.py` `patch_preview_media`): `stream_media` takes the caller's `cache_control`; public files get that header plus `X-KV-Public-Media: 1`, everything else (private media, chat files) stays `private, no-store`. Private mode middleware still runs before the route.
- Worker hashed-asset regex now accepts Vite base64url hashes (`[A-Za-z0-9_-]{8,64}`), so `/static/js|css/*` bundles get `public, max-age=31536000, immutable`.
- Route-level code splitting was already applied by `cloudflare_build.py` (lazy pages, Feed eager). Vendor chunk groups were tried and dropped: initial JS gzip rose from 177,736 to 186,776 (3 vendor groups) / 283,784 (all node_modules).
- Tests: `tests/test_media_cache.py` extended (preview streaming headers, forwarded decision, Vite asset regex).
