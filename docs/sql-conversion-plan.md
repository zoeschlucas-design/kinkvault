# Relational D1 conversion plan

Status: plan only. This document does not create tables, write D1, deploy, or flip a flag.

Snapshot: 2026-12-07, read-only. Counts drift as soon as the preview overlay accepts another write. The backfill below is repeatable, so a later run replaces these numbers with a fresh merge.

Worker `kinkvault-cloud-preview` serves https://kinkvault.online. The Python API runs in the container. D1 is reached only through the Worker bridge. Two databases:

| Database | Binding | Role | API file size |
| --- | --- | --- | --- |
| `kinkvault-recovery-dec02` | `RECOVERED` | Immutable recovered catalog. The app never writes it. | 536.8 MB |
| `kinkvault-preview-edits-dec04` | `PREVIEW` | Every live insert, update, and delete since recovery. | 157.9 MB |

A third database, `kinkvault-staging`, exists and is 53 KB. It is outside this path. Leave it alone.

The recovered file is above the Workers Free 500 MB database cap, so this account is on Workers Paid limits: 10 GB per database, 30-day Time Travel, 25 billion rows read and 50 million rows written included per month. Prices below are the D1 prices published on 2026-12-07.

## Guardrails

- Anonymous edge cache stays the five GETs in `cloudflare/public-cache.mjs`: `/api/tags/popular`, `/api/spotlight/verified`, `/api/users/suggested`, `/api/site-theme`, `/api/announcement`. A request with `Authorization` or an `access_token` cookie skips that cache. Every other response stays `private, no-store`. KSI routes stay out of that cache.
- `password_hash`, `google_sub`, reset and verification `token_hash`, and push-subscription `endpoint` / `keys.auth` / `keys.p256dh` become columns. Logs, checksum rows, docs, and list responses never print those values. The authenticated profile projection stays the existing `public_user` function. List and cached responses do not gain credential fields.
- Visibility predicates stay the PR #2 rule: a bool is public-excluding only when it is JSON `true`. Absent, `false`, and JSON `null` are not `true`. In SQL that is `banned IS NOT 1` (and the same for `is_deleted`, `hidden`, `is_private`). A `NOT NULL DEFAULT 0` column would change results for rows that never stored the field.
- Vectorize id stays the media id. This plan does not create an index, embed, or upsert.
- R2 object keys stay the current `storage_path` and `thumb_path` strings. No copy, no rename.
- Recovery rows stay. They are the byte archive and the checksum source. Dropping them is not a stage in this plan.

## How the adapter works today

`recovery_documents` stores one canonical extended-JSON payload per `(collection, document_id)`, plus `sha256`, `payload_bytes`, and `chunk_count`. Payloads that the importer split live in `recovery_chunks` `(collection, document_id, part)` and the parent payload is NULL. `recovery_collections` holds the importer's expected count (49 names). `recovery_identity` holds one row.

`preview_documents` stores the latest full payload, or a tombstone (`deleted = 1`, payload NULL). `preview_revision`, `preview_operations`, and `preview_receipts` make a commit idempotent. A trigger aborts a commit whose expected revision does not match.

The container's `ensure()` keyset-pages the recovery collection, checks `sha256` and byte length, stitches chunks, then applies the overlay. Reads and writes hit that disposable SQLite snapshot through a Mongo-shaped API (`sql_compat.py`). Writes commit back only to `PREVIEW`, in batches of at most 95 documents. The bridge refuses a single document over 1,500,000 bytes. D1 itself refuses a row over 2,000,000 bytes.

PR #2 (`0b930b1`) moved keyset paging and a provably-equivalent filter/sort/aggregate path onto that snapshot. The expression indexes in `migrations/d1/` are not in either database: `sqlite_master` on 2026-12-07 lists the tables and the preview revision trigger, and no secondary indexes. The primary key `(collection, document_id)` already supports the keyset page. Relational indexes replace those expression indexes; applying `001` / `002` is optional and independent.

PR #3 (`8f64021`) added hybrid KSI search on top of the same adapter. It did not change the document tables.

Extended JSON, confirmed on live rows: `_id` is `{"$oid": ...}` except where the id is already text. Whole-number counters such as `likes_count` are `{"$numberInt": ...}` on all 14,114 media rows. Bools are real JSON `true` / `false`. Most timestamps are ISO text. Some job documents store timestamps as extended-JSON dates instead. The codec has to accept both.

Explicit JSON `null` and a missing key are different. Examples on the recovered base: `comments.parent_id` is null on 8 rows, text on 1, and absent on the rest; `media.category` is null on 68 rows and absent on about 2,011. SQLite NULL is one value. Promoted columns use NULL for absent. An explicit JSON null is recorded in the `extras` object so a later round-trip can rebuild it. `$exists` in the current archive is rare (storage and thumbnail checks). Those fields stay promoted plus `extras`.

## Inventory

Recovered documents: 220,245. Chunk parts: 47,801, across 3,331 documents whose payload is NULL. Overlay documents: 15,275, of which 2,437 are tombstones (1,355 `ksi_evidence`, 1,070 `ksi_content_concept`, 12 `upload_sessions`). Overlay operations and receipts: 15,620 each. Overlay revisions: 14 collections.

The live row is the recovered document, replaced or removed by the overlay row with the same id. Overlay media (5,710) and embeddings (3,421) are mostly replacements of recovered ids, not a second catalog. Exact merged counts are a backfill output, not this snapshot. The cost model below uses the recovered document as the row to insert and treats the overlay as an update of that row, with a ceiling for ids that exist only in the overlay.

`payload_bytes` for recovered embeddings is 329,311,359 (every one of the 3,258 rows is 14 chunks). The live copies are the 3,421 overlay rows, average about 40 KB, inline, model `@cf/baai/bge-large-en-v1.5`, scope `content`, `vector` length 1024 on every row. Vectorize index `kinkvault-ksi-bge-v1` has 3,421 vectors, 1024 dimensions, cosine, no metadata indexes, processed through 2026-12-06. Those three counts match. There is no v2 index.

Largest recovered payload: a `crawl_jobs` document of 2,182,269 bytes. That is over the 2 MB D1 row limit, so it cannot become one TEXT column. Stories max out at 459,396 bytes and fit. Chunking in the recovered embeddings is an import split of ~100 KB documents; the live overlay already stores them as one row.

Key scans skipped NULL payloads (the chunked parents). Embedding shape was taken from the overlay, where every row is inline.

### Counts and shape

`docs` is the recovered count. `overlay` is non-tombstone preview rows. `tomb` is preview deletes. `chunked` is recovered parents with a NULL payload.

