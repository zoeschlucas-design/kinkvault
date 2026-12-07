#!/usr/bin/env python3
"""Operator CLI: paged JSON D1 -> kinkvault-sql backfill. Not for cron or HTTP.

Reads kinkvault-recovery-dec02 and kinkvault-preview-edits-dec04 (read-only).
Writes only kinkvault-sql. Does not flip SQL_DUAL_WRITE or deploy Workers.

When CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID are set, remote calls use
the D1 HTTP API. The token is read from the environment and is never logged.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cloudflare'))

from sql_backfill import (  # noqa: E402
    BackfillEngine,
    WranglerJsonCatalog,
    collection_order,
    ensure_checkpoint_schema,
    recovery_page_limit,
    safe_log_line,
)

SQL_DB = 'kinkvault-sql'


D1_IDS = {
    'kinkvault-sql': 'c31d8612-6372-4762-a14d-39aa6abd3d38',
    'kinkvault-preview-edits-dec04': '99509eba-3f5b-4288-9a53-eab0fb342d80',
    'kinkvault-recovery-dec02': '403811aa-1e32-4e12-8ea8-c8329b5e043a',
}


def _safe_error(parts):
    """Redact the API token before the shared log filter runs."""
    token = os.environ.get('CLOUDFLARE_API_TOKEN') or ''
    cleaned = []
    for part in parts:
        text = str(part)
        if token and token in text:
            text = text.replace(token, '[redacted]')
        cleaned.append(text)
    return safe_log_line(cleaned)


class WranglerRunner:
    def _http_send(self, database: str, payload: dict, timeout: int = 120):
        # Direct D1 REST call. Never log the token.
        import urllib.request, urllib.error
        acct = os.environ['CLOUDFLARE_ACCOUNT_ID']
        url = f'https://api.cloudflare.com/client/v4/accounts/{acct}/d1/database/{D1_IDS[database]}/query'
        body = json.dumps(payload).encode()
        req = urllib.request.Request(url, data=body, method='POST',
            headers={'Authorization': 'Bearer ' + os.environ['CLOUDFLARE_API_TOKEN'], 'Content-Type': 'application/json'})
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                err = e.read()[:400].decode('utf-8', 'replace')
                if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(2 * (attempt + 1)); continue
                raise RuntimeError(_safe_error(['d1-http', database, str(e.code), err]))
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < 3:
                    time.sleep(2 * (attempt + 1)); continue
                raise RuntimeError(_safe_error(['d1-http', database, str(e)]))
        if not data.get('success'):
            raise RuntimeError(_safe_error(['d1-http', database, json.dumps(data.get('errors'))[:400]]))
        if self.sleep_s:
            time.sleep(min(self.sleep_s, 0.05))
        return data

    def _http_query(self, database: str, sql: str, params=()):
        data = self._http_send(database, {'sql': sql, 'params': _json_params(params)})
        return _rows(data.get('result') or [])

    def _http_batch(self, database: str, statements):
        payload = {'batch': [{'sql': sql, 'params': _json_params(params)} for sql, params in statements]}
        data = self._http_send(database, payload, timeout=180)
        for item in data.get('result') or []:
            if isinstance(item, dict) and item.get('success') is False:
                raise RuntimeError(_safe_error(['d1-http', database, 'batch-item', json.dumps(item.get('error') or item.get('errors') or item)[:400]]))
        return data

    def __init__(self, cwd: Path, *, sleep_s: float = 0.25):
        self.cwd = cwd
        self.sleep_s = sleep_s

    def query(self, database: str, sql: str, params=(), remote: bool = True):
        if remote and os.environ.get('CLOUDFLARE_API_TOKEN') and database in D1_IDS:
            return self._http_query(database, sql, params)
        bound = _bind_sql(sql, params)
        cmd = [
            'npx', 'wrangler', 'd1', 'execute', database,
            '--command', bound,
            '--json',
        ]
        if remote:
            cmd.append('--remote')
        proc = subprocess.run(
            cmd,
            cwd=self.cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(_safe_error(['wrangler', database, proc.stderr[:500]]))
        data = json.loads(proc.stdout or '[]')
        if self.sleep_s:
            time.sleep(self.sleep_s)
        return _rows(data)

    def execute_write(self, sql: str, params=(), remote: bool = True):
        return self.query(SQL_DB, sql, params, remote=remote)


class WranglerSqlConnection:
    """sqlite3-like execute surface over wrangler (kinkvault-sql only)."""

    def __init__(self, runner: WranglerRunner, *, remote: bool = True, dry_run: bool = False):
        self.runner = runner
        self.remote = remote
        self.dry_run = dry_run
        self._last_rows = []

    # Writes are buffered and sent to D1 as a parameterized batch (one HTTP call
    # per chunk). Large story payloads must go as bind params, not inlined SQL,
    # or D1 returns SQLITE_TOOBIG. Reads flush first so they see prior writes.
    # The checkpoint save is the last write of a step, so it lands after its data.
    _BATCH_MAX_STMTS = 40
    _BATCH_MAX_BYTES = 1_500_000

    def _buffering(self):
        return (self.remote and os.environ.get('CLOUDFLARE_API_TOKEN')
                and SQL_DB in D1_IDS and os.environ.get('SQL_BACKFILL_BATCH', '1') != '0')

    def flush(self):
        buf = getattr(self, '_buf', None)
        if not buf:
            return
        i = 0
        while i < len(buf):
            chunk, size, n = [], 0, 0
            while i + n < len(buf) and n < self._BATCH_MAX_STMTS:
                sql, params, nbytes = buf[i + n]
                if n and size + nbytes >= self._BATCH_MAX_BYTES:
                    break
                chunk.append((sql, params))
                size += nbytes
                n += 1
            self.runner._http_batch(SQL_DB, chunk)
            i += n
            self._buf = buf[i:]
            self._buf_bytes = sum(x[2] for x in self._buf)

    def execute(self, sql, params=()):
        self._last_rows = []
        if self.dry_run:
            return self
        if self._buffering():
            head = sql.lstrip()[:6].upper()
            if head.startswith('SELECT') or head.startswith('WITH') or 'RETURNING' in sql.upper():
                self.flush()
                self._last_rows = self.runner._http_query(SQL_DB, sql, params) or []
                return self
            if not hasattr(self, '_buf'):
                self._buf, self._buf_bytes = [], 0
                import atexit
                atexit.register(self._flush_at_exit)
            nbytes = len(sql) + _params_bytes(params)
            if self._buf and (len(self._buf) >= self._BATCH_MAX_STMTS or self._buf_bytes + nbytes >= self._BATCH_MAX_BYTES):
                self.flush()
            self._buf.append((sql, params, nbytes))
            self._buf_bytes += nbytes
            if nbytes >= self._BATCH_MAX_BYTES and len(self._buf) == 1:
                self.flush()
            return self
        rows = self.runner.execute_write(sql, params, remote=self.remote)
        self._last_rows = rows or []
        return self

    def _flush_at_exit(self):
        try:
            self.flush()
        except Exception as e:  # make the step fail loudly so the loop retries it
            sys.stderr.write('ERR batch flush failed: ' + _safe_error([e])[:400] + '\n')
            sys.stderr.flush()
            os._exit(1)

    def commit(self):
        return None

    def fetchone(self):
        if not self._last_rows:
            return None
        row = self._last_rows[0]
        if isinstance(row, dict):
            return tuple(row.values())
        return row

    def fetchall(self):
        """Every row from the last execute, as tuples.

        The verify phase calls this. D1 HTTP results are dicts; sqlite3 rows
        are sequences. Both become tuples in column order.
        """
        out = []
        for row in self._last_rows or []:
            if isinstance(row, dict):
                out.append(tuple(row.values()))
            elif isinstance(row, tuple):
                out.append(row)
            else:
                out.append(tuple(row))
        return out

    def executescript(self, script: str):
        if self.dry_run:
            return
        for statement in filter(None, (s.strip() for s in script.split(';'))):
            if statement:
                self.runner.execute_write(statement, (), remote=self.remote)


def _json_params(params):
    out = []
    for p in params or ():
        if isinstance(p, (bytes, bytearray)):
            out.append(p.decode('utf-8', 'surrogateescape'))
        elif p is None or isinstance(p, (str, int, float, bool)):
            out.append(p)
        else:
            out.append(str(p))
    return out


def _params_bytes(params):
    n = 0
    for p in params or ():
        if isinstance(p, (str, bytes, bytearray)):
            n += len(p)
        else:
            n += 16
    return n


def _bind_sql(sql: str, params):
    # Substitute placeholders in one pass over the original SQL, so a '?'
    # inside an already-bound value is never treated as a placeholder.
    def lit(value):
        if value is None:
            return 'NULL'
        if isinstance(value, int):
            return str(value)
        if isinstance(value, float):
            return repr(float(value))
        return "'" + str(value).replace("'", "''") + "'"
    params = list(params)
    parts = []
    i = 0
    in_quote = False
    for ch in sql:
        if ch == "'":
            in_quote = not in_quote
            parts.append(ch)
        elif ch == '?' and not in_quote and i < len(params):
            parts.append(lit(params[i]))
            i += 1
        else:
            parts.append(ch)
    return ''.join(parts)


def _rows(payload):
    if not payload:
        return []
    if isinstance(payload, list) and payload and 'results' in payload[0]:
        return payload[0]['results']
    if isinstance(payload, list) and payload and isinstance(payload[0], dict) and 'success' in payload[0]:
        inner = payload[0].get('results', [])
        if inner and isinstance(inner[0], dict) and 'results' in inner[0]:
            return inner[0]['results']
    return []


def _checkpoint_bootstrap(conn: WranglerSqlConnection, dry_run: bool):
    if dry_run:
        return
    cmd = [
        'npx', 'wrangler', 'd1', 'execute', SQL_DB,
        '--file', str(ROOT / 'migrations/sql/003_backfill_checkpoint.sql'),
        '--json',
    ]
    if conn.remote:
        cmd.append('--remote')
    subprocess.run(cmd, cwd=ROOT, check=True)


def run_once(args):
    runner = WranglerRunner(ROOT, sleep_s=args.throttle)
    json_catalog = WranglerJsonCatalog(runner, remote=not args.local)
    sql_conn = WranglerSqlConnection(runner, remote=not args.local, dry_run=args.dry_run)
    if not args.dry_run:
        _checkpoint_bootstrap(sql_conn, args.dry_run)
    engine = BackfillEngine(
        json_catalog,
        sql_conn,
        dry_run=args.dry_run,
        sleep_s=args.throttle,
    )
    targets = [args.collection] if args.collection else collection_order()
    if args.collection and args.collection not in collection_order():
        targets = [args.collection]
    report = []
    for name in targets:
        if args.collection and name != args.collection:
            continue
        limit = args.limit or recovery_page_limit(name)
        result = engine.step(name, limit=limit)
        report.append(result)
        print(json.dumps(result, indent=2))
        if args.once:
            break
        if result.get('done') and args.collection:
            break
    return report


def main():
    parser = argparse.ArgumentParser(description='Stage 4 SQL backfill operator')
    parser.add_argument('--collection', help='Single collection name')
    parser.add_argument('--limit', type=int, help='Page size override')
    parser.add_argument('--once', action='store_true', help='Single page step then exit')
    parser.add_argument('--dry-run', action='store_true', help='Read JSON; build writes but do not execute SQL')
    parser.add_argument('--local', action='store_true', help='Use local D1 instead of --remote')
    parser.add_argument('--throttle', type=float, default=0.25, help='Seconds between wrangler calls')
    args = parser.parse_args()
    run_once(args)


if __name__ == '__main__':
    main()
