"""Paged JSON-to-SQL backfill (stage 4).

Reads recovery and preview overlay (read-only). Writes kinkvault-sql only.
Uses sql_mirror.build_statements for row shape. Overlay wins over recovery.
"""
from __future__ import annotations

import hashlib
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from extended_json import exceeds_row, join_payload, loads, needs_blobs, sha256
from sql_mirror import SPECS, build_statements, sqlite_params

RECOVERY_LIMITS = {
    'crawl_jobs': 2,
    'ksi_embeddings': 10,
    'stories': 10,
    'backfill_jobs': 10,
    'import_jobs': 10,
}
DEFAULT_RECOVERY_LIMIT = 200
OVERLAY_LIMIT = 100
PHASE_RECOVERY = 'recovery'
PHASE_OVERLAY = 'overlay'
PHASE_VERIFY = 'verify'
PHASE_DONE = 'done'

# Ephemeral; excluded from checksum catalog per conversion plan.
CHECKSUM_SKIP = frozenset({'upload_sessions', 'upload_chunks'})

SENSITIVE_LOG = re.compile(
    r'(password_hash|google_sub|token_hash|p256dh|auth_key|endpoint|keys\.auth|keys\.p256dh)',
    re.I,
)

_COLLECTION_ORDER = (
    'site_settings', 'settings', 'safety_progress', 'ksi_progress', 'users',
    'follows', 'likes', 'saved', 'blocks', 'concept_follows', 'media', 'thumbs',
    'comments', 'notifications', 'conversations', 'messages', 'conv_reads',
    'chat_files', 'stories', 'story_likes', 'stories_blocked', 'story_jobs',
    'watch_events', 'reblogs', 'reports', 'email_verifications', 'password_resets',
    'push_subscriptions', 'verification_requests', 'avatars',
    'ksi_concepts', 'ksi_concept_suggestions', 'ksi_content', 'ksi_content_concept',
    'ksi_evidence', 'ksi_pending_evidence', 'ksi_review_queue', 'ksi_corrections',
    'ksi_embeddings', 'ksi_runs', 'crawl_jobs', 'import_jobs', 'backfill_jobs',
    'upscale_jobs', 'discord_jobs', 'ops_jobs', 'ai_chats', 'ai_usage', 'donations',
    'upload_sessions', 'upload_chunks',
)


def collection_order():
    seen = set()
    out = []
    for name in _COLLECTION_ORDER:
        if name in SPECS and name not in seen:
            out.append(name)
            seen.add(name)
    for name in sorted(SPECS):
        if name not in seen:
            out.append(name)
            seen.add(name)
    return out


def recovery_page_limit(collection):
    return RECOVERY_LIMITS.get(collection, DEFAULT_RECOVERY_LIMIT)


def safe_log_line(parts):
    text = ' '.join(str(p) for p in parts)
    if SENSITIVE_LOG.search(text):
        return re.sub(r'[^\s=]+', '[redacted]', text)
    return text


def stitch_payload(row, chunk_rows):
    chunk_count = int(row.get('chunk_count') or 0)
    if not chunk_count:
        return row['payload']
    parts = chunk_rows.get(row['id'], [])
    if len(parts) != chunk_count:
        raise RuntimeError('chunk sequence')
    if row.get('payload') is not None:
        raise RuntimeError('chunk payload')
    return join_payload(parts)


def verify_recovery_payload(row, payload):
    raw = payload.encode('utf-8')
    if row['bytes'] != len(raw):
        raise RuntimeError('payload_bytes')
    if row['sha256'] != hashlib.sha256(raw).hexdigest():
        raise RuntimeError('sha256')


def overlay_for_range(overlay_rows, id_min, id_max):
    return {
        r['id']: r
        for r in overlay_rows
        if id_min <= r['id'] <= id_max
    }


def merged_change(collection, doc_id, payload, deleted=False):
    return {'id': doc_id, 'payload': payload, 'deleted': 1 if deleted else 0}


def statements_for(collection, doc_id, payload, deleted=False):
    change = merged_change(collection, doc_id, payload, deleted=deleted)
    return build_statements(collection, [change])


def junction_count_from_doc(collection, doc):
    spec = SPECS.get(collection)
    if not spec or not isinstance(doc, dict):
        return 0
    total = 0
    for junction in spec.get('junctions', ()):
        value = doc.get(junction['field'])
        if isinstance(value, list):
            if junction.get('pair'):
                total += sum(1 for item in value if isinstance(item, str))
            elif junction.get('strings'):
                total += sum(1 for item in value if isinstance(item, str))
            else:
                total += sum(1 for item in value if isinstance(item, dict))
    return total


