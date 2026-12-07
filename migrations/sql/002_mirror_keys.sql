-- Columns the dual-write needs that are not in 001.
-- Run once, after 001, and before turning any SQL_DUAL_WRITE flag on.
-- Not applied by the Worker build.
--   npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/002_mirror_keys.sql
--
-- Tombstones only carry the adapter document id. These tables are keyed by
-- something else, so doc_id is how a delete finds the row.
-- ALTER TABLE does not have IF NOT EXISTS. Do not run this file twice.

ALTER TABLE story_likes ADD COLUMN doc_id TEXT;
ALTER TABLE conv_reads ADD COLUMN doc_id TEXT;
ALTER TABLE ksi_content ADD COLUMN doc_id TEXT;
ALTER TABLE ksi_review_queue ADD COLUMN doc_id TEXT;
ALTER TABLE ksi_embeddings ADD COLUMN doc_id TEXT;
ALTER TABLE ksi_embeddings ADD COLUMN extras TEXT;

CREATE INDEX IF NOT EXISTS story_likes_doc ON story_likes(doc_id);
CREATE INDEX IF NOT EXISTS conv_reads_doc ON conv_reads(doc_id);
CREATE INDEX IF NOT EXISTS ksi_content_doc ON ksi_content(doc_id);
CREATE INDEX IF NOT EXISTS ksi_review_queue_doc ON ksi_review_queue(doc_id);
CREATE INDEX IF NOT EXISTS ksi_embeddings_doc ON ksi_embeddings(doc_id);

CREATE TABLE IF NOT EXISTS concept_follows (
  id TEXT PRIMARY KEY,
  user_id TEXT,
  concept_key TEXT,
  created_at TEXT,
  extras TEXT,
  source_sha256 TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS concept_follows_pair ON concept_follows(user_id, concept_key);

CREATE TABLE IF NOT EXISTS safety_progress (
  id TEXT PRIMARY KEY,
  extras TEXT,
  source_sha256 TEXT
);
