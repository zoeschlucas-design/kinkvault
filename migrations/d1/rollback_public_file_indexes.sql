-- Drop the public file lookup indexes only. Does not touch rows.
-- Not run by the build.
--
-- Recovered:
--   npx wrangler d1 execute kinkvault-recovery-dec02 --remote --file=migrations/d1/rollback_public_file_indexes.sql
-- Preview (run only the preview statements on kinkvault-preview-edits-dec04):

DROP INDEX IF EXISTS recovery_file_storage_path;
DROP INDEX IF EXISTS recovery_file_thumb_path;
DROP INDEX IF EXISTS preview_file_storage_path;
DROP INDEX IF EXISTS preview_file_thumb_path;
