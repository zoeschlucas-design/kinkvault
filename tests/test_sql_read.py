"""Media SQL reads match the JSON snapshot, including private and blocked rows."""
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

from extended_json import PART_LIMIT, dumps, loads  # noqa: E402
from sql_mirror import build_statements, sqlite_params  # noqa: E402
from sql_read import load_media_documents, read_enabled  # noqa: E402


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
from indexed_read import try_sql_count, try_sql_read, try_sql_window  # noqa: E402
from sql_compat import SQLStore, sorted_docs  # noqa: E402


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


def _relational():
    db = sqlite3.connect(':memory:')
    db.executescript((ROOT / 'migrations/sql/001_kinkvault_sql.sql').read_text(encoding='utf-8'))
    db.executescript((ROOT / 'migrations/sql/002_mirror_keys.sql').read_text(encoding='utf-8'))
    return db


def _apply(db, statements):
    for sql, params in statements:
        db.execute(sql, sqlite_params(params))
    db.commit()


def _mirror(db, doc):
    _apply(db, build_statements('media', [{
        'id': dumps(doc['_id']),
        'payload': dumps(doc),
        'deleted': 0,
    }]))


def _snapshot_docs(store):
    with store.connect() as db:
        rows = db.execute(
            "SELECT payload FROM kv_snapshot_documents WHERE collection = 'media' ORDER BY document_id"
        ).fetchall()
    return [store.codec.loads(payload) for (payload,) in rows]


def _pair(docs):
    """JSON snapshot store and a store filled from rebuilt SQL documents."""
    json_store = _store()
    for doc in docs:
        json_store.media.insert_one(dict(doc))
    originals = _snapshot_docs(json_store)
    rel = _relational()
    for doc in originals:
        _mirror(rel, doc)
    rebuilt = load_media_documents(rel)
    sql_store = _store()
    for doc in rebuilt:
        sql_store.media.insert_one(dict(doc))
    return json_store, sql_store, originals, rebuilt, rel


def _page(store, query, sort, offset, limit):
    with store.connect() as db:
        rows = try_sql_window(store.media, db, query, sort, offset, limit, None)
    assert rows is not None
    return rows


def _count(store, query):
    with store.connect() as db:
        return try_sql_count(store.media, db, query)


def _ids(docs):
    return [dumps(doc['_id']) for doc in docs]


def _drop_blocked(docs, blocked):
    """List pages drop a blocked author after the query, in _attach_liked."""
    return [doc for doc in docs if doc.get('author_id') not in blocked]


def _can_open(doc, viewer):
    """get_media: deleted is missing, private is owner or staff only.

    A block does not hide a direct open. Lists apply the block separately.
    """
    if not doc or doc.get('is_deleted') is True:
        return False
    if doc.get('is_private') is True:
        if not viewer:
            return False
        if viewer.get('staff'):
            return True
        return viewer.get('id') == doc.get('author_id')
    return True


PUBLIC = {'is_deleted': {'$ne': True}, 'hidden': {'$ne': True}, 'is_private': {'$ne': True}}
VISIBLE = {'is_deleted': {'$ne': True}, 'hidden': {'$ne': True}}


def test_read_flag_defaults_off_and_names_media_only(monkeypatch):
    monkeypatch.delenv('SQL_READ_COLLECTIONS', raising=False)
    assert read_enabled('media') is False
    for raw in ('', 'off', '0', 'false', 'none', 'comments', ' story_likes '):
        assert read_enabled('media', raw) is False
    assert read_enabled('comments', 'media,comments') is False
    assert read_enabled('story_likes', 'media,story_likes') is False
    assert read_enabled('media', ' media ') is True
    assert read_enabled('media', 'MEDIA,comments') is True


