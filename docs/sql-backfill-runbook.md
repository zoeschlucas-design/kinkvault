# Stage 4: JSON → SQL backfill runbook

Operator-only. This is **not** wired to the `*/5` cron or any HTTP route. It does not flip `SQL_DUAL_WRITE` or add production bindings.

## Preconditions (owner)

1. Time Travel bookmark on `kinkvault-sql` before the first write.
2. Schema applied on `kinkvault-sql`:
   - `migrations/sql/001_kinkvault_sql.sql`
   - `migrations/sql/002_mirror_keys.sql`
   - `migrations/sql/003_backfill_checkpoint.sql`
3. Dual-write for a collection may run before or after its backfill; overlay still wins during the merge.

Database ids (this repo does not create or bind them):

| Database | Id |
| --- | --- |
| `kinkvault-recovery-dec02` | `403811aa-1e32-4e12-8ea8-c8329b5e043a` |
| `kinkvault-preview-edits-dec04` | `99509eba-3f5b-4288-9a53-eab0fb342d80` |
| `kinkvault-sql` | `c31d8612-6372-4762-a14d-39aa6abd3d38` |

## Merge rule

For each document id: read recovery (stitch `recovery_chunks` when `chunk_count > 0`, verify `sha256` and `payload_bytes`), then apply preview overlay on that id (replace payload or tombstone). A second overlay page pass catches overlay-only ids. Row shape matches dual-write via `sql_mirror.build_statements`.

## Commands (repo root)

Bootstrap checkpoint table (once):

```sh
npx wrangler d1 execute kinkvault-sql --remote --file=migrations/sql/003_backfill_checkpoint.sql
```

Dry-run one recovery page for `site_settings` (reads remote JSON DBs; **no SQL writes**):

```sh
python3 scripts/sql_backfill.py --dry-run --collection site_settings --once --throttle 0.5
```

Live single-step (one page, then exit — safe for throttling):

```sh
python3 scripts/sql_backfill.py --collection media --once --throttle 0.5
```

Resume is automatic: re-run the same command; progress is in `sql_migration_checkpoint` on `kinkvault-sql`.

Run all collections until each reports `done` (operator loop):

```sh
while python3 scripts/sql_backfill.py --once --throttle 0.5 | tee -a sql-backfill.log | grep -q '"done": false'; do :; done
```

Per-collection verify-only (after phases reach `verify`):

```sh
python3 scripts/sql_backfill.py --collection notifications --once
```

## Checksums and mismatches

After the overlay pass, each collection (except ephemeral `upload_sessions` / `upload_chunks`) gets a row in `sql_migration_audit` with counts and a checksum of sorted `document_id || source_sha256` lines from merged JSON. Junction table counts are compared to array lengths in JSON. Failures land in `sql_migration_mismatch` with **document id and field name only** — no payloads, emails, or credential columns.

## Transport

When `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` are set, remote reads and writes use the D1 HTTP API. The token is read from the environment and is not printed. Writes are sent as parameterized batches. The verify phase reads checksum rows back through the same connection (`fetchall`). If the token is unset, the script uses `npx wrangler d1 execute` instead.

## Logging

The operator script and backfill module do not print `password_hash`, `google_sub`, `token_hash`, push key material, or the API token. Wrangler and HTTP errors are passed through a redaction helper.

## Rollback

- Reads: media follows `SQL_READ_COLLECTIONS`. `off` (or empty) loads that collection from the JSON snapshot again. Other collections stay on JSON either way.
- SQL: delete the collection’s rows on `kinkvault-sql`, or Time Travel restore the bookmark taken before backfill.
- Re-run: idempotent upserts and checkpoint resume.

## Scale (from `docs/sql-conversion-plan.md`, 2026-12-07 snapshot)

One full pass plus verification is on the order of **~1.1M D1 rows read** and **~1.4M rows written** (included on Workers Paid; incremental charge $0 at plan rates). Wall time depends on throttle and page sizes; with default limits (~200 recovery / 100 overlay rows per step) and `--throttle 0.5`, expect **roughly 3–6 hours** of operator stepping for the full catalog (thousands of wrangler calls), not a single long transaction.