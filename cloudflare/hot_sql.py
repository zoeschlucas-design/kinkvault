"""Index-friendly SQL for the public list endpoints.

Payloads are canonical extended JSON (bools stay true/false, strings stay
strings). `$ne: true` therefore matches every row whose JSON type is not
exactly true, including missing fields. Numeric tags are extended JSON
objects; those rows are detected and left on the Python fallback.
"""
import re

NOT_DELETED = "IFNULL(json_type(payload, '$.is_deleted'), 'null') != 'true'"
NOT_HIDDEN = "IFNULL(json_type(payload, '$.hidden'), 'null') != 'true'"
NOT_PRIVATE = "IFNULL(json_type(payload, '$.is_private'), 'null') != 'true'"
NOT_BANNED = "IFNULL(json_type(payload, '$.banned'), 'null') != 'true'"
NOT_FEATURED = "IFNULL(json_type(payload, '$.featured'), 'null') != 'true'"
IS_FEATURED = "json_type(payload, '$.featured') = 'true'"
PUBLIC_MEDIA = f"{NOT_DELETED} AND {NOT_HIDDEN} AND {NOT_PRIVATE}"
CREATED_ORDER = "json_extract(payload, '$.created_at') DESC, document_id ASC"

# Equality / $in on these fields is a scalar compare. Array fields (tags)
# stay on the Python matcher because Mongo equality also means "contains".
SCALAR_FIELDS = frozenset({
    'author_id', 'author_username', 'media_type', 'role', 'username', 'email',
    'user_id', 'follower_id', 'following_id', 'category', 'google_sub',
})
BOOL_FIELDS = frozenset({
    'verified', 'banned', 'is_deleted', 'hidden', 'is_private', 'featured',
    'read', 'email_verified',
})

_IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def _field(name):
    if not _IDENT.fullmatch(name or ''):
        raise ValueError('field')
    return name


def not_true(field):
    return f"IFNULL(json_type(payload, '$.{_field(field)}'), 'null') != 'true'"


def tags_sql(table):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    deleted = NOT_DELETED.replace('payload', f'{table}.payload')
    return (
        "SELECT tag, SUM(n) AS n FROM ("
        "SELECT je.value AS tag, COUNT(*) AS n "
        f"FROM {table}, json_each(CASE WHEN json_type({table}.payload, '$.tags') = 'array' "
        f"THEN json_extract({table}.payload, '$.tags') ELSE '[]' END) AS je "
        f"WHERE {table}.collection = 'media' AND {deleted} "
        f"AND json_type({table}.payload, '$.tags') = 'array' "
        "AND typeof(je.value) = 'text' AND je.value NOT LIKE '{%' AND je.value NOT LIKE '[%' "
        "GROUP BY je.value "
        "UNION ALL "
        f"SELECT json_extract({table}.payload, '$.tags') AS tag, COUNT(*) AS n "
        f"FROM {table} "
        f"WHERE {table}.collection = 'media' AND {deleted} "
        f"AND json_type({table}.payload, '$.tags') = 'text' "
        "GROUP BY tag) "
        "GROUP BY tag ORDER BY n DESC, tag ASC"
    )


def nonstandard_tag_sql(table):
    """1 when a public media tag is not a plain string (extended JSON number/object)."""
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    deleted = NOT_DELETED.replace('payload', f'{table}.payload')
    return (
        "SELECT 1 AS hit "
        f"FROM {table}, json_each(CASE WHEN json_type({table}.payload, '$.tags') = 'array' "
        f"THEN json_extract({table}.payload, '$.tags') ELSE '[]' END) AS je "
        f"WHERE {table}.collection = 'media' AND {deleted} "
        f"AND json_type({table}.payload, '$.tags') = 'array' "
        "AND (typeof(je.value) != 'text' OR je.value LIKE '{%' OR je.value LIKE '[%') "
        "LIMIT 1"
    )