def test_round_trip_keeps_nulls_children_and_extra_keys():
    doc = {
        '_id': ObjectId('656e6f742e6578616d706c65'),
        'author_id': 'a' * 24,
        'author_username': 'member',
        'title': 'Example',
        'description': 'Synthetic',
        'category': None,
        'created_at': '2026-12-02T07:47:45.165Z',
        'storage_path': 'media/example/original.jpg',
        'media_type': 'image',
        'content_type': 'image/jpeg',
        'likes_count': 0,
        'is_deleted': False,
        'is_private': True,
        'featured': False,
        'tags': ['hood', 'boots'],
        'ai_tags': ['hood'],
        'allow_download': False,
        'assets': [
            {
                'storage_path': 'media/example/set-0.jpg',
                'thumb_path': 'media/example/set-0.webp',
                'content_type': 'image/jpeg',
                'ext': 'jpg',
                'media_type': 'image',
                'order': 0,
                'caption': 'first',
            },
            {
                'storage_path': 'media/example/set-1.jpg',
                'thumb_path': None,
                'content_type': 'image/jpeg',
                'ext': 'jpg',
                'media_type': 'image',
                'order': 1,
            },
        ],
        'tagged_users': [{'id': 'b' * 24, 'username': 'other', 'note': 'kept'}],
    }
    plain = {
        '_id': ObjectId('656e6f742e6578616d706c66'),
        'author_id': 'c' * 24,
        'title': 'String tag',
        'tags': 'solo',
        'created_at': '2026-04-01T00:00:00+00:00',
        'is_deleted': False,
        'is_private': False,
        'hidden': False,
    }
    _json_store, _sql_store, originals, rebuilt, rel = _pair([doc, plain])
    by_id = {dumps(item['_id']): item for item in rebuilt}
    for original in originals:
        assert by_id[dumps(original['_id'])] == original
    assert rebuilt[0]['category'] is None or any(item.get('category') is None for item in rebuilt)
    private = by_id[dumps(doc['_id'])]
    assert private['is_private'] is True
    assert private['is_deleted'] is False
    assert private['likes_count'] == 0
    assert 'hidden' not in private
    assert private['assets'][1]['thumb_path'] is None
    assert private['assets'][0]['caption'] == 'first'
    assert private['tagged_users'][0]['note'] == 'kept'
    assert by_id[dumps(plain['_id'])]['tags'] == 'solo'
    tags = [row[0] for row in rel.execute(
        "SELECT tag FROM media_tags WHERE source = 'tags' ORDER BY position"
    )]
    assert tags == ['hood', 'boots']


def test_child_tables_fill_lists_missing_from_extras():
    doc = {
        '_id': ObjectId('656e6f742e6578616d706c67'),
        'author_id': 'a' * 24,
        'title': 'Indexed',
        'created_at': '2026-05-01T00:00:00+00:00',
        'is_private': False,
        'is_deleted': False,
        'tags': ['zipper', 'boots'],
        'ai_tags': ['zipper'],
        'assets': [{
            'storage_path': 'media/example/only.jpg',
            'content_type': 'image/jpeg',
            'ext': 'jpg',
            'media_type': 'image',
            'order': 0,
        }],
        'tagged_users': [{'id': 'b' * 24, 'username': 'other'}],
    }
    rel = _relational()
    _mirror(rel, doc)
    doc_id = dumps(doc['_id'])
    extras = loads(rel.execute('SELECT extras FROM media WHERE id = ?', (doc_id,)).fetchone()[0])
    for key in ('tags', 'ai_tags', 'assets', 'tagged_users'):
        extras.pop(key, None)
    rel.execute('UPDATE media SET extras = ? WHERE id = ?', (dumps(extras), doc_id))
    rel.commit()
    rebuilt = load_media_documents(rel)[0]
    assert rebuilt['tags'] == ['zipper', 'boots']
    assert rebuilt['ai_tags'] == ['zipper']
    assert rebuilt['assets'][0]['storage_path'] == 'media/example/only.jpg'
    assert rebuilt['assets'][0]['order'] == 0
    assert rebuilt['tagged_users'] == [{'id': 'b' * 24, 'username': 'other'}]


