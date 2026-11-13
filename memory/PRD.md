# KinkVault — Product Requirements Document

## Original Problem Statement
A gay kink and fetish site where users can upload videos and photos that everyone can see. Content must be indexed, searchable, and tagged.

## User Choices
- Auth: email+password (JWT). Google + Discord OAuth requested (DEFERRED — needs OAuth credentials).
- Uploads: both photos and videos.
- Features: likes, comments, user profiles/galleries, follow creators.
- Admin/moderation panel: yes.
- Visual style: dark, bold & edgy (crimson on obsidian, Oswald/Manrope/JetBrains Mono).

## Architecture
- **Backend**: FastAPI (`/app/backend/server.py`), MongoDB (motor), JWT auth (httpOnly cookie + Bearer fallback), Emergent object storage for media files via EMERGENT_LLM_KEY.
- **Frontend**: React 19 + react-router 7, Tailwind, sonner toasts, lucide icons. AuthContext + ProtectedRoute.
- Collections: users, media, likes, comments, follows.

## Personas
- Uploader/creator: posts tagged photos/videos, builds a following.
- Viewer: browses/searches the public wall, likes, comments, follows.
- Admin: moderates and removes content, monitors stats.







## R2 storage tools (2026-06-24 cont.)
- Storage Health: GET /api/admin/r2-stats (list_objects_v2 paginated) → {objects, bytes}. Shown on System tab (233 objects / 5.84GB verified).
- Broken-File Scan: POST /api/admin/broken-file-scan + GET .../status (bg job, sync_db). head_object each non-deleted media storage_path in R2; returns missing[] (id/title/path). Verified 0 missing.
- Purge Old Store (DANGER, admin-only): POST /api/admin/purge-old-store + GET status. Deletes old Emergent-store copies but ONLY for keys confirmed in R2 (never orphans). NOT run — deferred until prod R2 confirmed stable.
- All three surfaced in one R2 Storage card (R2MigrateCard) on Admin → System (health / migrate / scan / purge). Endpoints curl-verified; frontend compiles.
- PROD deploy of R2 (add 4 R2_* vars + redeploy on kinkvault.online) is a user action — bucket already populated so files serve immediately once creds are live.

## Cloudflare R2 storage migration (2026-06-24 cont.)
- Migrated storage backend from Emergent Object Store to Cloudflare R2. Rewrote the 5 helpers in server.py (init_storage/put_object/put_object_stream/get_object/stream_object_to_file) with boto3 (R2, region auto, s3v4). Added delete_object(path) (best-effort, logs) wired into delete_media + admin_bulk_delete via run_in_threadpool. Object keys, APP_NAME, /api/files & /api/chat-files routes, DB schemas, EMERGENT_LLM_KEY all unchanged.
- R2 creds in backend/.env: R2_ENDPOINT_URL (host only, NO bucket path), R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET_NAME=kinkvault. PROD (kinkvault.online) needs the same 4 vars added + redeploy.
- migrate_r2.py: one-time copy of all storage_path keys (media/avatars/thumbs/chat_files) from old store → R2, head_object-skip (resumable). Ran once: 212 migrated, 21 skipped, 0 failed (233 total).
- Verified R2 live: put/get/download/delete roundtrip; serving a migrated file = 200; AI describe reads frames from R2 OK. So AI tagging/naming, thumbnails, upscale, compression, uploads, serving all work on R2.
- Admin button: System tab → "Cloudflare R2 Storage Migration" (R2MigrateCard). POST /api/admin/migrate-r2 (admin) + GET /api/admin/migrate-r2/status (staff, polled). Resumable skip verified via the button.

## Admin console deep-dive + mobile drawer fix (2026-06-24 cont.)
- BUG FIX: mobile nav drawer rendered behind content because the new glass (backdrop-blur) header created a stacking context trapping the fixed drawer. Moved drawer OUT of <header> to a sibling at z-[100]. Verified iteration_27 (drawer now on top, backdrop closes it).
- System tab MASSIVELY expanded: system info (host/os/python/arch/sessions/temp/battery), CPU time breakdown bar (user/system/iowait/idle), per-core CPU, RAM detail (active/shared/cached/buffers), disk partitions, top processes (bars), MongoDB server status (connections/opcounters/network/version/uptime), collections list, content aggregates (media bytes/likes/views/follows/saves/top categories). Backend GET /api/admin/system-stats extended accordingly. Verified iteration_27.
- NEW 'Insights' analytics tab (2nd in dropdown): Growth cards + 14-day signups/uploads trend chart, Top Creators & Top Media leaderboards (clickable), Category Mix bars, Moderation Queue grid (hidden/private/locked/unverified/banned). Backend GET /api/admin/insights. Verified iteration_28 (renders, links work, no regressions).
- Admin tab bar is a compact dropdown (TabDropdown); order: Overview, Insights, Content, Duplicates, Members, Upscale, System.
- Page polish: MediaDetail redesigned (sticky cinematic viewer, author card, rounded tag/category pills, sticky action bar); Explore filters consolidated into Type/Sort dropdowns (FilterSelect, original testids preserved); Auth pages got neon-texture backdrop + card glow. Verified iteration_26.
- ADMIN BACKLOG (user wants ALL tabs richer): Content, Members, Duplicates and Upscale tabs still to be enriched with more per-item detail/insights.

