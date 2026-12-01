"""Operator commands; no implicit deletion or network data import.

Usage::

    python -m app.cli admin-token
    python -m app.cli export-demo demo.json
    python -m app.cli validate-data data/demo.json
    python -m app.cli import-data data/demo.json      # only into an empty data directory
    python -m app.cli backup backup.sqlite3
    python -m app.cli prune                           # apply the 30-day retention policy
    python -m app.cli v1-grant-admin <google-sub>     # first /api/v1 admin (verified Google sub)
    python -m app.cli v1-drill-event --title ... --starts-at ... --ends-at ... --district 大安區

The data directory is ``$SHELTER_DATA_DIR`` (default: ``.local/`` in the project root).
"""

import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from .data import fixture
from .datasets import quality_report, read_dataset
from .db import Database, admin_secret, bump_revision
from .v1_notifications import prune_notifications

RETENTION_DAYS = 30
RATE_LIMIT_RETENTION = 24 * 3600
ROUTE_RETENTION_SECONDS = 24 * 3600
REVOKED_SESSION_RETENTION = 7 * 86400


def data_directory() -> Path:
    default = Path(__file__).resolve().parent.parent / '.local'
    return Path(os.environ.get('SHELTER_DATA_DIR', default))


def open_database(directory: Path) -> Database:
    return Database(directory / 'shelter.sqlite3')


def cmd_admin_token(args, directory):
    print(admin_secret(directory))


def cmd_export_demo(args, directory):
    path = Path(args.output)
    with path.open('x', encoding='utf-8') as f:  # 'x' refuses to overwrite an existing file
        f.write(json.dumps(fixture(), ensure_ascii=False, indent=2) + '\n')
    print(path.resolve())


def validated_dataset(path):
    """Parse and validate a dataset file; return ``(data, quality_report)``."""
    data = read_dataset(path)
    report = quality_report(data)
    report['sha256'] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return data, report


def cmd_validate_data(args, directory):
    _, report = validated_dataset(args.path)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_import_data(args, directory):
    data, report = validated_dataset(args.path)
    db = open_database(directory)
    with db.transaction() as conn:
        has_history = any(
            conn.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone()
            for table in ('allocations', 'reports', 'shelter_audit')
        )
        if has_history:
            raise ValueError(
                '資料庫已有導航、災情或場所查核紀錄。請指定新的 SHELTER_DATA_DIR，以保留現有資料。'
            )
        conn.execute('DELETE FROM shelters')
        for shelter in data['shelters']:
            conn.execute(
                'INSERT INTO shelters VALUES (?,?,?)',
                (shelter['id'], json.dumps(shelter, ensure_ascii=False), time.time()),
            )
        conn.execute(
            "UPDATE meta SET value=? WHERE key='dataset'", (json.dumps(data, ensure_ascii=False),)
        )
        conn.execute(
            'INSERT OR REPLACE INTO meta VALUES (?,?)', ('import_sha256', report['sha256'])
        )
        bump_revision(conn)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_backup(args, directory):
    output = Path(args.output)
    if output.exists():
        raise ValueError('備份目的檔已存在，請使用新的檔名')
    db = open_database(directory)
    # closing() is required: sqlite3's own context manager commits but never closes.
    with closing(db.connect()) as source, closing(sqlite3.connect(output)) as target:
        source.backup(target)
    if os.name != 'nt':
        os.chmod(output, 0o600)
    print(output.resolve())


def _prune_v1_route_data(conn, now):
    tables = {
        row['name']
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('idempotency_keys', 'v1_routes', 'v1_road_reports')"
        )
    }
    if 'idempotency_keys' in tables:
        conn.execute('DELETE FROM idempotency_keys WHERE expires_at<=?', (now,))
    cutoff = now - ROUTE_RETENTION_SECONDS
    events_due = 'SELECT event_id FROM v1_drill_events WHERE ends_at<=?'
    if 'v1_road_reports' in tables:
        conn.execute(
            'UPDATE v1_road_reports SET note=NULL '
            f'WHERE note IS NOT NULL AND event_id IN ({events_due})',
            (cutoff,),
        )
    if 'v1_routes' not in tables:
        return

    if 'idempotency_keys' in tables:
        conn.execute(
            "DELETE FROM idempotency_keys WHERE path='/api/v1/routes' "
            "AND CASE WHEN json_valid(body) THEN json_extract(body, '$.route_id') END IN "
            f'(SELECT route_id FROM v1_routes WHERE event_id IN ({events_due}))',
            (cutoff,),
        )
    conn.execute(
        f'UPDATE v1_routes SET payload=NULL WHERE payload IS NOT NULL AND event_id IN ({events_due})',
        (cutoff,),
    )


