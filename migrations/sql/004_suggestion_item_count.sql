-- The mirror writes the document field `count` to column `item_count`
-- (`sql_mirror._RENAMES`). 001 created `ksi_concept_suggestions.count` and
-- did not create `item_count`. Production kinkvault-sql already has
-- `item_count`. Apply this on a database created from 001 that does not
-- have the column yet, so a fresh database matches production.
--
-- SQLite ALTER TABLE ADD COLUMN has no IF NOT EXISTS. Do not run this file
-- on a database that already has `ksi_concept_suggestions.item_count`
-- (production, or any database where this file has already succeeded).
-- A second run fails with a duplicate-column error and does not rewrite rows.
--
--   npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/004_suggestion_item_count.sql

ALTER TABLE ksi_concept_suggestions ADD COLUMN item_count INTEGER;
