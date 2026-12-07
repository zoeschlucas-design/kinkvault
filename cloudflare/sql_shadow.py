"""Compare the public site settings snapshot with its relational mirror."""
import json
import os
import threading
import time

from sql_read import payloads_from_page


LIMIT = 100
INTERVAL = 60


def _canonical(document):
    return json.dumps(document, sort_keys=True, separators=(',', ':'))


def compare_site_settings(snapshot, rows):
    if len(snapshot) > LIMIT or len(rows) > LIMIT:
        raise ValueError('site settings exceeds comparison limit')
    current = {}
    for doc_id, payload in snapshot:
        document = json.loads(payload)
        if _canonical(document['_id']) != _canonical(json.loads(doc_id)):
            raise ValueError('snapshot ID mismatch')
        current[doc_id] = _canonical(document)
    relational = {}
    for row in rows:
        doc_id = row['id']
        document = json.loads(row['body_json'])
        if not isinstance(document, dict) or '_id' in document or doc_id in relational:
            raise ValueError('invalid site settings row')
        document['_id'] = json.loads(doc_id)
        relational[doc_id] = _canonical(document)
    ids = current.keys() | relational.keys()
    return {
        'checked': len(ids),
        'mismatches': sum(current.get(doc_id) != relational.get(doc_id) for doc_id in ids),
        'errors': 0,
    }


class SiteSettingsShadow:
    def __init__(self, store):
        self.store = store
        self.next_check = 0
        self.last_check = None
        self.next_switch = 0

    def status(self):
        result = self.last_check
        if result is None:
            return 'pending'
        revision, timestamp, status = result
        if (revision != self.store.loaded.get('site_settings') or
                time.monotonic() - timestamp > 2 * INTERVAL):
            return 'pending'
        return status

    def maybe_start(self):
        """Called with the store lock held after the existing read loaded JSON."""
        enabled = os.environ.get('SQL_SHADOW_COLLECTIONS', '').lower().split(',')
        if 'site_settings' not in {name.strip() for name in enabled}:
            return
        now = time.monotonic()
        if now < self.next_check:
            return
        self.next_check = now + INTERVAL
        snapshot = self._snapshot()
        revision = self.store.loaded['site_settings']
        threading.Thread(target=self._compare, args=(snapshot, revision), daemon=True,
                         name='site-settings-shadow').start()

    def _snapshot(self):
        with self.store.connect() as conn:
            return conn.execute(
                "SELECT document_id, payload FROM kv_snapshot_documents "
                "WHERE collection = 'site_settings' ORDER BY document_id LIMIT ?",
                (LIMIT + 1,),
            ).fetchall()

    def select_verified(self):
        """Use the SQL copy only when it reconstructs the current snapshot exactly."""
        now = time.monotonic()
        if now < self.next_switch:
            return
        self.next_switch = now + INTERVAL
        try:
            rows = self.store.bridge.call('sql-shadow-site-settings', {})['rows']
            result = compare_site_settings(self._snapshot(), rows)
            if not result['checked'] or result['mismatches']:
                return
            payloads = payloads_from_page({'rows': rows}, 'site_settings')
            with self.store.connect() as conn:
                conn.execute('BEGIN IMMEDIATE')
                conn.execute("DELETE FROM kv_snapshot_documents WHERE collection='site_settings'")
                conn.executemany(
                    "INSERT INTO kv_snapshot_documents VALUES ('site_settings',?,?)",
                    [(row['id'], row['payload']) for row in payloads],
                )
            self.store.load_mode['site_settings'] = 'sql'
            self.next_switch = 0
        except Exception:
            # A SQL request or comparison failure leaves the existing snapshot in use.
            return

    def _compare(self, snapshot, revision):
        try:
            rows = self.store.bridge.call('sql-shadow-site-settings', {})['rows']
            result = compare_site_settings(snapshot, rows)
        except Exception:
            result = {'checked': 0, 'mismatches': 0, 'errors': 1}
        if result['errors'] or not result['checked']:
            status = 'error'
        elif result['mismatches']:
            status = 'mismatch'
        else:
            status = 'match'
        self.last_check = (revision, time.monotonic(), status)
        try:
            self.store.bridge.call('sql-shadow-result', result)
        except Exception:
            # A failed diagnostic must never affect application requests.
            pass
