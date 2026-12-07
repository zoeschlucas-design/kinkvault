"""Mirror one adapter commit into relational statements.

The preview JSON commit stays the member-facing write. This module only
builds statements. Scheduling them is off the request: a daemon thread, a
short HTTP timeout, and any failure is a log line plus a counter.
SQL_DUAL_WRITE defaults off. Reads stay on the JSON snapshot unless
SQL_READ_COLLECTIONS names a collection that sql_read implements.
"""
import base64
import logging
import os
import re
import struct
import threading
from datetime import datetime, timezone

from extended_json import divide_document, dumps, loads, needs_blobs, sha256, split_payload

_IDENT = re.compile(r'^[a-z_][a-z0-9_]*$')
_LOG = logging.getLogger('sql_mirror')
_LOCK = threading.Lock()
_FAILURES = 0
# Connect 1s, read 5s. The member request does not wait on this.
MIRROR_TIMEOUT = (1, 5)

# Doc field -> column when the names differ.
_RENAMES = {
    'profile_song': 'profile_song_json',
    'concept_dna': 'concept_dna_json',
    'model_versions': 'model_versions_json',
    'breakdown': 'breakdown_json',
    'contradicts': 'contradicts_json',
    'reasons': 'reasons_json',
    'from': 'from_json',
    'to': 'to_json',
    'count': 'item_count',
    'index': 'chunk_index',
}


def failure_count():
    with _LOCK:
        return _FAILURES


def reset_failures():
    global _FAILURES
    with _LOCK:
        _FAILURES = 0


def enabled(collection, raw=None):
    """Per-collection flag. Unset, empty, or off means every collection is off."""
    if raw is None:
        raw = os.environ.get('SQL_DUAL_WRITE', '')
    text = (raw or '').strip().lower()
    if text in ('', '0', 'off', 'false', 'none'):
        return False
    names = {part.strip() for part in text.split(',') if part.strip()}
    return collection in names


def record_failure(collection, operation, exc):
    global _FAILURES
    with _LOCK:
        _FAILURES += 1
        count = _FAILURES
    # Class name only. The message can echo a value; the counter is the metric.
    _LOG.warning(
        'sql mirror failed collection=%s operation=%s error=%s failures=%s',
        collection, operation, type(exc).__name__, count,
    )


def schedule(collection, operation, changes, poster=None, wait=False):
    """Start the mirror and return. wait is for tests. Never raises."""
    try:
        if not enabled(collection):
            return False
        snapshot = [dict(change) for change in changes]
    except Exception as exc:
        record_failure(collection, operation, exc)
        return False

    def run():
        try:
            statements = build_statements(collection, snapshot)
            (poster or post_mirror)(statements)
        except Exception as exc:
            record_failure(collection, operation, exc)

    thread = threading.Thread(target=run, name='sql-mirror', daemon=True)
    thread.start()
    if wait:
        thread.join(5)
    return True


def post_mirror(statements):
    import requests
    base = os.environ['KV_BRIDGE_URL'].rstrip('/')
    token = os.environ['KV_BRIDGE_TOKEN']
    response = requests.post(
        base + '/__internal/sql-mirror',
        json={'statements': statements},
        headers={'Authorization': 'Bearer ' + token},
        timeout=MIRROR_TIMEOUT,
        allow_redirects=False,
    )
    if response.status_code != 200:
        raise RuntimeError('mirror http')


def build_statements(collection, changes):
    spec = SPECS.get(collection)
    if spec is None:
        raise KeyError(collection)
    out = []
    for change in changes:
        doc_id = change.get('id')
        if not isinstance(doc_id, str) or not doc_id or len(doc_id) > 4096:
            raise ValueError('id')
        if change.get('deleted'):
            out.extend(_deletes(collection, spec, doc_id))
        else:
            payload = change.get('payload')
            if not isinstance(payload, str):
                raise TypeError('payload')
            out.extend(_upsert(collection, spec, doc_id, payload))
        for sql, _params in out:
            if ';' in sql or '--' in sql:
                raise ValueError('sql')
    return out


def sqlite_params(params):
    converted = []
    for value in params:
        if isinstance(value, dict) and set(value) == {'$blob'} and isinstance(value['$blob'], str):
            converted.append(base64.b64decode(value['$blob']))
        else:
            converted.append(value)
    return converted