def recent_sql(table, featured):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    flag = IS_FEATURED if featured else NOT_FEATURED
    return (
        f"SELECT document_id, payload FROM {table} "
        f"WHERE collection = 'media' AND {PUBLIC_MEDIA} AND {flag} "
        f"ORDER BY {CREATED_ORDER} LIMIT ?"
    )


def author_media_sql(table):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    return (
        f"SELECT document_id, payload FROM {table} "
        f"WHERE collection = 'media' AND json_extract(payload, '$.author_id') = ? "
        f"AND {PUBLIC_MEDIA} "
        f"ORDER BY {CREATED_ORDER} LIMIT ?"
    )


def author_count_sql(table):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    return (
        f"SELECT COUNT(*) AS n FROM {table} "
        "WHERE collection = 'media' AND json_extract(payload, '$.author_id') = ? "
        f"AND {NOT_DELETED}"
    )


def suggested_posts_sql(table):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    return (
        "SELECT json_extract(payload, '$.author_id') AS author_id, COUNT(*) AS n "
        f"FROM {table} WHERE collection = 'media' AND {PUBLIC_MEDIA} "
        "AND typeof(json_extract(payload, '$.author_id')) = 'text' "
        "GROUP BY author_id"
    )


def follower_counts_sql(table):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    return (
        "SELECT json_extract(payload, '$.following_id') AS id, COUNT(*) AS n "
        f"FROM {table} WHERE collection = 'follows' "
        "AND typeof(json_extract(payload, '$.following_id')) = 'text' "
        "GROUP BY id"
    )


def following_ids_sql(table):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    return (
        "SELECT json_extract(payload, '$.following_id') AS id "
        f"FROM {table} WHERE collection = 'follows' "
        "AND json_extract(payload, '$.follower_id') = ?"
    )


def spotlight_users_sql(table):
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    return (
        f"SELECT document_id, payload FROM {table} "
        f"WHERE collection = 'users' AND {NOT_BANNED} AND ("
        "json_type(payload, '$.verified') = 'true' "
        "OR json_extract(payload, '$.role') IN ('admin', 'moderator')) "
        "ORDER BY document_id ASC LIMIT ?"
    )


def page_sql(table, columns, after):
    """Collection page without `OR`, so (collection, document_id) is a range."""
    if not _IDENT.fullmatch(table):
        raise ValueError('table')
    if after:
        return f"SELECT {columns} FROM {table} WHERE collection = ? AND document_id > ? ORDER BY document_id LIMIT ?"
    return f"SELECT {columns} FROM {table} WHERE collection = ? ORDER BY document_id LIMIT ?"


def notification_sql(after):
    path = "json_extract(payload, '$.user_id')"
    where = f"collection = 'notifications' AND {path} = ?"
    if after:
        where += " AND document_id > ?"
    return (
        "SELECT document_id AS id, payload, sha256, payload_bytes AS bytes "
        f"FROM recovery_documents WHERE {where} ORDER BY document_id LIMIT 250"
    )


RECOVERY_INDEXES = [
    "CREATE INDEX IF NOT EXISTS recovery_documents_collection_document ON recovery_documents(collection, document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_notifications_user ON recovery_documents(json_extract(payload, '$.user_id'), document_id) WHERE collection = 'notifications'",
    "CREATE INDEX IF NOT EXISTS recovery_media_created ON recovery_documents(collection, json_extract(payload, '$.created_at') DESC, document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_media_featured_created ON recovery_documents(collection, json_type(payload, '$.featured'), json_extract(payload, '$.created_at') DESC, document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_media_author_created ON recovery_documents(collection, json_extract(payload, '$.author_id'), json_extract(payload, '$.created_at') DESC, document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_follows_follower ON recovery_documents(collection, json_extract(payload, '$.follower_id'), document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_follows_following ON recovery_documents(collection, json_extract(payload, '$.following_id'), document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_users_verified ON recovery_documents(collection, json_type(payload, '$.verified'), document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_users_role ON recovery_documents(collection, json_extract(payload, '$.role'), document_id)",
    "CREATE INDEX IF NOT EXISTS recovery_chunks_collection_document_part ON recovery_chunks(collection, document_id, part)",
]