| Collection | docs | chunked | overlay | tomb | Shape |
| --- | --- | --- | --- | --- | --- |
| notifications | 70,808 | 0 | 123 | 0 | Flat. `user_id` text on every row. `read` bool. `media_id` text or null. |
| ksi_evidence | 55,061 | 0 | 1,746 | 1,355 | Flat plus `model` `{provider, name, version}` and arrays `contradicts` (20,526 rows) and optional `region`. |
| ksi_content_concept | 40,231 | 0 | 1,488 | 1,070 | Flat. `breakdown` object on every row: `agreement` text, `contradiction` object, `evidence` array, `support` object, `human` text on 14. |
| thumbs | 21,273 | 0 | 11 | 0 | `storage_path`, `content_type`, `is_deleted` false on every row. R2 key only. |
| media | 14,114 | 0 | 5,710 | 0 | Wide. See below. Recovered visibility, before overlay: 1,641 `is_deleted`, 163 `is_private`, 1 `hidden`, 6 `featured`. A row can carry more than one flag; 1,711 rows have at least one of deleted, private, or hidden. |
| ksi_content | 6,316 | 0 | 164 | 0 | One per media. `concept_dna` is a map of kind to a nested score object. Kinds seen: attire, body, environment, presentation, action, material, object, footwear, headwear. `model_versions` object. `notes` text. |
| ksi_review_queue | 3,891 | 0 | 164 | 0 | `reasons` array. `resolved` true on 3,884, false on 7. |
| ksi_embeddings | 3,258 | 3,258 | 3,421 | 0 | Live row is the overlay. `vector` number[1024], `dim`, `model`, `scope`, `text`, `media_id`. |
| ksi_concepts | 1,555 | 0 | 0 | 0 | Text id. `parents` and `synonyms` arrays. `kind`, `label`, `active` true on every row. 1,476 marked discovered. |
| ksi_concept_suggestions | 1,493 | 0 | 0 | 0 | Text id. `sample_media_ids` array. Status, counts, confidence. |
| watch_events | 630 | 0 | 0 | 0 | `tags` array: 4,929 elements, max 23. `dwell_ms` extended-JSON number. |
| likes | 520 | 0 | 0 | 0 | `(user_id, media_id, created_at)`. |
| backfill_jobs | 221 | 4 | 0 | 0 | Job progress. `skipped` array on 205. Timestamps are often extended-JSON dates. |
| stories | 201 | 48 | 2 | 0 | `text_content` is the large field. `tags` array on every row. `hidden` false on every recovered row. 6 `is_deleted`. |
| messages | 126 | 0 | 0 | 0 | Flat. 6 rows also have `attachment_path`, `attachment_name`, `attachment_type`. |
| saved | 118 | 0 | 0 | 0 | `(user_id, media_id, created_at)`. |
| email_verifications | 57 | 0 | 0 | 0 | `token_hash`, `expires_at`, `used` bool. Credential-bearing. |
| users | 53 | 0 | 5 | 0 | See auth. |
| follows | 49 | 0 | 0 | 0 | `(follower_id, following_id, created_at)`. |
| crawl_jobs | 41 | 16 | 0 | 0 | `items` array. One payload is 2.18 MB. |
| import_jobs | 31 | 4 | 0 | 0 | `items` array. `private` bool. |
| discord_jobs | 23 | 0 | 0 | 0 | Legacy. No writer in the current native archive. Keep the rows. |
| ksi_corrections | 20 | 0 | 0 | 0 | Append-only. `from` and `to` are objects. |
| reblogs | 18 | 0 | 0 | 0 | `(user_id, media_id, author_id, note)`. |
| comments | 17 | 0 | 0 | 0 | `likes` array on 9. `parent_id` sometimes null, sometimes absent. |
| ksi_pending_evidence | 14 | 0 | 0 | 0 | Small queue of proposed concepts. |
| conv_reads | 12 | 0 | 0 | 0 | `(user_id, conversation_id, last_read_at)`. |
| upscale_jobs | 12 | 0 | 0 | 0 | Status, `media_id`, optional `new_media_id`. |
| ai_chats | 11 | 0 | 0 | 0 | `messages` array. No current writer in the archive. Keep the rows. |
| ksi_runs | 11 | 0 | 0 | 0 | Counters for a reindex run. |
| stories_blocked | 11 | 0 | 0 | 0 | Safety hold. Title, reason, author. |
| avatars | 10 | 0 | 0 | 0 | `storage_path`, `user_id`, optional `kind`. |
| ai_usage | 8 | 0 | 0 | 0 | Per-day counters. Nested count objects. |
| conversations | 7 | 0 | 0 | 0 | `member_ids` array. |
| chat_files | 6 | 0 | 0 | 0 | `storage_path`, `conversation_id`, `content_type`. |
| ops_jobs | 4 | 1 | 0 | 0 | Broken-file scan progress. Text ids on the inline rows. |
| push_subscriptions | 4 | 0 | 0 | 0 | `endpoint` plus `keys.auth` and `keys.p256dh`. Credentials. |
| password_resets | 3 | 0 | 0 | 0 | `token_hash`, `expires_at`, `used`. Credentials. |
| site_settings | 2 | 0 | 1 | 0 | Text ids. Theme and announcement. Scalar fields differ by id (`color`, `text`, `enabled`, and so on). One JSON `extras` column is the right store; the two documents are not one wide table. |
| donations | 1 | 0 | 0 | 0 | Legacy. Amount, currency, status, `session_id`. |
| ksi_progress | 1 | 0 | 1 | 0 | Text id. Reindex cursor. |
| reports | 1 | 0 | 0 | 0 | `reporter_id`, `target_type`, `target_id`, `reason`, `status`. |
| safety_progress | 1 | 0 | 1 | 0 | Text id. Scan cursor. |
| verification_requests | 1 | 0 | 0 | 0 | Account review. Links and note are member-written text. |
| blocks | 0 | 0 | 0 | 0 | Empty. Routes still write `(blocker, blocked)`. |
| concept_follows | 0 | 0 | 0 | 0 | Empty. Routes still write `(user_id, concept_key)`. |
| story_likes | 0 | 0 | 0 | 0 | Empty. Route still writes `(user_id, story_id)`. |
| upload_chunks | 0 | 0 | 0 | 0 | Empty. Ephemeral. |
| upload_sessions | 0 | 0 | 1 | 12 | Ephemeral. One live overlay row. |

`settings` and `story_jobs` are in the code and in neither database. Create the tables. They start empty.

### Users

53 recovered rows. 53 distinct emails, 53 distinct usernames, 10 distinct `google_sub` values on the 10 rows that have one. The 5 overlay user documents are also unique among themselves. Merged uniqueness (an overlay email colliding with a different recovered user) is checked again at backfill, and the users cutover stops if that count is not zero.

`password_hash` is text on 43 and JSON null on 10 (the Google-only accounts). `banned` is true on 5, false on 2, and absent on the rest. `verified` is true on 4. `role` is text on every row; 6 recovered rows have role `admin` and none have `moderator`. `profile_song` on 2 rows is `{id, provider, title, url}`.

Sessions and Google sign-in key off this id. The id does not change.

### Media fields worth columns

Present on all 14,114 recovered rows: `author_id`, `author_username`, `comments_count`, `content_type`, `created_at`, `description`, `likes_count`, `media_type`, `storage_path`, `title`, `views`.

Common: `thumb_path` 13,986; `tags` array 8,702 rows and 82,534 string elements (max 32); `ai_tags` 12,101 rows and 142,751 string elements (max 15); `ai_caption`, `category`, `file_hash`, `source`, `source_url`, `is_private`, `is_deleted`, `featured`, `hidden`, `safety_scanned`.