def _deletes(collection, spec, doc_id):
    rows = [('DELETE FROM job_blobs WHERE collection = ? AND document_id = ?', [collection, doc_id])]
    for table, column in spec.get('children', ()):
        rows.append((_delete(table, column), [doc_id]))
    rows.append((_delete(spec['table'], spec.get('delete_column', 'id')), [doc_id]))
    return rows


def _delete(table, column):
    return f'DELETE FROM {_ident(table)} WHERE {_ident(column)} = ?'


def _upsert(collection, spec, doc_id, payload):
    doc = loads(payload)
    if not isinstance(doc, dict):
        raise TypeError('document')
    blobbed = needs_blobs(payload)
    fields = spec['fields']
    promoted, extras, _order = divide_document(doc, set(fields))
    extras.pop('_id', None)
    columns = {'id': doc_id}
    if spec.get('doc_id'):
        columns['doc_id'] = doc_id
    for field in fields:
        column = _RENAMES.get(field, field)
        value = promoted.get(field)
        if field in spec.get('bools', ()):
            columns[column] = _bool(field, promoted, extras)
        elif field in spec.get('ints', ()):
            columns[column] = _int(value)
        elif field in spec.get('reals', ()):
            columns[column] = _real(value)
        elif field in spec.get('json_fields', ()):
            columns[column] = None if value is None else dumps(value)
        else:
            columns[column] = _text(value)
    _special(collection, doc, columns, extras)
    if blobbed:
        extras_json = None
    else:
        extras_json = dumps(extras) if extras else None
    if spec.get('plain'):
        pass
    elif spec.get('body'):
        columns['body_json'] = dumps({key: value for key, value in doc.items() if key != '_id'})
        columns['source_sha256'] = sha256(payload)
    else:
        columns['extras'] = extras_json
        columns['source_sha256'] = sha256(payload)
    if spec.get('doc_id'):
        columns['doc_id'] = doc_id
        columns.pop('id', None)
    if spec.get('pk_field'):
        columns.pop('id', None)
        columns[spec['pk_field']] = promoted.get(spec['pk_field']) or doc.get(spec['pk_field'])
        if columns.get(spec['pk_field']) is None:
            raise ValueError('pk')
    rows = [('DELETE FROM job_blobs WHERE collection = ? AND document_id = ?', [collection, doc_id])]
    if blobbed:
        for part, piece in enumerate(split_payload(payload)):
            rows.append((
                'INSERT INTO job_blobs (collection, document_id, part, payload) VALUES (?, ?, ?, ?) '
                'ON CONFLICT(collection, document_id, part) DO UPDATE SET payload = excluded.payload',
                [collection, doc_id, part, piece],
            ))
    conflict = spec.get('conflict', ('id',))
    rows.append(_insert(spec['table'], columns, conflict))
    for table, column in spec.get('children', ()):
        rows.append((_delete(table, column), [doc_id if column != 'doc_id' else doc_id]))
    rows.extend(_junctions(spec, doc, doc_id, columns))
    return rows


def _special(collection, doc, columns, extras):
    if collection == 'blocks':
        columns['blocker_id'] = _text(doc.get('user_id'))
        extras.pop('user_id', None)
    elif collection == 'push_subscriptions':
        keys = doc.get('keys') if isinstance(doc.get('keys'), dict) else {}
        columns['auth_key'] = _text(keys.get('auth')) if 'auth' in keys else None
        columns['p256dh'] = _text(keys.get('p256dh')) if 'p256dh' in keys else None
        if isinstance(doc.get('keys'), dict):
            leftover = {key: value for key, value in keys.items() if key not in ('auth', 'p256dh')}
            if leftover:
                extras['keys'] = leftover
            else:
                extras.pop('keys', None)
    elif collection == 'ksi_embeddings':
        blob = _vector(doc.get('vector'))
        if blob is None:
            columns['vector'] = None
            if isinstance(doc.get('vector'), list):
                extras['vector'] = doc['vector']
        else:
            columns['vector'] = {'$blob': base64.b64encode(blob).decode('ascii')}
            extras.pop('vector', None)
        columns['dim'] = len(doc['vector']) if isinstance(doc.get('vector'), list) else _int(doc.get('dim'))
    elif collection == 'ksi_evidence' and isinstance(doc.get('model'), dict):
        model = doc['model']
        columns['model_provider'] = _text(model.get('provider'))
        columns['model_name'] = _text(model.get('name'))
        columns['model_version'] = _text(model.get('version'))
        leftover = {key: value for key, value in model.items() if key not in ('provider', 'name', 'version')}
        if leftover:
            extras['model'] = leftover
        else:
            extras.pop('model', None)


