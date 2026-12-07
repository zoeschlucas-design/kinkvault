# Relational schema for kinkvault-sql

`001_kinkvault_sql.sql` creates empty tables and indexes. It does not insert
or update rows. Every statement is `CREATE TABLE IF NOT EXISTS` or
`CREATE INDEX IF NOT EXISTS`, so applying it again is safe.

The Worker build does not run these files. The generated Wrangler config
binds `kinkvault-sql` as `SQL`. `SQL_DUAL_WRITE` is not a var in that config
and still defaults to empty in the container. `SQL_READ_COLLECTIONS` is set
to `media` in that config. See the read-flag section below.

Stage 0 (Time Travel bookmarks and creating the empty `kinkvault-sql`
database) is done outside this change. Apply the file only after that
database exists.

Record a bookmark first. Restoring it rewinds the whole database:

```sh
npx wrangler d1 time-travel info kinkvault-sql
```

From the repo root:

```sh
npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/001_kinkvault_sql.sql
```

`002_mirror_keys.sql` adds `doc_id` on tables whose primary key is not the
adapter document id, plus `concept_follows` and `safety_progress`. It is
`ALTER TABLE`, so run it once, after 001. This repository does not run it.

```sh
npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/002_mirror_keys.sql
```

`003_backfill_checkpoint.sql` adds `sql_migration_checkpoint` for stage 4 backfill
resume state. Apply before the operator backfill:

```sh
npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/003_backfill_checkpoint.sql
```

The stage 4 operator script is `scripts/sql_backfill.py`. See
`docs/sql-backfill-runbook.md`. It is not invoked by deploy or cron.

`004_suggestion_item_count.sql` adds `item_count INTEGER` on
`ksi_concept_suggestions`. The mirror stores the document field `count`
there. Production already has the column. `ALTER TABLE` has no
`IF NOT EXISTS`. Do not run 004 on a database that already has
`item_count`. A second run stops with a duplicate-column error and does
not rewrite rows.

```sh
npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/004_suggestion_item_count.sql
```

## Dual-write flag

The preview commit stays the member write. A mirror runs only for a
collection named in `SQL_DUAL_WRITE`, on a background thread with a 5 second
timeout. A failure increments a log counter (`sql mirror failed
collection=… operation=… error=… failures=…`) and does not change the
member response. The log line has no document body.

Unset, empty, `off`, `0`, `false`, and `none` keep every collection off.
There is no value that turns every collection on. Names are comma-separated.

This tree does not set `SQL_DUAL_WRITE`. The `SQL` binding is in the
generated config. Without a value for the variable the mirror does not
write; the member request still succeeds. Set the variable on
`kinkvault-cloud-preview` (dashboard variable, or `npx wrangler secret put SQL_DUAL_WRITE`). Those commands publish a Worker version. This change does not run them.

One collection:

```text
site_settings
```

Several:

```text
site_settings,follows
```

Turn one collection off by saving the list without that name. Turn every
collection off by deleting the variable or setting it to `off`.

## Read flag

`SQL_READ_COLLECTIONS` uses the same values as `SQL_DUAL_WRITE`. The
generated config sets it to `media`, so a deploy reads the media
collection from `kinkvault-sql`. Every other name stays on the JSON
snapshot, including names that appear in the list but are not implemented.
Unset, empty, `off`, `0`, `false`, and `none` read every collection from
JSON. That is the rollback. Dual-write is a separate variable and stays
unchanged.

```text
media
```

To turn media back to JSON, set the variable to `off`. A deploy of a config
that still says `media` turns it on again.
