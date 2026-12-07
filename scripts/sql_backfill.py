#!/usr/bin/env python3
"""Operator CLI: paged JSON D1 -> kinkvault-sql backfill. Not for cron or HTTP.

Reads kinkvault-recovery-dec02 and kinkvault-preview-edits-dec04 (read-only).
Writes only kinkvault-sql. Does not flip SQL_DUAL_WRITE or deploy Workers.
"""
from __future__ import annotations

import argparse
import json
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


class WranglerRunner:
    def __init__(self, cwd: Path, *, sleep_s: float = 0.25):
        self.cwd = cwd
        self.sleep_s = sleep_s

    def query(self, database: str, sql: str, params=(), remote: bool = True):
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
            raise RuntimeError(safe_log_line(['wrangler', database, proc.stderr[:500]]))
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

    def execute(self, sql, params=()):
        self._last_rows = []
        if self.dry_run:
            return self
        rows = self.runner.execute_write(sql, params, remote=self.remote)
        self._last_rows = rows or []
        return self

    def commit(self):
        return None

    def fetchone(self):
        if not self._last_rows:
            return None
        row = self._last_rows[0]
        if isinstance(row, dict):
            return tuple(row.values())
        return row

    def executescript(self, script: str):
        if self.dry_run:
            return
        for statement in filter(None, (s.strip() for s in script.split(';'))):
            if statement:
                self.runner.execute_write(statement, (), remote=self.remote)


def _bind_sql(sql: str, params):
    out = sql
    for value in params:
        if value is None:
            repl = 'NULL'
        elif isinstance(value, int):
            repl = str(value)
        elif isinstance(value, float):
            repl = repr(float(value))
        else:
            repl = "'" + str(value).replace("'", "''") + "'"
        out = out.replace('?', repl, 1)
    return out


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