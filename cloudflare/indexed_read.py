"""Index-friendly reads for the Mongo compatibility adapter.

Every function returns None when it cannot prove the SQL result matches the
existing Python scan, sort, and aggregate. Callers then keep that scan.
Write paths do not call these functions.
"""
import logging

from hot_sql import (
    BOOL_FIELDS,
    SNAPSHOT_INDEXES,
    compile_filter,
)

log = logging.getLogger('indexed_read')
TABLE = 'kv_snapshot_documents'


def ensure_snapshot_indexes(db):
    for statement in SNAPSHOT_INDEXES:
        try:
            db.execute(statement)
        except Exception as error:
            log.warning('snapshot index skipped: %s', error)


def try_sql_read(collection, db, query):
    if _blocked(db, collection):
        return None
    compiled = compile_filter(query if query is not None else {}, collection.codec)
    if compiled is None:
        return None
    where, args = compiled
    return _load_where(collection, db, where, args)


def try_sql_count(collection, db, query):
    if _blocked(db, collection):
        return None
    query = query or {}
    if query == {}:
        where, args = '1', []
    else:
        compiled = compile_filter(query, collection.codec)
        if compiled is None:
            return None
        where, args = compiled
    row = db.execute(
        f"SELECT COUNT(*) FROM {TABLE} WHERE collection = ? AND ({where})",
        [collection.name, *args],
    ).fetchone()
    return int(row[0])


def try_sql_window(collection, db, query, sort, offset, limit, length):
    """Return one page, or None so the caller sorts and slices in Python.

    limit 0 means unlimited, matching Cursor.rows. A to_list length of 0
    means an empty page.
    """
    if offset is None or offset < 0 or (length is not None and length < 0):
        return None
    if _blocked(db, collection):
        return None
    query = query or {}
    if query == {}:
        where, args = '1', []
    else:
        compiled = compile_filter(query, collection.codec)
        if compiled is None:
            return None
        where, args = compiled
    order = _order_by(db, collection, sort or [])
    if order is None:
        return None
    cap = _page_cap(limit, length)
    sql = f"SELECT payload FROM {TABLE} WHERE collection = ? AND ({where}) ORDER BY {order}"
    params = [collection.name, *args]
    if cap is None:
        if offset:
            sql += ' LIMIT -1 OFFSET ?'
            params.append(offset)
    else:
        sql += ' LIMIT ? OFFSET ?'
        params.extend([cap, offset])
    rows = db.execute(sql, params).fetchall()
    return [collection.codec.loads(payload) for (payload,) in rows]


def try_sql_distinct(collection, db, key, query):
    if not isinstance(key, str) or not key.isidentifier() or _blocked(db, collection):
        return None
    query = query or {}
    if query == {}:
        where, args = '1', []
    else:
        compiled = compile_filter(query, collection.codec)
        if compiled is None:
            return None
        where, args = compiled
    if _distinct_unsafe(db, collection, key, where, args):
        return None
    rows = db.execute(
        f"SELECT json_extract(payload, '$.{key}') AS v, MIN(document_id) AS ord "
        f"FROM {TABLE} WHERE collection = ? AND ({where}) "
        f"AND json_type(payload, '$.{key}') IN ('text', 'null') "
        f"GROUP BY json_type(payload, '$.{key}'), v ORDER BY ord ASC",
        [collection.name, *args],
    ).fetchall()
    # GROUP BY splits text from JSON null, which is one Python None.
    out = []
    seen_null = False
    for value, _order in rows:
        if value is None:
            if seen_null:
                continue
            seen_null = True
            out.append(None)
        else:
            out.append(value)
    return out


def try_sql_aggregate(collection, db, pipeline):
    if _blocked(db, collection):
        return None
    parsed = _parse_pipeline(pipeline)
    if parsed is None:
        return None
    match, unwind, group_field, accumulators, sort, skip, limit = parsed
    if match == {}:
        where, args = '1', []
    else:
        compiled = compile_filter(match, collection.codec)
        if compiled is None:
            return None
        where, args = compiled
    if _aggregate_unsafe(db, collection, unwind, group_field, where, args):
        return None
    groups = _group_rows(collection, db, where, args, unwind, group_field, accumulators)
    if groups is None:
        return None
    if sort:
        from sql_compat import sorted_docs
        sorted_docs(groups, sort)
    if skip:
        groups = groups[skip:]
    if limit is not None:
        groups = groups[:limit]
    return groups