def checksum_digest(doc_map):
    """doc_map: document_id -> canonical payload string (live merged JSON)."""
    lines = []
    for doc_id in sorted(doc_map):
        payload = doc_map[doc_id]
        if payload is None:
            continue
        lines.append(f'{doc_id}\t{sha256(payload)}')
    blob = '\n'.join(lines).encode('utf-8')
    return hashlib.sha256(blob).hexdigest(), len(lines)


def _row_id_column(spec):
    if spec.get('pk_field'):
        return spec['pk_field']
    return spec.get('delete_column', 'id') if spec.get('doc_id') else 'id'


def sql_checksum_rows(conn, collection):
    spec = SPECS[collection]
    table = spec['table']
    col = _row_id_column(spec)
    if spec.get('plain'):
        rows = conn.execute(f'SELECT {col} AS id FROM {table} ORDER BY {col}').fetchall()
        lines = [f'{doc_id}\t' for (doc_id,) in rows]
    elif spec.get('body'):
        rows = conn.execute(f'SELECT id, source_sha256 FROM {table} ORDER BY id').fetchall()
        lines = [f'{doc_id}\t{digest or ""}' for doc_id, digest in rows]
    elif spec.get('pk_field'):
        rows = conn.execute(
            f'SELECT {spec["pk_field"]} AS id, source_sha256 FROM {table} ORDER BY {spec["pk_field"]}'
        ).fetchall()
        lines = [f'{doc_id}\t{digest or ""}' for doc_id, digest in rows]
    else:
        rows = conn.execute(f'SELECT id, source_sha256 FROM {table} ORDER BY id').fetchall()
        lines = [f'{doc_id}\t{digest or ""}' for doc_id, digest in rows]
    blob = '\n'.join(lines).encode('utf-8')
    return hashlib.sha256(blob).hexdigest(), len(lines)


def junction_sql_count(conn, collection):
    spec = SPECS[collection]
    total = 0
    for table, _column in spec.get('children', ()):
        total += conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
    return total


def compare_collection(conn, collection, json_doc_payloads, overlay_only_payloads):
    """Return list of mismatch dicts with document_id and field only."""
    mismatches = []
    json_map = dict(json_doc_payloads)
    json_map.update(overlay_only_payloads)
    json_digest, json_count = checksum_digest(json_map)
    sql_digest, sql_count = sql_checksum_rows(conn, collection)
    spec = SPECS[collection]
    if spec.get('plain'):
        plain_digest = hashlib.sha256(
            '\n'.join(f'{i}\t' for i in sorted(json_map)).encode('utf-8')
        ).hexdigest()
        if plain_digest != sql_digest:
            mismatches.append({'document_id': '*', 'field': 'checksum'})
    elif json_digest != sql_digest:
        mismatches.append({'document_id': '*', 'field': 'checksum'})
    if json_count != sql_count:
        mismatches.append({'document_id': '*', 'field': 'sql_count'})
    json_j = sum(
        junction_count_from_doc(collection, loads(p))
        for p in json_map.values()
        if p
    )
    sql_j = junction_sql_count(conn, collection)
    if json_j != sql_j:
        mismatches.append({'document_id': '*', 'field': 'junction_count'})
    if not spec.get('plain') and json_digest != sql_digest and json_count == sql_count:
        json_by_id = {doc_id: sha256(p) for doc_id, p in json_map.items() if p}
        table = spec['table']
        if spec.get('pk_field'):
            cur = conn.execute(
                f'SELECT {spec["pk_field"]}, source_sha256 FROM {table}'
            )
        else:
            cur = conn.execute(f'SELECT id, source_sha256 FROM {table}')
        for doc_id, digest in cur:
            want = json_by_id.get(doc_id)
            if want and digest != want:
                mismatches.append({'document_id': doc_id, 'field': 'source_sha256'})
    return mismatches, {
        'json_count': json_count,
        'sql_count': sql_count,
        'json_digest': json_digest,
        'sql_digest': sql_digest,
        'junction_count': sql_j,
        'json_junction_count': json_j,
    }


def apply_statements(conn, statements, dry_run=False):
    if dry_run or not statements:
        return 0
    n = 0
    for sql, params in statements:
        conn.execute(sql, sqlite_params(params))
        n += 1
    return n


