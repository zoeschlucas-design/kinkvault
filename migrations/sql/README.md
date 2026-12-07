# Relational schema for kinkvault-sql

`001_kinkvault_sql.sql` creates empty tables and indexes. It does not insert
or update rows. Every statement is `CREATE TABLE IF NOT EXISTS` or
`CREATE INDEX IF NOT EXISTS`, so applying it again is safe.

The Worker build does not run these files. The generated Wrangler config
does not bind `kinkvault-sql`. Dual-write code is present and idle:
`SQL_DUAL_WRITE` defaults to empty, and it is not a var in that config.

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

## Dual-write flag

The preview commit stays the member write. A mirror runs only for a
collection named in `SQL_DUAL_WRITE`, on a background thread with a 5 second
timeout. A failure increments a log counter (`sql mirror failed
collection=… operation=… error=… failures=…`) and does not change the
member response. The log line has no document body.

Unset, empty, `off`, `0`, `false`, and `none` keep every collection off.
There is no value that turns every collection on. Names are comma-separated.

This tree does not set the variable and does not add the `SQL` binding.
Without that binding the mirror route cannot write; the member request
still succeeds. Add the binding in a later change, then set the variable
on `kinkvault-cloud-preview` (dashboard variable, or `npx wrangler secret put SQL_DUAL_WRITE`). Those commands publish a Worker version. This change does not run them.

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
