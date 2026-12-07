"""Round-trip the canonical extended JSON the adapter already stores.

Fixtures use the field names and nesting of live collections. Values are
synthetic. Nothing here is a member document.
"""
import importlib.util
import pathlib
import sqlite3
import sys
import tempfile
import zipfile

from bson import Binary, ObjectId
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cloudflare'))

from extended_json import (  # noqa: E402
    PART_LIMIT,
    ROW_LIMIT,
    divide_document,
    document_id,
    dumps,
    exceeds_row,
    join_document,
    join_payload,
    loads,
    needs_blobs,
    sha256,
    split_payload,
)

OID = ObjectId('656e6f742e6578616d706c65')
MEDIA_COLUMNS = frozenset({
    '_id', 'author_id', 'author_username', 'title', 'description', 'category',
    'created_at', 'storage_path', 'thumb_path', 'media_type', 'content_type',
    'likes_count', 'comments_count', 'views', 'is_deleted', 'is_private',
    'hidden', 'featured', 'tags', 'ai_tags', 'assets', 'publish_at',
})
COMMENT_COLUMNS = frozenset({
    '_id', 'media_id', 'user_id', 'username', 'parent_id', 'text', 'created_at',
})


def _adapter_dumps(doc):
    tmp = pathlib.Path(tempfile.mkdtemp())
    path = tmp / 'sql_compat.py'
    path.write_bytes(zipfile.ZipFile(ROOT / 'KinkVault-Cloud-Native-Production.zip').read('backend/sql_compat.py'))
    spec = importlib.util.spec_from_file_location('sql_compat_codec', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Codec().dumps(doc)


def _stable(doc):
    encoded = dumps(doc)
    assert dumps(loads(encoded)) == encoded
    assert loads(encoded) == loads(dumps(loads(encoded)))
    return encoded


def test_document_id_matches_recovery_key_shape():
    oid = document_id(OID)
    assert oid == '{"$oid":"656e6f742e6578616d706c65"}'
    assert len(oid) == 35
    assert document_id('theme') == '"theme"'
    assert document_id('reindex') == '"reindex"'


def test_matches_adapter_codec():
    doc = _media()
    assert dumps(doc) == _adapter_dumps(doc)
    assert dumps(_backfill()) == _adapter_dumps(_backfill())
    assert dumps(_crawl(3)) == _adapter_dumps(_crawl(3))


def test_objectid_and_numbers_round_trip():
    doc = {
        '_id': OID,
        'likes_count': 3,
        'views': 0,
        'big': 2 ** 40,
        'score': 0.1,
        'confidence': -1.5,
    }
    encoded = _stable(doc)
    loaded = loads(encoded)
    assert loaded['_id'] == OID
    assert loaded['likes_count'] == 3
    assert loaded['big'] == 2 ** 40
    assert loaded['score'] == 0.1
    assert loaded['confidence'] == -1.5
    assert '$oid' in encoded and '$numberInt' in encoded and '$numberLong' in encoded
    assert '$numberDouble' in encoded


def test_iso_string_and_bson_date():
    instant = datetime(2026, 12, 2, 7, 47, 45, 123000, tzinfo=timezone.utc)
    doc = {'_id': OID, 'created_at': '2026-12-02T07:47:45.165Z', 'updated_at': instant}
    encoded = _stable(doc)
    loaded = loads(encoded)
    assert loaded['created_at'] == '2026-12-02T07:47:45.165Z'
    # bson stores UTC and returns a naive datetime. The canonical bytes keep the millis.
    assert loaded['updated_at'] == instant.replace(tzinfo=None)
    assert '$date' in encoded and '$numberLong' in encoded
    # BSON dates are milliseconds. A later microsecond does not survive.
    fuzzy = datetime(2026, 12, 2, 7, 47, 45, 123456, tzinfo=timezone.utc)
    assert loads(dumps({'_id': OID, 'updated_at': fuzzy}))['updated_at'] == instant.replace(tzinfo=None)


def test_bools_and_array_order():
    doc = {
        '_id': OID,
        'is_deleted': False,
        'featured': True,
        'cancel_requested': False,
        'tags': ['zipper', 'boots', 'hood'],
        'ai_tags': ['hood', 'zipper'],
    }
    encoded = _stable(doc)
    loaded = loads(encoded)
    assert loaded['is_deleted'] is False and loaded['featured'] is True
    assert loaded['tags'] == ['zipper', 'boots', 'hood']
    assert loaded['tags'] != list(reversed(loaded['tags']))
    swapped = dict(doc)
    swapped['tags'] = list(reversed(doc['tags']))
    assert dumps(swapped) != encoded


def test_explicit_null_differs_from_missing():
    present = {'_id': OID, 'parent_id': None, 'text': 'hello'}
    absent = {'_id': OID, 'text': 'hello'}
    assert dumps(present) != dumps(absent)
    assert loads(dumps(present))['parent_id'] is None
    assert 'parent_id' not in loads(dumps(absent))

    promoted, extras, order = divide_document(present, COMMENT_COLUMNS)
    assert 'parent_id' not in promoted
    assert extras['parent_id'] is None
    restored = join_document(promoted, extras, order)
    assert dumps(restored) == dumps(present)

    promoted, extras, order = divide_document(absent, COMMENT_COLUMNS)
    assert 'parent_id' not in promoted and 'parent_id' not in extras
    assert dumps(join_document(promoted, extras, order)) == dumps(absent)


def test_media_shape_keeps_nested_arrays():
    doc = _media()
    encoded = _stable(doc)
    assert dumps(doc) == _adapter_dumps(doc)
    loaded = loads(encoded)
    assert loaded['tags'] == ['boots', 'hood']
    assert loaded['assets'][0]['storage_path'] == 'media/example/set-0.jpg'
    assert loaded['assets'][1]['thumb_path'] is None
    assert loaded['assets'][0]['order'] == 0
    assert 'publish_at' not in loaded
    promoted, extras, order = divide_document(doc, MEDIA_COLUMNS)
    assert extras['category'] is None
    assert 'publish_at' not in promoted and 'publish_at' not in extras
    assert promoted['tags'] == ['boots', 'hood']
    assert dumps(join_document(promoted, extras, order)) == encoded


def test_user_and_embedding_shapes():
    user = {
        '_id': OID,
        'email': 'member@example.invalid',
        'username': 'member',
        'display_name': 'Member',
        'bio': '',
        'role': 'user',
        'password_hash': None,
        'google_sub': 'google-subject-example',
        'banned': True,
        'created_at': '2026-12-02T00:00:00+00:00',
        'profile_song': {'id': 'track-1', 'provider': 'example', 'title': 'Song', 'url': 'https://example.invalid/song'},
    }
    encoded = _stable(user)
    assert loads(encoded)['password_hash'] is None
    assert loads(encoded)['profile_song']['provider'] == 'example'
    omitted = dict(user)
    del omitted['banned']
    assert 'banned' not in loads(dumps(omitted))
    assert dumps(omitted) != encoded

    vector = [0.1, -1.5, 0.0, 2.0] + [float(i) / 1000 for i in range(1020)]
    assert len(vector) == 1024
    embedding = {
        '_id': OID,
        'media_id': document_id(OID),
        'scope': 'content',
        'model': '@cf/baai/bge-large-en-v1.5',
        'dim': 1024,
        'vector': vector,
        'text': 'title tags boots',
        'created_at': '2026-12-05T00:00:00+00:00',
    }
    loaded = loads(_stable(embedding))
    assert loaded['vector'] == vector
    assert loaded['dim'] == 1024

    dna = {
        '_id': OID,
        'media_id': 'media-1',
        'concept_dna': {'attire': {'boots': 0.94, 'hood': 0.1}, 'material': {}},
        'model_versions': {'embed': '@cf/baai/bge-large-en-v1.5'},
    }
    assert loads(_stable(dna))['concept_dna']['attire']['boots'] == 0.94


def test_comment_notification_and_binary_chunk():
    comment = {
        '_id': OID,
        'media_id': document_id(OID),
        'user_id': 'a' * 24,
        'username': 'member',
        'text': 'note',
        'created_at': '2026-12-02T00:00:00+00:00',
        'parent_id': None,
        'likes': ['bbbbbbbbbbbbbbbbbbbbbbbb', 'cccccccccccccccccccccccc'],
        'avatar_url': None,
    }
    loaded = loads(_stable(comment))
    assert loaded['likes'] == comment['likes']
    assert loaded['parent_id'] is None and loaded['avatar_url'] is None

    note = {
        '_id': OID,
        'user_id': 'a' * 24,
        'actor_id': 'b' * 24,
        'actor_username': 'member',
        'type': 'like',
        'text': 'liked a post',
        'media_id': document_id(OID),
        'comment_id': None,
        'read': False,
        'created_at': '2026-12-02T00:00:00+00:00',
    }
    assert loads(_stable(note))['read'] is False
    assert loads(_stable(note))['comment_id'] is None

    chunk = {
        '_id': OID,
        'upload_id': 'abc123',
        'index': 2,
        'data': Binary(b'\x00\xffbinary'),
        'created_at': datetime(2026, 12, 2, tzinfo=timezone.utc),
    }
    loaded = loads(_stable(chunk))
    assert bytes(loaded['data']) == b'\x00\xffbinary'
    assert loaded['index'] == 2


def test_crawl_items_and_oversized_blob():
    small = _crawl(2)
    encoded = _stable(small)
    loaded = loads(encoded)
    assert loaded['items'][0]['thumb'] is None
    assert loaded['items'][1]['type'] == 'video'
    assert loaded['items'][0]['url'] != loaded['items'][1]['url']
    assert split_payload(encoded) == [encoded]
    assert needs_blobs(encoded) is False

    # Long names, same item shape as the crawler: url, type, thumb, name.
    # The joined payload is past D1's 2 MB row limit and past the 1.5 MB
    # commit cap, so it has to be job_blobs parts.
    huge = _crawl(4000, name_pad=400)
    payload = dumps(huge)
    assert payload == _adapter_dumps(huge)
    assert exceeds_row(payload)
    assert needs_blobs(payload)
    parts = split_payload(payload)
    assert len(parts) >= 2
    assert all(len(part.encode('utf-8')) <= PART_LIMIT for part in parts)
    assert join_payload(parts) == payload
    assert sha256(join_payload(parts)) == sha256(payload)
    assert loads(join_payload(parts))['items'][0]['name'].startswith('frame-')
    assert loads(join_payload(parts))['count'] == 4000
    # A single TEXT column cannot hold it.
    assert byte_size(payload) > ROW_LIMIT


def test_split_does_not_cut_utf8():
    payload = 'aaa' + ('é' * 10) + 'zzz'
    parts = split_payload(payload, limit=4)
    assert join_payload(parts) == payload
    assert all(len(part.encode('utf-8')) <= 4 for part in parts)
    assert needs_blobs('x' * (PART_LIMIT + 1)) is True
    assert exceeds_row('x' * (ROW_LIMIT + 1)) is True
    assert exceeds_row('short') is False


def test_schema_is_empty_and_reapplyable():
    db = sqlite3.connect(':memory:')
    script = (ROOT / 'migrations/sql/001_kinkvault_sql.sql').read_text(encoding='utf-8')
    db.executescript(script)
    db.executescript(script)
    names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    for required in (
        'users', 'media', 'media_tags', 'notifications', 'comments', 'job_blobs',
        'crawl_jobs', 'ksi_embeddings', 'ksi_content', 'stories', 'blocks',
        'sql_migration_audit', 'sql_migration_mismatch', 'upload_chunks',
    ):
        assert required in names
    counts = db.execute(
        "SELECT SUM(n) FROM ("
        "SELECT COUNT(*) AS n FROM users "
        "UNION ALL SELECT COUNT(*) FROM media "
        "UNION ALL SELECT COUNT(*) FROM job_blobs "
        "UNION ALL SELECT COUNT(*) FROM sql_migration_audit)"
    ).fetchone()[0]
    assert counts == 0
    db.execute('INSERT INTO users (id, email) VALUES (?, NULL)', (document_id(OID),))
    db.execute('INSERT INTO users (id) VALUES (?)', (document_id(ObjectId('656e6f742e6578616d706c66')),))
    db.execute(
        'INSERT INTO users (id, email) VALUES (?, ?)',
        (document_id(ObjectId('656e6f742e6578616d706c67')), 'a@example.invalid'),
    )
    try:
        db.execute(
            'INSERT INTO users (id, email) VALUES (?, ?)',
            (document_id(ObjectId('656e6f742e6578616d706c68')), 'a@example.invalid'),
        )
        raised = False
    except sqlite3.IntegrityError:
        raised = True
    assert raised
    try:
        db.execute("INSERT INTO media_tags (media_id, source, position, tag) VALUES ('m', 'nope', 0, 'boots')")
        raised = False
    except sqlite3.IntegrityError:
        raised = True
    assert raised
    db.execute("INSERT INTO media_tags (media_id, source, position, tag) VALUES ('m', 'tags', 0, 'boots')")
    db.execute("INSERT INTO media_tags (media_id, source, position, tag) VALUES ('m', 'tags', 1, 'hood')")
    tags = [row[0] for row in db.execute('SELECT tag FROM media_tags ORDER BY position')]
    assert tags == ['boots', 'hood']


def byte_size(payload):
    return len(payload.encode('utf-8'))


def _media():
    return {
        '_id': OID,
        'author_id': 'a' * 24,
        'author_username': 'member',
        'title': 'Example',
        'description': 'A synthetic post',
        'category': None,
        'created_at': '2026-12-02T07:47:45.165Z',
        'storage_path': 'media/example/original.jpg',
        'thumb_path': 'media/example/thumb.webp',
        'media_type': 'image',
        'content_type': 'image/jpeg',
        'likes_count': 3,
        'comments_count': 0,
        'views': 10,
        'is_deleted': False,
        'is_private': False,
        'tags': ['boots', 'hood'],
        'ai_tags': ['hood'],
        'assets': [
            {
                'storage_path': 'media/example/set-0.jpg',
                'thumb_path': 'media/example/set-0.webp',
                'content_type': 'image/jpeg',
                'ext': 'jpg',
                'media_type': 'image',
                'order': 0,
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
    }


def _crawl(count, name_pad=0):
    items = []
    for i in range(count):
        kind = 'image' if i % 2 == 0 else 'video'
        items.append({
            'url': f'https://example.invalid/media/{i}',
            'type': kind,
            'thumb': None if i % 2 == 0 else f'https://example.invalid/thumb/{i}',
            'name': f'frame-{i}-' + ('x' * name_pad),
        })
    return {
        '_id': OID,
        'user_id': 'a' * 24,
        'url': 'https://example.invalid/start',
        'status': 'done',
        'pages_visited': 12,
        'pages_seen': 40,
        'found': count,
        'count': count,
        'items': items,
        'cancel_requested': False,
        'created_at': '2026-12-02T00:00:00+00:00',
        'updated_at': '2026-12-02T00:01:00+00:00',
        'title': 'Example crawl',
        'reason': '',
    }


def _backfill():
    return {
        '_id': OID,
        'job_id': 'abc123',
        'kind': 'thumbs',
        'total': 10,
        'processed': 1,
        'failed': 0,
        'skipped': [],
        'mode': 'fast',
        'status': 'running',
        'created_at': datetime(2026, 12, 2, 1, 2, 3, tzinfo=timezone.utc),
        'updated_at': datetime(2026, 12, 2, 1, 2, 4, tzinfo=timezone.utc),
    }