class MemoryJsonCatalog:
    """In-memory recovery + preview for tests."""

    def __init__(self, recovery, overlay, chunks=None, expected=None):
        self.recovery = recovery
        self.overlay = overlay
        self.chunks = chunks or {}
        self.expected = expected or {}

    def recovery_page(self, collection, after, limit):
        rows = sorted(self.recovery.get(collection, []), key=lambda r: r['id'])
        if after is not None:
            rows = [r for r in rows if r['id'] > after]
        page = rows[:limit]
        if not page:
            exp = self.expected.get(collection, len(self.recovery.get(collection, [])))
            return [], {}, exp
        lo, hi = page[0]['id'], page[-1]['id']
        chunk_rows = {}
        for cid, parts in self.chunks.items():
            if lo <= cid <= hi:
                chunk_rows[cid] = parts
        return page, chunk_rows, self.expected.get(collection, len(self.recovery.get(collection, [])))

    def overlay_page(self, collection, after, limit):
        rows = sorted(self.overlay.get(collection, []), key=lambda r: r['id'])
        if after is not None:
            rows = [r for r in rows if r['id'] > after]
        return rows[:limit]

    def overlay_slice(self, collection, id_min, id_max):
        return [
            r for r in self.overlay.get(collection, [])
            if id_min <= r['id'] <= id_max
        ]

    def preview_revision(self, collection):
        return 0

    def merged_payloads(self, collection):
        live = {}
        for row in sorted(self.recovery.get(collection, []), key=lambda r: r['id']):
            if row.get('payload') is not None:
                live[row['id']] = row['payload']
        for row in sorted(self.overlay.get(collection, []), key=lambda r: r['id']):
            if row.get('deleted'):
                live.pop(row['id'], None)
            else:
                live[row['id']] = row['payload']
        return live