def _junctions(spec, doc, doc_id, columns):
    rows = []
    parent = columns.get(spec.get('pk_field') or 'id', doc_id)
    for junction in spec.get('junctions', ()):
        value = doc.get(junction['field'])
        if not isinstance(value, list):
            continue
        if junction.get('strings') and any(not isinstance(item, str) for item in value):
            continue
        for position, item in enumerate(value):
            if junction.get('pair') and isinstance(item, str):
                rows.append((junction['sql'], [parent, item]))
            elif junction.get('strings') and isinstance(item, str):
                params = [parent, position, item]
                if 'source' in junction:
                    params = [parent, junction['source'], position, item]
                rows.append((junction['sql'], params))
            elif isinstance(item, dict) and junction.get('params'):
                rows.append((junction['sql'], junction['params'](parent, position, item)))
    return rows


def _insert(table, columns, conflict):
    names = [name for name in columns if _ident(name)]
    sql_cols = ', '.join(names)
    marks = ', '.join(['?'] * len(names))
    conflict_sql = ', '.join(_ident(name) for name in conflict)
    updates = ', '.join(f'{name}=excluded.{name}' for name in names if name not in conflict)
    if not updates:
        updates = f'{_ident(conflict[0])}={_ident(conflict[0])}'
    sql = (
        f'INSERT INTO {_ident(table)} ({sql_cols}) VALUES ({marks}) '
        f'ON CONFLICT({conflict_sql}) DO UPDATE SET {updates}'
    )
    return sql, [columns[name] for name in names]


def _ident(name):
    if not _IDENT.fullmatch(name or ''):
        raise ValueError('identifier')
    return name


def _bool(field, promoted, extras):
    if field not in promoted:
        return None
    value = promoted[field]
    if value is True:
        return 1
    if value is False:
        return 0
    return None