def _blocked(db, collection):
    try:
        row = db.execute(
            'SELECT 1 FROM app_ttl WHERE collection = ? LIMIT 1',
            (collection.name,),
        ).fetchone()
    except Exception:
        return False
    return row is not None


def _load_where(collection, db, where, args):
    rows = db.execute(
        f"SELECT payload FROM {TABLE} WHERE collection = ? AND ({where}) ORDER BY document_id ASC",
        [collection.name, *args],
    ).fetchall()
    return [collection.codec.loads(payload) for (payload,) in rows]


def _page_cap(limit, length):
    caps = []
    if limit:
        caps.append(limit)
    if length is not None:
        caps.append(length)
    if not caps:
        return None
    return min(caps)


def _order_by(db, collection, sort):
    if not sort:
        return 'document_id ASC'
    pieces = []
    for key, direction in sort:
        if direction not in (1, -1) or not isinstance(key, str) or not key.isidentifier():
            return None
        if _sort_unsafe(db, collection, key):
            return None
        if key in BOOL_FIELDS:
            pieces.append(
                "CASE json_type(payload, '$.{k}') WHEN 'true' THEN 2 WHEN 'false' THEN 1 ELSE 0 END {d}".format(
                    k=key, d='DESC' if direction == -1 else 'ASC'
                )
            )
        elif direction == -1 and not _has_missing(db, collection, key):
            pieces.append(f"json_extract(payload, '$.{key}') DESC")
        elif direction == -1:
            pieces.append(
                f"CASE WHEN json_type(payload, '$.{key}') = 'text' THEN 0 ELSE 1 END ASC"
            )
            pieces.append(f"json_extract(payload, '$.{key}') DESC")
        else:
            pieces.append(
                f"CASE WHEN json_type(payload, '$.{key}') = 'text' THEN 1 ELSE 0 END ASC"
            )
            pieces.append(f"json_extract(payload, '$.{key}') ASC")
    pieces.append('document_id ASC')
    return ', '.join(pieces)


def _sort_unsafe(db, collection, key):
    if key in BOOL_FIELDS:
        row = db.execute(
            f"SELECT 1 FROM {TABLE} WHERE collection = ? "
            f"AND json_type(payload, '$.{key}') IS NOT NULL "
            f"AND json_type(payload, '$.{key}') NOT IN ('true', 'false') LIMIT 1",
            (collection.name,),
        ).fetchone()
        return row is not None
    row = db.execute(
        f"SELECT 1 FROM {TABLE} WHERE collection = ? "
        f"AND json_type(payload, '$.{key}') IS NOT NULL "
        f"AND json_type(payload, '$.{key}') != 'text' LIMIT 1",
        (collection.name,),
    ).fetchone()
    return row is not None


def _has_missing(db, collection, key):
    row = db.execute(
        f"SELECT 1 FROM {TABLE} WHERE collection = ? AND json_type(payload, '$.{key}') IS NULL LIMIT 1",
        (collection.name,),
    ).fetchone()
    return row is not None


def _distinct_unsafe(db, collection, key, where, args):
    row = db.execute(
        f"SELECT 1 FROM {TABLE} WHERE collection = ? AND ({where}) "
        f"AND json_type(payload, '$.{key}') IS NOT NULL "
        f"AND json_type(payload, '$.{key}') NOT IN ('text', 'null') LIMIT 1",
        [collection.name, *args],
    ).fetchone()
    return row is not None


def _parse_pipeline(pipeline):
    if not isinstance(pipeline, list) or not pipeline:
        return None
    match = {}
    unwind = None
    group = None
    sort = None
    skip = 0
    limit = None
    seen_group = False
    for stage in pipeline:
        if not isinstance(stage, dict) or len(stage) != 1:
            return None
        op, body = next(iter(stage.items()))
        if op == '$match' and not seen_group and unwind is None and not match:
            if not isinstance(body, dict):
                return None
            match = body
        elif op == '$unwind' and unwind is None and not seen_group:
            if not isinstance(body, str) or not body.startswith('$') or not body[1:].isidentifier():
                return None
            unwind = body[1:]
        elif op == '$group' and not seen_group:
            parsed = _parse_group(body, unwind)
            if parsed is None:
                return None
            group, acc = parsed
            seen_group = True
        elif op == '$sort' and seen_group and sort is None:
            if not isinstance(body, dict) or not body:
                return None
            sort = []
            for key, direction in body.items():
                if direction not in (1, -1):
                    return None
                sort.append((key, direction))
        elif op == '$skip' and seen_group:
            if not isinstance(body, int) or body < 0:
                return None
            skip += body
        elif op == '$limit' and seen_group:
            if not isinstance(body, int) or body < 0:
                return None
            limit = body if limit is None else min(limit, body)
        else:
            return None
    if not seen_group:
        return None
    return match, unwind, group, acc, sort, skip, limit