class BackfillEngine:
    def __init__(self, json_catalog, sql_conn, *, dry_run=False, sleep_s=0):
        self.json = json_catalog
        self.sql = sql_conn
        self.dry_run = dry_run
        self.sleep_s = sleep_s
        self._live_payloads = {}
        self._overlay_only = {}
        self._stats = {
            'base': 0,
            'overlay': 0,
            'tombstones': 0,
            'statements': 0,
        }

    def load_checkpoint(self, collection):
        row = self.sql.execute(
            'SELECT phase, cursor_after, base_rows, overlay_rows, tombstones, preview_revision '
            'FROM sql_migration_checkpoint WHERE collection = ?',
            (collection,),
        ).fetchone()
        if not row:
            return {
                'phase': PHASE_RECOVERY,
                'cursor_after': None,
                'base_rows': 0,
                'overlay_rows': 0,
                'tombstones': 0,
                'preview_revision': None,
            }
        return {
            'phase': row[0],
            'cursor_after': row[1],
            'base_rows': row[2],
            'overlay_rows': row[3],
            'tombstones': row[4],
            'preview_revision': row[5],
        }

    def save_checkpoint(self, collection, state):
        if self.dry_run:
            return
        now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:23] + 'Z'
        self.sql.execute(
            'INSERT INTO sql_migration_checkpoint '
            '(collection, phase, cursor_after, base_rows, overlay_rows, tombstones, preview_revision, updated_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?) '
            'ON CONFLICT(collection) DO UPDATE SET '
            'phase=excluded.phase, cursor_after=excluded.cursor_after, base_rows=excluded.base_rows, '
            'overlay_rows=excluded.overlay_rows, tombstones=excluded.tombstones, '
            'preview_revision=excluded.preview_revision, updated_at=excluded.updated_at',
            (
                collection, state['phase'], state['cursor_after'],
                state['base_rows'], state['overlay_rows'], state['tombstones'],
                state.get('preview_revision'), now,
            ),
        )
        self.sql.commit()

    def _apply(self, collection, doc_id, payload, deleted):
        stmts = statements_for(collection, doc_id, payload, deleted=deleted)
        apply_statements(self.sql, stmts, dry_run=self.dry_run)
        self._stats['statements'] += len(stmts)
        if not deleted and payload and exceeds_row(payload):
            if not needs_blobs(payload):
                raise RuntimeError('oversized row')
        if not self.dry_run:
            self.sql.commit()

    def step_recovery(self, collection, limit=None):
        if collection not in SPECS:
            raise KeyError(collection)
        limit = limit or recovery_page_limit(collection)
        state = self.load_checkpoint(collection)
        if state['phase'] != PHASE_RECOVERY:
            return {'collection': collection, 'phase': state['phase'], 'done': False, 'processed': 0}
        after = state['cursor_after']
        page, chunk_rows, _expected = self.json.recovery_page(collection, after, limit)
        if not page:
            state['phase'] = PHASE_OVERLAY
            state['cursor_after'] = None
            self.save_checkpoint(collection, state)
            return {'collection': collection, 'phase': PHASE_OVERLAY, 'done': False, 'processed': 0}
        lo, hi = page[0]['id'], page[-1]['id']
        overlays = overlay_for_range(self.json.overlay_slice(collection, lo, hi), lo, hi)
        processed = 0
        for row in page:
            payload = stitch_payload(row, chunk_rows)
            verify_recovery_payload(row, payload)
            ov = overlays.get(row['id'])
            if ov and int(ov.get('deleted') or 0):
                self._apply(collection, row['id'], None, True)
                state['tombstones'] += 1
                self._live_payloads.pop(row['id'], None)
            elif ov and ov.get('payload'):
                payload = ov['payload']
                self._apply(collection, row['id'], payload, False)
                state['overlay_rows'] += 1
                self._live_payloads[row['id']] = payload
            else:
                self._apply(collection, row['id'], payload, False)
                self._live_payloads[row['id']] = payload
            state['base_rows'] += 1
            processed += 1
        state['cursor_after'] = page[-1]['id']
        state['preview_revision'] = self.json.preview_revision(collection)
        self.save_checkpoint(collection, state)
        if self.sleep_s:
            time.sleep(self.sleep_s)
        return {
            'collection': collection,
            'phase': PHASE_RECOVERY,
            'done': False,
            'processed': processed,
            'cursor_after': state['cursor_after'],
        }

    def step_overlay(self, collection, limit=None):
        limit = limit or OVERLAY_LIMIT
        state = self.load_checkpoint(collection)
        if state['phase'] == PHASE_RECOVERY:
            return self.step_recovery(collection)
        if state['phase'] not in (PHASE_OVERLAY,):
            return {'collection': collection, 'phase': state['phase'], 'done': state['phase'] == PHASE_DONE, 'processed': 0}
        after = state['cursor_after']
        page = self.json.overlay_page(collection, after, limit)
        if not page:
            state['phase'] = PHASE_VERIFY if collection not in CHECKSUM_SKIP else PHASE_DONE
            state['cursor_after'] = None
            self.save_checkpoint(collection, state)
            return {'collection': collection, 'phase': state['phase'], 'done': state['phase'] == PHASE_DONE, 'processed': 0}
        processed = 0
        for row in page:
            if int(row.get('deleted') or 0):
                self._apply(collection, row['id'], None, True)
                state['tombstones'] += 1
                self._live_payloads.pop(row['id'], None)
            else:
                payload = row['payload']
                self._apply(collection, row['id'], payload, False)
                state['overlay_rows'] += 1
                if row['id'] not in self._live_payloads:
                    self._overlay_only[row['id']] = payload
                self._live_payloads[row['id']] = payload
            processed += 1
        state['cursor_after'] = page[-1]['id']
        self.save_checkpoint(collection, state)
        if self.sleep_s:
            time.sleep(self.sleep_s)
        return {
            'collection': collection,
            'phase': PHASE_OVERLAY,
            'done': False,
            'processed': processed,
            'cursor_after': state['cursor_after'],
        }

    def step(self, collection, limit=None):
        state = self.load_checkpoint(collection)
        if state['phase'] == PHASE_RECOVERY:
            return self.step_recovery(collection, limit=limit)
        if state['phase'] == PHASE_OVERLAY:
            return self.step_overlay(collection, limit=limit)
        if state['phase'] == PHASE_VERIFY:
            return self.finalize_collection(collection)
        return {'collection': collection, 'phase': state['phase'], 'done': True, 'processed': 0}

    def finalize_collection(self, collection):
        state = self.load_checkpoint(collection)
        if collection in CHECKSUM_SKIP:
            state['phase'] = PHASE_DONE
            self.save_checkpoint(collection, state)
            return {'collection': collection, 'phase': PHASE_DONE, 'done': True, 'processed': 0, 'skipped_checksum': True}
        if hasattr(self.json, 'merged_payloads'):
            merged = self.json.merged_payloads(collection)
        else:
            merged = {**self._live_payloads, **self._overlay_only}
        mismatches, meta = compare_collection(self.sql, collection, merged, {})
        if not self.dry_run:
            now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:23] + 'Z'
            cur = self.sql.execute(
                'INSERT INTO sql_migration_audit '
                '(collection, started_at, finished_at, base_count, overlay_count, tombstone_count, '
                'sql_count, junction_count, checksum, mismatch_count) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id',
                (
                    collection, now, now, state['base_rows'], state['overlay_rows'],
                    state['tombstones'], meta['sql_count'], meta['junction_count'],
                    meta['json_digest'], len(mismatches),
                ),
            )
            audit_id = cur.fetchone()[0]
            for item in mismatches:
                self.sql.execute(
                    'INSERT INTO sql_migration_mismatch (audit_id, document_id, field) VALUES (?, ?, ?)',
                    (audit_id, item['document_id'], item['field']),
                )
            self.sql.commit()
        state['phase'] = PHASE_DONE
        self.save_checkpoint(collection, state)
        return {
            'collection': collection,
            'phase': PHASE_DONE,
            'done': True,
            'processed': 0,
            'mismatch_count': len(mismatches),
            'meta': meta,
        }


