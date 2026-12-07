-- Relational schema for kinkvault-sql.
--
-- Apply only after that empty database exists, and only after a Time Travel
-- bookmark. This file is not run by the Worker build or by a deploy.
--   npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/001_kinkvault_sql.sql
--
-- Safe to re-run. Every statement is CREATE TABLE IF NOT EXISTS or
-- CREATE INDEX IF NOT EXISTS. No INSERT, UPDATE, DELETE, or DROP.
--
-- id is the adapter document_id: canonical extended JSON of _id.
-- ObjectId rows are {"$oid":"<24 hex>"} (35 characters). Text ids are a
-- JSON string, quotes included. The value is not rewritten.
--
-- Bool columns are INTEGER 0, 1, or NULL. NULL means the field was absent.
-- An explicit JSON null is not stored as 0; it belongs in extras.
-- Absent is not true. Readers use `col IS NOT 1`.
--
-- extras is a JSON object of keys that are not columns, including explicit
-- nulls. It must not hold credential values in a log. job_blobs holds a
-- canonical payload that does not fit in one row (crawl items over the
-- 1.5 MB commit cap, and anything over D1's 2 MB row limit).

CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  email TEXT,
  username TEXT,
  google_sub TEXT,
  password_hash TEXT,
  display_name TEXT,
  bio TEXT,
  role TEXT,
  avatar_url TEXT,
  cover_url TEXT,
  banned INTEGER,
  verified INTEGER,
  email_verified INTEGER,
  show_activity INTEGER,
  profile_song_json TEXT,
  created_at TEXT,
  last_active TEXT,
  discord_id TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS users_email ON users(email) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS users_username ON users(username) WHERE username IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS users_google_sub ON users(google_sub) WHERE google_sub IS NOT NULL;

CREATE TABLE IF NOT EXISTS email_verifications (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  token_hash TEXT,
  expires_at TEXT,
  used INTEGER,
  used_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS email_verifications_user ON email_verifications(user_id);

CREATE TABLE IF NOT EXISTS password_resets (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  token_hash TEXT,
  expires_at TEXT,
  used INTEGER,
  used_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS password_resets_user ON password_resets(user_id);

CREATE TABLE IF NOT EXISTS push_subscriptions (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  endpoint TEXT,
  auth_key TEXT,
  p256dh TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS push_subscriptions_user ON push_subscriptions(user_id);

CREATE TABLE IF NOT EXISTS verification_requests (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  status TEXT,
  created_at TEXT,
  reviewed_at TEXT,
  reviewed_by TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS verification_requests_user ON verification_requests(user_id);

CREATE TABLE IF NOT EXISTS avatars (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  storage_path TEXT,
  content_type TEXT,
  kind TEXT,
  is_deleted INTEGER,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS avatars_user ON avatars(user_id);

CREATE TABLE IF NOT EXISTS media (
  id TEXT PRIMARY KEY,
  author_id TEXT,
  author_username TEXT,
  media_type TEXT,
  content_type TEXT,
  title TEXT,
  description TEXT,
  ai_title TEXT,
  ai_caption TEXT,
  ai_description TEXT,
  category TEXT,
  created_at TEXT,
  storage_path TEXT,
  thumb_path TEXT,
  file_hash TEXT,
  is_deleted INTEGER,
  is_private INTEGER,
  hidden INTEGER,
  featured INTEGER,
  is_set INTEGER,
  ai_analyzed INTEGER,
  safety_scanned INTEGER,
  likes_count INTEGER,
  comments_count INTEGER,
  reblogs_count INTEGER,
  views INTEGER,
  size_bytes INTEGER,
  publish_at TEXT,
  source TEXT,
  source_url TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS media_created ON media(created_at DESC, id);
CREATE INDEX IF NOT EXISTS media_featured_created ON media(featured, created_at DESC, id);
CREATE INDEX IF NOT EXISTS media_author_created ON media(author_id, created_at DESC, id);
CREATE INDEX IF NOT EXISTS media_visibility_created ON media(is_deleted, is_private, hidden, created_at DESC);
CREATE INDEX IF NOT EXISTS media_file_hash ON media(file_hash) WHERE file_hash IS NOT NULL;
CREATE INDEX IF NOT EXISTS media_publish_at ON media(publish_at) WHERE publish_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS media_tags (
  media_id TEXT NOT NULL,
  source TEXT NOT NULL CHECK (source IN ('tags', 'ai_tags')),
  position INTEGER NOT NULL,
  tag TEXT NOT NULL,
  PRIMARY KEY (media_id, source, position)
);
CREATE INDEX IF NOT EXISTS media_tags_tag ON media_tags(tag, media_id);

CREATE TABLE IF NOT EXISTS media_assets (
  media_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  storage_path TEXT,
  thumb_path TEXT,
  content_type TEXT,
  ext TEXT,
  media_type TEXT,
  sort_order INTEGER,
  PRIMARY KEY (media_id, position)
);

CREATE TABLE IF NOT EXISTS media_people (
  media_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  user_id TEXT,
  username TEXT,
  PRIMARY KEY (media_id, position)
);

CREATE TABLE IF NOT EXISTS thumbs (
  id TEXT PRIMARY KEY,
  storage_path TEXT,
  content_type TEXT,
  is_deleted INTEGER,
  extras TEXT,
  source_sha256 TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS thumbs_path ON thumbs(storage_path) WHERE storage_path IS NOT NULL;

CREATE TABLE IF NOT EXISTS comments (
  id TEXT PRIMARY KEY,
  media_id TEXT,
  user_id TEXT,
  username TEXT,
  parent_id TEXT,
  text TEXT,
  created_at TEXT,
  avatar_url TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS comments_media_created ON comments(media_id, created_at);

CREATE TABLE IF NOT EXISTS comment_likes (
  comment_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  PRIMARY KEY (comment_id, user_id)
);

CREATE TABLE IF NOT EXISTS likes (
  user_id TEXT NOT NULL,
  media_id TEXT NOT NULL,
  id TEXT,
  created_at TEXT,
  PRIMARY KEY (user_id, media_id)
);
CREATE INDEX IF NOT EXISTS likes_media ON likes(media_id);

CREATE TABLE IF NOT EXISTS saved (
  user_id TEXT NOT NULL,
  media_id TEXT NOT NULL,
  id TEXT,
  created_at TEXT,
  PRIMARY KEY (user_id, media_id)
);
CREATE INDEX IF NOT EXISTS saved_media ON saved(media_id);

CREATE TABLE IF NOT EXISTS follows (
  follower_id TEXT NOT NULL,
  following_id TEXT NOT NULL,
  id TEXT,
  created_at TEXT,
  PRIMARY KEY (follower_id, following_id)
);
CREATE INDEX IF NOT EXISTS follows_following ON follows(following_id);

CREATE TABLE IF NOT EXISTS blocks (
  blocker_id TEXT NOT NULL,
  blocked_id TEXT NOT NULL,
  id TEXT,
  created_at TEXT,
  PRIMARY KEY (blocker_id, blocked_id)
);
CREATE INDEX IF NOT EXISTS blocks_blocked ON blocks(blocked_id);

CREATE TABLE IF NOT EXISTS reblogs (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  media_id TEXT,
  author_id TEXT,
  note TEXT,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS reblogs_media ON reblogs(media_id);
CREATE INDEX IF NOT EXISTS reblogs_user ON reblogs(user_id);

CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  actor_id TEXT,
  type TEXT,
  text TEXT,
  media_id TEXT,
  comment_id TEXT,
  read INTEGER,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications(user_id, id);
CREATE INDEX IF NOT EXISTS notifications_user_read ON notifications(user_id, read);

CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY,
  reporter_id TEXT,
  target_type TEXT,
  target_id TEXT,
  reason TEXT,
  status TEXT,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS watch_events (
  id TEXT PRIMARY KEY,
  viewer_id TEXT,
  media_id TEXT,
  dwell_ms INTEGER,
  category TEXT,
  created_at TEXT,
  updated_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS watch_events_viewer_media ON watch_events(viewer_id, media_id);

CREATE TABLE IF NOT EXISTS watch_event_tags (
  event_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  tag TEXT NOT NULL,
  PRIMARY KEY (event_id, position)
);
CREATE INDEX IF NOT EXISTS watch_event_tags_tag ON watch_event_tags(tag);

CREATE TABLE IF NOT EXISTS conversations (
  id TEXT PRIMARY KEY,
  type TEXT,
  name TEXT,
  created_by TEXT,
  created_at TEXT,
  last_message_at TEXT,
  last_message_preview TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS conversation_members (
  conversation_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  PRIMARY KEY (conversation_id, user_id)
);

CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY,
  conversation_id TEXT,
  sender_id TEXT,
  text TEXT,
  created_at TEXT,
  attachment_path TEXT,
  attachment_name TEXT,
  attachment_type TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS messages_conversation_created ON messages(conversation_id, created_at);

CREATE TABLE IF NOT EXISTS conv_reads (
  conversation_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  last_read_at TEXT,
  PRIMARY KEY (conversation_id, user_id)
);

CREATE TABLE IF NOT EXISTS chat_files (
  id TEXT PRIMARY KEY,
  conversation_id TEXT,
  storage_path TEXT,
  content_type TEXT,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS stories (
  id TEXT PRIMARY KEY,
  author_id TEXT,
  author_username TEXT,
  title TEXT,
  summary TEXT,
  text_content TEXT,
  category TEXT,
  status TEXT,
  safety_flag TEXT,
  safety_reason TEXT,
  source TEXT,
  hidden INTEGER,
  is_deleted INTEGER,
  likes_count INTEGER,
  comments_count INTEGER,
  views INTEGER,
  word_count INTEGER,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS stories_created ON stories(created_at DESC, id);

CREATE TABLE IF NOT EXISTS story_tags (
  story_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  tag TEXT NOT NULL,
  PRIMARY KEY (story_id, position)
);

CREATE TABLE IF NOT EXISTS story_likes (
  user_id TEXT NOT NULL,
  story_id TEXT NOT NULL,
  PRIMARY KEY (user_id, story_id)
);

CREATE TABLE IF NOT EXISTS stories_blocked (
  id TEXT PRIMARY KEY,
  author_id TEXT,
  title TEXT,
  safety_reason TEXT,
  source TEXT,
  word_count INTEGER,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS story_jobs (
  id TEXT PRIMARY KEY,
  status TEXT,
  updated_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_concepts (
  id TEXT PRIMARY KEY,
  label TEXT,
  kind TEXT,
  active INTEGER,
  ontology_version TEXT,
  discovered INTEGER,
  approved_at TEXT,
  approved_by TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_concept_parents (
  concept_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  parent_key TEXT NOT NULL,
  PRIMARY KEY (concept_id, position)
);

CREATE TABLE IF NOT EXISTS ksi_concept_synonyms (
  concept_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  synonym TEXT NOT NULL,
  PRIMARY KEY (concept_id, position)
);
CREATE INDEX IF NOT EXISTS ksi_concept_synonyms_synonym ON ksi_concept_synonyms(synonym);

-- `count` is the original column name. The mirror writes `item_count`.
-- 004_suggestion_item_count.sql adds that column. Do not re-run 004 if it exists.
CREATE TABLE IF NOT EXISTS ksi_concept_suggestions (
  id TEXT PRIMARY KEY,
  label TEXT,
  kind TEXT,
  status TEXT,
  count INTEGER,
  max_confidence REAL,
  created_at TEXT,
  updated_at TEXT,
  approved_at TEXT,
  approved_by TEXT,
  rejected_at TEXT,
  rejected_by TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_suggestion_samples (
  suggestion_id TEXT NOT NULL,
  position INTEGER NOT NULL,
  media_id TEXT NOT NULL,
  PRIMARY KEY (suggestion_id, position)
);

CREATE TABLE IF NOT EXISTS ksi_content (
  media_id TEXT PRIMARY KEY,
  status TEXT,
  notes TEXT,
  n_concepts INTEGER,
  n_confident INTEGER,
  indexed_at TEXT,
  updated_at TEXT,
  review_accepted INTEGER,
  concept_dna_json TEXT,
  model_versions_json TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_content_concept (
  id TEXT PRIMARY KEY,
  media_id TEXT,
  concept_key TEXT,
  state TEXT,
  role TEXT,
  confidence REAL,
  ontology_version TEXT,
  updated_at TEXT,
  human_verified INTEGER,
  breakdown_json TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS ksi_content_concept_media ON ksi_content_concept(media_id);
CREATE INDEX IF NOT EXISTS ksi_content_concept_key_state ON ksi_content_concept(concept_key, state);

CREATE TABLE IF NOT EXISTS ksi_evidence (
  id TEXT PRIMARY KEY,
  media_id TEXT,
  concept_key TEXT,
  source TEXT,
  value TEXT,
  confidence REAL,
  role TEXT,
  region TEXT,
  model_provider TEXT,
  model_name TEXT,
  model_version TEXT,
  created_at TEXT,
  contradicts_json TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE INDEX IF NOT EXISTS ksi_evidence_media_concept ON ksi_evidence(media_id, concept_key);

CREATE TABLE IF NOT EXISTS ksi_pending_evidence (
  id TEXT PRIMARY KEY,
  media_id TEXT,
  concept_key TEXT,
  label TEXT,
  kind TEXT,
  role TEXT,
  confidence REAL,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_review_queue (
  media_id TEXT PRIMARY KEY,
  reasons_json TEXT,
  resolved INTEGER,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_corrections (
  id TEXT PRIMARY KEY,
  media_id TEXT,
  concept_key TEXT,
  action TEXT,
  from_json TEXT,
  to_json TEXT,
  source TEXT,
  reason TEXT,
  ontology_version TEXT,
  ts TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_embeddings (
  media_id TEXT PRIMARY KEY,
  scope TEXT,
  model TEXT,
  dim INTEGER,
  vector BLOB,
  text TEXT,
  created_at TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_runs (
  id TEXT PRIMARY KEY,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ksi_progress (
  id TEXT PRIMARY KEY,
  extras TEXT,
  source_sha256 TEXT
);

-- Job rows hold scalars. A canonical payload over 1.5 MB, including the
-- crawl document past D1's 2 MB row limit, is stored in job_blobs instead
-- of extras. Part 0 is the start of that payload. Joining parts in order
-- restores the bytes.

CREATE TABLE IF NOT EXISTS crawl_jobs (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  url TEXT,
  status TEXT,
  title TEXT,
  reason TEXT,
  pages_visited INTEGER,
  pages_seen INTEGER,
  found INTEGER,
  item_count INTEGER,
  cancel_requested INTEGER,
  created_at TEXT,
  updated_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS import_jobs (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  status TEXT,
  source TEXT,
  created_at TEXT,
  updated_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS backfill_jobs (
  id TEXT PRIMARY KEY,
  job_id TEXT,
  kind TEXT,
  status TEXT,
  mode TEXT,
  created_at TEXT,
  updated_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS upscale_jobs (
  id TEXT PRIMARY KEY,
  media_id TEXT,
  status TEXT,
  created_at TEXT,
  updated_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS discord_jobs (
  id TEXT PRIMARY KEY,
  status TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ops_jobs (
  id TEXT PRIMARY KEY,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ai_chats (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  session_id TEXT,
  created_at TEXT,
  updated_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS ai_usage (
  id TEXT PRIMARY KEY,
  day TEXT,
  model TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS donations (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  status TEXT,
  currency TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS settings (
  id TEXT PRIMARY KEY,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS job_blobs (
  collection TEXT NOT NULL,
  document_id TEXT NOT NULL,
  part INTEGER NOT NULL,
  payload TEXT NOT NULL,
  PRIMARY KEY (collection, document_id, part)
);

CREATE TABLE IF NOT EXISTS site_settings (
  id TEXT PRIMARY KEY,
  body_json TEXT,
  updated_at TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS upload_sessions (
  id TEXT PRIMARY KEY,
  upload_id TEXT,
  user_id TEXT,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS upload_chunks (
  id TEXT PRIMARY KEY,
  upload_id TEXT,
  user_id TEXT,
  chunk_index INTEGER,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);

CREATE TABLE IF NOT EXISTS sql_migration_audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  collection TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  base_count INTEGER,
  overlay_count INTEGER,
  tombstone_count INTEGER,
  sql_count INTEGER,
  junction_count INTEGER,
  checksum TEXT,
  mismatch_count INTEGER
);

-- document_id and field only. No payload, email, hash, or token.
CREATE TABLE IF NOT EXISTS sql_migration_mismatch (
  audit_id INTEGER NOT NULL,
  document_id TEXT NOT NULL,
  field TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sql_migration_mismatch_audit ON sql_migration_mismatch(audit_id);