`assets` on 49 rows, 301 objects. Each object is `storage_path`, `thumb_path` (null on 1), `content_type`, `ext`, `media_type`, `order` (extended-JSON number). These are R2 keys for sets.

`tagged_users` is an array on 35 recovered rows and 3 overlay rows, and the element count is 0 in both. The write path still updates it (including the filtered username rename). The junction table exists so the next tag is relational. It does not change today's results.

`publish_at` is what the cron uses to un-private a scheduled post. It is absent on the current recovered and overlay key sets. The column still exists, nullable, because the cron query is `is_private: true` and `publish_at` less than or equal to now.

### Proposed tables

All ids are the current document id, TEXT, unchanged. `extras` TEXT is the JSON object of keys that are not columns, including explicit nulls. `source_sha256` TEXT is the checksum of the canonical payload. Embedding rows store the hash and a float32 BLOB, and they do not copy the 40 KB JSON text; the overlay row remains the byte archive until the drop stage.

New database `kinkvault-sql`, binding `SQL`. Tables are created there and nowhere else, so a Time Travel restore of `PREVIEW` cannot wipe them and a restore of `SQL` cannot wipe the overlay.

**Accounts**

- `users` — id PK; email, username, google_sub each UNIQUE where not null (SQLite partial unique indexes); password_hash; display_name; bio; role; avatar_url; cover_url; banned, verified, email_verified, show_activity as nullable integers; profile_song_json; created_at; last_active; discord_id; extras; source_sha256.
- `email_verifications` — id PK; user_id; token_hash; expires_at; used; used_at. Index `(user_id)`.
- `password_resets` — same shape as verifications.
- `push_subscriptions` — id PK; user_id; endpoint; auth_key; p256dh. Index `(user_id)`.
- `verification_requests` — id PK; user_id; status; created_at; reviewed_at; reviewed_by; extras.
- `avatars` — id PK; user_id; storage_path; content_type; kind; is_deleted; created_at.

**Social graph and media**

- `media` — id PK; author_id; author_username; media_type; content_type; title; description; ai_title; ai_caption; ai_description; category; created_at; storage_path; thumb_path; file_hash; is_deleted, is_private, hidden, featured, is_set, ai_analyzed, safety_scanned as nullable integers; likes_count; comments_count; reblogs_count; views; size_bytes; publish_at; source; source_url; extras; source_sha256.
- Indexes: `(created_at DESC, id)`, `(featured, created_at DESC, id)`, `(author_id, created_at DESC, id)`, `(is_deleted, is_private, hidden, created_at DESC)`, `(file_hash)` where not null, `(publish_at)` where not null.
- `media_tags` — `(media_id, source, position, tag)` PK, source in `('tags','ai_tags')`. Index `(tag, media_id)`. This is the popular-tags aggregate and the tag filter.
- `media_assets` — `(media_id, position)` PK; storage_path; thumb_path; content_type; ext; media_type; sort_order.
- `media_people` — `(media_id, position)` PK; user_id; username. Empty today.
- `thumbs` — id PK; storage_path UNIQUE; content_type; is_deleted.
- `comments` — id PK; media_id; user_id; username; parent_id; text; created_at; avatar_url. Index `(media_id, created_at)`.
- `comment_likes` — `(comment_id, user_id)` PK.
- `likes` — `(user_id, media_id)` PK; id; created_at. Index `(media_id)`.
- `saved` — same shape as likes.
- `follows` — `(follower_id, following_id)` PK; id; created_at. Index `(following_id)`.
- `blocks` — `(blocker_id, blocked_id)` PK; id; created_at.
- `reblogs` — id PK; user_id; media_id; author_id; note; created_at. Index `(media_id)`, `(user_id)`.
- `notifications` — id PK; user_id; actor_id; type; text; media_id; comment_id; read; created_at. Index `(user_id, id)`, `(user_id, read)`.
- `reports` — id PK; reporter_id; target_type; target_id; reason; status; created_at.
- `watch_events` — id PK; viewer_id; media_id; dwell_ms; category; created_at; updated_at. Index `(viewer_id, media_id)`.
- `watch_event_tags` — `(event_id, position, tag)` PK. Index `(tag)`.

**Chat**

- `conversations` — id PK; type; name; created_by; created_at; last_message_at; last_message_preview.
- `conversation_members` — `(conversation_id, user_id)` PK.
- `messages` — id PK; conversation_id; sender_id; text; created_at; attachment_path; attachment_name; attachment_type. Index `(conversation_id, created_at)`.
- `conv_reads` — `(conversation_id, user_id)` PK; last_read_at.
- `chat_files` — id PK; conversation_id; storage_path; content_type; created_at.

**Stories**

- `stories` — id PK; author_id; author_username; title; summary; text_content; category; status; safety_flag; safety_reason; source; hidden; is_deleted; likes_count; comments_count; views; word_count; created_at; extras; source_sha256. `text_content` fits (max 459 KB).
- `story_tags` — `(story_id, position, tag)` PK.
- `story_likes` — `(user_id, story_id)` PK.
- `stories_blocked` — id PK; author_id; title; safety_reason; source; word_count; created_at; extras.
- `story_jobs` — id PK; status; extras; updated_at. Empty until a write.

**KSI**

- `ksi_concepts` — id PK (the concept key); label; kind; active; ontology_version; discovered; approved_at; approved_by.
- `ksi_concept_parents` — `(concept_id, position, parent_key)` PK.
- `ksi_concept_synonyms` — `(concept_id, position, synonym)` PK. Index `(synonym)`.
- `ksi_concept_suggestions` — id PK; label; kind; status; count; max_confidence; created_at; updated_at; approved_at; approved_by; rejected_at; rejected_by.
- `ksi_suggestion_samples` — `(suggestion_id, position, media_id)` PK.
- `ksi_content` — media_id PK; status; notes; n_concepts; n_confident; indexed_at; updated_at; review_accepted; concept_dna_json; model_versions_json; source_sha256. `concept_dna` stays JSON for this conversion. It is rewritten as a whole, the kind set is open, and nothing queries a single score with SQL today. A later junction `(media_id, kind, concept_key, score)` is optional and is not required to remove the adapter.
- `ksi_content_concept` — id PK; media_id; concept_key; state; role; confidence; ontology_version; updated_at; human_verified; breakdown_json. Index `(media_id)`, `(concept_key, state)`. `breakdown` stays JSON for the same reason as concept DNA.
- `ksi_evidence` — id PK; media_id; concept_key; source; value; confidence; role; region; model_provider; model_name; model_version; created_at; contradicts_json. Index `(media_id, concept_key)`.
- `ksi_pending_evidence` — id PK; media_id; concept_key; label; kind; role; confidence; created_at.
- `ksi_review_queue` — media_id PK; reasons_json; resolved; created_at.
- `ksi_corrections` — id PK; media_id; concept_key; action; from_json; to_json; source; reason; ontology_version; ts.
- `ksi_embeddings` — media_id PK; scope; model; dim; vector BLOB (1024 float32, 4,096 bytes); text; created_at; source_sha256. The BLOB is about 14 MB for 3,421 vectors. The JSON text of those vectors is about 138 MB on the overlay and stays there until the drop stage.
- `ksi_runs`, `ksi_progress` — id PK; counters and timestamps as columns where they are scalars; the rest in extras. Single-row cursors.

