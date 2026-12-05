-- Point lookups for public /api/files reads on the preview overlay.
-- Database: kinkvault-preview-edits-dec04
-- Binding: PREVIEW
--
-- Not applied by the build or by deploys. CREATE INDEX IF NOT EXISTS only.
-- preview_documents already has UNIQUE(collection, document_id). These indexes
-- add storage_path and thumb_path. The Worker falls back to the container
-- when the lookup would scan.

CREATE INDEX IF NOT EXISTS preview_file_storage_path
ON preview_documents(collection, json_extract(payload, '$.storage_path'));

CREATE INDEX IF NOT EXISTS preview_file_thumb_path
ON preview_documents(collection, json_extract(payload, '$.thumb_path'));
