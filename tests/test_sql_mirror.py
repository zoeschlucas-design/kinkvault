"""Dual-write statements. Flags default off. A mirror failure stays off the member path."""
import logging
import os
import sqlite3
import sys
from pathlib import Path

from bson import ObjectId

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cloudflare'))

from extended_json import dumps, sha256  # noqa: E402
from sql_mirror import (  # noqa: E402
    build_statements,
    enabled,
    failure_count,
    reset_failures,
    schedule,
    sqlite_params,
)

OID = ObjectId('656e6f742e6578616d706c65')
DOC_ID = dumps(OID)


def _db():
    db = sqlite3.connect(':memory:')
    db.executescript((ROOT / 'migrations/sql/001_kinkvault_sql.sql').read_text(encoding='utf-8'))
    db.executescript((ROOT / 'migrations/sql/002_mirror_keys.sql').read_text(encoding='utf-8'))
    return db


def _apply(db, statements):
    for sql, params in statements:
        db.execute(sql, sqlite_params(params))
    db.commit()


def _change(doc=None, deleted=False):
    if deleted:
        return {'id': DOC_ID, 'payload': None, 'deleted': 1}
    return {'id': DOC_ID, 'payload': dumps(doc), 'deleted': 0}


def test_flag_defaults_off(monkeypatch):
    monkeypatch.delenv('SQL_DUAL_WRITE', raising=False)
    assert enabled('media') is False
    assert enabled('site_settings', '') is False
    assert enabled('site_settings', 'off') is False
    assert enabled('site_settings', '0') is False
    assert enabled('site_settings', 'false') is False
    assert enabled('media', 'site_settings') is False
    assert enabled('site_settings', 'site_settings') is True
    assert enabled('follows', ' site_settings, follows ') is True
    called = []
    assert schedule('media', 'op', [], poster=lambda _rows: called.append(1), wait=True) is False
    assert called == []


def test_schedule_failure_does_not_escape(monkeypatch):
    monkeypatch.setenv('SQL_DUAL_WRITE', 'media')
    reset_failures()
    before = failure_count()
    messages = []

    class Grab(logging.Handler):
        def emit(self, record):
            messages.append(record.getMessage())

    handler = Grab()
    logger = logging.getLogger('sql_mirror')
    logger.addHandler(handler)
    logger.setLevel(logging.WARNING)
    try:
        secret = 'hash-value-should-not-be-logged'
        change = _change({
            '_id': OID,
            'author_id': 'a' * 24,
            'title': 'Example',
            'password_hash': secret,
            'email': 'member@example.invalid',
        })

        def blow(_rows):
            raise RuntimeError('boom ' + secret)

        assert schedule('media', 'abc123', [change], poster=blow, wait=True) is True
    finally:
        logger.removeHandler(handler)
    assert failure_count() == before + 1
    assert messages
    assert secret not in messages[-1]
    assert 'boom' not in messages[-1]
    assert 'RuntimeError' in messages[-1]
    assert 'failures=' in messages[-1]
    assert os.environ['SQL_DUAL_WRITE'] == 'media'


def test_media_privacy_bools_and_tags():
    doc = {
        '_id': OID,
        'author_id': 'a' * 24,
        'author_username': 'member',
        'title': 'Example',
        'description': 'Synthetic',
        'category': None,
        'created_at': '2026-12-02T07:47:45.165Z',
        'storage_path': 'media/example/original.jpg',
        'media_type': 'image',
        'content_type': 'image/jpeg',
        'likes_count': 3,
        'is_deleted': False,
        'is_private': True,
        'tags': ['hood', 'boots'],
        'ai_tags': ['hood'],
        'assets': [{
            'storage_path': 'media/example/set-0.jpg',
            'thumb_path': None,
            'content_type': 'image/jpeg',
            'ext': 'jpg',
            'media_type': 'image',
            'order': 0,
        }],
    }
    statements = build_statements('media', [_change(doc)])
    assert all(';' not in sql for sql, _params in statements)
    db = _db()
    _apply(db, statements)
    row = db.execute(
        'SELECT is_deleted, is_private, hidden, featured, category, likes_count, extras, source_sha256 FROM media'
    ).fetchone()
    assert row[0] == 0
    assert row[1] == 1
    assert row[2] is None  # absent, not a stored false
    assert row[3] is None
    assert row[4] is None  # explicit JSON null is not the number 0
    assert row[5] == 3
    assert '"category":null' in row[6]
    assert 'hidden' not in row[6]
    assert row[7] == sha256(dumps(doc))
    tags = [item[0] for item in db.execute(
        "SELECT tag FROM media_tags WHERE source = 'tags' ORDER BY position"
    )]
    assert tags == ['hood', 'boots']
    _apply(db, build_statements('media', [_change(deleted=True)]))
    assert db.execute('SELECT COUNT(*) FROM media').fetchone()[0] == 0
    assert db.execute('SELECT COUNT(*) FROM media_tags').fetchone()[0] == 0