**Jobs, settings, audit**

- `crawl_jobs`, `import_jobs`, `backfill_jobs`, `upscale_jobs`, `discord_jobs`, `ops_jobs`, `ai_chats`, `ai_usage`, `donations`, `settings` — id PK; the scalar status fields as columns; `items`, `messages`, and other unbounded arrays in a JSON column. `crawl_jobs.payload_json` does not exist for the 2.18 MB document. That document's `items` go to `job_blobs`:
- `job_blobs` — `(collection, document_id, part)` PK; payload TEXT. Same stitch rule as `recovery_chunks`. Only rows that do not fit in 1.5 MB use it. Today that is crawl jobs, and possibly a future story. The backfill counts them and refuses to silently truncate.
- `site_settings` — id PK; body_json; updated_at.
- `upload_sessions`, `upload_chunks` — ephemeral, same columns the writer already sets (`upload_id`, `user_id`, `index`, plus extras). Excluded from the checksum catalog. A container restart already treats them as disposable.
- `sql_migration_audit` — collection; started_at; finished_at; base_count; overlay_count; tombstone_count; sql_count; junction_count; sha256 of the sorted `id || source_sha256` lines; mismatch_count. The mismatch row stores the document id and which field differed. It does not store the payload, the email, or a credential.

Bool and number decoding is covered by unit tests that round-trip a fixture of extended JSON, including `$oid`, `$numberInt`, `$numberDouble`, `$date`, explicit null, and a missing key. Fixtures are synthetic. They are not copies of member documents.

## Readers and writers, and when they move

Every live read and write goes through the adapter. Endpoints do not each grow a SQL client. A collection flag switches that collection's snapshot read to `SQL`, and the single commit path writes the relational rows. The lists below are the native archive's 231 `/api` routes plus the jobs that are not routes. FastAPI's current-user dependency reads `users` and writes `last_active` on authenticated calls, including GETs. That side effect moves with `users`.

Until a collection's read flag is on, its routes keep using the adapter and return the same bodies they return today.

### Always on, unchanged by the table conversion

- Worker `scheduled` every five minutes: `SELECT 1` on `RECOVERED` and `PREVIEW`, then `GET /api/health`, then the original scheduled handler, which enqueues `{type:'native-tick'}` on `kinkvault-native-jobs`.
- Queue consumer, `max_concurrency` 1, 5 retries, dead letter `kinkvault-native-jobs-dead`: POSTs `/api/cron/native-tick` on the container. Public requests to `/api/cron/` and `/api/internal-native/` are answered 404 by the Worker and never reach the container.
- `POST /api/cron/native-tick` and `POST /api/cron/publish-scheduled`: the container checks the existing cron authorization. The tick publishes due drafts (`media` where `is_private` and `publish_at` is due), runs the disk janitor (local temp files, not D1), and refreshes at most 12 legacy `ksi_embeddings`, then upserts Vectorize. Those collection writes follow the media and embedding flags. The janitor does not.
- Bridge `object`: R2 bucket `kinkvault`, GET/HEAD by key, `Cache-Control: private, no-store`. Keys remain `storage_path` / `thumb_path` / avatar and chat-file paths.
- Bridge `vector-upsert`, `vector-query`, `vector-delete`: index `kinkvault-ksi-bge-v1`. Upsert id is the media id. Query is top 100, no metadata filter today (the index has no metadata indexes). Stays as it is through adapter removal. Search still drops deleted, private, hidden, missing, blocked-author, and banned-author rows when it loads them.
- Bridge `ai`: Workers AI. Not on the backfill path.
- `GET /api/health`, `GET /api/`, and the browser session routes. They do not read these collections: `POST /api/browser/start`, `POST /api/browser/frame`, `POST /api/browser/navigate`, `POST /api/browser/back`, `POST /api/browser/forward`, `POST /api/browser/reload`, `POST /api/browser/click`, `POST /api/browser/scroll`, `POST /api/browser/type`, `POST /api/browser/key`, `POST /api/browser/scan`, `POST /api/browser/import`, `POST /api/browser/stop`.
- Scrape helpers that only parse or preview: `POST /api/scrape/preview`, `POST /api/scrape/parse-html`, `POST /api/scrape/scan`, `POST /api/scrape/import-urls`, `GET /api/seedr/status`, `GET /api/seedr/browse`, `POST /api/drive/preview`. The import routes that insert jobs are in stage 6.

Startup `ksi.ensure_ontology` reads and writes `ksi_concepts` through the adapter. It moves with the KSI flag.

### Stage 3 — media, social, public lists

Reads that PR #2 already proved as SQL shapes move first: recent media, featured, author pages, popular tags, spotlight, suggested users, follower counts.

Routes: `POST /api/media`, `POST /api/media/set`, `POST /api/upload/init`, `POST /api/upload/chunk/{upload_id}`, `POST /api/upload/complete/{upload_id}`, `POST /api/upload/direct/init`, `POST /api/upload/direct/complete/{upload_id}`, `POST /api/upload/direct/abort/{upload_id}`, `GET /api/archive/months`, `GET /api/archive/items`, `GET /api/media`, `POST /api/media/{media_id}/describe`, `GET /api/feed`, `GET /api/tags/popular`, `GET /api/media/{media_id}`, `PUT /api/media/{media_id}`, `PUT /api/media/{media_id}/downloads`, `GET /api/media/{media_id}/download`, `PUT /api/media/{media_id}/people`, `DELETE /api/media/{media_id}/people/me`, `POST /api/media/{media_id}/visibility`, `POST /api/media/{media_id}/cover`, `DELETE /api/media/{media_id}`, `POST /api/media/{media_id}/ai-data-config`, `POST /api/media/{media_id}/reanalyze`, `POST /api/media/{media_id}/like`, `POST /api/media/{media_id}/save`, `GET /api/saved`, `POST /api/media/{media_id}/view`, `GET /api/media/{media_id}/comments`, `POST /api/media/{media_id}/comments`, `POST /api/comments/{comment_id}/like`, `DELETE /api/comments/{comment_id}`, `POST /api/media/{media_id}/reblog`, `GET /api/media/{media_id}/notes`, `POST /api/report`, `POST /api/media/{media_id}/schedule`, `DELETE /api/media/{media_id}/schedule`, `POST /api/media/bulk`, `GET /api/spotlight/verified`, `POST /api/media/{media_id}/upscale`, `GET /api/site-theme`, `GET /api/announcement`, `GET /api/files/{path:path}`, `GET /api/og/{media_id}`, `GET /api/internal-native/stats`.

`GET /api/tags/popular`, `GET /api/spotlight/verified`, `GET /api/users/suggested`, `GET /api/site-theme`, and `GET /api/announcement` stay on the anonymous cache. Suggested users still drop the viewer and existing follows when a session exists, and that variant stays uncached.

