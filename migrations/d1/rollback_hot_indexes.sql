-- Roll back the public-list indexes. Drops indexes only. Does not touch rows.
-- Not run by the build. Use it only if the new indexes themselves must go away.
--
-- npx wrangler d1 execute kinkvault-recovery-dec02 --remote --file=migrations/d1/rollback_hot_indexes.sql
-- Then the preview statements below, against kinkvault-preview-edits-dec04.
-- Preview statements are in this file too; run the whole file only on the
-- database that owns those index names, or split the two sections.
--
-- Recovered (kinkvault-recovery-dec02):
DROP INDEX IF EXISTS recovery_documents_collection_document;
DROP INDEX IF EXISTS recovery_notifications_user;
DROP INDEX IF EXISTS recovery_media_created;
DROP INDEX IF EXISTS recovery_media_featured_created;
DROP INDEX IF EXISTS recovery_media_author_created;
DROP INDEX IF EXISTS recovery_follows_follower;
DROP INDEX IF EXISTS recovery_follows_following;
DROP INDEX IF EXISTS recovery_users_verified;
DROP INDEX IF EXISTS recovery_users_role;
DROP INDEX IF EXISTS recovery_chunks_collection_document_part;

-- Preview (kinkvault-preview-edits-dec04). Do not run these on the recovered database.
DROP INDEX IF EXISTS preview_notifications_user;
DROP INDEX IF EXISTS preview_media_created;
DROP INDEX IF EXISTS preview_media_featured_created;
DROP INDEX IF EXISTS preview_media_author_created;
DROP INDEX IF EXISTS preview_follows_follower;
DROP INDEX IF EXISTS preview_follows_following;
DROP INDEX IF EXISTS preview_users_verified;
DROP INDEX IF EXISTS preview_users_role;
