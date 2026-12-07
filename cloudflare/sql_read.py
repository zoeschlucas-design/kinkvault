"""Read supported documents back from kinkvault-sql.

Media is keyed by `id`, the canonical adapter document id. Tables such as
story_likes are keyed by something else and keep the id in `doc_id`. A
payload that did not fit in `extras` is stored in `job_blobs` and those
parts are the document. Otherwise the row, `extras`, and the child tables
are joined.

`SQL_READ_COLLECTIONS` uses the same values as `SQL_DUAL_WRITE`: unset,
empty, `off`, `0`, `false`, and `none` select no collection. Names are
comma-separated. Media and site settings are supported. A cleared flag
keeps every collection on the JSON snapshot.
"""
import logging
import os

from extended_json import dumps, join_payload, loads
from sql_mirror import SPECS, _RENAMES

_LOG = logging.getLogger('sql_read')
IMPLEMENTED = frozenset({'media', 'site_settings'})
_WARNED = set()

_OFF = frozenset(('', '0', 'off', 'false', 'none'))


def read_enabled(collection, raw=None):
    """True only when this process should load `collection` from kinkvault-sql."""
    if not isinstance(collection, str) or not collection:
        return False
    if raw is None:
        raw = os.environ.get('SQL_READ_COLLECTIONS', '')
    text = (raw or '').strip().lower()
    if text in _OFF:
        return False
    names = {part.strip() for part in text.split(',') if part.strip()}
    if collection not in names:
        return False
    if collection not in IMPLEMENTED:
        if collection not in _WARNED:
            _WARNED.add(collection)
            _LOG.warning('sql read not implemented collection=%s', collection)
        return False
    return True


def payloads_from_page(page, collection='media'):
    """Bridge page -> snapshot rows `{id, payload}`.

    `id` is the relational primary key. `payload` is canonical extended JSON.
    """
    if not isinstance(page, dict):
        raise TypeError('page')
    if collection == 'site_settings':
        out = []
        for row in page['rows']:
            doc_id = row['id']
            doc = loads(row['body_json'])
            if not isinstance(doc, dict) or '_id' in doc:
                raise ValueError('invalid site settings row')
            doc['_id'] = loads(doc_id)
            if dumps(doc['_id']) != doc_id:
                raise ValueError('id')
            out.append({'id': doc_id, 'payload': dumps(doc)})
        return out
    if collection != 'media':
        raise ValueError('collection')
    tags = _group(page.get('tags') or [], 'media_id')
    assets = _group(page.get('assets') or [], 'media_id')
    people = _group(page.get('people') or [], 'media_id')
    blobs = _group(page.get('blobs') or [], 'document_id')
    out = []
    for raw in page.get('rows') or []:
        row = _mapping(raw)
        doc_id = row.get('id')
        if not isinstance(doc_id, str) or not doc_id:
            raise ValueError('id')
        doc = rebuild_media(
            row,
            tags.get(doc_id, []),
            assets.get(doc_id, []),
            people.get(doc_id, []),
            blobs.get(doc_id, []),
        )
        payload = dumps(doc)
        if dumps(doc.get('_id')) != doc_id:
            raise ValueError('id')
        out.append({'id': doc_id, 'payload': payload})
    return out


def load_media_documents(conn):
    """Every media document in a sqlite connection, in id order."""
    rows = _dicts(conn, 'SELECT * FROM media ORDER BY id')
    if not rows:
        return []
    page = {
        'rows': rows,
        'tags': _dicts(
            conn,
            'SELECT media_id, source, position, tag FROM media_tags '
            'ORDER BY media_id, source, position',
        ),
        'assets': _dicts(
            conn,
            'SELECT media_id, position, storage_path, thumb_path, content_type, '
            'ext, media_type, sort_order FROM media_assets ORDER BY media_id, position',
        ),
        'people': _dicts(
            conn,
            'SELECT media_id, position, user_id, username FROM media_people '
            'ORDER BY media_id, position',
        ),
        'blobs': _dicts(
            conn,
            "SELECT document_id, part, payload FROM job_blobs WHERE collection = 'media' "
            'ORDER BY document_id, part',
        ),
    }
    return [loads(item['payload']) for item in payloads_from_page(page)]