R2 reads for originals and thumbnails move nowhere. The column change is the key string on `media`, `media_assets`, `thumbs`, `avatars`, and `chat_files`.

### Stage 4 — notifications and chat

Notifications: `GET /api/notifications`, `GET /api/notifications/unread-count`, `POST /api/notifications/read-all`, `POST /api/notifications/{nid}/read`. The bridge's `notification-user` keyset (`user_id` plus document id, page 250) is the shape the new `(user_id, id)` index serves. Notification rows are also inserted by likes, comments, follows, messages, and media posts. Those writers dual-write `notifications` as soon as that collection's flag is on, even if the calling route's other collections are still on the adapter.

Chat: `POST /api/conversations`, `GET /api/conversations`, `GET /api/conversations/{conv_id}`, `GET /api/conversations/{conv_id}/messages`, `POST /api/conversations/{conv_id}/messages`, `POST /api/conversations/{conv_id}/attachment`, `GET /api/conversations/{conv_id}/reads`, `POST /api/conversations/{conv_id}/read`, `GET /api/conversations-unread/count`, `POST /api/conversations/{conv_id}/members`, `DELETE /api/conversations/{conv_id}/members/{member_id}`, `GET /api/chat-files/{path:path}`. Attachment bytes stay in R2. The route checks the conversation membership before it streams the object.

### Stage 5 — auth, Google, profiles

Auth and account admin: `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me`, `PUT /api/auth/profile`, `POST /api/auth/avatar`, `POST /api/auth/cover`, `DELETE /api/auth/cover`, `PUT /api/auth/profile-song`, `DELETE /api/auth/profile-song`, `GET /api/auth/{provider}/start`, `GET /api/auth/google/callback`, `GET /api/auth/token`, `GET /api/presence`, `GET /api/push/public-key`, `PUT /api/push/subscriptions`, `POST /api/push/unsubscribe`, `POST /api/push/test`, `GET /api/admin/users`, `PUT /api/admin/users/{user_id}/role`, `POST /api/admin/users/{user_id}/verified`, `GET /api/verification/me`, `POST /api/verification/request`, `GET /api/admin/verification-requests`, `POST /api/admin/verification-requests/{req_id}/decision`, `POST /api/admin/users/{user_id}/ban`, `DELETE /api/admin/users/{user_id}/media`, `POST /api/auth/forgot-password`, `POST /api/auth/reset-password`, `POST /api/auth/verify-email`, `POST /api/auth/resend-verification`, `POST /api/admin/users/{user_id}/reset-link`.

`GET /api/auth/google/callback` requires a verified Google email, then upserts on email or `google_sub`, and refuses a banned account. `GET /api/push/public-key` is the VAPID public key only.

Profiles and graph: `PUT /api/me/activity-status`, `GET /api/users/suggested`, `GET /api/members`, `GET /api/users/{username}`, `GET /api/users/{user_id}/connections`, `POST /api/users/{user_id}/follow`, `GET /api/users/{username}/reblogs`, `POST /api/users/{user_id}/block`, `GET /api/me/blocks`, `GET /api/me/concept-follows`, `GET /api/search/users`.

`GET /api/me/concept-follows` and `POST /api/concepts/{key}/follow` also need `ksi_concepts`. They stay on the adapter until both flags are on.

Username changes today fan out to `media.author_username`, `comments.username`, and `tagged_users`. That fan-out is one dual-write transaction per collection flag, and it stays a single adapter write for any collection whose flag is still off.

### Stage 6 — stories, jobs, remaining admin

Stories: `POST /api/stories/upload`, `GET /api/story-jobs/{job_id}`, `GET /api/stories`, `GET /api/stories/categories`, `GET /api/stories/{story_id}`, `POST /api/stories/{story_id}/like`, `DELETE /api/stories/{story_id}`, `GET /api/admin/stories/review`, `POST /api/admin/stories/{story_id}/approve`, `POST /api/admin/stories/{story_id}/reject`.

Jobs and admin that are not KSI: `POST /api/scrape/import`, `GET /api/import-jobs/{job_id}`, `GET /api/import-jobs`, `POST /api/import-jobs/{job_id}/cancel`, `POST /api/admin/import-jobs/stop-all`, `POST /api/scrape/crawl`, `GET /api/scrape/crawl/{job_id}`, `POST /api/scrape/crawl/{job_id}/cancel`, `POST /api/drive/import`, `POST /api/seedr/import`, `GET /api/admin/ai/config`, `PUT /api/admin/ai/config`, `GET /api/admin/ai/models`, `GET /api/admin/ai/health`, `POST /api/admin/safety/scan`, `GET /api/admin/safety/progress`, `POST /api/admin/safety/cancel`, `GET /api/admin/safety/flagged`, `POST /api/admin/safety/{media_id}/purge`, `POST /api/admin/safety/purge-all`, `POST /api/admin/safety/{media_id}/restore`, `POST /api/admin/delete-media`, `GET /api/admin/reports`, `POST /api/admin/reports/{rid}/resolve`, `GET /api/admin/reports/count`, `GET /api/admin/r2-stats`, `POST /api/admin/broken-file-scan`, `GET /api/admin/broken-file-scan/status`, `POST /api/admin/clear-cache`, `GET /api/admin/insights`, `GET /api/admin/stats`, `GET /api/admin/system-stats`, `GET /api/admin/media`, `POST /api/admin/media/{media_id}/feature`, `POST /api/admin/media/{media_id}/hide`, `POST /api/admin/media/{media_id}/lock-comments`, `POST /api/admin/compress/backfill`, `GET /api/admin/compress/status`, `POST /api/admin/upscale`, `GET /api/admin/upscale/status`, `POST /api/admin/upscale/{job_id}/cancel`, `POST /api/admin/upscale-all/start`, `GET /api/admin/upscale-all/status`, `POST /api/admin/upscale-all/cancel`, `POST /api/admin/video-upscale-all/start`, `GET /api/admin/video-upscale-all/status`, `POST /api/admin/video-upscale-all/cancel`, `PUT /api/admin/site-theme`, `PUT /api/admin/announcement`, `POST /api/admin/backfill-stop/{job_id}`, `GET /api/admin/backfill-active`, `GET /api/admin/backfill-status/{job_id}`, `GET /api/admin/data-config-missing`, `POST /api/admin/backfill-data-config`, `POST /api/admin/backfill-retag`, `GET /api/admin/ai-usage`, `POST /api/admin/backfill-thumbnails`, `GET /api/admin/thumbnails-missing`, `POST /api/admin/backfill-ai`, `GET /api/admin/ai-missing`, `GET /api/admin/generic-titles-count`, `POST /api/admin/backfill-titles`, `GET /api/admin/duplicates/status`, `POST /api/admin/duplicates/scan`, `GET /api/admin/duplicates`.

`POST /api/cron/publish-scheduled` and `POST /api/cron/native-tick` sit here for the draft publisher and sit in stage 7 for the embedding refresh. One flag per collection covers both.

