-- KinkVault PREVIEW D1 indexes for the overlay read by the same public lists.
-- Database: kinkvault-preview-edits-dec04
-- Binding: PREVIEW
--
-- Apply only after review. This file does not run automatically.
--   npx wrangler d1 execute kinkvault-preview-edits-dec04 --remote --file=migrations/d1/002_preview_hot_indexes.sql
--
-- Safe to re-run. Every statement is CREATE INDEX IF NOT EXISTS.
-- No INSERT, UPDATE, DELETE, DROP, or ALTER. Overlay rows are not rewritten.
-- preview_documents already has a UNIQUE key on (collection, document_id)
-- (the bridge uses ON CONFLICT(collection, document_id)). That key is not
-- recreated here. Paging must still be `collection = ? AND document_id > ?`
-- with no OR, or SQLite will not range-scan that key.
--
-- Run 001 first. If a statement fails because a column is missing, stop and
-- do not edit the file to force it; the code falls back to the existing reader.

CREATE INDEX IF NOT EXISTS preview_notifications_user ON preview_documents(json_extract(payload, '$.user_id'), document_id) WHERE collection = 'notifications';
CREATE INDEX IF NOT EXISTS preview_media_created ON preview_documents(collection, json_extract(payload, '$.created_at') DESC, document_id);
CREATE INDEX IF NOT EXISTS preview_media_featured_created ON preview_documents(collection, json_type(payload, '$.featured'), json_extract(payload, '$.created_at') DESC, document_id);
CREATE INDEX IF NOT EXISTS preview_media_author_created ON preview_documents(collection, json_extract(payload, '$.author_id'), json_extract(payload, '$.created_at') DESC, document_id);
CREATE INDEX IF NOT EXISTS preview_follows_follower ON preview_documents(collection, json_extract(payload, '$.follower_id'), document_id);
CREATE INDEX IF NOT EXISTS preview_follows_following ON preview_documents(collection, json_extract(payload, '$.following_id'), document_id);
CREATE INDEX IF NOT EXISTS preview_users_verified ON preview_documents(collection, json_type(payload, '$.verified'), document_id);
CREATE INDEX IF NOT EXISTS preview_users_role ON preview_documents(collection, json_extract(payload, '$.role'), document_id);