def ensure_checkpoint_schema(conn):
    script = Path(__file__).resolve().parents[1] / 'migrations/sql/003_backfill_checkpoint.sql'
    conn.executescript(script.read_text(encoding='utf-8'))
    conn.commit()


class WranglerJsonCatalog:
    """Read-only recovery and preview via wrangler d1 execute --json."""

    RECOVERED = 'kinkvault-recovery-dec02'
    PREVIEW = 'kinkvault-preview-edits-dec04'

    def __init__(self, runner, *, remote=True):
        self.runner = runner
        self.remote = remote

    def _query(self, db, sql, params=()):
        return self.runner.query(db, sql, params, remote=self.remote)

    def recovery_page(self, collection, after, limit):
        if after is None:
            sql = (
                'SELECT document_id AS id, payload, sha256, payload_bytes AS bytes, chunk_count '
                'FROM recovery_documents WHERE collection = ? ORDER BY document_id LIMIT ?'
            )
            rows = self._query(self.RECOVERED, sql, (collection, limit))
        else:
            sql = (
                'SELECT document_id AS id, payload, sha256, payload_bytes AS bytes, chunk_count '
                'FROM recovery_documents WHERE collection = ? AND document_id > ? '
                'ORDER BY document_id LIMIT ?'
            )
            rows = self._query(self.RECOVERED, sql, (collection, after, limit))
        if not rows:
            exp_row = self._query(
                self.RECOVERED,
                'SELECT expected_count FROM recovery_collections WHERE name = ?',
                (collection,),
            )
            expected = exp_row[0]['expected_count'] if exp_row else 0
            return [], {}, expected
        lo, hi = rows[0]['id'], rows[-1]['id']
        chunk_rows = {}
        for row in rows:
            if row.get('chunk_count'):
                parts = self._query(
                    self.RECOVERED,
                    'SELECT part, payload FROM recovery_chunks '
                    'WHERE collection = ? AND document_id = ? ORDER BY part',
                    (collection, row['id']),
                )
                chunk_rows[row['id']] = [p['payload'] for p in parts]
        exp_row = self._query(
            self.RECOVERED,
            'SELECT expected_count FROM recovery_collections WHERE name = ?',
            (collection,),
        )
        expected = exp_row[0]['expected_count'] if exp_row else len(rows)
        return rows, chunk_rows, expected

    def overlay_page(self, collection, after, limit):
        if after is None:
            sql = (
                'SELECT document_id AS id, payload, deleted FROM preview_documents '
                'WHERE collection = ? ORDER BY document_id LIMIT ?'
            )
            return self._query(self.PREVIEW, sql, (collection, limit))
        sql = (
            'SELECT document_id AS id, payload, deleted FROM preview_documents '
            'WHERE collection = ? AND document_id > ? ORDER BY document_id LIMIT ?'
        )
        return self._query(self.PREVIEW, sql, (collection, after, limit))

    def overlay_slice(self, collection, id_min, id_max):
        sql = (
            'SELECT document_id AS id, payload, deleted FROM preview_documents '
            'WHERE collection = ? AND document_id >= ? AND document_id <= ?'
        )
        return self._query(self.PREVIEW, sql, (collection, id_min, id_max))

    def preview_revision(self, collection):
        rows = self._query(
            self.PREVIEW,
            'SELECT revision FROM preview_revision WHERE collection = ?',
            (collection,),
        )
        return int(rows[0]['revision']) if rows else 0