Safety purge and restore write `media` (`is_deleted` and related fields). They follow the media flag even though the routes are admin.

### Stage 7 — KSI

`POST /api/ksi/search`, `POST /api/ai/search`, `POST /api/admin/ksi/reindex`, `GET /api/admin/ksi/progress`, `POST /api/admin/ksi/cancel`, `POST /api/admin/ksi/purge-tags`, `POST /api/admin/ksi/review/accept-all`, `GET /api/foryou`, `GET /api/concepts`, `GET /api/c/{key}`, `GET /api/home/collections`, `GET /api/admin/ksi/stats`, `GET /api/admin/ksi/ontology`, `GET /api/admin/ksi/review`, `GET /api/admin/ksi/content/{media_id}`, `POST /api/admin/ksi/search`, `POST /api/admin/ksi/content/{media_id}/correct`, `POST /api/admin/ksi/ontology`, `POST /api/admin/ksi/ontology/{key}/deactivate`, `POST /api/admin/ksi/ontology/merge`, `GET /api/admin/ksi/suggestions`, `POST /api/admin/ksi/suggestions/{key}/approve`, `POST /api/admin/ksi/suggestions/{key}/reject`, `GET /api/search/suggest`, `GET /api/media/{media_id}/related`, `GET /api/recommendations`, `POST /api/concepts/{key}/follow`.

`ksi.py` writes, all through the same adapter: concepts, suggestions, content, content-concept, evidence, pending evidence, review queue, corrections, embeddings. The reindex and the five-minute legacy refresh are the embedding writers. A normal media upload does not embed unless a reindex or that refresh runs.

`POST /api/admin/ksi/search` stays staff-only and may return private and hidden rows. Deleted rows stay out. Public KSI routes fail closed on deleted, private, hidden, missing, blocked authors, and banned authors, before rerank and again when the row is loaded. That check reads `media`, `users`, and `blocks`. Those three flags are on before the KSI read flag turns on.

`GET /api/recommendations` and `POST /api/ai/search` do not query Vectorize. They still move in this stage because they read concept and media rows and apply the same visibility rules.

## Staged migration

Each stage has a flag defaulting off, a rollback that leaves the JSON path serving, and a Time Travel bookmark taken before the stage touches a database. Restoring a bookmark rewinds that entire database, including later member writes. Bookmarks are the emergency tool. The normal rollback is the flag.

D1 is one Durable Object per database and runs queries one at a time. The backfill therefore uses a new database, and it writes a few hundred rows per statement so a statement stays under the 30 second query cap. Live overlay commits stay on `PREVIEW` and do not queue behind the backfill.

### Stage 0 — bookmarks and an empty database

Owner records bookmarks:

```sh
npx wrangler d1 time-travel info kinkvault-recovery-dec02
npx wrangler d1 time-travel info kinkvault-preview-edits-dec04
```

Owner creates `kinkvault-sql` and adds the `SQL` binding next to `RECOVERED` and `PREVIEW` in a later deploy PR. This plan does not create it.

Rollback: delete the empty database, or ignore it. Recovery and preview are untouched, so their bookmarks are only a reference point.

### Stage 1 — schema

`CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS` on `kinkvault-sql` only. No rows. The build does not run the file. Same rule as `migrations/d1/`.

Bookmark `kinkvault-sql` before apply. Rollback is `DROP TABLE` of the new tables, which are empty, or a Time Travel restore of `kinkvault-sql` to that bookmark. `RECOVERED` and `PREVIEW` are not in the file.

### Stage 2 — codec

Pure Python decoder and encoder for extended JSON, with tests for oid, number, date, bool, explicit null, missing key, and array order. No Worker deploy required for the tests. A container deploy can ship the module with the flag off, which changes no behavior.

Rollback: revert the commit. Nothing persisted.

### Stage 3 — dual-write

The commit path, after the existing preview batch returns the new revision, writes the same change into `SQL` when that collection's flag is on. JSON remains the source of truth. A SQL failure is logged as an audit mismatch (collection, document id, operation id) and retried by the repair pass. The member request still succeeds, because failing the request would be downtime and the JSON commit has already landed.

Repair re-merges that collection from recovery plus overlay. It does not replay receipt bodies, because receipts store a hash, not the document. Re-merge is cheap relative to the catalog (the hot collection is media, 14,114 base rows plus 5,710 overlay rows).

Idempotency uses the existing 32-hex operation id. A replayed preview commit upserts the same SQL row.

Order to turn flags on: `site_settings` (2 documents), `follows` (49), `likes`, `saved`, `blocks`, then `media`. Embeddings stay off until stage 7.

Rollback: flag off. SQL rows may lag. The next repair overwrites them from JSON. Member reads never left the adapter.

Bookmark `kinkvault-sql` when the first flag turns on. A bad dual-write is repaired by flag-off plus re-merge, which does not need a restore. Restore of `kinkvault-sql` is there if a dual-write corrupts the new tables. It does not roll back member edits, which are on `PREVIEW`.

### Stage 4 — backfill and checksums

Staff route, same shape as the KSI embed backfill: a cursor, a few hundred documents per call, no call from the five-minute cron, so the queue stays free for drafts and the embedding refresh. The caller repeats until the cursor is done. Each call:

1. Keyset-read `recovery_documents` by the primary key. For `chunk_count > 0`, read `recovery_chunks` in part order, join, and check `sha256` and `payload_bytes`. A mismatch aborts that collection and writes nothing for it.
2. Apply `preview_documents` for those ids: replace, insert, or drop tombstones.
3. Decode, upsert columns and junction rows, store `source_sha256`.
4. Append `sql_migration_audit` with counts and the checksum of `id || source_sha256`.

The checksum compares that digest to the same digest computed from the merged JSON. Junction counts are checked against array lengths, including empty `tagged_users` arrays (expected SQL count 0). Documents over 1.5 MB go to `job_blobs` and the part count is part of the checksum. A truncated value fails the collection.

Run dual-write for a collection before its backfill finishes, or run one delta pass after, so writes that land during the backfill are included. The audit row records the preview revision it included.

Rollback: flag stays off for reads. `DELETE` the collection's SQL rows, or restore the `kinkvault-sql` bookmark taken at the start of the backfill. Overlay writes that happened later are still on `PREVIEW` and the next backfill picks them up.

### Stage 5 — shadow read, then public read cutover

For a flagged collection, the request reads SQL and JSON, compares the canonical projection, serves JSON, and increments a mismatch counter. The log line is a count and a collection name. It does not include the document, the query text, or an id list.

When a collection has zero mismatches across a full read of its hot routes, the read flag serves SQL. First flags: public media lists, popular tags, spotlight, anonymous suggested users, site theme, announcement. Authenticated variants of suggested users stay uncached either way.

Rollback: read flag off. Serves JSON on the next request. No data restore.

Bookmark: none required beyond stage 4, because this stage does not write. Take one anyway if a shadow bug is later found to have written; the dual-write flag is the write switch.

### Stage 6 — auth and profiles