def test_user_ban_and_null_password():
    banned = {
        '_id': OID, 'email': 'a@example.invalid', 'username': 'a', 'role': 'user',
        'password_hash': None, 'banned': True, 'created_at': '2026-12-02T00:00:00Z',
    }
    statements = build_statements('users', [_change(banned)])
    db = _db()
    _apply(db, statements)
    row = db.execute('SELECT banned, password_hash, verified, extras FROM users').fetchone()
    assert row[0] == 1
    assert row[1] is None
    assert row[2] is None
    assert '"password_hash":null' in row[3]
    absent = dict(banned)
    del absent['banned']
    _apply(db, build_statements('users', [_change(absent)]))
    assert db.execute('SELECT banned FROM users').fetchone()[0] is None


def test_block_maps_user_and_deletes_by_document_id():
    doc = {'_id': OID, 'user_id': 'a' * 24, 'blocked_id': 'b' * 24, 'created_at': '2026-12-02T00:00:00Z'}
    db = _db()
    _apply(db, build_statements('blocks', [_change(doc)]))
    row = db.execute('SELECT blocker_id, blocked_id, id FROM blocks').fetchone()
    assert row == ('a' * 24, 'b' * 24, DOC_ID)
    _apply(db, build_statements('blocks', [_change(deleted=True)]))
    assert db.execute('SELECT COUNT(*) FROM blocks').fetchone()[0] == 0


def test_embedding_blob_and_crawl_parts():
    vector = [0.25] * 1024
    doc = {
        '_id': OID, 'media_id': 'media-1', 'scope': 'content',
        'model': '@cf/baai/bge-large-en-v1.5', 'dim': 1024, 'vector': vector,
        'text': 'title boots', 'created_at': '2026-12-05T00:00:00Z',
    }
    db = _db()
    _apply(db, build_statements('ksi_embeddings', [_change(doc)]))
    blob, dim, doc_id = db.execute('SELECT vector, dim, doc_id FROM ksi_embeddings').fetchone()
    assert isinstance(blob, bytes) and len(blob) == 4096
    assert dim == 1024
    assert doc_id == DOC_ID

    items = [{
        'url': f'https://example.invalid/{i}',
        'type': 'image',
        'thumb': None,
        'name': 'n' * 500,
    } for i in range(5000)]
    crawl = {
        '_id': OID, 'user_id': 'a' * 24, 'url': 'https://example.invalid/start',
        'status': 'done', 'count': 5000, 'items': items, 'cancel_requested': False,
        'created_at': '2026-12-02T00:00:00Z',
    }
    payload = dumps(crawl)
    statements = build_statements('crawl_jobs', [{'id': DOC_ID, 'payload': payload, 'deleted': 0}])
    _apply(db, statements)
    parts = [row[0] for row in db.execute(
        'SELECT payload FROM job_blobs WHERE collection = ? ORDER BY part', ('crawl_jobs',)
    )]
    assert len(parts) >= 2
    assert ''.join(parts) == payload
    extras = db.execute('SELECT extras, item_count FROM crawl_jobs').fetchone()
    assert extras[0] is None
    assert extras[1] == 5000


def test_comment_null_parent_differs_from_missing():
    base = {
        '_id': OID, 'media_id': 'm', 'user_id': 'a' * 24, 'username': 'm',
        'text': 'hello', 'created_at': '2026-12-02T00:00:00Z',
    }
    present = dict(base, parent_id=None)
    absent = dict(base)
    db = _db()
    _apply(db, build_statements('comments', [_change(present)]))
    extras = db.execute('SELECT parent_id, extras FROM comments').fetchone()
    assert extras[0] is None and '"parent_id":null' in extras[1]
    _apply(db, build_statements('comments', [_change(absent)]))
    parent, extras = db.execute('SELECT parent_id, extras FROM comments').fetchone()
    assert parent is None and (extras is None or 'parent_id' not in extras)


def test_unknown_collection_is_a_mirror_failure(monkeypatch):
    monkeypatch.setenv('SQL_DUAL_WRITE', 'not_a_collection')
    reset_failures()
    assert schedule('not_a_collection', 'op', [{'id': DOC_ID, 'payload': '{}', 'deleted': 0}], wait=True) is True
    assert failure_count() == 1