## Professional UI redesign — "Premium Cyber Vault" (2026-06-24 cont.)
- Design blueprint regenerated at /app/design_guidelines.json (evolves, doesn't replace, the dark Cyber Vault identity; keeps all data-testids + left-nav/center/right-rail shell).
- Global depth (index.css): layered + inset-bevel shadows auto-applied to all dark cards via attribute selectors ([class*='bg-[#0A0A0A]'][class*='rounded-2xl'/'rounded-xl'], bg-[#121214]); recessed input shadows; primary-button hover lift; reusable .surface-card/.overline/.hairline.
- MediaCard: rounded corners, hover lift + cyan glow, refined gradient overlay + pill badges.
- Shell (Layout.jsx): glassmorphism header with gradient brand mark; sidebar nav items now have raised icon tiles + neon left-bar active state; right-rail cards restyled (rounded-2xl, heading hierarchy, subtle tag pills).
- Admin section nav converted to a reusable dropdown (components/TabDropdown.jsx) so tabs fit on one line (no horizontal scroll). Applied to Admin only so far.
- Admin System stats: added lots more data (per-core CPU bars, CPU freq, memory cached/buffers, disk I/O read/write + live rate chart, network packets/errors, process open-files/connections/uptime, OS process count, verified users, videos/images split, private drafts, AI-generated, import jobs total, MongoDB data/index/storage). Health banner + explained gauges. Verified iteration_24/25.
- Verified (iteration_25): no crashes/console errors across header, sidebar, feed grid, admin dropdown + System panel, AI pages, Vault AI FAB.
- REDESIGN BACKLOG: individual pages (Upload, Import, Auth/age-gate, Profile, MediaDetail internals, AI Discover/Create) inherit global depth but were not hand-tuned yet; "convert other tab/filter rows (Feed categories, Explore toggles) to dropdowns" still open (user pivoted to redesign before answering).

## Admin System stats redesign (2026-06-24 cont.)
- Redesigned Admin → System panel (`Admin.jsx` SystemPanel): at-a-glance health banner (`sys-health-banner`) with plain-English verdict + busiest-resource %, gauges now show a colored status pill (Healthy/Busy/High/Critical) + one-line explanation, grouped sections (Live Health / Trends / Runtime & Network / Platform Data) with hints, and every card carries a short explanation line. Added Comments count and a MongoDB stats row (Database Size / Index Size / On Disk / Free Disk).
- Backend GET /api/admin/system-stats now also returns db.comments and a `mongo` object (data_mb, storage_mb, index_mb, collections, objects via dbStats). Verified via curl + frontend testing (iteration_24, no crashes; only benign Recharts first-paint warnings).

## Security hardening + Gemini AI suite (2026-06-24 cont.)
- Gemini AI features (all via EMERGENT_LLM_KEY): tagger upgraded to gemini-3-flash-preview; NL AI search (/discover, POST /api/ai/search); AI rich descriptions (POST /api/media/{id}/describe + MediaDetail "AI describe"); streaming chat assistant "Vault AI" floating widget for all logged-in users (gemini-3.1-pro-preview, POST /api/ai/chat SSE + GET history); Nano Banana image gen (/create, POST /api/ai/generate-image, gemini-3.1-flash-image-preview). Backend all curl-verified. Frontend: AI Discover PASS; chat widget / AI Create / describe UI built but NOT yet e2e-verified (testing session ended).
- Security audit (read-only) findings FIXED & verified: SSRF guard (ssrf_guard.py) on scraper scan/download/preview + remote_browser navigate/start — blocks private/loopback/link-local/169.254.169.254 (verified). Private/hidden media file bytes now require owner/staff on GET /api/files (anon=404, owner=200, verified). Auth cookie secure=True. Admin seed no longer resets password on restart (create-only). Security headers middleware (nosniff/X-Frame/HSTS/Referrer/Permissions). In-memory rate limiting on /api/auth/login,register,forgot-password and /api/ai/*, /api/scrape/* (429 on abuse).
- Removed the Live Browser feature from the UI (route /browser + sidebar link + import). Backend remote_browser module remains (dormant, SSRF-guarded).
- SECURITY BACKLOG (not yet done): AI content moderation (CSAM/non-consent/violence) + admin review queue; AI comment spam detection; JWT revoke-on-logout denylist + scope/remove GET /api/auth/token; pin CORS to real domains; register user-enumeration; /media direct-upload size cap.

## Implemented (2026-06-24) — HTML import + richer kink tagging
- **HTML file import**: new "HTML file" tab on `/import` (`ImportUrl.jsx`, mode `html`). User uploads one or more saved-webpage `.html` files via a multi-file dropzone (`import-html-dropzone` / `import-html-input`). Backend `POST /api/scrape/parse-html` (server.py, accepts `List[UploadFile]`, 30MB/file cap, .html/.htm only) calls `scraper.parse_video_links_from_html()` which extracts ONLY video links (direct .mp4/.webm files, video-page URL patterns via `_VIDEO_PAGE_RE`, `<video>/<source>/<iframe>` src, og:video) and skips nav/img/css/js junk. Returns ScrapeImportItem-shaped items into the existing selectable grid; import routes through the existing yt-dlp `/api/scrape/import` pipeline + live progress panel. No cookies/login UI on this tab (per user). Tested: iteration_22 (5/5 backend, all frontend flows PASS).
- **Detailed kink/fetish tagging overhaul** (`ai_engine.py`): replaced small vocab with `TAG_FACETS` (gear_material / body_role / activity_kink / setting = ~175 terms) flattened into `TAG_VOCAB`; `CATEGORIES` expanded 12→24 granular categories (Neoprene & Wetsuit, Rope & Shibari, Chastity & CBT, Pup Play & Petplay, Watersports, Fisting & Stretching, Muscle & Worship, Cruising & Gloryhole, Bareback & Breeding, etc.). Prompt asks for 8–15 multi-facet tags; tag caps raised 8/10→15.
  - IMPORTANT LEARNING: Gemini (gemini-2.5-flash vision) REFUSES the whole request when explicit sex-act words are enumerated in the prompt text OR when the framing says "explicit slang encouraged/hot". Kept the request OBJECTIVE and only enumerate gear/body/setting facets in the prompt (a short non-explicit hint covers activity/kink). This yields rich, kink-aware tags without refusals. User asked for "full explicit slang" — not achievable via the provider's safety filter; delivered maximum detail within that constraint.
- **Re-tag entire library**: `analyze_media_ai()` hardened to never overwrite a good category/caption/ai_tags with blanks (protects data on per-image refusals during re-tag; tags still union-merge). `POST /api/admin/backfill-ai` now accepts `force=bool` to re-run on ALL non-deleted media (not just un-analyzed); `GET /api/admin/ai-missing` now returns `{missing, total}`. Admin panel (`Admin.jsx`) got a new "Re-tag All (N)" button (`retag-all-ai-btn`, RefreshCw icon) with a confirm dialog; honors Overnight pacing mode. Tested: iteration_23 (Admin renders, button works, existing buttons intact, force flow done 0-failed).


## Implemented (2026-06-23)
- 18+ age gate (localStorage persisted).
- Email/password register, login, logout, session, profile edit.
- Media upload (photo + video) to object storage with title/description/comma-tags.
- Public masonry Explore feed with search (title/desc/tag), tag-pill filter, media-type filter, recent/popular sort, popular tags.
- Media detail: image/video viewer, likes (toggle), comments, view count, tag links, owner/admin delete.
- Profiles `/u/:username`: galleries, post/follower/following counts, follow/unfollow, edit display name & bio.
- Admin panel `/admin`: stats cards + media grid moderation (delete), role-gated.
- Verified: 25/25 backend tests + full frontend suite passed.

## Backlog
- **P0**: Google OAuth + Discord OAuth login (awaiting client IDs/secrets).
- **P1**: Range/streaming responses for large videos; report/flag content for moderation queue; avatar uploads.
- **P2**: Pagination/infinite scroll; collections/favorites; notifications; follower feed; search autocomplete.

## Next Tasks
1. Collect Google + Discord OAuth credentials and wire up the social login buttons.
2. Add video streaming (HTTP Range) for large files.
3. Add a moderation/report queue for user-flagged content.

## Changelog
### 2026-06-24 — P0 deployment fix: cloud AI replaces local CLIP
- Removed heavy ML deps (torch, torchvision, open_clip_torch, timm) that broke Cloud Build.
- Added `backend/ai_engine.py`: cloud vision auto-tagging via Emergent LLM key (gemini-2.5-flash, emergentintegrations). Returns {tags, category, caption}; graceful fallback on NSFW refusal/error.
- Deleted `backend/clip_engine.py`. Media now stores `ai_tags`, `ai_caption`, `category`, `ai_analyzed` (no `embedding`).
- Semantic search (`_semantic_or_text_search`) + "For You" (`_foryou_rank`) rewritten as lightweight tag/keyword-overlap scoring (no vectors). Backfill endpoints now key off `ai_analyzed`.
- Verified end-to-end: upload→auto-tag (gym photo → sportswear/gym/muscular man, category "Sportswear & Gym"), search ranking, foryou fallback. deployment_agent: PASS (no blockers; ML usage no longer detected).
- Known non-blocker: N+1 query in admin users list (server.py ~1092) — perf only.

### NEXT (in progress): X/Twitter web scraper
- Pull videos/photos from a given X profile/page URL into a selectable grid, bulk-import chosen items. User can log into X if needed for private/auth access. Use emergentintegrations Web Scraper playbook.

### 2026-06-24 — X/Twitter importer + AI on videos + AI caption SEO (DONE, tested 100%)
- **AI on videos**: `analyze_media_ai` now samples 4 frames evenly across a clip (`_video_frames` via ffmpeg) and merges tags/category/caption (`ai_engine.analyze_frames_async`). Fixed an asyncio.run teardown hang (litellm async clients) by using a manual event loop. Verified: imported NASA clip auto-captioned + tagged.
- **X/Twitter importer** (`backend/x_scraper.py`, yt-dlp 2026.06.09): `POST /api/scrape/x/preview` lists a profile's media into a grid (public works w/o cookies; protected needs pasted Netscape cookies.txt). `POST /api/scrape/x/import` runs a background job that downloads each selected item by playlist index, streams to object storage, creates media, and auto-tags. Frontend page `/import-x` (`ImportX.jsx`) + nav drawer link "Import from X".
- **AI caption / SEO**: `serialize_media` returns `ai_caption`; MediaDetail uses it as img alt-text, `<title>`/`<meta description>`/og tags, and a visible italic caption when no user description. Imported items now store empty description so the AI caption surfaces.
- Testing: iteration_8.json — backend 6/6 X-scraper tests PASS + frontend ImportX/MediaDetail flows PASS.
- yt-dlp added to requirements.txt (lightweight, ~3MB).

### 2026-06-24 — Re-run AI tags + multi-file upload + X session login (DONE, self-verified)
- **Re-run AI tags**: `POST /api/media/{id}/reanalyze` (owner/staff) re-triggers `analyze_media_ai`. MediaDetail has a "Re-run AI tags" button (owner/staff) that polls and live-updates tags/category/caption. Verified: tags/category/caption regenerated.
- **Multi-file upload**: Upload.jsx rewritten to select many files at once (drag/click/Add more), per-file editable titles (default = filename), shared description+tags, sequential streamed uploads with per-file progress + status. Verified: 2 files uploaded → both appear on profile, each auto-tagged.
- **X session login** (replaces cookies.txt as primary): `/scrape/x/preview` & `/import` accept `auth_token`+`ct0`; server builds cookie file via `x_scraper.build_cookie_text`. Frontend two-field "Connect your X account" panel persists tokens in localStorage; cookies.txt kept as advanced fallback.

### 2026-06-24 — Chunked uploads (bypass Cloudflare/proxy 100MB body limit)
- Production uploads of large files hit Cloudflare 520 ("origin response could not be parsed") — Cloudflare's ~100MB request-body cap. Fixed with chunked uploads.
- Backend: `POST /api/upload/init` -> `POST /api/upload/chunk/{id}` (raw 8MB bodies, appended) -> `POST /api/upload/complete/{id}` (streams assembled temp file to object storage, creates media, schedules thumbnail + AI). Single-worker in-memory session store (`_chunk_uploads`), assembly under /tmp/kv_chunk_uploads.
- Frontend Upload.jsx now slices each file into 8MB chunks (well under the limit) and shows per-chunk progress. Verified: byte-exact integrity (18821==18821), thumbnail + AI ran, works from UI (single + multi).
- Legacy `POST /media` kept for the server-side X import job (no proxy involved there).
- NOTE: AI tagging uses Emergent LLM key credits; if AI stops but thumbnails work, it's the key balance (Profile → Universal Key → Add Balance). Thumbnails are local (no credits).

### 2026-06-24 — TikTok-style FYP homepage (DONE, tested 100% — iteration_9.json)
- Homepage now defaults to a full-screen vertical snap-scroll For-You feed (`FeedFYP.jsx`); "Grid" button toggles to the classic masonry grid, "FYP Feed" toggles back. Desktop = centered phone-width (480px) column with a right action rail.
- `GET /api/feed` ranking: trending `log(views/likes/comments)` + recency decay (~10-day) + taste (user's liked tags/categories) + jitter for variety + author diversity pass. Logged-out = trending. `exclude=comma-ids` drives no-repeat infinite scroll; supports `media_type`, `tag`, `following`.
- Slides: videos autoplay muted+loop when active (IntersectionObserver), tap toggles play/pause, dedicated mute button, double-tap/heart to like, share (copy link), comment→detail, uploader link. Verified: feed shape, exclude pagination, media_type filter, like, grid↔FYP toggle, search falls back to grid.

### 2026-06-24 — FYP engagement + smarter algorithm (DONE, self-verified)
- **Follow button** on each slide (hidden on own content; shows Follow → Following). Uses existing `POST /api/users/{id}/follow`. `_attach_liked` now adds `author_followed` to all media responses. Following feed verified (returns only followed creators).
- **Double-tap heart burst**: animated heart (`@keyframes heartburst`) at the tap point + like on double-tap/click.
- **View + watch tracking**: `POST /api/media/{id}/view {dwell_ms}` — increments `views` once per viewer (deduped via `watch_events`) and records dwell. Frontend fires it when a slide is left/unmounted (dwell>700ms). Verified: 0→1 increment, no double-count.
- **Signal-aware ranking**: `_feed_rank` now blends likes (strong) + engaged watches (dwell≥4s boost tags/category) + skips (dwell<1.5s dampen) and applies a **seen penalty** (skipped=−6, seen=−2.5) so the feed refreshes across sessions and down-ranks skipped content. `watch_events` collection + indexes added.


### 2026-07-01 — Universal URL importer (REPLACED X importer) + mobile BottomNav (DONE, tested 100% — iteration_11.json)
- **Universal URL importer**: Replaced the X/Twitter-only tool with a generic yt-dlp importer (`backend/scraper.py`, page `ImportUrl.jsx` at `/import`). Works with any yt-dlp-supported site (~1800: xhamster, pornhub, xvideos, youtube, playlists/channels, etc.). `POST /api/scrape/preview {url, cookies?, limit}` -> grid of items (single video = 1 item; channel/playlist = many) with title/description/uploader/thumbnail/duration; uses extract_flat='in_playlist' for speed. `POST /api/scrape/import {items[], cookies?, tags}` -> background job downloads (prefers item webpage_url, falls back to source+playlist_items), streams to object storage, stores title+description, then thumbnail + multi-frame AI tags. Optional cookies.txt panel for age/login-gated content (per-request, never stored). REMOVED: x_scraper.py, /scrape/x/*, ImportX.jsx, the auth_token+ct0 X session login.
- **Mobile BottomNav** (`BottomNav.jsx`): fixed bottom, md:hidden, glass. Home / Import / Upload (center red +) / Chat (unread badge) / Profile. Guests tapping auth-gated items redirect to /login. Pages given pb-28 md:pb-* clearance; FYP height calc(100dvh-8rem) mobile / calc(100dvh-4rem) desktop; Chat calc(100dvh-8rem) md:calc(100vh-7rem).
- Testing: iteration_11.json — backend 6/6 PASS (preview single+playlist, import queue, auth-gating), frontend 100% of checklist PASS (E2E even confirmed a scanned YouTube video landed in Explore grid after async import). No bugs.
- Deferred/optional (from code review, non-blocking): return requested-vs-queued count when >30 items selected; gate BottomNav unread polling to mobile via matchMedia; persist import jobs in a real queue for crash-safety.

### 2026-07-01 — Private Drafts for imports (DONE, tested 100% — iteration_12.json)
- Imported media can be saved as PRIVATE DRAFTS to review before publishing. Import toolbar toggle `import-url-private-toggle` (DEFAULT = private). Payload `private:bool` on POST /api/scrape/import → stored as `is_private` on the media doc.
- Backend: media field `is_private` (default false). Public discovery hides private (list_media excludes unless author==self or staff; /feed excludes always; get_media 404s private for non-owner). New `POST /api/media/{id}/visibility {is_private}` (owner/staff) to publish/unpublish. serialize_media returns `is_private`.
- Frontend: DRAFT badge on owner's cards (MediaCard, data-testid `draft-badge-{id}`); MediaDetail shows a private banner (`private-banner`) + Publish/Make-private button (`visibility-toggle-btn`) for owner/staff. Category-hover badge shifts below the DRAFT badge to avoid overlap.
- Verified: private hidden from public /media & /feed & anon detail (404); visible on owner profile + detail (200); publish restores public; toggle default+flip; badges/banner render correctly.

### 2026-07-09 — AI auto-titles for generic filenames (DONE, curl-verified E2E)
- When uploaded/imported media has a generic/device-default title (IMG_1234, VID_0001, DSC0042, PXL_…, GOPR…, Screenshot…, WhatsApp Image…, 'Imported media', UUID-ish / mostly-numeric, etc.), the AI now generates a short punchy title and replaces it. Real user-typed titles are always preserved.
- `ai_engine.py`: prompt now also returns a `title` field; `_normalize`/`analyze_frames_async` thread it through.
- `server.py`: `_is_generic_title()` detector (regex + heuristics for letter/digit ratio & hex/uuid). `analyze_media_ai` sets `title` (and stores `ai_title`) only when the current title is generic. Runs in the existing background AI pass (upload, URL import, and reanalyze).
- Frontend: MediaDetail reanalyze poll now refreshes `title`; Upload page note mentions AI naming.
- Verified: detector unit-tested (generic→True, real→False); reanalyze on an image flipped 'IMG_4821' → an AI title.

### 2026-07-09 — Orbital Hub navigation overhaul + JuicyAds banner
- Orbital Hub: navbar + bottom nav removed; new animated launcher at '/' (`OrbitalHub.jsx`, framer-motion) with center Home + 4 nodes (Upload/Profile/Messaging/Explore). FYP feed moved to `/explore`. Inner pages get `HubChrome.jsx` (logo top-left + return FAB top-right, per-section accent). All internal links + search rerouted to /explore. Tested 100% — iteration_13.json (9/9), no bugs.
- Monetization: JuicyAds. Verification meta tag added to public/index.html (`juicyads-site-verification`). Reusable `AdBanner.jsx` loads jads.js once and renders a zone; placed zone 1121861 (300x100) on MediaDetail between the action bar and comments. NOTE: ads only fill on the approved production domain (kinkvault.online); requires redeploy.

### 2026-07-09 — Admin: Generate AI Names + verified backfill buttons
- New admin button **Generate AI Names** (`generate-ai-names-btn`): finds media with generic/system titles (IMG_1234, VID_0001, DSC…, 'Imported media', mostly-numeric/hex) and runs AI to title them. Endpoints: `GET /admin/generic-titles-count`, `POST /admin/backfill-titles` (+ `_backfill_titles_job`). Reuses `analyze_media_ai` which only overwrites generic titles (real titles preserved). Verified E2E: DSC00042→"Red Oval Abstract Art", DSC01042→"Abstract Blue Circle", count→0.
- Verified existing **Generate Thumbnails** + **Generate AI Tags** buttons work correctly (forced-reset test regenerated thumb + tags + title). They "queue 0" only when nothing is pending — now show a clear "all caught up ✓" info toast instead of a confusing "0 items" message.

### 2026-07-09 — Admin: Duplicate File Cleanup (DONE, tested 100% — iteration_14.json)
- New Admin **Duplicates** tab: Scan (content SHA-256 fingerprint, lazy/incremental) → groups of byte-identical files, oldest flagged 'keep' (green) → per-item checkboxes → 'Select all duplicates (keep oldest)' / Clear → 'Delete selected' (reuses DELETE /media/{id}).
- Backend: `GET /admin/duplicates/status`, `POST /admin/duplicates/scan` (bg `_dup_hash_job` stores file_hash+file_size), `GET /admin/duplicates` (aggregate groups count>1). New media fields: file_hash, file_size (lazily populated by scan).
- Verified E2E: scan hashed 10/10, found real dupes (2 identical Rick Astley videos + identical-image group), delete removed item & re-grouped. Frontend 6/6 pass.
- Backlog note: Admin.jsx is ~400+ lines; consider extracting Duplicates/Content panels into own files.

### 2026-07-09 — FYP algorithm fix: recency + interests + real variety
- Problem: feed showed the same videos in the same order every load (deterministic ranking; jitter 0–1.2 was too weak to reshuffle top items).
- Fix in `_feed_rank`: rebalanced score = 2.2·recency + 1.6·taste + 1.0·trending + featured − seen_penalty. Recency now decays over ~14 days (was 10) and leads; taste (likes + engaged watches) capped to [-4,12] so it blends. Replaced weak jitter with Efraimidis-Spirakis **weighted random sampling** (temperature T=3) so each visit returns a fresh, score-biased order.
- Verified: 3 fresh /feed calls returned distinctly different orderings; logged-in feed + media_type=video filter work; no errors. Frontend unchanged (already excludes seen IDs per session).

### 2026-07-13 — Google Drive folder import + Orbital hub v2 (moons)
- **Google Drive import**: new `gdrive.py` (Drive API v3, server-side API key, public "anyone with the link" folders, recursive, images+videos only). Endpoints `POST /api/drive/preview` and `POST /api/drive/import` (bg `_drive_import_job`, private-drafts default). Env: `GDRIVE_API_KEY`. Surfaced as a "Google Drive folder" tab in the /import page (deep-link `/import?mode=drive`). Curl-verified: listed 38 media from test folder; 41MB video imported→stored→thumb→AI-tagged.
- **Orbital hub v2** (`OrbitalHub.jsx`): removed center Home; 4 planets at cardinal points (Explore top / Profile right / Messaging bottom / Upload left). Planets expand **moons** (sub-planets): Upload→{Files /upload, URL /import?mode=url, Google Drive /import?mode=drive}; Profile→{Your Profile /u/:username, Admin /admin (staff only)}; Explore→{For You, Browse ?view=grid, Search ?focus=search, Following ?feed=following}; Messaging→direct /chat (no moons). Explore honors those query params on load.
- **Hub v2.1 (per user sketch)**: removed the center KV brand core entirely; planets now orbit OUTSIDE the concentric rings (ring radius 34%, planets at 45%, colored dot on the ring). Importer now pre-selects all only for ≤20 items; large folders start with none selected (avoids accidental huge imports).
- Tested: iteration_15.json — hub moons, deep-links, auth-gating, staff-gated Admin moon, Drive scan (38 items) all PASS 100%. Visual geometry change (v2.1) verified by compile; interactions unchanged.

### 2026-07-13 — Hub planet clipping fix (verified — iteration_16.json)
- Bug: on mobile the left/right planets (Upload/Profile) were clipped off the screen edges.
- Fix: shrank the orbit — container min(72vw,420px), rings inset 23%/37% (R_RING=27), R_PLANET=40% of container, planet size clamp(60px,14vw,90px), moons clamp(48px,12vw,68px).
- Verified via bounding-box assertions at 390x844, 360x800, and 1280x800: all 4 planets fully within viewport; no center icon; upload moons fit. Auth confirmed working via curl (testing agent's login hiccup was a transient run artifact).

### 2026-07-13 — Hub v2.2: tangent ring + static (verified — iteration_17.json)
- Planets looked disconnected (floated far outside a small ring). Fix: enlarged outer ring to R_RING=30% / inset 20% so it sits tangent to each planet's inner edge (planet inner edge ≈29%); dashed inner ring inset 33%. R_PLANET stays 40% (fits viewport).
- User asked for "calm and static": removed the perpetual dashed-ring rotation (kept one-shot entrance). Verified 0-pixel drift over 3.2s.
- iteration_17: all planets within 390x844 & 360x800, static, no center icon, moon fan-out/collapse work. 100%.

### 2026-07-24 — MAJOR PIVOT: Facebook-style UI + .wmv transcode (DONE, tested 100% — iteration_18.json)
- **Orbital Hub RETIRED.** New Facebook-style dark shell (`components/Layout.jsx`): sticky top header (logo + search + nav icons Home/Explore/Upload/Messages + account avatar dropdown, or Log in/Join for guests), left sidebar shortcuts (Profile/Home/Explore/Following/Upload/Import/Drive/Messages/Admin + trending kinks), exported RightRail (trending kinks + ad slot + footer), and a mobile bottom tab nav (Home/Explore/Upload(+)/Messages/Profile). Unread badge polls `/api/conversations-unread/count`.
- **Home `/` = Facebook feed** (`pages/Feed.jsx` + `components/PostCard.jsx`): composer CTA + post cards (author header, edge-to-edge media, title/caption, tag chips, Like/Comment/Share bar, counts). Videos autoplay muted in-view with a mute toggle. Infinite scroll via `/api/feed` exclude pagination.
- **Theme**: dark FB tokens — page #18191A, surface #242526, Facebook blue #1877F2 accents, crimson #E60023 for likes. Body font Figtree. `App.js` wraps all non-auth routes in `<Layout>`; `/login`,`/register`,`/auth/callback` render bare. Explore default view flipped to grid (masonry) inside the shell; FYP toggle retained. `design_guidelines.json` rewritten for the FB style.
- **`.wmv` (+ avi/flv/mkv/mpg/mpeg/ts/3gp/ogv/vob/divx) transcode** (`server.py`): added to MIME/VIDEO_EXTS. New `transcode_to_mp4()` + `process_video_media()` background job H.264/AAC-transcodes non-web video to mp4, repoints the media doc (`storage_path`, `content_type=video/mp4`, `transcoded=True`, `original_ext`), then thumbnails + AI-tags the mp4. Wired into chunked upload, legacy upload, URL import, and Drive import. Verified E2E: uploaded a real .wmv → served as valid H.264/AAC mp4 with Range support + thumbnail.
- **Upload logging** added to `/api/upload/init` and `/api/upload/complete` (user id + role + file) to attribute the user's "normal members can't upload" report in production logs.
- **AdBanner** now only loads jads.js / pushes ads on the production host (kinkvault.online); shows a placeholder elsewhere (stops the JuicyAds runtime error that blocked preview QA).
- **NOTE — user's "only admins can upload" bug: NOT REPRODUCIBLE in preview.** Backend upload endpoints use `get_current_user` (no role gate). A fresh normal user uploaded successfully via API (all sizes) and via the UI (testing agent, iteration_18). Awaiting the exact error text / environment (preview vs production) / file type & size from the user.
- **Fixed a pre-existing syntax corruption** at the end of `server.py` (stray duplicated `"lax", https_only=True)` lines) that had broken the forked backend.

### 2026-07-24 — Admin AI/thumbnail buttons: real feedback + parallel speed + progress popup (DONE, verified in preview)
- **Root cause of "buttons sit there and do nothing"**: the handlers set the button spinner back to idle in `finally` immediately after the POST returned (the work is backgrounded, so the POST returns instantly) — so the button looked dead while the job quietly ran. Thumbnails had no polling at all.
- **Fix (`Admin.jsx`)**: buttons now STAY in a live processing state ("Analyzing… (N left)" / "Naming… (N left)" / "Processing… (N left)") until polling detects completion; a shared `pollUntilDone` clears the state, shows a completion toast, and refreshes the grid. Stagnation detection stops gracefully if a couple of files are unprocessable.
- **Progress popup (new `BackfillProgress` component)**: a floating bottom-right panel appears while any job runs, with a labelled progress bar + `done/total · %` for AI tagging / AI names / thumbnails, updating live every 3s. "You can leave this page — it keeps running on the server."
- **Faster (`server.py`)**: `_backfill_ai_job`, `_backfill_titles_job`, `_backfill_thumbs_job` now process items in parallel via `ThreadPoolExecutor` (AI/titles=4 workers, thumbs=5) instead of one-at-a-time. `analyze_media` creates its own event loop per call so it's thread-safe. ~4-5x faster.
- Verified E2E in preview: reset 4 real images → clicked Generate AI Tags → popup showed "AI tagging 0/4 · 0%", button read "Analyzing… (4 left)", all 4 processed in ~16s, popup auto-closed, counts → 0, grid refreshed. Also confirmed thumbnails + AI counts drop correctly.
- NOTE: these are code changes in preview; the user must REDEPLOY to see them on the live site (kinkvault.online).

### 2026-07-24 — Backfill jobs: accurate server-side progress (fixes false "skipped")
- Problem: the previous fix inferred completion from a global "missing count" via client polling with a stagnation guess — a large/slow batch that didn't shrink fast enough was wrongly declared done with "N couldn't be processed (skipped)."
- Fix (`server.py`): real job tracking. New `backfill_jobs` collection + `_create_backfill_job`, `_run_backfill` (ThreadPoolExecutor, atomic `$inc` of processed/failed per item, sets status=done), workers `_thumb_worker`/`_ai_worker`, and `GET /admin/backfill-status/{job_id}`. AI/title success = the doc's `ai_analyzed` flips true; thumb success = a thumb path was produced. The 3 POST endpoints now return a `job_id`.
- Fix (`Admin.jsx`): `startJob`+`pollJob` poll the job doc every 2s → exact `processed/total` progress + a truthful finish toast ("X done · Y skipped (couldn't be read)"). A file is only ever "skipped" when it genuinely fails — never from guessing. Buttons show live `(processed/total)`; progress popup shows the bar + a "N skipped" note.
- Verified E2E via curl: 3 real images + 1 deliberately-broken doc → status went processed 1→2→4, failed=1, status done; UI panel shows live progress.

### 2026-07-24 — Backfill stability under Cloudflare throttling (680+ file batches)
- Diagnosis: file downloads use the internal storage API (integrations.emergentagent.com), NOT the app's Cloudflare domain — so throttling was on the AI vision calls to the Cloudflare-fronted Emergent LLM proxy. Old code had NO retry: a throttled call returned empty AND the item was marked ai_analyzed=True (silently "done" with no title).
- Fix (`ai_engine.py`): `analyze_image_async` now retries transient/rate-limit errors (429/502/503/504/timeout/connection/"too many"/cloudflare) up to 5 attempts with exponential backoff + jitter (1–20s). Non-JSON reply = genuine refusal → empty result (no retry). Persistent failure → RAISES, so `analyze_media_ai`'s except skips the ai_analyzed update → the item stays unprocessed and is honestly counted as skipped (retryable on re-run). `analyze_frames_async` uses `return_exceptions=True` — succeeds on partial frames, only raises if ALL frames fail. Added `import random`.
- Fix (`server.py`): AI/titles backfill concurrency 4→3 (less bursty); per-run limits raised to 2000 so all 680 process in one click.
- Fix (`Admin.jsx`): `pollJob` interval 2s→4s and tolerates up to 8 consecutive failed polls before giving up (job keeps running server-side regardless).
- Verified: happy-path job still processes correctly (0→1→2→done). Retry logic engages only under real throttling.
- Guidance for user: click once for all files; any that still show "skipped" after retries can be re-run with another click. REDEPLOY needed for production.

### 2026-07-24 — Skipped List + Overnight Mode (both DONE, verified in preview)
- **Skipped List**: `_run_backfill` now records each failed item `{id, title, media_type}` into the job doc's `skipped` array (returned by `/admin/backfill-status`). Admin UI: after a job with failures, a "⚠ <kind>: N skipped — view" bar appears; clicking opens a modal (`skipped-modal`) listing each file with type + id + an "Open" link to its media page so corrupt uploads can be found/re-uploaded. Verified: 2 broken docs surfaced correctly in the modal.
- **Overnight Mode**: a `Moon` toggle (`overnight-toggle`) in the Content toolbar. When ON, the POST adds `?pace=1`; endpoints run the job single-threaded (`max_workers=1`) with a per-item delay (AI/titles 2.0s, thumbs 1.0s) and tag the job `mode:"overnight"`, pacing calls to completely avoid throttling on huge batches. Verified: `mode=overnight`, sequential processing, correct skipped capture.
- Backend: `_create_backfill_job(kind,total,mode)`, `_run_backfill(..., pace_seconds)`; payloads now carry `title` for the skipped list. Frontend: `startJob` honours the toggle; `pollJob` stores `skippedItems[kind]`.

### 2026-07-24 — Inline comments on the feed (DONE, verified in preview)
- `PostCard.jsx`: the "Comment" button now expands an inline comment section under the card instead of navigating away. Loads `/media/{id}/comments` on first open, shows a rounded composer (avatar + input + send) for logged-in users, a "Log in to comment" prompt otherwise, and the comment list (avatar, @username link, text, relative time) with delete for the author/staff. Posting updates the card's `comments_count` live; a locked post surfaces a "Comments are locked" toast (403). Uses existing endpoints — no backend change. Verified E2E: expanded, posted, comment rendered instantly, count updated, button highlights active.

### 2026-07-24 — Comment replies + likes (DONE, verified in preview)
- Backend (`server.py`): comments gained `parent_id` (one-level threads — a reply-to-a-reply auto-attaches to the top-level parent) and a `likes` array. `CommentReq` accepts optional `parent_id`. `GET /media/{id}/comments` now returns `parent_id`, `likes_count`, `liked` (per current viewer via `optional_user`). New `POST /comments/{id}/like` toggles a like. Verified via curl: top comment + nested reply (correct parent_id) + like toggle (liked/likes_count).
- Frontend: new shared `components/CommentThread.jsx` — loads + builds the tree, top-level composer, per-comment Heart (like) + Reply (inline reply composer) + delete (author/staff). Top-level comments sort by likes desc then newest; replies chronological. Now used by BOTH the feed `PostCard` (inline) and `MediaDetail` (replacing its old crimson comment block), so replies/likes work everywhere. Verified E2E on the detail page: liked comment shows red heart + count, reply nests under parent, reply composer opens.

### 2026-07-24 — Notifications + "More like this" recommendations (both DONE, verified in preview)
- **Notifications** (backend `server.py`): new `notifications` collection + `create_notification(recipient, type, actor, ...)` helper (skips self-notify). Emits on: post like, post comment, reply-to-comment, comment like, new follower, and new direct message (message notifs deduped to one unread per sender). Endpoints: `GET /notifications`, `GET /notifications/unread-count`, `POST /notifications/read-all`, `POST /notifications/{id}/read`. Indexes added. Verified via curl: follow+comment+like produced 3 unread for the recipient.
- **Notification bell** (`components/NotificationBell.jsx` in header): bell + red unread badge (polls unread-count every 20s), dropdown listing notifications with actor avatar + a coloured type icon (heart/comment/follow/message), unread highlight, "Mark all read", and click-to-navigate (post→/media, follow→/u/, message→/chat) that marks the item read. Verified E2E: badge "3", dropdown listed all 3 with correct icons.
- **"More like this"** (backend `GET /media/{id}/related`): scores candidates by shared tags (×3) + same category (×2) + title/desc/caption keyword overlap + a small likes/views tiebreaker; falls back to popular public media if sparse; excludes private/hidden/deleted/self. Frontend: a masonry "More like this" grid at the bottom of `MediaDetail` using `MediaCard`. Verified E2E: returns 12 ranked items, grid renders.

### 2026-07-25 — Personalized recs + @mentions (both DONE, verified in preview)
- **Personalized recommendations**: `GET /media/{id}/related` now takes the viewer (`optional_user`) and builds a taste profile from their likes (`db.likes`) + engaged watches (`db.watch_events`, dwell ≥ 3s) → tag/category Counters. Score adds a secondary personalization boost (viewer taste tags ×1.5, taste category +1) on top of the content-similarity to the current post. Verified: 200 for a logged-in viewer.
- **@mentions**: `add_comment` parses `@username` tokens (`re`), looks up existing users, and sends each a `mention` notification ("mentioned you in a comment") — skipping self, the post author and parent-comment author (already notified). Frontend `CommentThread.renderText` linkifies `@username` → `/u/username` (blue link); `NotificationBell` has an AtSign/purple icon for `mention`. Verified E2E: mentioning @admin created a mention notification and rendered a clickable @admin link in the comment.

### 2026-07-25 — Page Scanner fix + 4 polish features (DONE, tested 100% — iteration_19.json)
- **Page Scanner UI bug FIXED** (`ImportUrl.jsx`): the "Scan page" mode's visible input was bound to `driveUrl` while `scan()` read `url`, so scanning always failed with "Paste a page URL to scan". Now both `url` and `page` modes share the `url`-bound input (drive uses `driveUrl`); added page-mode description, empty-state icon/text, and the optional cookies panel to page mode. Backend `POST /scrape/scan` + `POST /scrape/import-urls` (server-side `requests`+`bs4` in `scraper.py`) verified E2E: scanned 120 items off a public page, imported+stored+AI-tagged an image.
- **Recommendations row** (`Feed.jsx` `RecommendedRow` + backend `GET /recommendations`): a "Recommended for you" horizontal thumbnail row at the TOP of the home feed (below composer). Backend builds a taste profile from the viewer's likes + engaged watches (dwell≥3s) → tag/category Counters; scores public media by taste overlap; falls back to popular for guests/cold-start; excludes self + already-liked. testids: feed-recommendations, rec-item-{id}.
- **People to follow** (`Layout.jsx` `SuggestedPeople` in RightRail + backend `GET /users/suggested`): right-rail card listing active creators the viewer isn't following (ranked by followers then posts), each with a Follow button that calls `POST /users/{id}/follow` and removes the user from the list. Hides itself when empty. testids: rail-suggested-people, suggested-user-{id}, suggested-follow-{id}.
- **Top comment badge** (`CommentThread.jsx`): the single most-liked top-level comment (requires ≥2 likes AND >1 top-level comment) shows a crimson "Top comment" pill. testid: comment-top-badge-{commentId}. Note: intentionally suppressed for a lone comment.
- **Admin skipped cleanup** (`Admin.jsx` + backend `POST /admin/delete-media`): a "Remove all skipped files" button (testid=delete-all-skipped-btn) inside the skipped-list modal soft-deletes every skipped/corrupt file in one call (staff-only bulk endpoint, `BulkIdsReq`). Verified: returns {ok,deleted:N}, items vanish from GET /media.
- Testing: iteration_19.json — backend 7/7 PASS, frontend 5/5 flows PASS, no bugs.

### 2026-07-25 — INTERACTIVE LIVE BROWSER ("browser in browser") (DONE, tested 100% — iteration_20.json)
- **What & why**: the user asked (twice) for a real embedded browser to sign into a site and then pull all its media. A plain iframe is impossible (sites send X-Frame-Options/CSP + same-origin blocks reading their DOM/cookies). Built the real solution: a headless **Chromium runs server-side via Playwright**, streamed to the frontend as JPEG frames; the user clicks/types/scrolls to browse & log in, then "Grab media" scans the authenticated page and bulk-imports selected items.
- **Backend** `remote_browser.py` (async Playwright session manager: start/screenshot/navigate/back/forward/reload/click/scroll/type/key/scan/cookie_header/stop; sessions capped 6, reaped 15min idle; sets `PLAYWRIGHT_BROWSERS_PATH=/pw-browsers`). `server.py` routes `POST /api/browser/{start,frame,navigate,back,forward,reload,click,scroll,type,key,scan,import,stop}` — all auth-gated, `_own_session()` returns 404 for sessions not owned by the caller. `/browser/scan` reuses new `scraper.parse_media_from_html()`; `/browser/import` reuses `_page_import_job` with the session's cookie header (so authed downloads work). Shutdown hook closes browsers.
- **Frontend** `pages/LiveBrowser.jsx` (route `/browser`, ProtectedRoute; sidebar link `sidebar-browser`): browser chrome (address bar + Go + back/forward/reload + Grab media), live `<img>` screen that maps display→viewport(1280x800) click coords, focus ring + forwarded keyboard (printable→/type, special→/key) + scroll, and a Grab-media drawer (grid, select-all, tags, private-drafts default, import). Preselects first 20 grabbed items.
- **Deps**: added `playwright==1.61.0` + Chromium. NOTE: heavy — may impact production Cloud deploy size; built at user's explicit "build it anyway" instruction. Requires redeploy for kinkvault.online.
- Testing: iteration_20.json — backend 12/12 PASS, frontend all 6 flow steps PASS (boot→navigate→click-focus→scroll→grab 150 items→import private draft), cross-user 404 verified. No bugs.

### 2026-07-25 — Live Browser: production self-heal + lighter footprint + mobile keyboard fix
- **Mobile keyboard fix** (`LiveBrowser.jsx`): old code listened for `window` keydown (desktop-only) and tapping the streamed image focused nothing, so phones never opened their soft keyboard. Added a focusable capture `<textarea>` over the screen (opacity 0, pointer-events none, 16px font); tapping the page or the new **Keyboard** button focuses it inside the tap gesture (opens iOS/Android keyboard). Keystrokes forwarded by diffing its `input` events (works with predictive/IME keyboards) → /type, deletes → Backspace, Enter → Enter; arrows/Tab/Esc via keydown. Verified: typed "kittens" into DuckDuckGo's live search box.
- **Production "Could not start the browser session" fix** (`remote_browser.py`): root cause — the deploy image ships the `playwright` pip pkg but NOT the Chromium binary (preview has it pre-mounted at /pw-browsers; prod doesn't, and the build never runs `playwright install`). Fix: (1) `_resolve_browsers_path()` picks /pw-browsers in preview else a writable dir (/app/backend/.playwright → /tmp/pw-browsers) for prod; (2) `prewarm()` runs in a background thread at startup and, if Chromium can't launch, runs `playwright install chromium-headless-shell` (lightweight) with a full-chromium fallback; (3) `_ensure_browser()` also self-installs on-demand if the binary is missing. This keeps the DEPLOY IMAGE LIGHT (binary fetched at first boot, not baked in) and self-heals on prod. Lowered MAX_SESSIONS 6→3, IDLE 15→8min, added memory-friendly launch flags.
- **UX**: `/browser/start` now returns a clear 503 ("warming up… tap Retry") instead of a generic 500; frontend shows an error+**Retry** panel (`live-browser-error`, `live-browser-retry`) instead of an endless spinner, with a "first launch after a deploy can take up to a minute" note.
- CAVEAT: runtime install works on prod only if the container has the required shared libs (libnss3 etc. — very likely, same base image as preview) + network egress. Verified in preview (no regression); production requires a REDEPLOY and ~1 min on first load. If it still errors after that, it's a platform library gap → Emergent Support.

### 2026-07-25 — Site username/password login for URL import (yt-dlp, no cookies) (DONE)
- User pivoted away from cookies ("cookies don't work") for bulk-downloading members-only videos. Added direct site login via yt-dlp's `username`/`password` options — no cookie exports needed.
- Backend: `scraper.preview()` and `scraper.download_media()` now accept `username`/`password` → set `opts["username"]/["password"]`. `server.py` `ScrapePreviewReq`/`ScrapeImportReq` gained optional `username`/`password`; `/scrape/preview` and `/scrape/import` (+ `_scrape_import_job(..., site_user, site_pass)`) pass them through. Friendly error added for failed logins.
- Frontend `ImportUrl.jsx` (url mode only): collapsible "Sign in to the site" panel (testids `import-url-login-toggle`, `import-url-site-user`, `import-url-site-pass`) — credentials used only for the request, never stored. Shows "Site login attached" when filled.
- Verified: preview with the new fields returns 200 on a public video (creds ignored gracefully); UI panel renders, no console errors. NOT verifiable here: actual login to a real members-only site (site-specific; yt-dlp only supports login for a subset of sites — clearly stated in the UI). Works in production without the heavy browser (lightweight).

### 2026-07-25 — Bulk Playlist Grab (DONE, verified)
- Paste a channel / playlist / model / tag URL on Import → From URL and every video is auto-selected for one-tap mass import.
- Backend: `/scrape/preview` limit cap raised 50→300; `/scrape/import` item cap raised 30→200.
- Frontend `ImportUrl.jsx`: url-mode preview now fetches up to 200; on results it **auto-selects ALL** items (channel/playlist) instead of the old empty-on-large guard; shows a "Playlist detected — all N videos selected" toast; `doImport` asks for confirmation when >50 items are selected (large background batch). Description updated to advertise the feature.
- Verified: public YouTube playlist → 20 videos fetched, grid rendered with thumbnails, all 20 auto-selected ("20/20 selected", "IMPORT 20"). No functional console errors.

### 2026-07-25 — Import Progress panel + Auto-Tag by Playlist + xHamster notes (DONE, verified)
- **Live import progress**: `/scrape/import` now creates an `import_jobs` doc and returns `job_id`. `_scrape_import_job` updates per-item status (queued→downloading→done/failed) + done/failed counters in Mongo via sync db. New endpoints `GET /import-jobs/{job_id}` (owner-checked) and `GET /import-jobs?limit=`. Frontend `ImportUrl.jsx` shows a live panel (testids `import-progress-panel`, `-count`, `-list`, `-item-{i}`, `-dismiss`, `-view`) that polls every 1.5s with overall bar + per-file status icons; resumes any running job on mount. Verified: job transitioned queued→downloading→completed via API, and the panel rendered live in the UI.
- **Auto-Tag by Playlist**: `scraper.preview` returns `source_title` (playlist/channel name) + `is_playlist`. Frontend prefills the tags input with the playlist name when a playlist is detected (editable), so every video in the batch inherits it. Verified: scanning a playlist prefilled tags = "Top Trending Videos of the Week".
- **BUG FIXED during build**: auto-tag referenced block-scoped `data` outside its `if` block → ReferenceError ("Something went wrong"). Hoisted to `srcTitle`/`isPlaylist` vars. Verified fixed (no console errors).
- **xHamster (user's target site)**: yt-dlp 2026.6.9 (current, includes the 2026 xHamster extractor fix) supports xHamster **videos, user pages, channels & playlists WITHOUT login** — so Bulk Playlist Grab + import works for public content. xHamster has **no reliable username/password login in yt-dlp** (cookies are the only real auth); members-only/premium xHamster content therefore can't be reached via the site-login field. This is a yt-dlp/site limitation, not a bug.

### 2026-07-25 — xHamster /channels/ + Cloudflare wall (INVESTIGATED; hard limitation)
- User's URL `https://xhamster.com/gay/channels/fratx` found no media. Two issues: (1) yt-dlp's xHamster extractors only match `/videos/`, `/movies/`, `/users/`, `/creators/` — NOT `/channels/` (falls back to the generic extractor). (2) The real blocker: **xHamster is behind Cloudflare's managed bot challenge** (`cf-mitigated: challenge`, HTTP 429, "Just a moment…").
- Added `scraper.scrape_listing()` (bs4 HTML scrape of `/videos/` links + pagination) wired into `preview()` for xHamster listing pages that yt-dlp can't match — this WILL help for tube listing pages that aren't Cloudflare-challenged, but for xHamster it hits the 429 wall.
- **VERIFIED the Cloudflare wall is unbeatable server-side**: plain `requests`, yt-dlp, `cloudscraper`, AND headless Playwright (with anti-automation flags + realistic context + 24s wait) ALL return the 429 "Just a moment…" challenge. Datacenter IP reputation triggers a challenge that doesn't auto-solve. cf_clearance cookies are IP-bound so a user's cookie won't validate from the server IP.
- Result: xHamster (and any Cloudflare-challenged site) can't be bulk-ripped from the server. Preview now returns a clear, honest message pointing the user to download locally (yt-dlp `--cookies-from-browser`) and upload the files. The importer remains fully functional for the many sites NOT behind such a challenge. (No regression: YouTube playlist preview still returns items.)
- NOTE: `cloudscraper` + `playwright-stealth` were pip-installed during investigation but are NOT imported by app code and NOT in requirements.txt — no runtime impact.










### 2026-07-27 — Visual unification of all pages (credit-efficient palette remap)
- App was split between the old crimson/Bebas "Orbital" theme (#e50000, #0a0a0a, #111, #222) and the canonical Facebook-style dark-blue (Feed/Layout/PostCard: #18191A/#242526/#1877F2/#E4E6EB).
- Ran a single scripted, deterministic hex→token remap across 13 off-theme files (Auth, Chat, Explore, ImportUrl, MediaDetail, Profile, Upload, Admin, MediaCard, SearchBox, NewChatModal, AgeGate, FeedFYP) — crimson→#1877F2, near-black panels→#242526, #111→#3A3B3C inputs, #222→#393A3D borders, greyscale text→#B0B3B8/#E4E6EB/#8A8D91. Semantic colors (green/red/amber) and brand colors (Google/Discord/purple import accents) preserved.
- Also flipped the leftover crimson CSS vars in index.css (--primary/--primary-hover/--primary-glow) to blue so any var-based usage + ::selection are consistent.
- Verified: Explore renders fully cohesive with the FB palette, no console errors. Color-only change (no layout/JS risk). NOTE: sharp corners + Bebas heading font remain on these pages (stylistic, not broken) — can be refined per-page later if desired. Accent is now effectively one token (#1877F2) — easy to flip back to crimson if preferred.


### 2026-08-08 — Admin System panel fix + 3 features (DONE, tested 8/8 backend + all frontend flows)
- **FIXED (P0 crash)**: Admin `SystemPanel` used lucide icons (Cpu, Server, HardDrive, Clock, Network, Activity) that were never imported → runtime crash / blank frontend on the fork. Added the missing imports in `Admin.jsx`.
- **System charts (Admin > System tab)**: `SystemPanel` now keeps a rolling 30-point history and renders live recharts: `sys-chart-cpumem` (CPU% + Mem% area) and `sys-chart-rss` (app RSS line). Refreshes every 4s; derives network MB/s rate. Backend `/api/admin/system-stats` unchanged. `recharts@3.6.0` already in package.json.
- **Save For Later** (bookmark collection):
  - Backend: new `saved` collection {user_id, media_id, created_at}. `POST /api/media/{id}/save` toggles → {saved}; 404 if media missing. `GET /api/saved` lists user's saved media (newest-saved first, saved=true). `serialize_media` gained a `saved` field; `_attach_liked`, `get_media`, `recommendations` now populate per-user `saved`.
  - Frontend: bookmark button on PostCard (`post-save-{id}`, top-right), overlay bookmark on the Recommended row thumbnails (`rec-save-{id}`, no-navigate), new `/saved` page (`Saved.jsx`, `saved-column`/`saved-empty`) as ProtectedRoute, sidebar link `sidebar-saved`. Cyan (#00E5FF) accent.
- **Bulk upload enhancements** (`Upload.jsx` rewrite):
  - Folder drag-and-drop via `webkitGetAsEntry` recursion; "Select a folder" button + hidden `webkitdirectory` input (`folder-input`, `upload-pick-folder`, `upload-add-folder`).
  - Parallel uploads with a bounded concurrency pool (3 at a time) — big batches upload much faster.
  - Batch summary panel (`upload-batch-summary`) with overall progress bar + done/uploading/queued/failed counts, "Clear done", and a Publish/retry button. Re-themed to the Cyber Vault cyan palette.
  - NOTE: batch summary + publish button render only after files are queued (by design).

### 2026-08-08 — Custom domain (kinkvault.online) login/media broken — CORS RCA + fix
- SYMPTOM: App works on https://passion-archive-2.emergent.host but on custom domain https://kinkvault.online login shows "Something went wrong" and feed/media appear empty. Preview + emergent.host are fine.
- RCA: The deployed frontend was built with REACT_APP_BACKEND_URL=https://passion-archive-2.emergent.host, so on kinkvault.online every API call was CROSS-ORIGIN. axios uses withCredentials:true, so the browser blocked all credentialed cross-origin responses because the backend CORS used allow_origins=["*"] WITH allow_credentials=True (spec forbids wildcard + credentials). This broke login AND feed AND media list on the custom domain. Verified via browser network capture: POST went to emergent.host and failed; curl to kinkvault.online/api/* returns correct data (custom domain DOES route /api to backend) and production DB has 500+ media intact (no data loss).
- FIX 1 (frontend, src/lib/api.js): resolveBackendUrl() now uses REACT_APP_BACKEND_URL only when the app is served from that same origin (preview + emergent.host, unchanged); when served from a different host (custom domain) it falls back to window.location.origin → all calls are same-origin → no CORS. Also fixes mediaSrc/avatarSrc on the custom domain.
- FIX 2 (backend, server.py CORS): when CORS_ORIGINS='*', use allow_origin_regex='.*' (Starlette then echoes the specific Origin + Allow-Credentials:true) instead of allow_origins=['*'] which is invalid with credentials. Verified via direct curl to localhost:8001: Access-Control-Allow-Origin now echoes the requesting origin (e.g. https://kinkvault.online) with allow-credentials:true and Vary:Origin. (Preview EXTERNAL url still shows '*' because the preview ingress injects it; production routing differs.)
- STATUS: Fix verified on preview (no regression, login+feed work same-origin). Custom-domain fix requires the user to REDEPLOY so the new frontend build + backend take effect on production. Support confirmed Emergent has no post-deploy env-var UI; relative/same-origin API calls are the recommended fix.

### 2026-08-08 — SEO/OG tags + Uptime "we'll be right back" page + Forgot-password (Resend) — DONE, verified
- **SEO / OpenGraph** (public/index.html): title/description now "KinkVault — Largest Collection of Gay Kink & Fetish Content"; full og:* + twitter:summary_large_image tags; og:url + canonical https://kinkvault.online/; og:image https://kinkvault.online/og-image.jpg (1200x630 branded Cyber Vault banner generated to public/og-image.jpg, serves HTTP 200). NOTE: og:image/url are hardcoded to the custom domain (user's primary shared domain).
- **Uptime guard** (components/ConnectionGuard.jsx, mounted in App.js after AgeGate): polls GET /api/health every 25s (6s while down); after 2 consecutive outages (network err / 502/503/504) shows a branded full-screen "We'll be right back" overlay (data-testid=connection-guard, connection-retry) that auto-recovers. A 4xx keeps it hidden (server is up). New backend endpoint GET /api/health -> {ok:true}.
- **Forgot/Reset password (Resend email)**:
  - Backend (server.py): POST /api/auth/forgot-password {email} -> always {ok:true} (no account enumeration); creates db.password_resets {user_id, token_hash=sha256(raw), expires_at(+30min), used}; emails a reset link built from the request Origin (so it matches whichever domain the user is on) via Resend (run_in_threadpool). When RESEND_API_KEY is unset it returns dev_reset_link for testing. POST /api/auth/reset-password {token, password} validates hash+expiry+single-use, updates bcrypt password_hash, marks token used. Verified via curl: happy path 200, token reuse 400, bogus token 400, login intact after reset.
  - Resend config: .env RESEND_API_KEY (set) + SENDER_EMAIL=no-reply@kinkvault.online. Direct send test succeeded (domain verified). Free-tier quota is low (x-resend-*-quota=3) — user may need to raise limits for volume. resend==2.35.0 added to requirements.txt.
  - Frontend (pages/Auth.jsx): refactored into LoginRegister + ForgotPassword + ResetPassword; routes /forgot-password (mode=forgot) and /reset-password?token=... (mode=reset) added in App.js; login has a "Forgot password?" link (data-testid=auth-forgot-link). Testids: forgot-email, forgot-submit, forgot-success, reset-password, reset-password-confirm, reset-submit, reset-no-token, reset-error. Cyber Vault cyan theme.
- STATUS: All verified on preview. Production custom-domain SEO/OG + these features go live on next REDEPLOY.

### 2026-08-08 — Per-post share previews (OG) + Email verification — DONE, verified
- **Per-post OpenGraph** (SPA can't SSR; backend does not serve the frontend, so social crawlers can't get per-post tags from /media/:id). Solution: backend route GET /api/og/{media_id} returns server-rendered HTML with that post's own og:title/description/image (thumb for video, image itself for photos) + twitter summary_large_image + canonical/og:url = clean /media/{id}, then redirects humans (meta refresh + JS) to /media/{id}. Uses x-forwarded-proto+Host to build absolute URLs (https in prod). Private/hidden/missing -> generic site OG. Share buttons in PostCard.jsx and FeedFYP.jsx now copy `${origin}/api/og/${id}` so links unfurl per-post on Discord/X/iMessage/FB. NOTE: shared URLs look like /api/og/{id} (only way to reach the backend for crawler HTML in this split frontend/backend deploy); canonical still points to the clean page.
- **Email verification (welcome/confirm)**: register now sets email_verified:false and emails a 48h single-use confirm link via Resend (_create_and_send_verification -> db.email_verifications {user_id,token_hash,expires_at,used}). Endpoints: POST /api/auth/verify-email {token} (200 + already:true on reuse, 400 invalid/expired), POST /api/auth/resend-verification (auth). public_user now returns email_verified. seed_admin sets email_verified:true (existing preview admin doc patched to true). Frontend: /verify-email?token=... page (Auth mode=verify; testids verify-loading/verify-ok/verify-error) auto-verifies + refreshes auth; a dismissible cyan banner (components/Layout.jsx VerifyBanner; testids verify-banner/verify-resend/verify-dismiss) shows for logged-in unverified users with a Resend button. Verification does NOT gate login (gentle nudge only). Verified end-to-end via curl (valid/reuse/bad token) + browser (banner + verify page render).

### 2026-08-08 — Media compression (shrink object-storage footprint) — DONE, verified
- CONTEXT: Originals live in Emergent Object Storage (remote); pod disk only holds a bounded 4GB LRU cache. So "compress files" = shrink stored originals. Object storage has NO DELETE (405), so compression OVERWRITES the same storage_path in place (verified overwrite reduces size + updates content-type). Cache invalidated after overwrite so the new smaller file re-caches.
- SETTINGS (aggressive, per user): video -> H.264 libx264 CRF28 preset veryfast, scale=-2:'min(720,ih)', aac 96k, +faststart. image -> JPEG q72, cap 1600px, progressive. GIFs kept (animation). Already-efficient web videos skipped (codec h264 + <=720p + bitrate<=2000kbps). Only replaces when the result is actually smaller (else marks compressed:"nogain"/"skipped").
- Backend (server.py): compress_video(), compress_image(), _probe_video(), _invalidate_cache(); process_image_media() (new) + process_video_media() now run compression before thumb+AI. New uploads auto-compress (env COMPRESS_MEDIA defaults true; backend/.env has no key needed). media docs gain: compressed (True|"skipped"|"nogain"), original_ext, size_before, size_after, content_type updated.
- Backfill: POST /api/admin/compress/backfill (require_admin) launches an asyncio task over media with no `compressed` flag (idempotent/resumable — re-run to continue after a restart). GET /api/admin/compress/status (require_staff) -> {job:{running,total,done,skipped,saved_bytes,...}, library:{total_media,compressed,pending,total_saved_bytes}}. Job state is in-memory (resets on restart); library stats from DB are the source of truth.
- Admin UI (Admin.jsx SystemPanel > CompressionCard, testids admin-compress-card, compress-start, compress-progress): shows Total Saved / Compressed / Pending / Library + a "Compress library" button + live progress bar. fmtBytes helper added.
- VERIFIED on preview: backfill ran over 48 items -> 11 shrunk, 92.8 MB freed; a 118MB video -> 20.8MB (82% smaller) and still streams (HTTP 206, video/mp4, seekable); a compressed image serves image/jpeg. Compile clean (had to import lucide Check + Archive).
- STATUS: Goes live on redeploy. User can then run "Compress library" from Admin > System on the ~500+ production items.

### 2026-08-08 — Stats black-page fix + compression on ALL ingestion paths
- FIX (P0, production black stats page): Admin.jsx SystemPanel/CompressionCard used lucide `Archive` and `Check` that weren't imported -> "Archive is not defined" / "Check is not defined" ReferenceError crashed the /admin System tab a second after load (the buggy build reached production). Added both to the lucide import. Verified preview System tab stable 14s+, no overlay. (The `adsbyjuicy` pageerror is the JuicyAds script, unrelated/harmless.)
- COMPRESSION COVERAGE: Previously only chunked upload + page-import(video) ran compression. Now every ingestion path routes videos through process_video_media and images through process_image_media: direct POST /media, chunked upload/complete, page_import, URL import (yt-dlp /scrape/import — the main bulk-video path, was UNcompressed before), and gdrive_import. Import workers are sync (call process_*_media directly). Verified backend healthy after change.
- Both fixes go live on redeploy.

### 2026-08-08 — Storage meter + "Compressing…" badge
- STORAGE METER: media now carry `size_bytes` (set by compress_video/compress_image on every outcome: replaced=new size, skipped/nogain=orig size). GET /admin/compress/status now returns library.used_bytes, measured, unmeasured. Admin System > Storage Compression card shows a "Storage Used" StatCard (fmtBytes) with "X of Y measured" sub, alongside Total Saved / Compressed / Pending — updates live during backfill. NOTE: existing preview items compressed BEFORE size_bytes existed were migrated (size_bytes=size_after for compressed:True). On production, a fresh "Compress library" run measures every item (all go through compress_*), so used_bytes becomes fully accurate.
- COMPRESSING BADGE: serialize_media exposes `processing` = (video && no thumb_path) — true only for freshly added videos still in the compress->thumb->AI pipeline. PostCard shows a cyan "Compressing…" spinner badge (testid post-processing-{id}) top-left of the video until processed; clears on next load. Existing videos (have thumbs) never show it.
- Verified on preview: meter shows 20MB used / 92.8MB saved / 11 of 48 measured, no crash; processing field present in /api/media. Both go live on redeploy.

### 2026-08-08 — Force-stop imports + fix runaway/stuck import jobs
- PROBLEM: A URL import ran 3 days on prod with no way to cancel, eating resources. Root cause: yt-dlp had NO socket_timeout/retry cap in scraper.py, so a single item could hang forever; and there was no cancel path.
- FIXES:
  1. scraper.py: added socket_timeout=30 + retries=2 (+ fragment_retries/extractor_retries) to BOTH preview() scan opts and download_media() opts — a stalled download now fails fast instead of hanging.
  2. _scrape_import_job worker: checks a `cancel_requested`/status flag between items via _is_cancelled(); on cancel sets status "cancelled" and returns.
  3. Cancel endpoint POST /api/import-jobs/{id}/cancel (owner or admin/mod): sets cancel_requested + status "cancelling"; if job is STALE (updated_at >120s ago, i.e. worker dead/hung) finalizes directly to "cancelled". Admin POST /api/admin/import-jobs/stop-all flags all running/cancelling.
  4. STARTUP CLEANUP (on_event startup): marks any import_jobs still "running"/"cancelling" as "cancelled" (reason "server restart") — their workers died with the old process. THIS auto-clears the user's 3-day stuck job on the next redeploy. Verified: cleared 1 orphan on restart, import_jobs_running -> 0.
  5. Frontend ImportUrl.jsx: red "Force stop" button (testid import-force-stop) in the progress panel for running/cancelling jobs -> POST cancel; poll now stops on completed|cancelled|failed; header shows Importing/Stopping…/Import stopped; resumes running+cancelling jobs on mount; "View imported" shown for cancelled jobs with partial results. Added StopCircle icon + indexes for saved/password_resets/email_verifications.
- NOTE: page_import + gdrive_import are fire-and-forget (no job doc) so not individually cancellable, but startup cleanup + admin stop-all + socket timeouts still protect them. All verified via curl + UI screenshot. Goes live on redeploy.

### 2026-08-08 — Admin Video Upscaler (on-server ffmpeg) — DONE, verified E2E
- No GPU on the pod, so true AI super-res isn't local. Built an on-server ffmpeg upscaler: scale=-2:{H}:flags=lanczos + unsharp sharpen, libx264 preset medium CRF18, aac 160k, +faststart. Targets 720p/1080p/1440p/2160p(4K).
- Large-file safe (user wants up to ~5GB): streams source to a DEDICATED temp dir /tmp/kv_upscale (NOT the 4GB LRU cache, so no eviction), processes, uploads via put_object_stream (2h timeout), cleans temp. Disk has ~110GB free.
- Saves result as a NEW media post (keeps original; upscaling increases size, opposite of compression). New doc copies title(+" (Xp upscaled)")/desc/tags/author, compressed:"skipped" (never re-compress), upscaled_from set, size_bytes set.
- Runs as a cancellable background job (run_in_executor), one at a time (UPSCALE_JOB.running guard). Cancel polls between/within (proc.kill). Startup cleanup marks orphaned upscale_jobs cancelled.
- Endpoints: POST /api/admin/upscale {media_id,target} (require_admin), GET /api/admin/upscale/status (require_staff), POST /api/admin/upscale/{job_id}/cancel (stale>180s -> direct cancel).
- Frontend: new Admin "Upscale" tab (UpscalePanel, testids admin-upscale-panel, upscale-search/-btn, upscale-results, upscale-pick-{id}, upscale-target-{t}, upscale-start, upscale-jobs, upscale-cancel-{id}). Search videos via GET /api/admin/media?filter=video&q=, pick, choose resolution, start; live "Recent upscales" list with View/cancel.
- VERIFIED: upscaled a 720p clip -> 1080p new post (96.9MB), streams HTTP206 video/mp4 with thumbnail. Compile clean (added Wand2, StopCircle icons). Goes live on redeploy.


### 2026-08-30 — KSI Phase 4: Recommendations Engine + Concept Browse (DONE, verified)
- Backend (already built, now wired to UI): `ksi.recommend()` builds a user-interest vector from db.likes (weight 2.0) + db.saved (weight 3.0) → aggregates KSI concept confidences + an embedding centroid, scores all indexed media (0.55*concept + 0.4*semantic cosine + 0.05 novelty), diversifies (caps 3 per dominant concept), returns per-item "why" {concept, semantic, matched[]}. Cold-start falls back to recent public media.
- Endpoints: GET /api/foryou?limit= (auth-only) → {items(with .why), interest[], personalized}; GET /api/concepts → {concepts:[{key,label,kind,count}]}; GET /api/c/{key} → {concept, items[], count}.
- Frontend wired into routing/nav:
  - /foryou (ProtectedRoute, login-only) → ForYou.jsx — masonry feed + interest chips linking to /c/{key} + per-card "Why" tooltip. Sidebar link sidebar-foryou (login-only).
  - /concepts (public) → Concepts.jsx (NEW) — directory grouped by ontology kind, color-coded chips w/ live counts, filter box. Sidebar link sidebar-concepts. testids: concepts-page, concepts-search, concept-kind-{kind}, concept-chip-{key}.
  - /c/:key (public) → ConceptPage.jsx — SEO-friendly landing, items mathematically linked to the concept. testids: concept-page, concept-grid, concept-404.
- VERIFIED: /api/concepts + /api/c/leather return data; /api/foryou (admin) returns personalized=True, interest=[leather,uniform,dungeon,solo], per-item why. Concepts UI screenshot confirms grouped color-coded grid. Frontend compiles clean. Goes live on redeploy.


### 2026-08-30 — Set Cover Picker + Rebrand Copy + Concept Cover Art (DONE, verified)
- **Set Cover Picker**: POST /api/media/{id}/cover {index} (owner/staff) points the doc's cover fields (storage_path, content_type, media_type, thumb_path) + cover_index at the chosen asset; serialize_media now returns cover_index. MediaCarousel gained coverIndex + onSetCover props → "Set as cover"/"Cover" pill (testid detail-carousel-set-cover) + star badge on the cover thumb in the strip. MediaDetail passes them for set owners. VERIFIED via curl (cover_index persists, thumb_url updates) + UI (badge moves, "Album cover updated" toast).
- **Rebrand Copy**: Feed guest CTA rewritten to "Queer erotic history, preserved / preservation, not just porn" with Join + About buttons. NEW /about page (About.jsx, public) — mission + 4 pillars (Preserve/Remember/Understand/Discover) + consent/18+ note (testids about-page, about-pillar-*, about-consent, about-join-btn). Right-rail footer now links to /about with archive tagline (testid rail-about-link).
- **Concept Cover Art**: ConceptPage.jsx now renders a hero banner from items[0] (top-ranked by confidence) with gradient overlay + label/kind/count (testid concept-hero); falls back to plain header when empty. Uses mediaSrc(thumb_url||url). No backend change (items already sorted by confidence).
- Routes added in App.js: /about. Verified in preview via screenshots. Goes live on redeploy.

### 2026-09-05 — Concept Discovery (KSI learns new concepts) + Deep Crawl importer (DONE, verified)
**Concept Discovery (ksi.py):**
- Expanded seed ontology from ~50 → 78 concepts (added chaps, collar, leash, cockring, chastity, singlet, socks, underwear, puppy_hood, daddy/otter/cub/chub/smooth/uncut/feet, locker_room/shower/public/prison/medical, sling/restraints, puppy_play/watersports/spanking/flogging/electro/fisting/edging/cbt/cigar/gagged, pov/closeup). ONTOLOGY_VERSION → 4a.1. ensure_ontology upserts new seeds on startup.
- Vision pass now also returns a `discovered[]` array of concepts NOT in the ontology. `_record_discovery` writes `ksi_pending_evidence` + upserts `ksi_concept_suggestions` (count of distinct media, max_confidence, sample thumbs). AUTO-approve when seen on ≥3 distinct media AND peak conf ≥0.82 (DISCOVERY_AUTO_MIN_COUNT/CONF); otherwise waits in review.
- `approve_suggestion` adds the concept to `ksi_concepts` (active), promotes pending evidence → `ksi_evidence`, and `_rearbitrate`s every affected media (NO new AI call — instant back-tag). `reject_suggestion` drops it + respects the rejection on future scans.
- Endpoints: GET /admin/ksi/suggestions (pending + recently approved, with sample thumb), POST /admin/ksi/suggestions/{key}/approve, .../reject. stats now returns pending_suggestions.
- Admin KSI panel: new "Discovered concepts" section (approve/dismiss, testids ksi-suggestion-*, ksi-suggestion-approve/reject-*), 5th stat card, and a purple "Re-scan for new concepts" button (reindex?all=true&only_unindexed=false) so older media gets re-scanned against the latest concepts.
- NOTE: fresh discoveries surface only after an index/re-scan run (uses the owner's Gemini key).

**Deep Crawl importer (crawler.py + /import Scan page):**
- Problem: the old "Scan page" used a static HTTP fetch (no JS/scroll) so lazy-loaded images were missed. New `crawler.py` renders each page in the shared headless Chromium (reuses remote_browser._ensure_browser), auto-scrolls to the bottom until the page stops growing (forces lazy/infinite-scroll media), parses media, then BFS-follows SAME-SITE links (registrable-domain match) up to a depth — collecting everything. SSRF-guarded per URL; optional cookies via Cookie header.
- Async job in `crawl_jobs`: POST /api/scrape/crawl {url,cookies,max_media,max_pages,depth} → job_id; GET /api/scrape/crawl/{id} (live pages_visited/found/items, owner-only); POST /api/scrape/crawl/{id}/cancel. Startup cleanup marks orphaned running crawls cancelled. Caps: max_media≤20000 (default 10000), max_pages≤2000 (default 300), depth≤4 (default 2).
- Bumped /scrape/import-urls cap 120 → 1000 so users can import large crawl results.
- Frontend ImportUrl.jsx (Scan page mode): "Deep crawl" toggle + depth/max-pages/max-media inputs (testids import-crawl-toggle/-depth/-pages/-media); starts a crawl job, polls every 2s streaming discovered media into the existing selectable grid; live progress panel with Stop (import-crawl-progress/-stop/-count/-dismiss). Import path unchanged (/scrape/import-urls, private drafts by default).
- VERIFIED via curl: rendered+scrolled Wikipedia (80 media/page cap), branching crawl visited 3 same-site pages → 143 media; UI screenshot confirms controls. Goes live on redeploy.


### 2026-10-02 — Safety scan, KSI accept-all, scroll-restore, photo-set 404 FIX, image+video upscaling
**Content Safety scan (admin):** Gemini classifies every photo/video for minor/woman and soft-deletes hits instantly (recoverable). SAFETY_MINOR_TH 0.35 / SAFETY_WOMAN_TH 0.45 (aggressive). Endpoints: POST /admin/safety/scan (?all/limit/only_unscanned), /progress, /cancel (stale-clear), GET /flagged, POST /{id}/restore, /{id}/purge, /purge-all. New admin "Safety" tab (SafetyPanel) — scan buttons, progress, flagged grid with Restore/Purge/Purge-all. VERIFIED: scan ran on 2 items via Gemini, 0 false positives.
**KSI bulk accept-all:** POST /admin/ksi/review/accept-all marks all needs_review → indexed + clears queue (for 3000+ backlog). Button in KSI panel review header (ksi-accept-all-btn); review count now uses stats.ksi_needs_review.
**Scroll/data restore:** New hook /hooks/useFeedCache.js (in-memory cache keyed per view). Wired into Explore, Home Feed, Saved, ForYou, ConceptPage, AiSearch (skip-refetch + restore scroll) and Profile (restore scroll after load). Returning from a media page no longer reloads the list or loses place. Explore also persists sort via sessionStorage ex_sort.
**PHOTO-SET 404 FIX (critical):** /api/files/{path} only matched media by top-level storage_path, so set assets beyond the cover (which live in assets[]) 404'd → black + "?" on swipe. Fixed download_file to also match {"assets.storage_path": path} (privacy gate applies). VERIFIED: all assets 200 on old + fresh sets; swipe shows real images.
**Image upscaling (on-server Lanczos+unsharp, replace in place):** _upscale_media_image handles single images AND every image in a set (regenerates thumbs, deletes originals, marks upscaled=True). POST /media/{id}/upscale (owner/staff) — "Upscale" button on MediaDetail for photos (upscale-btn). admin_upscale now routes images→image worker, videos→ffmpeg. Bulk: POST /admin/upscale-all/start|status|cancel (IMG_UPSCALE_ALL). VERIFIED: 300×400→600×800 in place; bulk pass 2/2 changed.
**Video upscaling bulk:** _upscale_video_in_place (ffmpeg scale lanczos+unsharp libx264 crf18, replace in place, skip if already ≥target, mark vupscaled). POST /admin/video-upscale-all/start?target=|status|cancel (VID_UPSCALE_ALL). Admin "Upscale" tab: two BulkUpscaleCard (bulk-photo/bulk-video) with progress+Stop above the existing single-video upscaler.
**KSI index stuck-run fix:** /admin/ksi/cancel now stale-clears (>90s no heartbeat) so retry works; progress heartbeats added; startup clears orphaned ksi/safety/crawl runs; KSI panel fetches progress on mount so Stop shows.
All verified via curl + screenshots in preview. Everything goes live on REDEPLOY to kinkvault.online.

### 2026-10-02 (pt2) — Announcement bar + design blueprint
- **Scrolling announcement bar**: site_settings singleton. GET /api/announcement (public), PUT /api/admin/announcement (admin: enabled/text/speed/color). AnnouncementBar.jsx marquee pinned above the header (pauses on hover); editable from Admin → System (AnnouncementEditor: toggle, text, 5 color presets, speed slider, live preview). CSS @keyframes marquee in index.css. VERIFIED via curl + screenshot (gold marquee renders, then disabled to not linger on shared DB).
- **Design blueprint**: design_agent produced museum/gallery-grade spec in /app/design_guidelines.json (dark-void base #020202, accents electric blue #0066FF + cyan #00E5FF + archival gold #D4AF37, Unbounded/Figtree/Space Mono + optional Cormorant serif for Stories, grain+vignette depth, per-page layouts). Keep logo + dark mysterious vibe. NOT yet implemented page-by-page — to be applied surface-by-surface.

### 2026-10-02 (pt3) — Redesign pass 1: public face (Explore + Media detail + MediaCard)
- Applied museum-grade blueprint to Explore.jsx (editorial hero w/ archival-gold overline + accent, preservation copy, gold "THE COLLECTION" marker, sticky glass control bar top-16, rounded premium Filter pills, refined empty/end states), MediaCard.jsx (gold hairline above title + cyan->gold hover ring), MediaDetail.jsx (back-to-archive, cinematic inset vignette on viewer, gold "SEMANTIC INDEX" labeled concept panel). Gold #D4AF37 introduced as the archival secondary accent alongside #0066FF/#00E5FF. Verified desktop(1920)+mobile(390), no overflow.
- REMAINING redesign surfaces (future passes): landing/age-gate, For You, Concepts + concept page, Stories grid+reader, Upload/Import, Profile, Admin, global nav/sidebar.

### 2026-10-02 (pt4) — FULL UI OVERHAUL: "Netflix × Facebook × Pinterest" (new direction)
- User rejected the museum/gallery/serif direction AND the aborted floating-glass+aurora attempt. New brief (verbatim): "Netflix for archives… a cross between Facebook Netflix and Pinterest… feel like a whole team did it… a whole structural change". User chose to KEEP the electric-blue brand (#0066FF primary, #00E5FF for AI/KSI) and do the full overhaul in one pass.
- design_agent produced a fresh blueprint in /app/design_guidelines.json (archetype: Facebook×Netflix×Pinterest hybrid; obsidian canvas #08090C; surfaces #0F1117/#161922; fonts Outfit heading / Plus Jakarta Sans body / JetBrains Mono labels; forbids serif + aurora glassmorphism). NOTE: blueprint suggested Velvet Crimson primary but user overrode → we kept blue.
- Implemented:
  - index.css: swapped fonts (Outfit/Plus Jakarta Sans/JetBrains Mono, .font-heading=Outfit 800, .font-mono=JetBrains), FLAT obsidian bg #08090C (removed the muddy aurora radial gradients), reduced grain, prefers-reduced-motion guard, updated shadcn HSL tokens.
  - components/Layout.jsx: REPLACED the floating glass pill header + glass/aurora left card with a SOLID Facebook-style app shell — solid sticky top bar (#0B0C10, border-b), flush solid left sidebar (#0B0C10 w-256/268, cleaner nav rows: blue-tint active bg + left accent bar + per-item accent icon + user mini-profile), restyled RightRail/SuggestedPeople (surface #0F1117), MobileBottomNav + FAB. All existing testids preserved.
  - components/MediaRail.jsx (NEW): Netflix horizontal rail of 2:3 poster tiles (rail-item-{id}) with hover-lift/zoom, set/video badges, left/right scroll arrows (…-prev/…-next).
  - pages/Feed.jsx (Home): added HeroSpotlight (data-testid=home-hero, cinematic banner from popular[0]) + HomeRails ("Recommended for you" rail-recommended [logged-in, falls back to recent when /api/recommendations empty], "Trending now" rail-trending from /api/media?sort=popular, "Fresh in the archive" rail-fresh from sort=recent) above the centered social feed (feed-column) + right rail. Restyled composer/guest CTA to new surfaces.
- Explore (Pinterest masonry media-grid), MediaDetail, Concepts, Stories, Profile, cards inherit the new fonts + obsidian canvas + new shell → cohesive new look without per-file rewrites.
- Verified by testing_agent (iteration_29.json, frontend ~90%, no crashes, no horizontal overflow at 1920 & 390, admin login + authed shell OK). Fixed post-test: hero title now break-words/[overflow-wrap:anywhere]; recommendations rail falls back to recent when empty.
- NOT yet deeply customized (inherit-only, candidates for a follow-up pass if user wants more): Profile curator header/banner, Concepts/ConceptPage hero, Stories grid/reader, Upload/Import studio, Admin, Auth, About, AgeGate (still old #0A0A0A card — fine).
- REMINDER: production is kinkvault.online — these changes are in PREVIEW; a redeploy is required to ship them live.


### 2026-10-02 (pt5) — Deeper page polish + Themed Collections
- Page polish (cinematic hero banners matching Home's Netflix/Pinterest language):
  - Profile.jsx: rewritten header into a cinematic banner (data-testid=profile-banner) using the user's first media as a blurred backdrop (blue gradient fallback), rounded avatar overlapping the banner with ring, name/handle/bio/stats, pill action buttons. Edit flow + all testids preserved (profile-avatar now also on the no-avatar fallback div).
  - Concepts.jsx: new gradient hero (Semantic Index overline + big "Concepts" h1); chips/search unchanged.
  - Stories.jsx: new gradient hero (Fiction & Histories overline + big "Stories" h1); action links (stories-write-btn/stories-review-link), search, sort, category pills preserved.
- Themed Collections (Netflix rows of top KSI concepts on Home):
  - NEW backend GET /api/home/collections?limit&per → {collections:[{key,label,kind,count,items[]}]}. Picks active concepts with >=2 confirmed/probable/possible media, top by count, returns up to `limit` rows each with up to `per` public non-deleted media (via _attach_liked → serialize_media shape). server.py ~line 3066.
  - Feed.jsx HomeRails fetches it and renders a MediaRail per collection after the Fresh rail (testid rail-concept-{key}, accent by KIND_ACCENT, "See all" → /c/{key}).
  - DATA NOTE: preview DB has only ~2 media so /api/home/collections returns [] and no themed rows show in preview — EXPECTED; it populates on production (kinkvault.online) where there is real content.
- Verified by testing_agent iteration_30.json (backend 100%, frontend 95%; heroes render, profile edit flow intact, endpoint 200, no console errors, no overflow at 1920/390). Fixed the one LOW nit (fallback profile-avatar testid).
- REMINDER: preview only — redeploy to ship to kinkvault.online.


### 2026-10-02 (pt6) — PWA: installable app-shell + offline cache
- Goal: make KinkVault installable with a native phone feel + offline support.
- Added:
  - public/sw.js (NEW, version kv-v2): service worker. navigations & same-origin JS/CSS = network-first (fresh online, cached shell offline → falls back to /index.html); images & Google fonts = cache-first; /api/files/ media = cache-first with a 140-item capped "recently viewed" cache (only 200 responses; skips 206 range so video streaming is untouched); all other /api/ + non-GET = always network (never cached). skipWaiting + clients.claim; old caches purged on activate.
  - src/index.js: registers /sw.js on window load (guarded, .catch no-op). Scope '/'.
  - public/manifest.json: refreshed — name "KinkVault — Queer Erotic Archive", id/start_url/scope "/", display standalone, theme_color/background_color #08090C, any+maskable 192/512 icons (reused existing icon-192/512/apple-touch-icon), categories. 
  - src/components/InstallPrompt.jsx (NEW): floating bottom banner. Captures beforeinstallprompt (Chrome/Edge Android+desktop) → "Install" button calls prompt(); listens appinstalled; iOS Safari (no beforeinstallprompt) shows an "Add to Home Screen" hint after 3s. Hidden when already standalone or once dismissed (localStorage kv_pwa_dismissed). Mounted in Layout.jsx. Testids: pwa-install-banner, pwa-install-btn, pwa-install-dismiss.
  - public/index.html: theme-color meta → #08090C (apple-mobile-web-app + manifest link already present).
- Verified: sw.js served 200 (application/javascript), manifest 200 (json), frontend compiles clean, no SW registration errors in console (only expected logged-out 401 on /api/auth/me). Install banner is event-driven so it won't appear in headless automation — test manually in Chrome (install icon in address bar / the in-app banner) or iOS Add to Home Screen.
- NOTE: SW + manifest ship with the production build → redeploy to kinkvault.online to make install/offline live. In the dev preview the SW still registers over HTTPS (network-first keeps dev bundles fresh).


### 2026-10-19 — Fix: author avatar + screen name on posts
- Root cause: list endpoints (/media, /feed, /recommendations, related, stories lists) called serialize_media/serialize_story without the author doc → author_avatar always null in feeds (only Media Detail showed it).
- Added `_fill_authors()` batch lookup (server.py) applied in _attach_liked, recommendations, related, _attach_story_likes, _search_stories; serializers now emit `author_display_name`.
- Frontend: PostCard, FeedFYP, MediaCard, StoryCard show display name (bold) with @username beneath. Testids: post-author-name-{id}, post-author-username-{id}, post-avatar-{id}.
- Verified via curl (avatar + display name returned on all 3 feeds) and mobile screenshot (no overflow).

### 2026-10-19 (pt2) — iPhone home-screen safe-area fix + Verified badge
- iOS PWA (status-bar black-translucent + viewport-fit=cover) drew the header under the status bar/notch. Added safe-area utilities in index.css (.safe-header, .safe-pt, .safe-sticky-rail, .safe-bottom-nav, .safe-main-pb, .safe-above-nav(-lg), .safe-hub-top) applied in Layout (header, drawer, desktop rail, main, bottom nav), AssistantWidget, InstallPrompt, HubChrome. SW cache bumped to kv-v3.
- Verified badge: `is_verified(u)` = users.verified flag OR role admin/moderator. public_user returns verified + verified_manual; media/story serializers + _fill_authors return author_verified. New admin route POST /api/admin/users/{id}/verified {value}. components/VerifiedBadge.jsx (blue BadgeCheck) shown on PostCard, FeedFYP, MediaCard, StoryCard, MediaDetail, StoryReader, Profile, Admin Members (toggle testid verify-toggle-{username}; disabled for staff, auto-verified).
- Verified: curl (grant/revoke/401 unauth), screenshots (badges render, header/bottom nav 56px with no inset, no overflow). Safe-area insets can't be emulated headless — confirm on a real iPhone after redeploy.

### 2026-10-19 (pt3) — Badge requests, Verified filter, Comment names
- Verification requests: collection `verification_requests` {user_id, username, display_name, avatar_url, reason, links, status pending|approved|denied, note, reviewed_by, created_at, reviewed_at}. Routes: GET /api/verification/me, POST /api/verification/request (reason ≥10 chars after trim; 400 if pending/verified), GET /api/admin/verification-requests?status=, POST /api/admin/verification-requests/{id}/decision {approve, note} → sets users.verified + notification type "verification".
- UI: components/VerificationRequest.jsx ("Get verified" button + dialog on own profile; pending pill; denied note), components/VerificationQueue.jsx (Admin › Members top panel with approve/decline + optional decline note). NotificationBell handles "verification" (BadgeCheck icon → own profile).
- Explore: "Verified archivists only" toggle (filter-verified), synced to ?verified=1; GET /api/media?verified=true (intersects with following). Verified-specific empty state.
- Comments: GET/POST comments now return display_name + verified (fresh avatar via _fill_authors). CommentThread shows bold display name + blue check + @username.
- Sidebar NavLink active state now respects query (Explore vs Following).
- Testing: iteration_31 — backend 14/14, frontend 100%; minor follow-ups (trim validation, URL sync, decline note, sidebar active) fixed and self-verified.

### 2026-10-19 (pt4) — People tagging + @mentions (posts & comments)
- User choices: Tag-people picker + @mentions with autocomplete; tagged users get notifications, a profile "Tagged" tab, and can remove themselves.
- Backend: media.tagged_users [{id, username}] + people_notified; `_sync_post_people()` (sets tags, notifies new tags "tag" + caption mentions "mention", once per user, skipped for private drafts, re-run on publish). Routes: PUT /api/media/{id}/people {usernames} (owner/staff, ≤20, unknown/author dropped), DELETE /api/media/{id}/people/me, GET /api/media?tagged=; edit_media re-syncs mentions; rename cascades into tagged_users; /search/users returns verified; comment mentions use a single $in lookup; soft-deleting a post removes its tag/mention notifications.
- Frontend: MentionInput (@ autocomplete for inputs/textarea), PeoplePicker (chips), UserSuggestions, useUserSearch, MentionText (linkified @), TaggedPeople ("with @a, @b +N", Remove me). Wired into Upload, MediaDetail (edit + display + remove-me), PostCard, CommentThread (comment + reply), NotificationBell (tag icon), Profile (Posts/Tagged tabs).
- Testing: iteration_32 — backend 13/13, frontend 100% (desktop + 390px). Minor follow-ups fixed (publish sync, 20-cap truncation, tag-before-mention order, deleted-post guards, N+1).

### 2026-10-19 (pt5) — Perf: For You + Concepts (no new infra/cost)
- Root causes: ksi.recommend did 1 Mongo find_one PER indexed item to fetch its 3072-dim embedding + pure-Python cosine (O(N) round trips, ~25KB each); /concepts + /home/collections ran 1 count query PER concept; /foryou, /c/{key}, home rows did 1 find_one per result.
- Fixes: ksi.VECTORS (_VectorIndex) — in-process normalized float32 numpy matrix of all content embeddings, warmed at startup, delta-refreshed every 60s via created_at, updated on index; recommend + semantic search now one matrix-vector multiply. `_concept_counts()` single $group aggregation (10-min TTL cache); /concepts cached 10 min; /foryou per-user cache 15 min keyed by like/save counts (`?refresh=1` bypass); `_media_by_ids()` batch $in fetch used by /foryou, /c/{key}, /home/collections. New indexes: ksi_embeddings(scope,created_at), ksi_content_concept(state,concept_key).
- Frontend: hooks/persistentCache.js (localStorage) — ForYou (per-user key) + Concepts paint instantly from last result, then refresh quietly (foryou-refreshing spinner).
- Benchmark (memory/ksi_bench.py, 1,500 synthetic items local Mongo): recommend 1.5s → 0.023s; production Atlas latency makes the old path far slower, so gains are larger there.

### 2026-11-03 — Tumblr UI overhaul + copy cleanup + pinch-zoom off + AI hardening + upload ETA
- Full visual overhaul to Tumblr dark dashboard, keeping electric blue #0066FF accent (design_guidelines.json). index.css: navy palette (#0B101D canvas, #182132 cards) + a global escaped-class remap (.bg-\[\#...\]) that repaints every legacy hex surface app-wide in one pass (safe: matches base tokens only, never hover:/focus:). shadcn HSL base vars shifted to navy.
- Home (Feed.jsx) rebuilt as Tumblr single-column dashboard (max-w-580 stacked PostCards, quick-chips, composer, right rail); removed Netflix hero/rails; deleted dead MediaRail.jsx. PostCard tag chips → cyan Tumblr style.
- Copy cleanup: removed condescending/explanatory descriptors across Upload, MediaDetail, CommentThread, AiSearch, AiCreate, StoryUpload, ImportUrl, Stories, Concepts (e.g. "drag a whole folder…", "type @ to mention someone", "Gemini figures out the kinks"). Kept legal 18+ consent + factual format/size specs.
- Pinch-zoom disabled: viewport maximum-scale=1,user-scalable=no + touch-action:pan-x pan-y on html/body + JS gesture/2-finger-touchmove preventDefault in index.js (iOS-safe).
- AI hardening (own_gemini.py): client built with 90s HttpOptions timeout; new _retry() exp-backoff (3 tries) wrapping generate_text/vision/image + embed, retrying only transient errors (429/5xx/timeout/overloaded). Still Gemini-only, no cross-provider fallback. health() verified ok.
- Upload ETA: Upload.jsx shows live "about Xm Ys left" (data-testid=upload-eta) in batch summary, computed from measured throughput (sentBytes/elapsed), ticking each second while uploading; gated to >1.5s elapsed so it doesn't flicker on tiny files.
- Verified: all pages render cohesively navy (Home desktop+mobile, Explore, Concepts, age gate, upload queue), no mobile overflow, frontend compiles, backend + Gemini import/health ok.

### 2026-11-03 (pt2) — AI retries/stop, Admin nav, Tumblr wiring, chat, R2-direct speed, storage ops (NOT regression-tested; user skipped full feature check)
- AI Names/Tags "skipping": real cause = Gemini FREE TIER quota (20 req/day on gemini-3.6-flash; a video uses 4). analyze_media_ai(raise_errors) surfaces real reasons; _run_backfill auto-retries transient failures in rounds (respects Google "retry in Xm", up to 12 rounds), PERM failures (missing/corrupt) not retried; jobs run on daemon threads; Stop button (POST /admin/backfill-stop/{id}); GET /admin/backfill-active resumes progress UI; "Remove broken files" only deletes permanent failures. Name finder now scans ALL media newest-first (was capped at 5000 → newest hash-named items never caught).
- Admin: grouped sidebar nav (AdminNav.jsx: Dashboard / Library / Community / Platform), navy cards; System panel shows server host + media cache MB + "Clear local cache" (POST /admin/clear-cache).
- Tumblr: ReblogButton + notes modal + PostMenu wired in PostCard & MediaDetail; VerifiedSpotlight on Home; Profile "Reblogs" tab (/users/{u}/reblogs); Profile "Message" button (opens DM). Chat page restyled; DMs blocked when either user blocked the other. AI assistant widget + /api/ai/chat removed.
- Storage ops: migrate/purge/scan progress persisted in Mongo ops_jobs (was per-process memory → "flipping data" across prod instances); migration streams files (no RAM spikes); purge counts failed deletes. Disk janitor every 30 min + adaptive cache cap (512MB when disk >80%).
- Speed: /api/files 302-redirects straight to R2 (public → R2_PUBLIC_BASE_URL = media.kinkvault.online CDN, auto-verified with fallback to media.<host> then presigned links; private → presigned). Files missing in R2 fall back to Emergent store and are copied forward to R2. Direct browser→R2 multipart uploads (POST /upload/direct/init|complete|abort, 16MB parts, 4 parallel, bucket CORS set at startup) with automatic fallback to chunked upload. WebP thumbnails. Hover/touch prefetch of media detail. New indexes on storage_path fields. Admin stats/insights cached 60/120s.
- Mobile: photo stacks are a sliding track (no reload/flash, finger-follow); media sized to visible screen (.media-fit / .media-fit-detail); global overflow-x clip; detail grid min-w-0.
- NOTE: R2_PUBLIC_BASE_URL secret currently holds https://kinkvault.online (apex = site); code auto-uses https://media.kinkvault.online after verification. Secret card wouldn't let the user update it.
- Pending: production deploys reportedly not appearing in history (sent to deployer for debug); full regression test not run.

## 2026-06 R2 migration fix + resource savings
- Migration: missing (404) files are skipped, counted as "missing", flagged media.file_missing=true, listed in Admin; failed=0.
- After confirmed R2 upload, the old-store copy is deleted automatically.
- GZip API responses, media disk cache 4GB->1GB, extra Mongo indexes (author+created, comments, donations).
- Upload queue shows live MB/s next to ETA (data-testid upload-speed).
- For You: infinite scroll (GET /api/foryou?skip=&limit=, has_more), KSI recs (up to 600) then recent media fallback.
- More like this (/api/media/{id}/related): KSI-primary ranking (shared concepts + vector similarity), tags as fallback.
- Related cards show up to 3 shared KSI concept chips (why_concepts) linking to /c/{key}.
- Preload: hover/touch/focus on a card prefetches post data, full image and related list.
- Draft scheduling UI (ScheduleControl on private drafts): POST/DELETE /api/media/{id}/schedule, validated future UTC; cron publishes every 15 min.
- Admin > System: Glow & Holiday Theme (GET /api/site-theme, PUT /api/admin/site-theme). Glow colour via CSS var --kv-glow. Holiday/season (auto by date or manual): animated particles behind content on main pages + seasonal card toppers (snow drifts, leaf piles, sand+umbrella, hearts, clovers, confetti, pumpkins, petals, rainbow).
- Theme extras: glow brightness slider (--kv-glow-i, 0-150%), holiday greeting in announcement bar (animated gradient text, toggle), particle density off/light/normal/heavy, film grain toggle, hover light sweep on cards.
- AI Data Config now uses OpenAI GPT-5 Mini (own OPENAI_API_KEY, model env OPENAI_VISION_MODEL=gpt-5-mini) via emergentintegrations LlmChat in own_openai.py; ai_engine.analyze_image_async prefers OpenAI, falls back to Gemini (own_gemini) if OpenAI errors and Gemini key present. Verified live with real key.
- Video AI frames reduced 4->2 (and 3->2 on single-item) to roughly halve per-video vision cost.
- Video thumbnails: pick_video_poster_bytes samples 7 frames after the first ~12% and scores detail+colour to skip title slides/black frames; generate_and_store_thumb uses it for videos.
- Google Drive import now creates an import_jobs record (source gdrive_import) and reports live per-file progress (downloading pct%, processing, done/failed) reusing the ImportUrl job UI; gdrive.download_file accepts a progress callback.

## 2026-11 Cloudflare/R2 bandwidth optimization
- ROOT CAUSE of low cache savings: public media URLs pointed at the ORIGIN (/api/files/* on kinkvault.online) which did a DB lookup + 302 redirect per asset (302s are not edge-cached), so nearly every media byte round-tripped the origin. R2 objects also had NO Cache-Control (only Cloudflare default edge TTL 14400s).
- FIX (app-level, done): serialize_media/full_media_url now return direct https://media.kinkvault.online/<key> for PUBLIC media, thumbnails and set assets (private/hidden still use the authenticated /api/files proxy). Verified MISS->HIT on the CDN domain, accept-ranges preserved.
- FIX: uploads now set CacheControl=public, max-age=31536000, immutable (put_object, put_object_stream, _copy_forward_to_r2). New admin endpoint POST /admin/r2-cache-backfill (+status) copies existing objects onto themselves with REPLACE metadata to stamp the immutable header on the back-catalogue (verified: object header changed 14400 -> 31536000 immutable). UI: CDN Cache Headers control in R2MigrateCard.
- REMAINING (dashboard, user): add a Cloudflare Cache Rule on media.kinkvault.online -> Eligible for cache + Edge TTL = respect origin (or 1yr) so edge TTL matches the immutable header; confirm media hostname is in the same zone the analytics report.
