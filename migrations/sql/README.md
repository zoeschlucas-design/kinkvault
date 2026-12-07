# Relational schema for kinkvault-sql

`001_kinkvault_sql.sql` creates empty tables and indexes. It does not insert
or update rows. Every statement is `CREATE TABLE IF NOT EXISTS` or
`CREATE INDEX IF NOT EXISTS`, so applying it again is safe.

The Worker build does not run this file. Nothing in `cloudflare_build.py`
reads `migrations/sql/`. The `SQL` binding is not in the generated Wrangler
config. Adding it there would change the Worker that deploys from this
branch, and the database is created separately. The binding lands with the
dual-write work.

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
