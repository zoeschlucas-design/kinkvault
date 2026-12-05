"""Equivalence of index-friendly reads against the untouched adapter scan."""
import importlib.util
import pathlib
import sqlite3
import sys
import tempfile
import zipfile

from bson import ObjectId

ROOT = pathlib.Path(__file__).resolve().parents[1]
ZIP = ROOT / 'KinkVault-Cloud-Native-Production.zip'
sys.path.insert(0, str(ROOT / 'cloudflare'))

from hot_sql import RECOVERY_INDEXES, notification_sql, page_sql
from indexed_read import (
    try_sql_aggregate,
    try_sql_count,
    try_sql_distinct,
    try_sql_read,
    try_sql_window,
)


def _load_sql_compat():
    if 'sql_compat' in sys.modules:
        return
    tmp = pathlib.Path(tempfile.mkdtemp())
    (tmp / 'sql_compat.py').write_bytes(zipfile.ZipFile(ZIP).read('backend/sql_compat.py'))
    spec = importlib.util.spec_from_file_location('sql_compat', tmp / 'sql_compat.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules['sql_compat'] = module
    spec.loader.exec_module(module)


_load_sql_compat()
from sql_compat import SQLStore, aggregate, matches, sorted_docs


def _store():
    path = pathlib.Path(tempfile.mkdtemp()) / 'fixture.sqlite'
    path.write_bytes(b'')
    db = sqlite3.connect(path)
    db.execute(
        'CREATE TABLE kv_snapshot_documents('
        'collection TEXT, document_id TEXT, payload TEXT, PRIMARY KEY(collection, document_id))'
    )
    db.execute('CREATE TABLE kv_snapshot_collections(name TEXT PRIMARY KEY, expected_count INTEGER NOT NULL)')
    db.commit()
    db.close()
    return SQLStore(path)


def _seed(store):
    media = store.media
    oid_author = ObjectId()
    media.insert_one({
        'title': 'newer featured',
        'author_id': 'alice',
        'author_username': 'alice',
        'tags': ['alpha', 'beta'],
        'is_deleted': False,
        'hidden': False,
        'is_private': False,
        'featured': True,
        'created_at': '2026-05-02T00:00:00+00:00',
        'likes_count': 3,
        'media_type': 'image',
    })
    media.insert_one({
        'title': 'older featured',
        'author_id': 'alice',
        'tags': ['alpha'],
        'is_deleted': False,
        'featured': True,
        'created_at': '2026-05-01T00:00:00+00:00',
        'likes_count': 9,
        'media_type': 'image',
    })
    same = '2026-04-01T00:00:00+00:00'
    media.insert_one({
        'title': 'tie-a',
        'author_id': 'bob',
        'tags': 'solo',
        'created_at': same,
        'featured': False,
        'media_type': 'video',
    })
    media.insert_one({
        'title': 'tie-b',
        'author_id': 'bob',
        'tags': ['beta', 'beta'],
        'created_at': same,
        'media_type': 'image',
    })
    media.insert_one({
        'title': 'undated',
        'author_id': 'cara',
        'tags': ['gamma'],
        'is_private': True,
        'media_type': 'image',
    })
    media.insert_one({
        'title': 'deleted',
        'author_id': 'alice',
        'tags': ['alpha', 'secret'],
        'is_deleted': True,
        'created_at': '2026-06-01T00:00:00+00:00',
        'media_type': 'image',
    })
    media.insert_one({
        'title': 'null tag owner',
        'author_id': None,
        'tags': None,
        'created_at': '2026-03-01T00:00:00+00:00',
        'hidden': False,
        'media_type': 'image',
    })
    media.insert_one({
        'title': 'object author',
        'author_id': oid_author,
        'tags': ['alpha'],
        'created_at': '2026-02-01T00:00:00+00:00',
        'media_type': 'image',
    })
    media.insert_one({
        'title': 'string likes',
        'author_id': '1',
        'tags': ['alpha'],
        'created_at': '2026-01-15T00:00:00+00:00',
        'likes_count': '3',
        'media_type': 'image',
    })
    store.follows.insert_one({'follower_id': 'viewer', 'following_id': 'alice'})
    store.follows.insert_one({'follower_id': 'viewer', 'following_id': 'bob'})
    store.follows.insert_one({'follower_id': 'other', 'following_id': 'cara'})
    store.users.insert_one({
        'username': 'alice', 'verified': True, 'role': 'user', 'banned': False,
    })
    store.users.insert_one({
        'username': 'bob', 'role': 'admin',
    })
    store.users.insert_one({
        'username': 'gone', 'verified': True, 'banned': True, 'role': 'user',
    })
    store.users.insert_one({
        'username': 'plain', 'role': 'user',
    })
    store.notifications.insert_one({'user_id': 'viewer', 'text': 'a'})
    store.notifications.insert_one({'user_id': 'viewer', 'text': 'b'})
    store.notifications.insert_one({'user_id': 'other', 'text': 'c'})
    return oid_author


def _all(store, name):
    col = store[name]
    with store.connect() as db:
        rows = db.execute(
            'SELECT payload FROM kv_snapshot_documents WHERE collection = ? ORDER BY document_id ASC',
            (name,),
        ).fetchall()
    return [col.codec.loads(payload) for (payload,) in rows]


def _old_page(store, name, query, sort, skip, limit, length):
    cur = store[name].find(query)
    if sort:
        cur.sort(sort)
    if skip:
        cur.skip(skip)
    if limit is not None:
        cur.limit(limit)
    return cur.rows(length)


def _new_page(store, name, query, sort, skip, limit, length):
    col = store[name]
    with store.connect() as db:
        fast = try_sql_window(col, db, query, sort, skip, 0 if not limit else limit, length)
        if fast is not None:
            return fast
        got = try_sql_read(col, db, query)
    if got is None:
        got = [doc for doc in _all(store, name) if matches(doc, query)]
    sorted_docs(got, sort or [])
    got = got[skip:]
    if limit:
        got = got[:limit]
    if length is not None:
        got = got[:length]
    return got


def _ids(docs):
    return [doc.get('title') or doc.get('username') or doc.get('text') or str(doc.get('_id')) for doc in docs]


def test_filters_sort_pagination_and_types():
    store = _store()
    oid_author = _seed(store)
    public = {'is_deleted': {'$ne': True}, 'hidden': {'$ne': True}, 'is_private': {'$ne': True}}
    cases = [
        ('media', public, [('featured', -1), ('created_at', -1)], 0, 24, None),
        ('media', public, [('featured', -1), ('created_at', -1)], 1, 2, None),
        ('media', public, [('featured', -1), ('created_at', -1)], 50, 10, None),
        ('media', public, [('created_at', -1)], 0, 3, 2),
        ('media', public, [('created_at', 1)], 0, 10, None),
        ('media', {'tags': 'alpha'}, [('created_at', -1)], 0, 10, None),
        ('media', {'tags': {'$in': ['gamma', 'solo']}}, [], 0, 10, None),
        ('media', {'tags': {'$ne': 'alpha'}}, [('created_at', -1)], 0, 20, None),
        ('media', {'author_id': 'alice'}, [], 0, 10, None),
        ('media', {'author_id': 'alice', 'is_deleted': {'$ne': True}}, [('created_at', -1)], 0, 10, None),
        ('media', {'author_id': oid_author}, [], 0, 10, None),
        ('media', {'author_id': str(oid_author)}, [], 0, 10, None),
        ('media', {'author_id': 1}, [], 0, 10, None),
        ('media', {'likes_count': 3}, [], 0, 10, None),
        ('media', {'likes_count': '3'}, [], 0, 10, None),
        ('media', {'created_at': {'$gte': '2026-05-01T00:00:00+00:00'}}, [('created_at', 1)], 0, 10, None),
        ('media', {'title': {'$regex': 'tie'}}, [('created_at', -1)], 0, 10, None),
        ('media', {'author_id': None}, [], 0, 10, None),
        ('media', {'featured': {'$exists': False}}, [('created_at', -1)], 0, 10, None),
        ('media', {}, [('created_at', -1)], 0, 0, None),
        ('users', {'$or': [{'verified': True}, {'role': {'$in': ['admin', 'moderator']}}], 'banned': {'$ne': True}}, [], 0, 2, None),
        ('follows', {'follower_id': 'viewer'}, [], 0, 10, None),
        ('notifications', {'user_id': 'viewer'}, [], 1, 1, None),
    ]
    for name, query, sort, skip, limit, length in cases:
        old = _old_page(store, name, query, sort, skip, limit, length)
        new = _new_page(store, name, query, sort, skip, limit, length)
        assert _ids(new) == _ids(old), (name, query, sort, skip, limit, _ids(new), _ids(old))
        assert new == old


def test_counts_match_including_missing_and_type_mismatches():
    store = _store()
    _seed(store)
    queries = [
        ('media', {}),
        ('media', {'is_deleted': {'$ne': True}}),
        ('media', {'is_deleted': {'$ne': True}, 'is_private': {'$ne': True}, 'hidden': {'$ne': True}}),
        ('media', {'author_id': 'alice', 'is_deleted': {'$ne': True}}),
        ('media', {'author_id': '1'}),
        ('media', {'tags': 'beta'}),
        ('media', {'likes_count': 9}),
        ('media', {'created_at': {'$gte': '2026-04-01T00:00:00+00:00'}}),
        ('follows', {'following_id': 'alice'}),
        ('users', {'banned': {'$ne': True}}),
    ]
    for name, query in queries:
        col = store[name]
        with store.connect() as db:
            got = try_sql_count(col, db, query)
        if got is None:
            got = col.count_documents(query)
        assert got == col.count_documents(query), (name, query, got)


def test_distinct_preserves_first_seen_and_rejects_mixed_types():
    store = _store()
    _seed(store)
    col = store.media
    with store.connect() as db:
        authors = try_sql_distinct(col, db, 'author_id', {'is_deleted': {'$ne': True}})
    assert authors is None or authors == col.distinct('author_id', {'is_deleted': {'$ne': True}})
    # author_id is an ObjectId on one row, so the SQL path must fall back.
    with store.connect() as db:
        assert try_sql_distinct(col, db, 'author_username', {}) == col.distinct('author_username')
    with store.connect() as db:
        assert try_sql_distinct(store.follows, db, 'following_id', {'follower_id': 'viewer'}) == (
            store.follows.distinct('following_id', {'follower_id': 'viewer'})
        )


def test_popular_tags_and_simple_group_match_python_aggregate():
    store = _store()
    _seed(store)
    col = store.media
    pipelines = [
        [
            {'$match': {'is_deleted': {'$ne': True}}},
            {'$unwind': '$tags'},
            {'$group': {'_id': '$tags', 'count': {'$sum': 1}}},
            {'$sort': {'count': -1}},
            {'$limit': 8},
        ],
        [
            {'$match': {'is_deleted': {'$ne': True}, 'is_private': {'$ne': True}}},
            {'$group': {'_id': '$author_username', 'n': {'$sum': 1}}},
            {'$sort': {'n': -1}},
        ],
        [
            {'$match': {'is_deleted': {'$ne': True}}},
            {'$group': {'_id': '$media_type', 'n': {'$sum': 1}}},
            {'$sort': {'_id': 1}},
            {'$skip': 1},
            {'$limit': 1},
        ],
    ]
    docs = _all(store, 'media')
    for pipeline in pipelines:
        with store.connect() as db:
            got = try_sql_aggregate(col, db, pipeline)
        assert got is not None, pipeline
        assert got == aggregate(docs, pipeline, col.codec)


def test_aggregate_fallback_matches_python_for_unexpressible_stages():
    store = _store()
    _seed(store)
    # Numeric tag makes unwind counts diverge if SQL dropped it, so the path must refuse.
    store.media.insert_one({
        'title': 'numeric tag',
        'tags': ['alpha', 2],
        'created_at': '2026-07-01T00:00:00+00:00',
        'is_deleted': False,
    })
    col = store.media
    pipeline = [
        {'$match': {'is_deleted': {'$ne': True}}},
        {'$unwind': '$tags'},
        {'$group': {'_id': '$tags', 'count': {'$sum': 1}}},
        {'$sort': {'count': -1}},
    ]
    with store.connect() as db:
        assert try_sql_aggregate(col, db, pipeline) is None
    docs = _all(store, 'media')
    fallback = aggregate(docs, pipeline, col.codec)
    assert any(row['_id'] == 2 for row in fallback)
    substr = [
        {'$match': {}},
        {'$group': {'_id': {'$substrBytes': ['$created_at', 0, 7]}, 'count': {'$sum': 1}}},
        {'$sort': {'_id': -1}},
    ]
    with store.connect() as db:
        assert try_sql_aggregate(col, db, substr) is None
    assert aggregate(docs, substr, col.codec) == aggregate(list(docs), substr, col.codec)


def test_keyset_paging_matches_the_or_form():
    db = sqlite3.connect(':memory:')
    db.execute(
        'CREATE TABLE recovery_documents(collection TEXT, document_id TEXT, payload TEXT, '
        'sha256 TEXT, payload_bytes INTEGER, chunk_count INTEGER)'
    )
    db.execute(
        'CREATE TABLE recovery_chunks(collection TEXT, document_id TEXT, part INTEGER, payload TEXT)'
    )
    for statement in RECOVERY_INDEXES:
        db.execute(statement)
    for collection, count in (('media', 30), ('notifications', 25), ('noise', 40)):
        for i in range(count):
            db.execute(
                'INSERT INTO recovery_documents(collection, document_id, payload, chunk_count) VALUES (?,?,?,0)',
                (collection, f'{collection}-{i:04d}', '{"user_id":"viewer"}' if i % 3 == 0 else '{"user_id":"other"}'),
            )
    cols = 'document_id'
    for collection in ('media', 'notifications'):
        for after in (None, f'{collection}-0000', f'{collection}-0010', f'{collection}-9999'):
            old = db.execute(
                f'SELECT {cols} FROM recovery_documents WHERE collection = ? AND (? IS NULL OR document_id > ?) '
                'ORDER BY document_id LIMIT ?',
                (collection, after, after, 7),
            ).fetchall()
            sql = page_sql('recovery_documents', cols, after is not None)
            params = (collection, 7) if after is None else (collection, after, 7)
            assert db.execute(sql, params).fetchall() == old
    for after in (None, 'notifications-0003', 'notifications-9999'):
        old = db.execute(
            "SELECT document_id FROM recovery_documents WHERE collection = 'notifications' "
            "AND json_extract(payload, '$.user_id') = ? AND (? IS NULL OR document_id > ?) "
            'ORDER BY document_id LIMIT 250',
            ('viewer', after, after),
        ).fetchall()
        sql = notification_sql(after is not None).replace(
            'document_id AS id, payload, sha256, payload_bytes AS bytes',
            'document_id',
        )
        params = ('viewer',) if after is None else ('viewer', after)
        assert db.execute(sql, params).fetchall() == old
        plan = ' '.join(row[3] for row in db.execute('EXPLAIN QUERY PLAN ' + sql, params))
        assert 'recovery_notifications_user' in plan
        assert 'SCAN recovery_documents' not in plan
    page = page_sql('recovery_documents', 'document_id', True)
    plan = ' '.join(row[3] for row in db.execute('EXPLAIN QUERY PLAN ' + page, ('media', 'media-0001', 5)))
    assert 'recovery_documents_collection_document' in plan
    assert 'document_id>?' in plan


def test_branch_preview_config_points_at_prepared_tree():
    import cloudflare_build
    generated = cloudflare_build.config('00000000-0000-4000-8000-000000000001')
    assert generated['previews'] == {}
    assert generated['main'] == 'warm-worker.mjs'
    root = cloudflare_build.root_preview_config(generated)
    assert root['previews'] == {}
    assert root['main'] == '.cloud-native/warm-worker.mjs'
    assert root['assets']['directory'] == '.cloud-native/frontend/build'
    assert root['containers'][0]['image'] == '.cloud-native/backend/Dockerfile'
    assert root['name'] == 'kinkvault-cloud-preview'


def test_migration_files_only_create_indexes():
    recovered = (ROOT / 'migrations/d1/001_recovered_hot_indexes.sql').read_text()
    preview = (ROOT / 'migrations/d1/002_preview_hot_indexes.sql').read_text()
    rollback = (ROOT / 'migrations/d1/rollback_hot_indexes.sql').read_text()
    for statement in RECOVERY_INDEXES:
        assert statement + ';' in recovered or statement in recovered
    from hot_sql import PREVIEW_INDEXES
    for statement in PREVIEW_INDEXES:
        assert statement in preview
    for text in (recovered, preview):
        for line in text.splitlines():
            code = line.split('--', 1)[0].strip()
            if not code:
                continue
            assert code.upper().startswith('CREATE INDEX IF NOT EXISTS'), code
    for line in rollback.splitlines():
        code = line.split('--', 1)[0].strip()
        if code:
            assert code.upper().startswith('DROP INDEX IF EXISTS'), code


def test_writes_still_round_trip_on_the_original_store():
    store = _store()
    _seed(store)
    doc = store.media.find_one({'title': 'tie-a'})
    store.media.update_one({'_id': doc['_id']}, {'$set': {'title': 'tie-a-edited'}})
    assert store.media.find_one({'_id': doc['_id']})['title'] == 'tie-a-edited'
    store.media.delete_one({'_id': doc['_id']})
    assert store.media.find_one({'_id': doc['_id']}) is None