Shadow-compare `users`, verifications, resets, push subscriptions, and the ban flag before the read flag. Unique indexes are created in stage 1 and rechecked here: duplicate email, username, or `google_sub` aborts the cutover. Partial unique indexes allow many NULLs, which is what the 43 password hashes and 10 Google-only accounts need (`password_hash` null on the Google-only rows, `google_sub` null on the password rows).

Google callback and password login stay on JSON until this flag. Session cookies and JWTs keep the same user id, so existing sessions keep working when the flag flips.

Rollback: read flag off. Password hashes and tokens never move to another store; both copies live in D1 the whole time. A restore is not required to undo a bad read.

### Stage 7 — notifications, chat, and the rest of the social writes

Turn read flags on for `notifications`, `comments`, `follows`, `likes`, `saved`, `blocks`, `reblogs`, `reports`, `watch_events`, conversations, messages, and chat files. Dual-write for these was already available in stage 3; this stage is the read cutover after their checksums are clean.

The notification fan-out from likes, comments, follows, and posts is covered because those handlers call the same collection methods.

Rollback: per-collection read flag off.

### Stage 8 — stories and jobs

Stories, story likes, story jobs, blocked stories, crawl and import jobs, backfill and upscale and ops jobs, safety progress, AI config, AI usage, legacy discord jobs, AI chats, and the one donation. `job_blobs` is required before the crawl-job read flag turns on. The backfill refuses the flag if any payload over 1.5 MB lacks blob parts.

Ephemeral upload sessions stay on the adapter until this stage, and losing them on rollback only aborts an in-flight upload. That matches today's container-local behavior.

Rollback: read flag off. In-flight upload sessions are disposable.

### Stage 9 — KSI

Order inside the stage:

1. Concepts, synonyms, parents, suggestions, content, content-concept, evidence, review, corrections, progress, runs. `concept_dna` and `breakdown` stay JSON columns.
2. Shadow-compare public search, for-you, related, concept pages, and home collections. Visibility is still applied in Python from `media`, `users`, and `blocks` after the SQL ids come back. Vectorize is still queried by the bridge, and it still cannot filter. A row that is private, hidden, deleted, or from a banned or blocked author is dropped at hydration, the same as PR #3.
3. Embeddings last. The SQL row stores the float32 vector and the metadata. The in-process matrix reads that BLOB instead of parsing the JSON array. Vectorize upserts keep using the media id. The five-minute refresh dual-writes the BLOB and the overlay together once this flag is on.
4. Staff `POST /api/admin/ksi/search` keeps its wider visibility. The public routes do not.

Rollback: KSI read flag off. Search uses the adapter and the existing Vectorize index. No index is dropped. No vectors are deleted.

### Stage 10 — adapter removal

Preconditions, all true at once: every collection's checksum is clean, every read flag is on, dual-write has been on for a full overlay revision cycle, and a bookmark exists for all three databases.

Then the commit path writes SQL first and treats a SQL failure as a failed request. The preview JSON write continues for one soak so a flag can still fall back. After that soak, the JSON write stops. `ensure()` stops paging that collection into the snapshot. The Mongo-shaped methods for that collection call SQL only.

`recovery_*` tables stay. `preview_documents` stays until stage 11, so fallback during the soak still works.

Rollback during the soak: turn the JSON write back on and the read flag off. Repair from the overlay. After the JSON write has been stopped, rollback is a Time Travel restore of `PREVIEW` to the bookmark taken when the write stopped, which drops member writes made after that bookmark, plus a re-merge into SQL. That is the one rollback that loses intervening edits. It is why the soak keeps the JSON write on until the owner says to stop it.

### Stage 11 — drop overlay JSON

Owner-run, after the soak. Bookmark `PREVIEW`. Drop `preview_documents` for the migrated collections, or leave them and stop the app from reading them. Leaving them costs the current 157.9 MB, which is inside the 5 GB included storage, and it keeps the byte archive next to recovery. Recommended: leave `preview_documents` in place for the rest of the 30-day Time Travel window, then drop in a separate reviewed SQL file. Do not drop `recovery_documents`. Do not drop `preview_receipts` until the operation-id idempotency check has moved to `sql_migration_audit` or a small `sql_operations` table.

Rollback: Time Travel restore of `PREVIEW` to the pre-drop bookmark. That also rewinds any new overlay writes if something was still writing JSON. Stage 10 has to have stopped those writes first.

## Risks

**Auth.** A wrong `users` row logs someone into the wrong account, or drops the ban. Mitigation: ids unchanged, partial unique indexes, shadow compare of email / username / `google_sub` / `banned` / `role` / `password_hash` presence (the hash itself is compared as a checksum, not logged), and the read flag last among the account tables. Google callback stays on JSON until that flag. Ten recovered accounts have a `google_sub` and a null password hash; the unique index has to allow that null.

**Privacy and access control.** The bug that matters is a bool default. Absent `is_private`, `hidden`, `is_deleted`, and `banned` must not become `true` or become a filtered-in `false` that disagrees with `$ne: true`. The predicate is `IS NOT 1`. Public list SQL is the same shape `hot_sql.py` already tests. Blocks and banned authors are applied for signed-in KSI and for the feed. The anonymous cache key function stays in front of the new reads. Staff routes that reveal private or hidden media stay staff-only. Scheduled posts are `is_private` until the cron clears the flag; a public media query that forgets `is_private` would publish a draft early.

**KSI.** Vectorize returns neighbors with no visibility metadata. SQL conversion does not fix that, and it must not start trusting Vectorize order as an access-control decision. Hydration against `media` and `users` stays mandatory. Embedding dual-write can diverge from Vectorize if the BLOB lands and the upsert fails, or the reverse. The current code already keeps the D1 vector when Vectorize defers. The relational row is that D1 vector. The refresh limit of 12 per tick stays. Concept counts can include non-public media today; the rows are filtered later. That quirk stays until a separate change. `concept_dna` and `breakdown` as JSON columns avoid a lossy flatten of nested scores.

**Checksum false confidence.** Comparing counts alone misses a swapped payload. The checksum covers `id || source_sha256` of the canonical bytes, and a round-trip test rebuilds canonical JSON from columns plus `extras` on a synthetic fixture and on one staff-only hash compare per collection. The staff compare logs the hash and the id on mismatch, not the body.

**Row size.** One crawl job is 2.18 MB. Inserting it into a single column fails the D1 2 MB limit and would fail the collection. `job_blobs` is the planned place for it. The backfill aborts the collection rather than dropping the tail.

**Null versus missing.** Promoted columns cannot represent both. Explicit nulls live in `extras`. Forgetting to write `extras` drops a null `parent_id` or `category` and changes `$exists`. The round-trip test includes those fields.

**Single-threaded D1.** A multi-million-row `UPDATE` in one statement will hit the 30 second cap and can stall the database. Pages of a few hundred rows avoid that. Doing the backfill on `PREVIEW` would stall member writes. The new database avoids that.

**Time Travel.** Restoring `PREVIEW` throws away overlay writes after the bookmark, including member edits. Restoring `RECOVERED` is unnecessary for this plan because the app does not write it; a restore there would matter only if someone wrote it by mistake. Restoring `kinkvault-sql` throws away the relational copy and nothing members are reading, until stage 10. Retention is 30 days on Paid. A bookmark older than that cannot be restored. Take a fresh bookmark at the start of stages 0, 1, 4, 10, and 11.

