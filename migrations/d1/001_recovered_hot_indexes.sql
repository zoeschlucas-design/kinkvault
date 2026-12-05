-- KinkVault RECOVERED D1 indexes for public list reads.
-- Database: kinkvault-recovery-dec02
-- Binding: RECOVERED
--
-- Apply only after review. This file does not run automatically.
--   npx wrangler d1 execute kinkvault-recovery-dec02 --remote --file=migrations/d1/001_recovered_hot_indexes.sql
--
-- Safe to re-run. Every statement is CREATE INDEX IF NOT EXISTS.
-- No INSERT, UPDATE, DELETE, DROP, or ALTER. Documents are not rewritten.
-- CREATE INDEX reads existing rows once to build the index.
-- The Worker keeps working if these indexes are not created yet; the same
-- SQL is valid without them and just scans more rows.
--
-- Query shape these indexes serve (literal json paths, never json_extract(payload, ?)):
--   WHERE collection = ? AND document_id > ? ORDER BY document_id LIMIT ?
--   WHERE collection = 'notifications' AND json_extract(payload, '$.user_id') = ?
--   WHERE collection = 'media' AND json_extract(payload, '$.author_id') = ?
--     ORDER BY json_extract(payload, '$.created_at') DESC, document_id ASC LIMIT ?
--   WHERE collection = 'media' ORDER BY json_extract(payload, '$.created_at') DESC LIMIT ?
--   WHERE collection = 'follows' AND json_extract(payload, '$.follower_id') = ?

CREATE INDEX IF NOT EXISTS recovery_documents_collection_document ON recovery_documents(collection, document_id);
CREATE INDEX IF NOT EXISTS recovery_notifications_user ON recovery_documents(json_extract(payload, '$.user_id'), document_id) WHERE collection = 'notifications';
CREATE INDEX IF NOT EXISTS recovery_media_created ON recovery_documents(collection, json_extract(payload, '$.created_at') DESC, document_id);
CREATE INDEX IF NOT EXISTS recovery_media_featured_created ON recovery_documents(collection, json_type(payload, '$.featured'), json_extract(payload, '$.created_at') DESC, document_id);
CREATE INDEX IF NOT EXISTS recovery_media_author_created ON recovery_documents(collection, json_extract(payload, '$.author_id'), json_extract(payload, '$.created_at') DESC, document_id);
CREATE INDEX IF NOT EXISTS recovery_follows_follower ON recovery_documents(collection, json_extract(payload, '$.follower_id'), document_id);
CREATE INDEX IF NOT EXISTS recovery_follows_following ON recovery_documents(collection, json_extract(payload, '$.following_id'), document_id);
CREATE INDEX IF NOT EXISTS recovery_users_verified ON recovery_documents(collection, json_type(payload, '$.verified'), document_id);
CREATE INDEX IF NOT EXISTS recovery_users_role ON recovery_documents(collection, json_extract(payload, '$.role'), document_id);
CREATE INDEX IF NOT EXISTS recovery_chunks_collection_document_part ON recovery_chunks(collection, document_id, part);