def _parse_group(body, unwind):
    if not isinstance(body, dict) or '_id' not in body:
        return None
    ident = body['_id']
    if not isinstance(ident, str) or not ident.startswith('$') or not ident[1:].isidentifier():
        return None
    field = ident[1:]
    if unwind is not None and field != unwind:
        return None
    acc = []
    for name, spec in body.items():
        if name == '_id':
            continue
        if not isinstance(spec, dict) or set(spec) != {'$sum'} or spec['$sum'] != 1:
            return None
        if not name.isidentifier():
            return None
        acc.append(name)
    if not acc:
        return None
    return field, acc


def _aggregate_unsafe(db, collection, unwind, group_field, where, args):
    field = unwind or group_field
    extra = ''
    if unwind:
        extra = (
            f" AND json_type(payload, '$.{field}') = 'array' "
            f"AND EXISTS (SELECT 1 FROM {_each(field)} je "
            "WHERE typeof(je.value) != 'text' OR je.value LIKE '{%' OR je.value LIKE '[%')"
        )
    else:
        extra = (
            f" AND json_type(payload, '$.{field}') IS NOT NULL "
            f"AND json_type(payload, '$.{field}') NOT IN ('text', 'null')"
        )
    row = db.execute(
        f"SELECT 1 FROM {TABLE} WHERE collection = ? AND ({where}) {extra} LIMIT 1",
        [collection.name, *args],
    ).fetchone()
    return row is not None


def _each(field):
    return (
        "json_each(CASE WHEN json_type(payload, '$.{f}') = 'array' "
        "THEN json_extract(payload, '$.{f}') ELSE '[]' END)"
    ).format(f=field)


def _group_rows(collection, db, where, args, unwind, group_field, accumulators):
    # One narrow row per value, in document order, so group insertion order
    # matches the Python aggregator. Full payloads stay in SQLite.
    if unwind:
        sql = (
            "SELECT document_id, idx, value FROM ("
            f"SELECT document_id AS document_id, je.key AS idx, je.value AS value "
            f"FROM {TABLE}, {_each(unwind)} je "
            f"WHERE collection = ? AND ({where}) AND json_type(payload, '$.{unwind}') = 'array' "
            "AND typeof(je.value) = 'text' AND je.value NOT LIKE '{%' AND je.value NOT LIKE '[%' "
            "UNION ALL "
            f"SELECT document_id, 0, json_extract(payload, '$.{unwind}') "
            f"FROM {TABLE} WHERE collection = ? AND ({where}) "
            f"AND json_type(payload, '$.{unwind}') = 'text'"
            ") ORDER BY document_id ASC, idx ASC"
        )
        params = [collection.name, *args, collection.name, *args]
    else:
        sql = (
            f"SELECT document_id, 0, json_extract(payload, '$.{group_field}') "
            f"FROM {TABLE} WHERE collection = ? AND ({where}) "
            f"AND (json_type(payload, '$.{group_field}') = 'text' "
            f"OR json_type(payload, '$.{group_field}') IS NULL "
            f"OR json_type(payload, '$.{group_field}') = 'null') "
            "ORDER BY document_id ASC"
        )
        params = [collection.name, *args]
    try:
        rows = db.execute(sql, params).fetchall()
    except Exception as error:
        log.warning('aggregate sql failed: %s', error)
        return None
    grouped = {}
    order = []
    for _doc_id, _idx, value in rows:
        if value not in grouped:
            grouped[value] = {'_id': value, **{name: 0 for name in accumulators}}
            order.append(value)
        for name in accumulators:
            grouped[value][name] += 1
    return [grouped[key] for key in order]
