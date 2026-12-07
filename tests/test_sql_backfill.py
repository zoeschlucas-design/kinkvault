"""Stage 4 backfill: paging, overlay precedence, resume, checksums."""
import hashlib
import sqlite3
import sys
from pathlib import Path

from bson import ObjectId

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cloudflare'))

from extended_json import dumps, sha256  # noqa: E402
from sql_backfill import (  # noqa: E402
    BackfillEngine,
    MemoryJsonCatalog,
    PHASE_DONE,
    PHASE_OVERLAY,
    PHASE_RECOVERY,
    checksum_digest,
    compare_collection,
    ensure_checkpoint_schema,
    safe_log_line,
)

OID_A = ObjectId('656e6f742e6578616d706c65')
OID_B = ObjectId('656e6f742e6578616d706c66')
ID_A = dumps(OID_A)
ID_B = dumps(OID_B)


def _sql():
    db = sqlite3.connect(':memory:')
    db.executescript((ROOT / 'migrations/sql/001_kinkvault_sql.sql').read_text(encoding='utf-8'))
    db.executescript((ROOT / 'migrations/sql/002_mirror_keys.sql').read_text(encoding='utf-8'))
    ensure_checkpoint_schema(db)
    return db


def _recovery_row(doc_id, payload):
    raw = payload.encode('utf-8')
    return {
        'id': doc_id,
        'payload': payload,
        'sha256': hashlib.sha256(raw).hexdigest(),
        'bytes': len(raw),
        'chunk_count': 0,
    }


def _media_doc(oid, title):
    return dumps({
        '_id': oid,
        'author_id': 'a' * 24,
        'author_username': 'member',
        'title': title,
        'description': '',
        'created_at': '2026-12-02T07:47:45.165Z',
        'storage_path': 'media/example.jpg',
        'media_type': 'image',
        'content_type': 'image/jpeg',
        'likes_count': 0,
        'is_deleted': False,
        'is_private': False,
        'tags': ['boots'],
    })


def test_overlay_replaces_recovery_title():
    base = _media_doc(OID_A, 'recovered')
    overlay = _media_doc(OID_A, 'overlay-wins')
    catalog = MemoryJsonCatalog(
        recovery={'media': [_recovery_row(ID_A, base)]},
        overlay={'media': [{'id': ID_A, 'payload': overlay, 'deleted': 0}]},
    )
    db = _sql()
    engine = BackfillEngine(catalog, db)
    while True:
        r = engine.step('media', limit=50)
        if r.get('done'):
            break
    row = db.execute('SELECT title, source_sha256 FROM media WHERE id = ?', (ID_A,)).fetchone()
    assert row[0] == 'overlay-wins'
    assert row[1] == sha256(overlay)


def test_overlay_tombstone_drops_row():
    base = _media_doc(OID_A, 'gone')
    catalog = MemoryJsonCatalog(
        recovery={'media': [_recovery_row(ID_A, base)]},
        overlay={'media': [{'id': ID_A, 'payload': None, 'deleted': 1}]},
    )
    db = _sql()
    engine = BackfillEngine(catalog, db)
    while not engine.step('media', limit=50).get('done'):
        pass
    assert db.execute('SELECT COUNT(*) FROM media').fetchone()[0] == 0


def test_paging_and_resume():
    base_a = _media_doc(OID_A, 'a')
    base_b = _media_doc(OID_B, 'b')
    catalog = MemoryJsonCatalog(
        recovery={'media': [_recovery_row(ID_A, base_a), _recovery_row(ID_B, base_b)]},
        overlay={'media': []},
    )
    db = _sql()
    engine = BackfillEngine(catalog, db)
    first = engine.step('media', limit=1)
    assert first['phase'] == PHASE_RECOVERY
    assert first['processed'] == 1
    assert db.execute('SELECT COUNT(*) FROM media').fetchone()[0] == 1
    cp = db.execute(
        'SELECT phase, cursor_after FROM sql_migration_checkpoint WHERE collection = ?',
        ('media',),
    ).fetchone()
    assert cp[0] == PHASE_RECOVERY
    assert cp[1] == ID_A
    while not engine.step('media', limit=1).get('done'):
        pass
    assert db.execute('SELECT COUNT(*) FROM media').fetchone()[0] == 2


def test_checksum_detects_sql_drift():
    payload = _media_doc(OID_A, 'match')
    catalog = MemoryJsonCatalog(
        recovery={'media': [_recovery_row(ID_A, payload)]},
        overlay={'media': []},
    )
    db = _sql()
    engine = BackfillEngine(catalog, db)
    while not engine.step('media', limit=50).get('done'):
        pass
    db.execute("UPDATE media SET source_sha256 = 'deadbeef' WHERE id = ?", (ID_A,))
    db.commit()
    merged = catalog.merged_payloads('media')
    mismatches, _meta = compare_collection(db, 'media', merged, {})
    fields = {m['field'] for m in mismatches}
    assert 'source_sha256' in fields or 'checksum' in fields


def test_safe_log_redacts_sensitive_keys():
    line = safe_log_line(['failed', 'password_hash=secret', 'id', ID_A])
    assert 'secret' not in line
    assert 'password_hash' not in line


def test_plain_collection_checksum_uses_ids_only():
    like_payload = dumps({
        '_id': OID_A,
        'user_id': 'a' * 24,
        'media_id': 'b' * 24,
        'created_at': '2026-12-02T00:00:00+00:00',
    })
    catalog = MemoryJsonCatalog(
        recovery={'likes': [_recovery_row(ID_A, like_payload)]},
        overlay={'likes': []},
    )
    db = _sql()
    engine = BackfillEngine(catalog, db)
    while not engine.step('likes', limit=50).get('done'):
        pass
    merged = catalog.merged_payloads('likes')
    mismatches, meta = compare_collection(db, 'likes', merged, {})
    assert mismatches == []
    assert meta['json_count'] == meta['sql_count'] == 1