def rebuild_media(row, tag_rows, asset_rows, people_rows, blob_rows):
    """One media document. Blob parts win, because they are the original payload."""
    row = _mapping(row)
    parts = _blob_parts(blob_rows)
    if parts is not None:
        doc = loads(parts)
        if not isinstance(doc, dict):
            raise TypeError('document')
        return doc
    spec = SPECS['media']
    extras_raw = row.get('extras')
    if extras_raw in (None, ''):
        doc = {}
    else:
        doc = loads(extras_raw)
        if not isinstance(doc, dict):
            raise TypeError('extras')
    doc['_id'] = loads(row['id'])
    for field in spec['fields']:
        column = _RENAMES.get(field, field)
        if column not in row or row[column] is None:
            continue
        decoded = _decode(field, row[column], spec)
        # None means the column is not a value we can put back (junk, or a
        # type the mirror would have left out). False and 0 are values.
        if decoded is None:
            continue
        doc[field] = decoded
    _overlay_tags(doc, 'tags', tag_rows)
    _overlay_tags(doc, 'ai_tags', tag_rows)
    _overlay_optional(doc, 'assets', _assets(asset_rows))
    _overlay_optional(doc, 'tagged_users', _people(people_rows))
    return doc


def _overlay_tags(doc, field, rows):
    """String lists are stored in media_tags. That table is the list.

    A list that was not all strings never produced child rows, so extras
    stays as it was written.
    """
    source_rows = [_mapping(row) for row in rows if _mapping(row).get('source') == field]
    if not source_rows:
        return
    source_rows.sort(key=lambda item: item.get('position') if isinstance(item.get('position'), int) else 0)
    doc[field] = [item.get('tag') for item in source_rows]


def _overlay_optional(doc, field, built):
    """Child rows fill a list that extras does not already carry.

    Asset and person objects can hold keys and explicit nulls that the
    child columns do not. When extras has the list, that copy is the document.
    """
    if not built:
        return
    if field not in doc:
        doc[field] = built


def _assets(rows):
    built = []
    ordered = sorted((_mapping(row) for row in rows), key=lambda item: _position(item))
    for row in ordered:
        item = {}
        for key, column in (
            ('storage_path', 'storage_path'),
            ('thumb_path', 'thumb_path'),
            ('content_type', 'content_type'),
            ('ext', 'ext'),
            ('media_type', 'media_type'),
        ):
            if row.get(column) is not None:
                item[key] = row[column]
        order = row.get('sort_order')
        if isinstance(order, int) and not isinstance(order, bool):
            item['order'] = order
        built.append(item)
    return built


def _people(rows):
    built = []
    ordered = sorted((_mapping(row) for row in rows), key=lambda item: _position(item))
    for row in ordered:
        item = {}
        if row.get('user_id') is not None:
            item['id'] = row['user_id']
        if row.get('username') is not None:
            item['username'] = row['username']
        built.append(item)
    return built


def _position(row):
    value = row.get('position')
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return 0


def _blob_parts(rows):
    if not rows:
        return None
    ordered = sorted((_mapping(row) for row in rows), key=lambda item: _position({'position': item.get('part')}))
    parts = []
    for index, row in enumerate(ordered):
        if row.get('part') != index or not isinstance(row.get('payload'), str):
            raise ValueError('blob sequence')
        parts.append(row['payload'])
    return join_payload(parts)


def _decode(field, value, spec):
    if field in spec['bools']:
        if value in (1, True):
            return True
        if value in (0, False):
            return False
        return None
    if field in spec['ints']:
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return value
    if field in spec['reals']:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return float(value)
    if field in spec['json_fields']:
        if isinstance(value, str):
            return loads(value)
        return value
    if isinstance(value, str):
        return value
    return None


def _group(rows, key):
    grouped = {}
    for raw in rows:
        row = _mapping(raw)
        parent = row.get(key)
        if not isinstance(parent, str):
            raise ValueError('parent')
        grouped.setdefault(parent, []).append(row)
    return grouped


def _mapping(row):
    if isinstance(row, dict):
        return row
    if hasattr(row, 'keys'):
        return {key: row[key] for key in row.keys()}
    raise TypeError('row')


def _dicts(conn, sql, params=()):
    cursor = conn.execute(sql, params)
    names = [item[0] for item in cursor.description]
    return [dict(zip(names, row)) for row in cursor.fetchall()]
