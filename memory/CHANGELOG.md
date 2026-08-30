# KinkVault — Changelog

## 2026-08-30 (later 2) — KSI becomes the core: bulk index, KSI-powered search, tag removal
- **Bulk index whole library**: `/api/admin/ksi/reindex?all=true` runs a resumable background job over
  every item with live progress (`/api/admin/ksi/progress`) + cancel (`/api/admin/ksi/cancel`).
  Admin KSI panel: "Index entire library", progress meter, Stop.
- **KSI powers public search**: new `POST /api/ksi/search` (semantic embeddings + ontology concepts,
  with a title/caption keyword fallback for coverage). AI Discover (`AiSearch.jsx`) now calls it.
- **Tag fields removed**: Upload page no longer has a tags input ("KSI organizes automatically").
- **Purge legacy tags**: `POST /api/admin/ksi/purge-tags` unsets `media.tags` everywhere (KSI evidence
  kept). Admin button with confirm. Ran on preview (120 cleared). With tags gone, tag chips no longer render.
- ⚠️ Production order: redeploy → **Index entire library FIRST** (copies tags into KSI evidence) → then Purge.

## 2026-08-30 (later) — KSI Phase 3b: embeddings + vector search + corrections + ontology editor
- **Embeddings + vector search**: `own_gemini.embed_text` (gemini-embedding-001, 3072-dim). KSI indexing
  now stores a semantic embedding per item in `ksi_embeddings`. `ksi.search` = hybrid **in-Mongo cosine**
  (interim, swappable) + ontology-concept lexical boost. Shadow endpoint `POST /api/admin/ksi/search`
  (does NOT touch production search). Admin KSI panel has a shadow search box. Verified.
- **Tag Corrections**: `POST /api/admin/ksi/content/{id}/correct` (confirm/add/remove) → sets the concept
  to CONFIRMED@1.0 (or CONTRADICTED), writes a human evidence row, and appends to append-only
  `ksi_corrections` (future training data). Inspector has ✓/✗ buttons per concept. Verified.
- **Ontology Editor**: `POST /api/admin/ksi/ontology` (upsert), `/ontology/{key}/deactivate`,
  `/ontology/merge`. Admin form to add concepts (key/label/kind/synonyms). Verified.
- Deferred: **Recommendations Engine (Phase 4)** — user-interest vector + diverse "For You" + "Why
  recommended?" — a large phase to build next on its own.

## 2026-08-30 — KSI (KinkVault Semantic Index) Phase 3a + per-feature model switcher + key health + rename fix
- **KSI Phase 3a (shadow, accuracy-first)** — `ksi.py` + new collections (`ksi_concepts`,
  `ksi_evidence`, `ksi_content`, `ksi_content_concept`, `ksi_review_queue`, `ksi_runs`).
  Evidence-weighted model: text sources (filename/title/description/existing tags) + one structured
  Gemini vision observation pass → ontology mapping → modular arbitration engine (support vs
  contradiction, source weights, model agreement, ontology exclusivity) → states
  CONFIRMED/PROBABLE/POSSIBLE/UNKNOWN/CONTRADICTED + roles + Concept DNA. Seeded ~42-concept
  hierarchical ontology. Never edits the media doc's own tags. Low-confidence/contradiction/refusal → review queue.
  Endpoints: `/api/admin/ksi/{reindex,stats,ontology,review,content/{id}}`. Admin "KSI" tab with stats,
  sample-index button, review queue, and "Why was this tagged?" evidence inspector. Verified end-to-end.
  Vector/embeddings + hybrid KSI search = Phase 3b (next). Interim vector store = in-Mongo cosine.
- **Per-feature Gemini model switcher** — `settings` doc `ai_config`; own_gemini resolves a model per
  feature (tagging/descriptions/stories/search/chat/image). Endpoints `/api/admin/ai/{config,models,health}`.
- **Key health probe** — `/api/admin/ai/health` (free list-models probe).
- **Rename fix** — `_is_generic_title` now catches filename-style titles (`Foo_scene1_mobile`,
  `xxx_source`, random slugs) so AI names replace them (forward + via "Generate AI Names" backfill).

## 2026-08-29 — AI features moved to the owner's OWN Google Gemini key (no Emergent key)
- New `own_gemini.py` (google-genai SDK) — text (`gemini-3.6-flash`), vision, and image
  generation (`gemini-3.1-flash-image`) using `GEMINI_API_KEY` from .env. NO fallback to the
  Emergent universal key (per user request).
- Rewired ALL AI call sites off `emergentintegrations`: `ai_engine.analyze_image_async`
  (vision tagging), `story_ai.analyze_story_async` (story scan), and `gemini_features`
  (expand_search_query, generate_description, chat_stream, generate_image).
