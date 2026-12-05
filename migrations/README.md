# D1 indexes for public list endpoints

These files are not applied by the Worker build or by deploys. Lucas runs them
against production after review. They only create indexes. They do not rewrite
documents, and they are safe to run more than once.

Before applying anything, record a D1 Time Travel bookmark for each database
and keep the bookmark id. Time Travel restore rewinds the whole database,
including overlay writes made after the bookmark, so it is the emergency
rollback. The normal rollback is `migrations/d1/rollback_hot_indexes.sql`
(DROP INDEX only) plus `git revert` of this change. The adapter still answers
reads if the indexes are absent.

```sh
npx wrangler d1 time-travel info kinkvault-recovery-dec02
npx wrangler d1 time-travel info kinkvault-preview-edits-dec04
```

Restore only if a bookmark rewind is actually required:

```sh
npx wrangler d1 time-travel restore kinkvault-recovery-dec02 --bookmark <bookmark-id>
npx wrangler d1 time-travel restore kinkvault-preview-edits-dec04 --bookmark <bookmark-id>
```

From the repo root, with a Wrangler login that can administer the two D1
databases:

```sh
npx wrangler d1 execute kinkvault-recovery-dec02 --remote --file=migrations/d1/001_recovered_hot_indexes.sql
npx wrangler d1 execute kinkvault-preview-edits-dec04 --remote --file=migrations/d1/002_preview_hot_indexes.sql
```

Optional local check (no production access):

```sh
npx wrangler d1 execute kinkvault-recovery-dec02 --local --file=migrations/d1/001_recovered_hot_indexes.sql
```

The container creates the same expression indexes on its disposable SQLite
snapshot at startup (`CREATE INDEX IF NOT EXISTS`). Public reads stay correct
if a D1 index is missing; they just read more rows until the index exists.

Public file lookups are a separate pair of indexes, also not applied by the
build. The Worker serves `/api/files` from R2 only when those lookups are
index searches. Until Lucas runs them, file requests stay on the container.

```sh
npx wrangler d1 execute kinkvault-recovery-dec02 --remote --file=migrations/d1/003_recovered_file_lookup.sql
npx wrangler d1 execute kinkvault-preview-edits-dec04 --remote --file=migrations/d1/004_preview_file_lookup.sql
```

Rollback is dropping the named indexes. Do not drop tables. The file-lookup
rollback is `migrations/d1/rollback_public_file_indexes.sql`.

```sh
# example, after an explicit decision to roll back:
# DROP INDEX IF EXISTS recovery_media_created;
```
