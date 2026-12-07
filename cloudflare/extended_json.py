"""Canonical extended JSON for the relational tables.

Same bytes as the adapter's Codec in the native archive: bson json_util,
CANONICAL_JSON_OPTIONS, ASCII, no spaces. Document ids stay that encoding
(`{"$oid":"<24 hex>"}` or a JSON string), which is what recovery_documents
and preview_documents already store.

Payloads larger than the preview commit cap are split into UTF-8 safe parts
for job_blobs and joined back with no change in bytes. This module does not
open D1 and does not write a flag.
"""
import hashlib

from bson import json_util

CANONICAL = json_util.CANONICAL_JSON_OPTIONS
# Preview commits reject a document above this. D1 rejects a row above 2 MB.
PART_LIMIT = 1_500_000
ROW_LIMIT = 2_000_000


def loads(payload):
    if not isinstance(payload, str):
        raise TypeError('payload')
    return json_util.loads(payload)


def dumps(doc):
    return json_util.dumps(
        doc,
        json_options=CANONICAL,
        ensure_ascii=True,
        separators=(',', ':'),
    )


def document_id(value):
    """Canonical text of an _id. This is the relational primary key."""
    return dumps(value)


def sha256(payload):
    if not isinstance(payload, str):
        raise TypeError('payload')
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def byte_length(payload):
    if not isinstance(payload, str):
        raise TypeError('payload')
    return len(payload.encode('utf-8'))


def needs_blobs(payload):
    """True when the canonical payload must be stored as job_blobs parts."""
    return byte_length(payload) > PART_LIMIT


def exceeds_row(payload):
    """True when one D1 TEXT/BLOB column cannot hold the payload."""
    return byte_length(payload) > ROW_LIMIT


def split_payload(payload, limit=PART_LIMIT):
    """Split a canonical payload into parts of at most `limit` UTF-8 bytes.

    A payload that already fits is one part. The join of the parts is the
    original string. A multibyte character is never cut in half.
    """
    if not isinstance(payload, str):
        raise TypeError('payload')
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError('limit')
    raw = payload.encode('utf-8')
    if len(raw) <= limit:
        return [payload]
    parts = []
    start = 0
    size = len(raw)
    while start < size:
        end = min(start + limit, size)
        if end < size:
            while end > start and (raw[end] & 0xC0) == 0x80:
                end -= 1
            if end == start:
                raise ValueError('utf-8 sequence does not fit in one part')
        parts.append(raw[start:end].decode('utf-8'))
        start = end
    return parts


def join_payload(parts):
    if not isinstance(parts, (list, tuple)) or not parts:
        raise ValueError('parts')
    if any(not isinstance(part, str) for part in parts):
        raise TypeError('part')
    return ''.join(parts)


def divide_document(doc, columns):
    """Split a document into promoted values, extras, and key order.

    A missing key is omitted. An explicit null on a promoted key is stored
    only in extras, so a SQL NULL means absent and extras null means JSON
    null. Every other key that is not a promoted value goes to extras,
    including nested arrays and objects, in their original form.
    """
    if not isinstance(doc, dict):
        raise TypeError('document')
    promoted = {}
    extras = {}
    order = []
    for key, value in doc.items():
        if not isinstance(key, str):
            raise TypeError('key')
        order.append(key)
        if key in columns and value is not None:
            promoted[key] = value
        else:
            extras[key] = value
    return promoted, extras, order


def join_document(promoted, extras, order):
    """Inverse of divide_document. Key order is the order to encode."""
    if not isinstance(promoted, dict) or not isinstance(extras, dict):
        raise TypeError('document')
    if not isinstance(order, (list, tuple)):
        raise TypeError('order')
    doc = {}
    seen = set()
    for key in order:
        seen.add(key)
        if key in promoted:
            doc[key] = promoted[key]
        elif key in extras:
            doc[key] = extras[key]
    for key, value in list(promoted.items()) + list(extras.items()):
        if key not in seen:
            doc[key] = value
    return doc