- Sync SDK wrapped with `asyncio.to_thread` in async handlers. Verified live on the user's key:
  tagging, AI search, story scan, and image gen all succeed.
- ENV (preview) added: GEMINI_API_KEY, GEMINI_TEXT_MODEL=gemini-3.6-flash,
  GEMINI_IMAGE_MODEL=gemini-3.1-flash-image.
- ⚠️ PRODUCTION must add GEMINI_API_KEY (+ optional model vars) and redeploy, or live AI
  features will error (no fallback by design). Cost now bills to the user's Google account
  (Gemini Flash — far cheaper, free daily tier).

## 2026-08-29 — Photo Sets (multi-image/video posts) + Discord slash-command bot + backfill hardening

### Photo Sets / albums (images + videos in one post)
- Backend: media docs gain optional `assets[]` (each {storage_path, thumb_path, media_type, ext, order}),
  `is_set`, and cover fields mirror `assets[0]` for full back-compat with feed/thumbnails/AI/OG.
- New `POST /api/media/set` (multipart, 2–30 files) → one media doc + background `process_set_media`
  (per-asset thumbnails, cover thumb, AI-tags the set from its first image).
- `serialize_media` now returns `is_set`, `asset_count`, `assets[]` (url/thumb_url/media_type).
- Frontend: `components/MediaCarousel.jsx` (swipeable, counter N/total, arrows, dots for cards,
  thumbnail strip for detail). Wired into `MediaDetail` (detail view) and `PostCard` (feed).
  `MediaCard` shows a Layers + count badge. `Upload.jsx` has a "Combine into one post (set)"
  toggle + set-title field → posts to `/api/media/set`.
- Verified: set upload (curl), detail carousel (screenshot), upload toggle (screenshot).

### Backfill / bulk AI tools hardening (the "it skips + Cloudflare errors" report)
- Root cause of intermittent failures = Emergent Universal LLM key running out of balance
  (tagging/naming/descriptions all share it). No code bug. Guidance: add balance / auto top-up.
- `backfill-ai` & `backfill-thumbnails` now count first then defer the heavy DB scan to a
  background task (`_fetch_and_backfill`, lightweight projection) → POST returns instantly,
  fixing Cloudflare 100s timeouts on large libraries.
- Skips now carry a `reason` (surfaced in Admin "View skipped"): "original file missing in
  storage", "could not generate a thumbnail", "could not read a frame to analyze", etc.
- Storage reads normalise keys (`_norm_key` strips a leading "/") + `object_exists` HEAD pre-check
  so missing files skip WITHOUT wasting an AI call.

### Discord importer + slash-command bot
- REST importer `discord_import.py` (paginated full-history attachment fetch, Bot token in .env).
- Admin endpoints: `/api/admin/discord/{status,check,import}` + `/api/admin/discord/import/{job}`.
  Admin → **Import** tab UI (channel id + tags + live progress).
- Internal bot endpoints (shared-secret): `/api/integrations/discord/archive` + `/job/{id}`.
- `discord_bot.py` (discord.py 2.7.1) slash commands: `/archive`, `/archive_channel`,
  `/archive_status`, `/help` (Manage-Server gated). Reads `BOT_BACKEND_URL` so it can target
  preview OR production. `discord_bot.env.example` provided for the user's own server.
- Ingest: docs (.txt/.pdf/.docx/.html) → Stories (AI scan + safety); images/videos → Media library.
- Supervisor program `discord_bot` (autostart=false; started manually, currently pointed at
  https://kinkvault.online as a temporary bridge). NOTE: a persistent bot process can't run
  inside the Emergent deployment itself — for permanence the user runs discord_bot.py on their
  own server. Only one instance per token (Discord gateway limit).
- ENV set in PREVIEW .env: DISCORD_BOT_TOKEN, DISCORD_BOT_API_SECRET, BOT_BACKEND_URL.
  Production already has DISCORD_BOT_TOKEN + DISCORD_BOT_API_SECRET (verified via live endpoint).

### Stories (earlier this session)
- Upload erotic fiction/personal histories (.txt/.pdf/.docx/.html + paste), bulk or single.
- AI (Gemini) generates title/summary/tags/category + safety verdict. Two-tier local pre-screen:
  unambiguous CSAM → hard block (never stored); softer minor signals → review queue; else AI judges.
- Pages: `/stories` (browse), `/stories/upload`, `/stories/:id` (reader), `/admin/stories` (review).
  Stories included in `/api/ai/search`. Sidebar nav link added.
- Backend: `story_ai.py`, `stories`/`story_likes`/`story_jobs`/`stories_blocked` collections.