def _prune_v1_sessions(conn, now):
    tables = {
        row['name']
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('v1_sessions', 'v1_retired_refresh')"
        )
    }
    if 'v1_sessions' not in tables:
        return

    stale = 'expires_at<=? OR revoked_at<=?'
    cutoff = (now, now - REVOKED_SESSION_RETENTION)
    if 'v1_retired_refresh' in tables:
        conn.execute(
            'DELETE FROM v1_retired_refresh WHERE session_id IN '
            f'(SELECT session_id FROM v1_sessions WHERE {stale})',
            cutoff,
        )
    conn.execute(f'DELETE FROM v1_sessions WHERE {stale}', cutoff)


def prune(db: Database, now: float | None = None) -> dict:
    """Apply the retention policy. Confirmed road closures are never cleared here."""
    now = time.time() if now is None else now
    cutoff = now - RETENTION_DAYS * 86400
    with db.transaction() as conn:
        deleted = conn.execute(
            'DELETE FROM allocations WHERE created_at<? '
            "AND status IN ('cancelled','expired','invalidated','left')",
            (cutoff,),
        ).rowcount
        conn.execute('DELETE FROM photos WHERE created_at<?', (cutoff,))
        redacted = conn.execute(
            "UPDATE reports SET owner_id=NULL, description='已依保存期限移除內容' WHERE created_at<?",
            (cutoff,),
        ).rowcount
        conn.execute(
            'DELETE FROM profile_history WHERE created_at<? '
            'AND (user_id,version) NOT IN (SELECT id,version FROM users)',
            (cutoff,),
        )
        conn.execute('DELETE FROM rate_limits WHERE starts_at<?', (now - RATE_LIMIT_RETENTION,))
        # Keep expired sessions that still own arrivals; an operator must reconcile occupants.
        conn.execute(
            'DELETE FROM sessions WHERE expires_at<? '
            "AND id NOT IN (SELECT owner_id FROM allocations WHERE status='arrived')",
            (cutoff,),
        )
        _prune_v1_sessions(conn, now)
        _prune_v1_route_data(conn, now)
        prune_notifications(conn, now)
    return {
        'deleted_inactive_allocations': deleted,
        'redacted_reports': redacted,
        'closed_edges_retained': True,
    }


def cmd_prune(args, directory):
    print(json.dumps(prune(open_database(directory))))


def cmd_v1_grant_admin(args, directory):
    from .v1_auth import create_tables, grant_admin

    db = open_database(directory)
    create_tables(db)
    print(json.dumps(grant_admin(db, args.google_sub), ensure_ascii=False))


def cmd_v1_drill_event(args, directory):
    from .api_v1 import ApiError
    from .public_map import PublicRepository
    from .v1_navigation import create_drill_event, create_tables

    default = Path(__file__).resolve().parent.parent / 'data/public'
    repository = PublicRepository(os.environ.get('SHELTER_PUBLIC_DATA_DIR', default))
    db = open_database(directory)
    create_tables(db)
    try:
        event = create_drill_event(
            db, repository, args.title, args.starts_at, args.ends_at, args.district, args.shelter_id
        )
    except ApiError as error:
        raise ValueError(error.message) from error
    print(json.dumps(event, ensure_ascii=False))


def _notification_db(directory):
    from .v1_auth import create_tables as create_accounts
    from .v1_notifications import create_tables as create_notifications

    db = open_database(directory)
    create_accounts(db)
    create_notifications(db)
    return db


def cmd_v1_cwa_sync(args, directory):
    from .v1_earthquakes import DATASETS, create_tables, get_api_key, make_fetcher, sync_once

    key = get_api_key()
    if not key:
        raise ValueError('氣象署同步尚未設定授權碼')
    db = _notification_db(directory)
    create_tables(db)
    fetch = make_fetcher(key)
    if args.once:
        result = sync_once(db, fetch, force=True)
        success = all(result.get(source) for source in DATASETS)
        print('同步成功' if success else '同步未完成')
        return 0 if success else 1
    while True:
        sync_once(db, fetch)
        time.sleep(5)