PREVIEW_INDEXES = [
    statement.replace('recovery_documents', 'preview_documents').replace('recovery_', 'preview_')
    for statement in RECOVERY_INDEXES
    if 'recovery_chunks' not in statement and 'recovery_documents_collection_document' not in statement
]

SNAPSHOT_INDEXES = [
    "CREATE INDEX IF NOT EXISTS kv_media_recent_v1 ON kv_snapshot_documents(json_extract(payload, '$.created_at') DESC, document_id ASC) WHERE collection = 'media'",
    "CREATE INDEX IF NOT EXISTS kv_media_date_type_v1 ON kv_snapshot_documents(json_type(payload, '$.created_at')) WHERE collection = 'media'",
    "CREATE INDEX IF NOT EXISTS kv_media_created ON kv_snapshot_documents(collection, json_extract(payload, '$.created_at') DESC, document_id)",
    "CREATE INDEX IF NOT EXISTS kv_media_featured_created ON kv_snapshot_documents(collection, json_type(payload, '$.featured'), json_extract(payload, '$.created_at') DESC, document_id)",
    "CREATE INDEX IF NOT EXISTS kv_media_author_created ON kv_snapshot_documents(collection, json_extract(payload, '$.author_id'), json_extract(payload, '$.created_at') DESC, document_id)",
    "CREATE INDEX IF NOT EXISTS kv_follows_follower ON kv_snapshot_documents(collection, json_extract(payload, '$.follower_id'), document_id)",
    "CREATE INDEX IF NOT EXISTS kv_follows_following ON kv_snapshot_documents(collection, json_extract(payload, '$.following_id'), document_id)",
    "CREATE INDEX IF NOT EXISTS kv_notifications_user ON kv_snapshot_documents(json_extract(payload, '$.user_id'), document_id) WHERE collection = 'notifications'",
    "CREATE INDEX IF NOT EXISTS kv_users_verified ON kv_snapshot_documents(collection, json_type(payload, '$.verified'), document_id)",
    "CREATE INDEX IF NOT EXISTS kv_users_role ON kv_snapshot_documents(collection, json_extract(payload, '$.role'), document_id)",
]


def compile_filter(query, codec):
    """Return (sql, args) for a Mongo filter SQLite can answer, or None.

    `_id` equality and `$in` become document_id predicates. Anything else
    the compiler does not understand returns None so the caller keeps the
    existing full-document matcher.
    """
    if not isinstance(query, dict):
        return None
    ident = query.get('_id', None)
    rest = {k: v for k, v in query.items() if k != '_id'}
    parts = []
    args = []
    if '_id' in query:
        compiled = _compile_id(ident, codec)
        if compiled is None:
            return None
        sql, extra = compiled
        parts.append(sql)
        args.extend(extra)
    compiled = _compile_doc(rest)
    if compiled is None:
        return None
    sql, extra = compiled
    if sql != '1':
        parts.append(sql)
        args.extend(extra)
    if not parts:
        return None
    return ' AND '.join(parts), args


def _compile_id(ident, codec):
    if isinstance(ident, dict) and set(ident) == {'$in'} and isinstance(ident.get('$in'), list):
        values = ident['$in']
        if len(values) > 100:
            return None
        if not values:
            return '0', []
        encoded = []
        for value in values:
            if isinstance(value, (dict, list)):
                return None
            encoded.append(codec.dumps(value))
        return 'document_id IN (' + ','.join('?' for _ in encoded) + ')', encoded
    if isinstance(ident, (dict, list)):
        return None
    try:
        import re as _re
        if isinstance(ident, _re.Pattern):
            return None
    except Exception:
        return None
    return 'document_id = ?', [codec.dumps(ident)]


