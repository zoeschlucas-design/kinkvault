# KSI — KinkVault Semantic Index — Technical Implementation Plan

Status: PLAN (awaiting user sign-off on Phase 1 scope + vector-store decision). Nothing in
production search/recs changes until KSI is validated in shadow mode.

## 1. Audit findings (current system)
- **Backend**: FastAPI monolith `server.py` (~5.2k lines) + `ai_engine.py` (Gemini vision tagging),
  `gemini_features.py` (search-query expansion, description, chat, image gen), `own_gemini.py`
  (owner's Gemini key; per-feature model switcher already added), `story_ai.py`.
- **DB**: MongoDB 7 self-hosted. `media` docs carry a **flat** `tags[]`, `category`, `ai_caption`,
  `title`, `ai_analyzed`. Likes/comments/saves/follows/watch_events collections exist.
- **Tagging**: one Gemini vision pass → tags/category/caption/title written directly onto the media
  doc. No provenance, no confidence, no regions, no contradictions. This is the root of the
  "hallucinated / over-tagged / wrong material" problems.
- **Search**: `/api/ai/search` = Gemini expands the query to tags/keywords, then keyword/tag overlap
  scoring in Python over the flat tags. No embeddings, no ontology, no rerank.
- **Recs**: feed ranking is recency/engagement + tag overlap. No user-interest vector, no diversity.
- **Storage**: Cloudflare R2. **Scale today**: ~120 media in preview (larger in prod).

## 2. Infrastructure reality (section 42 — no faking)
| Capability | Status | KSI plan |
|---|---|---|
| Text/vision LLM | Gemini (owner key) ✅ | VisionProvider = structured Gemini "observations" |
| Embeddings | Gemini `gemini-embedding-001` ✅ | EmbeddingProvider (real) |
| Vector index | ❌ no Atlas/pgvector/Qdrant | **DECISION NEEDED** (see §7) |
| Object detection / segmentation | ❌ none | ObjectDetectionProvider interface + Gemini-region fallback + `mock` |
| Material/specialist classifiers | ❌ none | ClassificationProvider interface + Gemini fallback + `mock` |
| OCR | ❌ none (Gemini can read text) | OCRProvider interface, Gemini-backed |
All providers record `{provider, model, version, ts}`; specialist ones ship as pluggable stubs so
real models drop in without schema change.

## 3. KSI data model (new collections, Mongo; provenance-first, no flat tag table)
- `ksi_concepts` — ontology node: `{_id, key, label, kind(material|object|action|environment|
  presentation|body|attire|other), parents[], children[], synonyms[], aliases[], related[],
  exclusive_with[], active, ontology_version}`
- `ksi_concept_edges` — typed graph edges `{from, to, type(subtype_of|related_to|associated_with|
  excludes), weight}` (denormalized from concepts for graph queries)
- `ksi_content` — one per media: `{media_id, status(uploaded|processing|analyzing|indexing|indexed|
  needs_review|failed), concept_dna{dim:score}, model_versions{}, indexed_at, ontology_version}`
- `ksi_evidence` — one row per (content, concept, source): `{media_id, concept_key, source
  (vision|material|region|filename|title|description|ocr|existing_tag|behavior), value, confidence,
  region_id?, model{provider,name,version}, supports[], contradicts[], created_at}`
- `ksi_content_concept` — arbitrated result: `{media_id, concept_key, state(CONFIRMED|PROBABLE|
  POSSIBLE|UNKNOWN|CONTRADICTED), confidence, role{present,worn,held,attached,primary_subject,
  background,...}, evidence_ids[], classification_version, updated_at}`
- `ksi_regions` — `{media_id, bbox[x,y,w,h], label, area_frac, concepts[]}`
- `ksi_embeddings` — `{media_id, scope(image|region|description|concept|keyframe), vector[],
  dim, model, model_version, content_version, created_at}`
- `ksi_corrections` — `{media_id, concept_key, from, to, source, reason, ts, model_version,
  ontology_version}` (append-only)
- `ksi_review_queue` — `{media_id, reasons[], priority, created_at, resolved}`
- `ksi_user_interest` — `{user_id, vector{concept:score}, updated_at}` (aggregate, decayed)
- `ksi_interactions` — `{user_id, media_id, type, weight, ts}` (feeds interest + evaluation)
- `ksi_model_versions`, `ksi_eval_set`, `ksi_search_log`, `ksi_rec_log` — versioning + evaluation.
Indexes: `ksi_content.status`, `ksi_content_concept.{concept_key,state,confidence}`,
`ksi_evidence.{media_id,concept_key}`, `ksi_embeddings.media_id`, `ksi_user_interest.user_id`.

## 4. Evidence arbitration (modular, configurable — not hard-coded)
`arbitration.py` with a registry of scorers each returning a per-concept contribution:
source-reliability weights (configurable dict, versioned) × source confidence, + model-agreement
bonus, + region-localization bonus, + ontology-consistency (exclusive_with penalty), − contradiction
penalty, then calibrate → final confidence. State thresholds configurable
(e.g. ≥0.8 CONFIRMED, 0.55 PROBABLE, 0.35 POSSIBLE, contradictions>support ⇒ CONTRADICTED, tie⇒UNKNOWN).
Every result stores the evidence breakdown → powers "Why was this tagged?".

## 5. Concept DNA
Derived from arbitrated concepts grouped by ontology `kind` → `{material:{rubber:.94,leather:.12},
footwear:{boots:.98}, environment:{industrial:.71}, presentation:{solo:.88}}`. Precomputed, stored on
`ksi_content.concept_dna`. Used by search, clustering, recs, similarity.

## 6. Indexing pipeline (async, tiered for cost — section 27/41)
Upload → store (unchanged, instant success) → enqueue `ksi_index_job`. Worker stages:
1) gather cheap evidence (filename/title/description/existing tags → low-confidence evidence)
2) 1 structured Gemini vision "observation" pass → concept candidates + regions + roles + per-item confidence
3) embeddings (image + description) via Gemini
4) ontology mapping (candidates → concept keys via synonyms/aliases; unknown → review + suggested concept)
5) arbitration → `ksi_content_concept` + Concept DNA
6) status→indexed, or needs_review when low-confidence/disagreement/contradiction/new-concept.
**Tiering**: cheap pass first; expensive region/specialist passes ONLY when confidence low or models disagree.
Jobs run on the existing BackgroundTasks now; designed to move to a real queue/worker for scale.

