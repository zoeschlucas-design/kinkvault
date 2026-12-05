-- Point lookups for public /api/files reads.
-- Database: kinkvault-recovery-dec02
-- Binding: RECOVERED
--
-- Not applied by the build or by deploys. Lucas runs it after a Time Travel
-- bookmark. Safe to re-run. CREATE INDEX IF NOT EXISTS only.
--
-- The Worker serves a file from R2 only when EXPLAIN QUERY PLAN uses one of
-- these indexes. Until then every /api/files request stays on the container.

CREATE INDEX IF NOT EXISTS recovery_file_storage_path
ON recovery_documents(collection, json_extract(payload, '$.storage_path'));

CREATE INDEX IF NOT EXISTS recovery_file_thumb_path
ON recovery_documents(collection, json_extract(payload, '$.thumb_path'));