def test_non_string_tags_stay_in_extras():
    doc = {
        '_id': ObjectId('656e6f742e6578616d706c68'),
        'author_id': 'a' * 24,
        'title': 'Numeric tag',
        'created_at': '2026-05-02T00:00:00+00:00',
        'tags': ['boots', 2],
        'is_deleted': False,
    }
    rel = _relational()
    _mirror(rel, doc)
    assert rel.execute('SELECT COUNT(*) FROM media_tags').fetchone()[0] == 0
    rebuilt = load_media_documents(rel)[0]
    assert rebuilt['tags'] == ['boots', 2]


def test_job_blobs_are_the_document_when_present():
    doc = {
        '_id': ObjectId('656e6f742e6578616d706c69'),
        'author_id': 'a' * 24,
        'title': 'Large',
        'description': 'x' * (PART_LIMIT + 8),
        'created_at': '2026-05-03T00:00:00+00:00',
        'tags': ['boots'],
        'is_private': True,
        'is_deleted': False,
    }
    rel = _relational()
    _mirror(rel, doc)
    doc_id = dumps(doc['_id'])
    extras, description = rel.execute(
        'SELECT extras, description FROM media WHERE id = ?', (doc_id,)
    ).fetchone()
    assert extras is None
    parts = rel.execute(
        "SELECT COUNT(*) FROM job_blobs WHERE collection = 'media' AND document_id = ?",
        (doc_id,),
    ).fetchone()[0]
    assert parts >= 2
    rel.execute("UPDATE media SET description = 'truncated', title = 'changed' WHERE id = ?", (doc_id,))
    rel.commit()
    rebuilt = load_media_documents(rel)[0]
    assert rebuilt == doc
    assert rebuilt['description'] != 'truncated'
    assert description is not None