def cmd_v1_inject_earthquake(args, directory):
    from .v1_earthquakes import create_tables, inject_record

    db = _notification_db(directory)
    create_tables(db)
    try:
        record = json.loads(Path(args.path).read_text(encoding='utf-8'))
        if isinstance(record, dict) and 'records' in record:
            records = record['records']['Earthquake']
            if len(records) != 1:
                raise ValueError
            record = records[0]
        earthquake_id = inject_record(db, record)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise ValueError('無法匯入地震報告，請提供一筆氣象署格式的資料') from None
    print(json.dumps({'earthquake_id': earthquake_id}))
    return 0


def cmd_v1_notify_worker(args, directory):
    from .v1_earthquakes import create_tables
    from .v1_email import smtp_sender, work_once

    sender = smtp_sender()
    if sender is None:
        return 1
    db = _notification_db(directory)
    create_tables(db)
    if args.once:
        print(json.dumps({'processed': work_once(db, sender)}))
        return 0
    while True:
        work_once(db, sender)
        time.sleep(10)


def cmd_v1_send_test_email(args, _directory):
    from .v1_email import smtp_sender

    try:
        sender = smtp_sender(log_unavailable=False)
        if sender is None:
            raise ValueError
        sender(args.to, '安行 Email 測試', '這是一封安行 SMTP 設定測試信。')
    except Exception:  # noqa: BLE001 - SMTP errors may include addresses or credentials
        print('發送失敗')
        return 1
    print('發送成功')
    return 0


def build_parser() -> argparse.ArgumentParser:
    from .public_data import DISTRICTS

    parser = argparse.ArgumentParser(description='安行本機演練後端管理')
    sub = parser.add_subparsers(dest='command', required=True)

    def command(name, handler, help_text, *arguments):
        p = sub.add_parser(name, help=help_text)
        for argument in arguments:
            p.add_argument(argument)
        p.set_defaults(handler=handler)

    command('admin-token', cmd_admin_token, '顯示管理金鑰，僅在可信終端使用')
    command('export-demo', cmd_export_demo, '輸出標準演練資料 JSON', 'output')
    command('validate-data', cmd_validate_data, '驗證標準化資料與拓撲', 'path')
    command('import-data', cmd_import_data, '匯入新資料；僅允許無導航／災情紀錄的資料庫', 'path')
    command('backup', cmd_backup, '以 SQLite backup API 產生一致備份', 'output')
    command('prune', cmd_prune, '清理過期導航、災情內容與重送紀錄；封閉狀態保留')
    command(
        'v1-grant-admin',
        cmd_v1_grant_admin,
        '把已核實的 Google sub 設為 /api/v1 有效管理員（部署端初始化）',
        'google_sub',
    )
    drill = sub.add_parser('v1-drill-event', help='建立 /api/v1 演練事件')
    drill.add_argument('--title', required=True)
    drill.add_argument('--starts-at', required=True)
    drill.add_argument('--ends-at', required=True)
    places = drill.add_mutually_exclusive_group(required=True)
    places.add_argument('--district', action='append', choices=DISTRICTS)
    places.add_argument('--shelter-id', action='append')
    drill.set_defaults(handler=cmd_v1_drill_event)
    for name, handler, help_text in (
        ('v1-cwa-sync', cmd_v1_cwa_sync, '同步氣象署地震報告'),
        ('v1-notify-worker', cmd_v1_notify_worker, '處理 Email 發送佇列'),
    ):
        worker = sub.add_parser(name, help=help_text)
        mode = worker.add_mutually_exclusive_group(required=True)
        mode.add_argument('--once', action='store_true')
        mode.add_argument('--loop', action='store_true')
        worker.set_defaults(handler=handler)
    command(
        'v1-inject-earthquake', cmd_v1_inject_earthquake, '在開發資料庫注入一筆地震報告', 'path'
    )
    command('v1-send-test-email', cmd_v1_send_test_email, '經已設定的 SMTP 發送一封測試信', 'to')
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = args.handler(args, data_directory())
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return result or 0


if __name__ == '__main__':
    sys.exit(main())