**PR #2 indexes.** They are not applied. The backfill does not need them, because it pages the primary key. Public SQL after cutover uses the new B-tree indexes, not `json_extract` expression indexes.

**Secrets in the dual-write log.** A failed SQL statement logged with bound parameters would write a password hash or a push key into Workers logs. The error log records collection, document id, and the exception class.

## Effort and how to split it

PR #2 (`0b930b1`) is the unit: indexed adapter reads, about 1,700 lines across 11 files, one reviewable behavior change. PR #3 (`8f64021`) is the other unit: KSI retrieval, about 1,400 lines. The estimates below are agent implementation time of that kind of PR. Owner review and the soak between read flags sit between PRs and are not included. No calendar schedule.

The work is smaller than a 231-route rewrite because the commit path and the collection read path are each one module.

| PR | What ships | Effort | Runtime effect |
| --- | --- | --- | --- |
| 0 | This plan. | This PR. | None. |
| 1 | Stage 1 SQL file plus stage 2 codec tests. Applied by the owner to the empty database only. | About 1 hour like PR #2's migration, plus about 2 hours for the codec tests. One PR, smaller than PR #2. | None while the file is unapplied. Applied, it creates empty tables on `kinkvault-sql`. |
| 2 | Stage 3 dual-write, flags default off, repair re-merge. | About 3 hours, one PR the size of PR #2. | None until a flag is turned on. First flag is `site_settings`. |
| 3 | Stage 4 staff backfill and `sql_migration_audit`. Not called from cron. Not invoked by the PR. | About 3 hours, one PR the size of PR #2. | None until someone calls the staff route. |
| 4 | Stage 5 shadow compare and the public-list read flag. | About 3 hours, one PR the size of PR #2. | Anonymous list reads can switch after the checksum is clean. Cache rules unchanged. |
| 5 | Stage 6 auth and profile read flag. | About 3 hours. Same size, more tests around ban, Google, and unique email. | Login and profile reads switch only with the flag. |
| 6 | Stage 7 notifications, chat, follows, likes, comments, blocks. | About 3 hours, one PR the size of PR #2. | Those reads switch per flag. |
| 7 | Stage 8 stories, jobs, `job_blobs`. | About 2 hours. | Crawl jobs stay on JSON until the blob checksum passes. |
| 8 | Stage 9 KSI tables, then the embedding BLOB. No Vectorize writes in the PR. | About 4 hours, about the size of PR #3. | Search stays on the adapter until the KSI flag. Visibility checks stay in the loader. |
| 9 | Stage 10. SQL write becomes required, then JSON writes stop after a soak. | About 3 hours. Ship the code with the stop-write flag off. | Owner turns the flag on after the soak. |
| 10 | Stage 11 drop file for overlay JSON. Owner-run, separate from the app deploy. | About 1 hour like the index migration. | Destructive to `PREVIEW` JSON only. Recovery stays. |

Sum of the implementation PRs is about 28 agent-hours, roughly nine PRs the size of PR #2, one of them closer to PR #3. Stages 0 and the bookmarks are owner Wrangler commands, not agent time.

Do not combine PR 5 (auth) with PR 8 (KSI). A bad users read and a bad search read are different rollbacks, and the search flag depends on the users flag already being on.

## Cloudflare cost

Prices, Workers Paid, from the D1 pricing page: rows read, first 25 billion per month included, then $0.001 per million. Rows written, first 50 million included, then $1.00 per million. Storage, first 5 GB included, then $0.75 per GB-month. Extra databases, first 100,000 included, then $0.10 per database-month. An index write counts as an extra row written. A row's byte size does not change the row count. DDL counts as reads and writes. Dashboard and Wrangler queries count. There is no egress charge.

This inventory, on 2026-12-07, was read-only and wrote 0 rows. It read about 7.8 million rows, almost all of that from `json_each` key scans used to build the field list (4.69 million for top-level keys, plus nested scans of `breakdown` and `model`). At the paid rate that is inside the included 25 billion. It is recorded here so the dashboard bump for this date has an explanation.

Backfill, if it `SELECT`s payloads and decodes them in the container, reads about one D1 row per document rather than one per JSON key.

| Step | Rows read | Rows written |
| --- | --- | --- |
| Page `recovery_documents` | 220,245 | 0 |
| Page `recovery_chunks` for the 3,331 split documents | 47,801 | 0 |
| Page `preview_documents` | 15,275 | 0 |
| One verification pass of the same three | 283,321 | 0 |
| Insert merged documents (about one per recovered row; overlay replaces) | 0 | ~220,000 |
| Junction inserts: 82,534 tags, 142,751 ai tags, 301 assets, 4,929 watch tags, plus parents, synonyms, samples, reasons, story tags (those last sets were not element-counted; budget 20,000) | 0 | ~251,000 |
| Secondary index maintenance, about one write per index entry: media, both tag tables, notifications (70,808 × 2), evidence (55,061 × 2), content-concept (40,231 × 2), thumbs, and the small tables | 0 | ~880,000 |
| Read the new rows back for the checksum | ~470,000 | 0 |
| Embedding BLOB rewrite of 3,421 rows, included in the document insert above | 0 | included |

One backfill plus one verification is about 1.1 million rows read and about 1.4 million rows written. A ceiling that double-counts overlay-only ids and rebuilds every index is about 3 million rows written. Both sit inside the 50 million writes and 25 billion reads included on Workers Paid. Incremental D1 charge for the backfill: $0. A second full rebuild during a repair is the same order of magnitude and is still inside that inclusion.

Doing the transform with SQL `json_each` instead of parsing in the container would multiply reads. The top-level key scan of this inventory read 4.69 million rows to walk every key of every payload. Nested scans added more. Even that style is under 10 million reads and still $0 at the included rate. Prefer parsing in the container so a retry does not repeat the multiplier.

Storage. Recovery 536.8 MB plus preview 157.9 MB is 695 MB today. The new database holds the relational copy. Embedding vectors as float32 are 3,421 × 1,024 × 4 = 14.0 MB, against about 138 MB of overlay JSON and 329 MB of recovered chunk text. The rest of the catalog is on the order of 200 MB plus indexes. Plan on the new database using well under 1 GB. Account total during the whole dual-write window is under 2 GB, inside the 5 GB included. Incremental storage charge: $0. Keeping `recovery_documents` forever is the 536.8 MB archive and is the point of the zero-loss rollback. One extra database is inside the 100,000 included. Charge: $0.

Workers AI and Vectorize. The backfill does not call a model and does not upsert. The five-minute job may still refresh up to 12 legacy embeddings per tick, which is existing spend, not new. No new Vectorize index.

What would cost money is a mistake this plan avoids: re-embedding the catalog, copying the 329 MB embedding JSON into the new database as text and keeping it, or running the backfill as a single statement that retries in a loop against the live `PREVIEW` database and stalls writes. None of those are in the stages above.