## 7. Search & recs (shadow first)
Hybrid: query understanding (Gemini) → ontology expansion (bounded by edge type/weight) → lexical
(tags/title) + vector (cosine over `ksi_embeddings`) + graph → candidate pool → reranker (confidence,
Concept-DNA match, interest vector) → results. Recs: interest-vector + semantic + visual similarity +
compatibility + novelty/diversity (MMR), mix configurable (70/20/10). Both exposed under **new**
`/api/ksi/*` endpoints running PARALLEL to current search; production `/api/ai/search` untouched until A/B proves KSI better.

### Vector store DECISION (blocker for §7)
- **A. Interim in-app cosine** over vectors stored in `ksi_embeddings` (no new infra; fine ≤ ~100k
  items; ships now). Abstracted behind `VectorIndex` so we swap later. ← recommended for Phase 3.
- **B. Qdrant / pgvector** dedicated service (needs provisioning; scales to millions).
- **C. MongoDB Atlas Vector Search** (requires migrating the DB to Atlas — biggest change).

## 8. Admin (KSI console) — phased
Concept/ontology CRUD + merge/split; review queue; evidence inspector ("Why tagged?"); correction
tool (append-only); model comparison; reindex controls; search/rec debug ("Why recommended?");
indexing stats/observability. Folds in the per-feature **model switcher + key health** already built.

## 9. Migration & backward compat
Import existing `media.tags` → `ksi_evidence(source=existing_tag, confidence≈0.4)` (evidence, not
truth). Existing tags/search keep working. KSI populated in shadow. No destructive changes.

## 10. Phases (each validated + tested before next)
- **P3a (first build, this track)**: collections + ontology seed (~150 kink concepts w/ hierarchy) +
  migration of existing tags to evidence + EmbeddingProvider + one structured Gemini observation pass +
  arbitration + Concept DNA + status field + "Why tagged?" admin view. Runs on a **sample**, shadow only.
- **P3b**: `VectorIndex` (option A) + hybrid `/api/ksi/search` shadow + eval harness (precision/recall
  vs a small hand-labeled set).
- **P4**: interest vector + rec engine + diversity + "Why recommended?" + interaction logging.
- **P5**: full admin console (ontology editor, review queue, corrections, model versioning, A/B).
- **P6**: A/B in production, gradual cutover with rollback.

## 11. Risks / mitigations
- Cost blowup → tiered processing + batch + only-when-needed specialist passes + admin cap.
- Vector scale → abstraction now, managed store when volume demands.
- Gemini refusals on explicit content → same safe-fallback pattern (state=UNKNOWN, queue review).
- Scope → strictly phased; production search/recs stay on the current engine until A/B wins.