def _int(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _real(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


def _text(value):
    if value is None or isinstance(value, (dict, list)):
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')[:23] + 'Z'
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, (int, float)):
        return str(value)
    return None


def _vector(value):
    if not isinstance(value, list) or len(value) != 1024:
        return None
    try:
        return struct.pack('<' + 'f' * 1024, *[float(item) for item in value])
    except (TypeError, ValueError):
        return None


def _spec(table, fields, **extra):
    spec = {
        'table': table,
        'fields': fields,
        'bools': extra.get('bools', ()),
        'ints': extra.get('ints', ()),
        'reals': extra.get('reals', ()),
        'json_fields': extra.get('json_fields', ()),
        'children': extra.get('children', ()),
        'junctions': extra.get('junctions', ()),
        'conflict': extra.get('conflict', ('id',)),
        'delete_column': extra.get('delete_column', 'id'),
        'doc_id': extra.get('doc_id', False),
        'pk_field': extra.get('pk_field'),
        'body': extra.get('body', False),
        'plain': extra.get('plain', False),
    }
    return spec


_TAG = 'INSERT INTO media_tags (media_id, source, position, tag) VALUES (?, ?, ?, ?) ON CONFLICT(media_id, source, position) DO UPDATE SET tag=excluded.tag'
_ASSET = (
    'INSERT INTO media_assets (media_id, position, storage_path, thumb_path, content_type, ext, media_type, sort_order) '
    'VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(media_id, position) DO UPDATE SET '
    'storage_path=excluded.storage_path, thumb_path=excluded.thumb_path, content_type=excluded.content_type, '
    'ext=excluded.ext, media_type=excluded.media_type, sort_order=excluded.sort_order'
)
_PERSON = (
    'INSERT INTO media_people (media_id, position, user_id, username) VALUES (?, ?, ?, ?) '
    'ON CONFLICT(media_id, position) DO UPDATE SET user_id=excluded.user_id, username=excluded.username'
)


def _asset_params(parent, position, item):
    return [
        parent, position, _text(item.get('storage_path')), _text(item.get('thumb_path')),
        _text(item.get('content_type')), _text(item.get('ext')), _text(item.get('media_type')),
        _int(item.get('order')),
    ]


def _person_params(parent, position, item):
    return [parent, position, _text(item.get('id') or item.get('user_id')), _text(item.get('username'))]


def _string_junction(table, parent_column):
    return (
        f'INSERT INTO {table} ({parent_column}, position, tag) VALUES (?, ?, ?) '
        f'ON CONFLICT({parent_column}, position) DO UPDATE SET tag=excluded.tag'
    )


SPECS = {
    'users': _spec('users', (
        'email', 'username', 'google_sub', 'password_hash', 'display_name', 'bio', 'role',
        'avatar_url', 'cover_url', 'banned', 'verified', 'email_verified', 'show_activity',
        'profile_song', 'created_at', 'last_active', 'discord_id',
    ), bools=('banned', 'verified', 'email_verified', 'show_activity'), json_fields=('profile_song',)),
    'email_verifications': _spec('email_verifications', (
        'user_id', 'token_hash', 'expires_at', 'used', 'used_at',
    ), bools=('used',)),
    'password_resets': _spec('password_resets', (
        'user_id', 'token_hash', 'expires_at', 'used', 'used_at',
    ), bools=('used',)),
    'push_subscriptions': _spec('push_subscriptions', ('user_id', 'endpoint', 'auth_key', 'p256dh')),
    'verification_requests': _spec('verification_requests', (
        'user_id', 'status', 'created_at', 'reviewed_at', 'reviewed_by',
    )),
    'avatars': _spec('avatars', (
        'user_id', 'storage_path', 'content_type', 'kind', 'is_deleted', 'created_at',
    ), bools=('is_deleted',)),
    'media': _spec('media', (
        'author_id', 'author_username', 'media_type', 'content_type', 'title', 'description',
        'ai_title', 'ai_caption', 'ai_description', 'category', 'created_at', 'storage_path',
        'thumb_path', 'file_hash', 'is_deleted', 'is_private', 'hidden', 'featured', 'is_set',
        'ai_analyzed', 'safety_scanned', 'likes_count', 'comments_count', 'reblogs_count',
        'views', 'size_bytes', 'publish_at', 'source', 'source_url',
    ), bools=('is_deleted', 'is_private', 'hidden', 'featured', 'is_set', 'ai_analyzed', 'safety_scanned'),
       ints=('likes_count', 'comments_count', 'reblogs_count', 'views', 'size_bytes'),
       children=(('media_tags', 'media_id'), ('media_assets', 'media_id'), ('media_people', 'media_id')),
       junctions=(
           {'field': 'tags', 'strings': True, 'source': 'tags', 'sql': _TAG},
           {'field': 'ai_tags', 'strings': True, 'source': 'ai_tags', 'sql': _TAG},
           {'field': 'assets', 'strings': False, 'sql': _ASSET, 'params': _asset_params},
           {'field': 'tagged_users', 'strings': False, 'sql': _PERSON, 'params': _person_params},
       )),
    'thumbs': _spec('thumbs', ('storage_path', 'content_type', 'is_deleted'), bools=('is_deleted',)),
    'comments': _spec('comments', (
        'media_id', 'user_id', 'username', 'parent_id', 'text', 'created_at', 'avatar_url',
    ), children=(('comment_likes', 'comment_id'),), junctions=(
        {'field': 'likes', 'pair': True, 'sql': 'INSERT INTO comment_likes (comment_id, user_id) VALUES (?, ?) ON CONFLICT(comment_id, user_id) DO UPDATE SET user_id=excluded.user_id'},
    )),
    'likes': _spec('likes', ('user_id', 'media_id', 'created_at'), conflict=('user_id', 'media_id'), delete_column='id', plain=True),
    'saved': _spec('saved', ('user_id', 'media_id', 'created_at'), conflict=('user_id', 'media_id'), delete_column='id', plain=True),
    'follows': _spec('follows', ('follower_id', 'following_id', 'created_at'), conflict=('follower_id', 'following_id'), delete_column='id', plain=True),
    'blocks': _spec('blocks', ('blocked_id', 'created_at'), conflict=('blocker_id', 'blocked_id'), delete_column='id', plain=True),
    'reblogs': _spec('reblogs', ('user_id', 'media_id', 'author_id', 'note', 'created_at')),
    'notifications': _spec('notifications', (
        'user_id', 'actor_id', 'type', 'text', 'media_id', 'comment_id', 'read', 'created_at',
    ), bools=('read',)),
    'reports': _spec('reports', (
        'reporter_id', 'target_type', 'target_id', 'reason', 'status', 'created_at',
    )),
    'watch_events': _spec('watch_events', (
        'viewer_id', 'media_id', 'dwell_ms', 'category', 'created_at', 'updated_at',
    ), ints=('dwell_ms',), children=(('watch_event_tags', 'event_id'),), junctions=(
        {'field': 'tags', 'strings': True, 'sql': _string_junction('watch_event_tags', 'event_id')},
    )),
    'conversations': _spec('conversations', (
        'type', 'name', 'created_by', 'created_at', 'last_message_at', 'last_message_preview',
    ), children=(('conversation_members', 'conversation_id'),), junctions=(
        {'field': 'member_ids', 'pair': True, 'sql': 'INSERT INTO conversation_members (conversation_id, user_id) VALUES (?, ?) ON CONFLICT(conversation_id, user_id) DO UPDATE SET user_id=excluded.user_id'},
    )),
    'messages': _spec('messages', (
        'conversation_id', 'sender_id', 'text', 'created_at', 'attachment_path', 'attachment_name', 'attachment_type',
    )),
    'conv_reads': _spec('conv_reads', ('conversation_id', 'user_id', 'last_read_at'),
                        conflict=('conversation_id', 'user_id'), delete_column='doc_id', doc_id=True, plain=True),
    'chat_files': _spec('chat_files', ('conversation_id', 'storage_path', 'content_type', 'created_at')),
    'stories': _spec('stories', (
        'author_id', 'author_username', 'title', 'summary', 'text_content', 'category', 'status',
        'safety_flag', 'safety_reason', 'source', 'hidden', 'is_deleted', 'likes_count',
        'comments_count', 'views', 'word_count', 'created_at',
    ), bools=('hidden', 'is_deleted'), ints=('likes_count', 'comments_count', 'views', 'word_count'),
       children=(('story_tags', 'story_id'),), junctions=(
           {'field': 'tags', 'strings': True, 'sql': _string_junction('story_tags', 'story_id')},
       )),
    'story_likes': _spec('story_likes', ('user_id', 'story_id'), conflict=('user_id', 'story_id'), delete_column='doc_id', doc_id=True, plain=True),
    'stories_blocked': _spec('stories_blocked', (
        'author_id', 'title', 'safety_reason', 'source', 'word_count', 'created_at',
    ), ints=('word_count',)),
    'story_jobs': _spec('story_jobs', ('status', 'updated_at')),
    'ksi_concepts': _spec('ksi_concepts', (
        'label', 'kind', 'active', 'ontology_version', 'discovered', 'approved_at', 'approved_by',
    ), bools=('active', 'discovered'), children=(('ksi_concept_parents', 'concept_id'), ('ksi_concept_synonyms', 'concept_id')),
       junctions=(
           {'field': 'parents', 'strings': True, 'sql': 'INSERT INTO ksi_concept_parents (concept_id, position, parent_key) VALUES (?, ?, ?) ON CONFLICT(concept_id, position) DO UPDATE SET parent_key=excluded.parent_key'},
           {'field': 'synonyms', 'strings': True, 'sql': 'INSERT INTO ksi_concept_synonyms (concept_id, position, synonym) VALUES (?, ?, ?) ON CONFLICT(concept_id, position) DO UPDATE SET synonym=excluded.synonym'},
       )),
    'ksi_concept_suggestions': _spec('ksi_concept_suggestions', (
        'label', 'kind', 'status', 'count', 'max_confidence', 'created_at', 'updated_at',
        'approved_at', 'approved_by', 'rejected_at', 'rejected_by',
    ), ints=('count',), reals=('max_confidence',), children=(('ksi_suggestion_samples', 'suggestion_id'),),
       junctions=(
           {'field': 'sample_media_ids', 'strings': True, 'sql': 'INSERT INTO ksi_suggestion_samples (suggestion_id, position, media_id) VALUES (?, ?, ?) ON CONFLICT(suggestion_id, position) DO UPDATE SET media_id=excluded.media_id'},
       )),
    'ksi_content': _spec('ksi_content', (
        'status', 'notes', 'n_concepts', 'n_confident', 'indexed_at', 'updated_at', 'review_accepted',
        'concept_dna', 'model_versions', 'media_id',
    ), bools=('review_accepted',), ints=('n_concepts', 'n_confident'),
       json_fields=('concept_dna', 'model_versions'), pk_field='media_id', conflict=('media_id',),
       delete_column='doc_id', doc_id=True),
    'ksi_content_concept': _spec('ksi_content_concept', (
        'media_id', 'concept_key', 'state', 'role', 'confidence', 'ontology_version', 'updated_at',
        'human_verified', 'breakdown',
    ), bools=('human_verified',), reals=('confidence',), json_fields=('breakdown',)),
    'ksi_evidence': _spec('ksi_evidence', (
        'media_id', 'concept_key', 'source', 'value', 'confidence', 'role', 'region',
        'created_at', 'contradicts',
    ), reals=('confidence',), json_fields=('contradicts',)),
    'ksi_pending_evidence': _spec('ksi_pending_evidence', (
        'media_id', 'concept_key', 'label', 'kind', 'role', 'confidence', 'created_at',
    ), reals=('confidence',)),
    'ksi_review_queue': _spec('ksi_review_queue', (
        'reasons', 'resolved', 'created_at', 'media_id',
    ), bools=('resolved',), json_fields=('reasons',), pk_field='media_id', conflict=('media_id',),
       delete_column='doc_id', doc_id=True),
    'ksi_corrections': _spec('ksi_corrections', (
        'media_id', 'concept_key', 'action', 'from', 'to', 'source', 'reason', 'ontology_version', 'ts',
    ), json_fields=('from', 'to')),
    'ksi_embeddings': _spec('ksi_embeddings', (
        'scope', 'model', 'dim', 'text', 'created_at', 'media_id', 'vector',
    ), ints=('dim',), pk_field='media_id', conflict=('media_id',), delete_column='doc_id', doc_id=True),
    'ksi_runs': _spec('ksi_runs', ()),
    'ksi_progress': _spec('ksi_progress', ()),
    'safety_progress': _spec('safety_progress', ()),
    'crawl_jobs': _spec('crawl_jobs', (
        'user_id', 'url', 'status', 'title', 'reason', 'pages_visited', 'pages_seen', 'found',
        'count', 'cancel_requested', 'created_at', 'updated_at',
    ), bools=('cancel_requested',), ints=('pages_visited', 'pages_seen', 'found', 'count')),
    'import_jobs': _spec('import_jobs', ('user_id', 'status', 'source', 'created_at', 'updated_at')),
    'backfill_jobs': _spec('backfill_jobs', ('job_id', 'kind', 'status', 'mode', 'created_at', 'updated_at')),
    'upscale_jobs': _spec('upscale_jobs', ('media_id', 'status', 'created_at', 'updated_at')),
    'discord_jobs': _spec('discord_jobs', ('status',)),
    'ops_jobs': _spec('ops_jobs', ()),
    'ai_chats': _spec('ai_chats', ('user_id', 'session_id', 'created_at', 'updated_at')),
    'ai_usage': _spec('ai_usage', ('day', 'model')),
    'donations': _spec('donations', ('user_id', 'status', 'currency')),
    'settings': _spec('settings', ()),
    'site_settings': _spec('site_settings', ('updated_at',), body=True),
    'upload_sessions': _spec('upload_sessions', ('upload_id', 'user_id', 'created_at')),
    'upload_chunks': _spec('upload_chunks', ('upload_id', 'user_id', 'index', 'created_at'), ints=('index',)),
    'concept_follows': _spec('concept_follows', ('user_id', 'concept_key', 'created_at')),
}
