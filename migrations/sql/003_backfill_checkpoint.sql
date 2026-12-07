-- Stage 4 backfill progress on kinkvault-sql only.
-- Safe to re-run: CREATE TABLE IF NOT EXISTS only.
--   npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/003_backfill_checkpoint.sql

CREATE TABLE IF NOT EXISTS sql_migration_checkpoint (
  collection TEXT PRIMARY KEY,
  phase TEXT NOT NULL,
  cursor_after TEXT,
  base_rows INTEGER NOT NULL DEFAULT 0,
  overlay_rows INTEGER NOT NULL DEFAULT 0,
  tombstones INTEGER NOT NULL DEFAULT 0,
  preview_revision INTEGER,
  updated_at TEXT
);