def _compile_doc(query):
    if not isinstance(query, dict):
        return None
    parts = []
    args = []
    for key, value in query.items():
        if key == '$or':
            if not isinstance(value, list) or not value:
                return None
            groups = []
            for item in value:
                compiled = _compile_doc(item)
                if compiled is None:
                    return None
                groups.append(compiled[0])
                args.extend(compiled[1])
            parts.append('(' + ' OR '.join(groups) + ')')
        elif key == '$and':
            if not isinstance(value, list) or not value:
                return None
            for item in value:
                compiled = _compile_doc(item)
                if compiled is None:
                    return None
                parts.append(compiled[0])
                args.extend(compiled[1])
        elif key.startswith('$') or not _IDENT.fullmatch(key):
            return None
        else:
            compiled = _compile_pred(key, value)
            if compiled is None:
                return None
            parts.append(compiled[0])
            args.extend(compiled[1])
    if not parts:
        return '1', []
    return ' AND '.join(parts), args


def _odd_text(value):
    return isinstance(value, str) and (value.startswith('{') or value.startswith('['))


def _each_array(field):
    return (
        "json_each(CASE WHEN json_type(payload, '$.{f}') = 'array' "
        "THEN json_extract(payload, '$.{f}') ELSE '[]' END)"
    ).format(f=field)


def _text_clause(field, predicate, values):
    """Match a JSON string or a plain string inside an array. Extended JSON
    objects (numbers, ObjectIds) are not strings, so they stay unmatched.
    """
    if any(_odd_text(value) for value in values):
        return None
    each = _each_array(field)
    sql = (
        f"((json_type(payload, '$.{field}') = 'text' AND json_extract(payload, '$.{field}') {predicate}) "
        f"OR EXISTS (SELECT 1 FROM {each} je WHERE typeof(je.value) = 'text' "
        f"AND je.value NOT LIKE '{{%' AND je.value NOT LIKE '[%' AND je.value {predicate}))"
    )
    return sql, list(values) + list(values)


def _compile_pred(field, cond):
    if not _IDENT.fullmatch(field):
        return None
    if isinstance(cond, dict):
        if set(cond) == {'$ne'}:
            value = cond['$ne']
            if value is True and field in BOOL_FIELDS:
                return not_true(field), []
            if value is None:
                return (
                    f"json_type(payload, '$.{field}') IS NOT NULL AND json_type(payload, '$.{field}') != 'null'",
                    [],
                )
            if isinstance(value, str):
                matched = _text_clause(field, '= ?', [value])
                if matched is None:
                    return None
                return (
                    f"(json_type(payload, '$.{field}') IS NULL OR json_type(payload, '$.{field}') = 'null' OR NOT {matched[0]})",
                    matched[1],
                )
            return None
        if set(cond) == {'$in'}:
            values = cond['$in']
            if not isinstance(values, list) or len(values) > 100:
                return None
            if not values:
                return '0', []
            if not all(isinstance(value, str) for value in values):
                return None
            marks = ','.join('?' for _ in values)
            return _text_clause(field, f'IN ({marks})', values)
        if set(cond) == {'$eq'}:
            return _compile_pred(field, cond['$eq'])
        if set(cond) == {'$exists'}:
            if cond['$exists']:
                return f"json_type(payload, '$.{field}') IS NOT NULL", []
            return f"json_type(payload, '$.{field}') IS NULL", []
        if set(cond) <= {'$gt', '$gte', '$lt', '$lte'} and len(cond) == 1:
            op, value = next(iter(cond.items()))
            if not isinstance(value, str) or _odd_text(value):
                return None
            symbol = {'$gt': '>', '$gte': '>=', '$lt': '<', '$lte': '<='}[op]
            return _text_clause(field, f'{symbol} ?', [value])
        return None
    if isinstance(cond, bool) and field in BOOL_FIELDS:
        return f"json_type(payload, '$.{field}') = '{'true' if cond else 'false'}'", []
    if isinstance(cond, str):
        return _text_clause(field, '= ?', [cond])
    if cond is None:
        return f"IFNULL(json_type(payload, '$.{field}'), 'null') = 'null'", []
    return None