def test_json_and_sql_reads_match_for_private_and_blocked():
    alice = 'a' * 24
    bob = 'b' * 24
    cara = 'c' * 24
    docs = [
        {'author_id': alice, 'author_username': 'alice', 'title': 'public',
         'created_at': '2026-04-01T00:00:00+00:00', 'likes_count': 1,
         'is_deleted': False, 'is_private': False, 'hidden': False, 'tags': ['boots']},
        {'author_id': alice, 'author_username': 'alice', 'title': 'draft',
         'created_at': '2026-03-01T00:00:00+00:00', 'likes_count': 4,
         'is_deleted': False, 'is_private': True, 'hidden': False},
        {'author_id': bob, 'author_username': 'bob', 'title': 'blocked-author',
         'created_at': '2026-05-01T00:00:00+00:00', 'likes_count': 2,
         'is_deleted': False, 'is_private': False, 'hidden': False},
        {'author_id': alice, 'author_username': 'alice', 'title': 'hidden',
         'created_at': '2026-02-01T00:00:00+00:00',
         'is_deleted': False, 'is_private': False, 'hidden': True},
        {'author_id': cara, 'author_username': 'cara', 'title': 'deleted',
         'created_at': '2026-01-01T00:00:00+00:00',
         'is_deleted': True, 'is_private': False, 'hidden': False},
        {'author_id': cara, 'author_username': 'cara', 'title': 'newer',
         'created_at': '2026-06-01T00:00:00+00:00', 'likes_count': 9,
         'is_deleted': False, 'is_private': False, 'hidden': False, 'media_type': 'image'},
    ]
    json_store, sql_store, originals, rebuilt, _rel = _pair(docs)
    assert len(rebuilt) == len(originals)
    by_title = {doc['title']: doc for doc in rebuilt}
    for original in originals:
        assert by_title[original['title']] == original

    sort = [('created_at', -1)]
    for query, offset, limit in (
        (PUBLIC, 0, 10),
        (PUBLIC, 0, 2),
        (PUBLIC, 1, 1),
        (VISIBLE, 0, 10),
        ({'author_id': alice, 'is_deleted': {'$ne': True}, 'hidden': {'$ne': True}}, 0, 10),
        ({'author_username': 'cara', 'is_deleted': {'$ne': True}}, 0, 5),
    ):
        left = _page(json_store, query, sort, offset, limit)
        right = _page(sql_store, query, sort, offset, limit)
        assert _ids(left) == _ids(right)
        assert _count(json_store, query) == _count(sql_store, query)

    public_page = _page(json_store, PUBLIC, sort, 0, 10)
    assert [doc['title'] for doc in public_page] == ['newer', 'blocked-author', 'public']
    assert [doc['title'] for doc in _page(sql_store, PUBLIC, sort, 0, 10)] == ['newer', 'blocked-author', 'public']

    blocked = {bob}
    assert [doc['title'] for doc in _drop_blocked(public_page, blocked)] == ['newer', 'public']
    assert _drop_blocked(public_page, blocked) == _drop_blocked(
        _page(sql_store, PUBLIC, sort, 0, 10), blocked
    )
    # The server queries a page, then drops blocked authors. A short page stays short.
    short = _page(json_store, PUBLIC, sort, 0, 2)
    assert [doc['title'] for doc in short] == ['newer', 'blocked-author']
    assert [doc['title'] for doc in _drop_blocked(short, blocked)] == ['newer']
    assert _ids(_drop_blocked(short, blocked)) == _ids(_drop_blocked(
        _page(sql_store, PUBLIC, sort, 0, 2), blocked
    ))

    staff = _page(json_store, VISIBLE, sort, 0, 10)
    assert 'draft' in [doc['title'] for doc in staff]
    assert 'hidden' not in [doc['title'] for doc in staff]
    assert _ids(staff) == _ids(_page(sql_store, VISIBLE, sort, 0, 10))

    owner = _page(
        json_store,
        {'author_id': alice, 'is_deleted': {'$ne': True}, 'hidden': {'$ne': True}},
        sort, 0, 10,
    )
    assert [doc['title'] for doc in owner] == ['public', 'draft']
    assert _ids(owner) == _ids(_page(
        sql_store,
        {'author_id': alice, 'is_deleted': {'$ne': True}, 'hidden': {'$ne': True}},
        sort, 0, 10,
    ))

    with json_store.connect() as db:
        liked = try_sql_read(json_store.media, db, {})
    # An empty filter is not a SQL predicate. Compare the popularity order in Python.
    json_all = _page(json_store, PUBLIC, [('created_at', 1)], 0, 10)
    sql_all = _page(sql_store, PUBLIC, [('created_at', 1)], 0, 10)
    assert _ids(sorted_docs(json_all, [('likes_count', -1), ('created_at', -1)])) == _ids(
        sorted_docs(sql_all, [('likes_count', -1), ('created_at', -1)])
    )
    assert liked is None

    draft = next(doc for doc in originals if doc['title'] == 'draft')
    with json_store.connect() as db:
        json_one = try_sql_read(json_store.media, db, {'_id': draft['_id']})
    with sql_store.connect() as db:
        sql_one = try_sql_read(sql_store.media, db, {'_id': draft['_id']})
    assert json_one == sql_one
    assert _can_open(json_one[0], None) is False
    assert _can_open(sql_one[0], None) is False
    assert _can_open(json_one[0], {'id': alice}) is True
    assert _can_open(sql_one[0], {'id': bob}) is False
    assert _can_open(json_one[0], {'id': bob, 'staff': True}) is True
    assert _can_open(sql_one[0], {'id': bob, 'staff': True}) is True

    blocked_row = next(doc for doc in originals if doc['title'] == 'blocked-author')
    with json_store.connect() as db:
        json_blocked = try_sql_read(json_store.media, db, {'_id': blocked_row['_id']})
    with sql_store.connect() as db:
        sql_blocked = try_sql_read(sql_store.media, db, {'_id': blocked_row['_id']})
    assert json_blocked == sql_blocked
    assert _drop_blocked(json_blocked, blocked) == []
    assert _drop_blocked(sql_blocked, blocked) == []
    assert _can_open(json_blocked[0], {'id': alice, 'blocked': blocked}) is True
