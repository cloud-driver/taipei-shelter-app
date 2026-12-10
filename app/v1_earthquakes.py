"""Local CWA earthquake snapshots, incremental synchronization, and read API."""

import hashlib
import json
import logging
import math
import os
import time
import urllib.parse
import urllib.request
import uuid
from contextlib import closing, nullcontext
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, Query

from .api_v1 import PREFIX, ApiError, page_limit, utc_iso
from .earthquake_intensity import (
    DEMO_REPORT_PREFIX,
    INTENSITY_RANK,
    is_demo_report,
    taipei_intensity,
)
from .v1_notifications import enqueue_notification

logger = logging.getLogger(__name__)
DATASETS = ('E-A0015-001', 'E-A0016-001')
BASE_URL = 'https://opendata.cwa.gov.tw/api/v1/rest/datastore/'
SYNC_INTERVAL = 60
STALE_AFTER = 300
NOTIFY_WINDOW = 1800
SOURCE_LEASE = 90
DIGEST_PREFIX = '2:'
STORED_DIGEST_PREFIX = '2-stored:'
SCHEMA = """
CREATE TABLE IF NOT EXISTS v1_earthquakes (
 earthquake_id TEXT PRIMARY KEY, occurred_at REAL NOT NULL, latitude REAL NOT NULL,
 longitude REAL NOT NULL, source_url TEXT, taipei INTEGER NOT NULL, digest TEXT NOT NULL,
 latest_issue_at REAL, version INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS v1_quakes_order ON v1_earthquakes(occurred_at,earthquake_id);
CREATE INDEX IF NOT EXISTS v1_quakes_location ON v1_earthquakes(occurred_at,latitude,longitude);
CREATE INDEX IF NOT EXISTS v1_quakes_url ON v1_earthquakes(source_url);
CREATE INDEX IF NOT EXISTS v1_quakes_unversioned ON v1_earthquakes(earthquake_id)
 WHERE instr(digest, ':')=0;
CREATE TABLE IF NOT EXISTS v1_earthquake_sources (
 dataset TEXT NOT NULL, source_key TEXT NOT NULL, source_url TEXT,
 earthquake_id TEXT NOT NULL REFERENCES v1_earthquakes(earthquake_id),
 PRIMARY KEY(dataset, source_key));
CREATE INDEX IF NOT EXISTS v1_quake_source_url ON v1_earthquake_sources(source_url);
CREATE TABLE IF NOT EXISTS v1_earthquake_sync (
 source TEXT PRIMARY KEY, lease_id TEXT, lease_until REAL NOT NULL DEFAULT 0,
 next_attempt_at REAL NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0,
 advanced INTEGER NOT NULL DEFAULT 0, last_complete_sync_at REAL);
"""


def create_tables(db):
    with db.transaction() as conn:
        for statement in SCHEMA.split(';'):
            if statement.strip():
                conn.execute(statement)
        conn.executemany(
            'INSERT OR IGNORE INTO v1_earthquake_sync(source) VALUES (?)',
            ((source,) for source in (*DATASETS, 'complete')),
        )


def get_api_key(environ=None):
    environ = os.environ if environ is None else environ
    if key := environ.get('SHELTER_CWA_API_KEY', '').strip():
        return key
    if path := environ.get('SHELTER_CWA_API_KEY_FILE'):
        try:
            return Path(path).read_text(encoding='utf-8').strip() or None
        except (OSError, UnicodeError):
            logger.warning('cwa_key_file_unavailable')
    return None


def make_fetcher(key):
    def fetch(dataset):
        url = BASE_URL + dataset + '?' + urllib.parse.urlencode({'Authorization': key})
        request = urllib.request.Request(url, headers={'User-Agent': 'anxing-backend'})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)

    return fetch


def _text(value):
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if not isinstance(value, str) or len(value) > 200:
        raise ValueError('invalid text')
    return value.strip() or None


def _time(value):
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        raise ValueError('timezone required')
    return moment.astimezone(UTC)


def _number(value, low=-math.inf, high=math.inf):
    if isinstance(value, bool):
        raise ValueError('not a number')
    num = float(value)
    if not math.isfinite(num) or not low <= num <= high:
        raise ValueError('invalid number')
    return num


def _areas(record):
    areas = (record.get('Intensity') or {}).get('ShakingArea') or []
    if not isinstance(areas, list):
        raise ValueError('invalid intensity areas')
    output = []
    for area in areas:
        name = _text(area.get('AreaDesc'))
        if name is None:
            raise ValueError('no intensity area name')
        if name.startswith('最大震度'):
            continue
        county = _text(area.get('CountyName'))
        intensity = _text(area.get('AreaIntensity'))
        if intensity is not None:
            intensity = intensity.removesuffix('級')
            if intensity not in INTENSITY_RANK:
                raise ValueError('unknown intensity')
        output.append({'area': name, 'county': county, 'intensity': intensity})
    return _sort_areas(output)


def _sort_areas(areas):
    return sorted(
        areas,
        key=lambda a: (-INTENSITY_RANK.get(a['intensity'], -1), a['area'], a['county'] or ''),
    )


def _normalize_location(location):
    return ' '.join(location.split()) if location else None


def _parse_record(dataset, record):
    info = record['EarthquakeInfo']
    origin = _time(info['OriginTime'])
    issued = _time(record['IssueTime']) if record.get('IssueTime') else None
    epicenter = info['Epicenter']
    mag = info['EarthquakeMagnitude']
    report_no = _text(record.get('EarthquakeNo'))
    url = record.get('Web') or None
    if url is not None:
        parsed = urllib.parse.urlsplit(url)
        if (
            parsed.scheme != 'https'
            or parsed.hostname not in {'scweb.cwa.gov.tw', 'www.cwa.gov.tw'}
            or parsed.username
            or parsed.password
        ):
            raise ValueError('invalid official report URL')
    latitude = _number(epicenter['EpicenterLatitude'], -90, 90)
    longitude = _number(epicenter['EpicenterLongitude'], -180, 180)
    occurred_at = origin.timestamp()
    key = None
    if report_no and (
        report_no.startswith(DEMO_REPORT_PREFIX)
        or not (dataset == DATASETS[1] and report_no.endswith('000'))
    ):
        key = 'number:' + report_no
    elif url:
        key = 'url:' + url
    else:
        key = 'origin:' + json.dumps([occurred_at, latitude, longitude], separators=(',', ':'))
    magnitude_type = _text(mag.get('MagnitudeType'))
    intensities = _areas(record)
    content = {
        'epicenter': {'lat': latitude, 'lon': longitude},
        'location_text': _normalize_location(_text(epicenter.get('Location'))),
        'magnitude': _number(mag['MagnitudeValue']),
        'magnitude_type': 'ML' if magnitude_type == '芮氏規模' else magnitude_type,
        'depth_km': _number(info['FocalDepth'], 0),
        'intensities': intensities,
        'occurred_at': utc_iso(origin),
    }
    normalized = {**content, 'origin': occurred_at, 'report_content': record.get('ReportContent')}
    digest = (
        DIGEST_PREFIX
        + hashlib.sha256(
            json.dumps(normalized, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
    )
    return {
        'source': 'CWA',
        'source_dataset': dataset,
        'source_report_no': report_no,
        'source_url': url,
        'issued_at': utc_iso(issued) if issued else None,
        **content,
    }, (key, occurred_at, latitude, longitude, issued.timestamp() if issued else None, digest)


def _existing(conn, dataset, key, url, location, *, demo=False):
    alias = conn.execute(
        'SELECT earthquake_id FROM v1_earthquake_sources WHERE dataset=? AND source_key=?',
        (dataset, key),
    ).fetchone()
    if alias:
        return alias['earthquake_id']
    if demo:
        return None
    if url:
        matches = conn.execute(
            'SELECT DISTINCT earthquake_id FROM v1_earthquake_sources WHERE source_url=?',
            (url,),
        ).fetchall()
        if len(matches) == 1:
            return matches[0]['earthquake_id']
    matches = conn.execute(
        'SELECT q.earthquake_id FROM v1_earthquakes q WHERE occurred_at=? AND latitude=? '
        "AND longitude=? AND COALESCE(json_extract(q.payload,'$.source_report_no'),'') "
        'NOT GLOB ? LIMIT 2',
        (*location, DEMO_REPORT_PREFIX + '*'),
    ).fetchall()
    if len(matches) != 1:
        return None
    matched = matches[0]['earthquake_id']
    same = conn.execute(
        'SELECT 1 FROM v1_earthquake_sources WHERE earthquake_id=? AND dataset=? LIMIT 1',
        (matched, dataset),
    ).fetchone()
    return None if same else matched


def _write_record(conn, dataset, record, now, *, notify):
    body, (key, occurred, lat, lon, issued, digest) = _parse_record(dataset, record)
    url = body['source_url']
    earthquake_id = _existing(
        conn, dataset, key, url, (occurred, lat, lon), demo=is_demo_report(body)
    )
    previous = (
        conn.execute(
            'SELECT version,latest_issue_at,digest,payload FROM v1_earthquakes WHERE earthquake_id=?',
            (earthquake_id,),
        ).fetchone()
        if earthquake_id
        else None
    )
    if previous is None:
        earthquake_id = str(uuid.uuid4())
    newer = issued is not None and (
        previous is None
        or previous['latest_issue_at'] is None
        or issued > previous['latest_issue_at']
    )
    reparse = (
        previous is not None
        and not previous['digest'].startswith(DIGEST_PREFIX)
        and (
            newer
            or (
                issued == previous['latest_issue_at']
                and dataset == json.loads(previous['payload'])['source_dataset']
            )
        )
    )
    taipei = taipei_intensity(body['intensities']) not in (None, '0')
    if previous is None or reparse or (newer and previous['digest'] != digest):
        version = previous['version'] + (not reparse) if previous else 1
        payload = {
            **body,
            'earthquake_id': earthquake_id,
            'version': version,
            'synced_at': utc_iso(datetime.fromtimestamp(now, UTC)),
        }
        conn.execute(
            'INSERT INTO v1_earthquakes VALUES (?,?,?,?,?,?,?,?,?,?) '
            'ON CONFLICT(earthquake_id) DO UPDATE SET occurred_at=excluded.occurred_at, '
            'latitude=excluded.latitude,longitude=excluded.longitude,source_url=excluded.source_url, '
            'taipei=excluded.taipei,digest=excluded.digest,latest_issue_at=excluded.latest_issue_at, '
            'version=excluded.version,payload=excluded.payload',
            (
                earthquake_id,
                occurred,
                lat,
                lon,
                url,
                int(taipei),
                digest,
                issued,
                version,
                json.dumps(payload),
            ),
        )
    elif newer:
        conn.execute(
            'UPDATE v1_earthquakes SET latest_issue_at=? WHERE earthquake_id=?',
            (issued, earthquake_id),
        )
    elif issued is None and previous['digest'] != digest:
        logger.warning('cwa_revision_missing_issue_time %s', dataset)
    conn.execute(
        'INSERT INTO v1_earthquake_sources VALUES (?,?,?,?) ON CONFLICT(dataset,source_key) '
        'DO UPDATE SET source_url=COALESCE(excluded.source_url,v1_earthquake_sources.source_url)',
        (dataset, key, url, earthquake_id),
    )
    if previous is None and notify and taipei and occurred <= now < occurred + NOTIFY_WINDOW:
        users = [
            r['user_id'] for r in conn.execute("SELECT user_id FROM v1_users WHERE status='active'")
        ]
        enqueue_notification(
            conn,
            users,
            'earthquake_report',
            {'earthquake_id': earthquake_id},
            None,
            occurred + NOTIFY_WINDOW,
            now=now,
        )
    return earthquake_id


def _source_records(response):
    if response.get('success') not in (True, 'true'):
        raise ValueError('upstream unsuccessful')
    records = response['records']['Earthquake']
    if not isinstance(records, list):
        raise ValueError('upstream records missing')
    return records


def _last_complete(conn):
    return conn.execute(
        "SELECT last_complete_sync_at FROM v1_earthquake_sync WHERE source='complete'"
    ).fetchone()[0]


def _refresh_archived_payloads(conn, now):
    # Reports can age out of the feeds. Normalize their stored fields and keep the old source hash
    # marked separately until a source replay can supply the full digest, including ReportContent.
    rows = conn.execute(
        "SELECT earthquake_id,digest,payload FROM v1_earthquakes WHERE instr(digest, ':')=0"
    ).fetchall()
    for row in rows:
        payload = json.loads(row['payload'])
        areas = _sort_areas(
            a for a in payload['intensities'] if not a['area'].startswith('最大震度')
        )
        payload['intensities'] = areas
        payload['location_text'] = _normalize_location(payload['location_text'])
        payload['synced_at'] = utc_iso(datetime.fromtimestamp(now, UTC))
        taipei = int(taipei_intensity(areas) not in (None, '0'))
        conn.execute(
            'UPDATE v1_earthquakes SET taipei=?,digest=?,payload=? WHERE earthquake_id=?',
            (
                taipei,
                STORED_DIGEST_PREFIX + row['digest'],
                json.dumps(payload),
                row['earthquake_id'],
            ),
        )


def _claim(db, dataset, now, force):
    token = str(uuid.uuid4())
    with db.transaction() as conn:
        matched = conn.execute(
            'UPDATE v1_earthquake_sync SET lease_id=?,lease_until=? '
            'WHERE source=? AND lease_until<=? AND (? OR next_attempt_at<=?)',
            (token, now + SOURCE_LEASE, dataset, now, force, now),
        ).rowcount
    return token if matched else None


def _finish_source(db, dataset, lease, records, now):
    with db.transaction() as conn:
        state = conn.execute(
            'SELECT * FROM v1_earthquake_sync WHERE source=? AND lease_id=?', (dataset, lease)
        ).fetchone()
        if state is None:
            return False
        if records is None:
            failures = state['failures'] + 1
            delay = min(10 * 2 ** min(failures - 1, 6), 600)
            conn.execute(
                'UPDATE v1_earthquake_sync SET failures=?,next_attempt_at=?,lease_id=NULL,lease_until=0 WHERE source=?',
                (failures, now + delay, dataset),
            )
            return False
        notify = _last_complete(conn) is not None
        for index, record in enumerate(records):
            try:
                _write_record(conn, dataset, record, now, notify=notify)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
                logger.warning('cwa_record_invalid %s index=%s', dataset, index)
        conn.execute(
            'UPDATE v1_earthquake_sync SET failures=0,next_attempt_at=?,lease_id=NULL,lease_until=0,advanced=1 WHERE source=?',
            (now + SYNC_INTERVAL, dataset),
        )
        if not conn.execute(
            "SELECT 1 FROM v1_earthquake_sync WHERE source<>'complete' AND advanced=0"
        ).fetchone():
            _refresh_archived_payloads(conn, now)
            conn.execute("UPDATE v1_earthquake_sync SET advanced=0 WHERE source<>'complete'")
            conn.execute(
                "UPDATE v1_earthquake_sync SET last_complete_sync_at=? WHERE source='complete'",
                (now,),
            )
        return True


def sync_once(db, fetcher, clock=time.time, *, force=False):
    results = {}
    for dataset in DATASETS:
        if not (lease := _claim(db, dataset, clock(), force)):
            continue
        try:
            records = _source_records(fetcher(dataset))
        except Exception:  # noqa: BLE001 - transport/response errors may contain credentials
            logger.warning('cwa_source_unavailable %s', dataset)
            records = None
        results[dataset] = _finish_source(db, dataset, lease, records, clock())
    return results


def inject_record(db, record, clock=time.time, *, conn=None):
    """Insert a single CWA-shaped dev record without updating live sync metadata."""
    report_no = str(record.get('EarthquakeNo', ''))
    dataset = DATASETS[1] if report_no.endswith('000') else DATASETS[0]
    with nullcontext(conn) if conn is not None else db.transaction() as transaction:
        return _write_record(transaction, dataset, record, clock(), notify=True)


def _require_complete(conn):
    completed = _last_complete(conn)
    if completed is None:
        raise ApiError(503, '氣象署地震報告尚未完成首次同步', headers={'Retry-After': '60'})
    return completed


def make_router(db, current, cursors, clock):
    create_tables(db)
    router = APIRouter(prefix=PREFIX, tags=['地震'], dependencies=[Depends(current)])

    @router.get('/earthquakes')
    def earthquakes(
        taipei_only: bool = False,
        limit: int | None = None,
        cursor: str | None = Query(None, max_length=512),
    ):
        size = page_limit(limit)
        filters = {'resource': 'earthquakes', 'taipei_only': taipei_only}
        clauses = ['taipei=1'] if taipei_only else []
        params = []
        if cursor is not None:
            decoded = cursors.decode(cursor)
            at, key = decoded.get('at'), decoded.get('id')
            if (
                decoded.get('filters') != filters
                or not isinstance(at, (int, float))
                or not isinstance(key, str)
            ):
                raise ApiError(400, '分頁游標無效，請從第一頁重新查詢')
            clauses.append('(occurred_at,earthquake_id)<(?,?)')
            params.extend((at, key))
        where = 'WHERE ' + ' AND '.join(clauses) if clauses else ''
        with closing(db.connect()) as conn:
            completed = _require_complete(conn)
            rows = conn.execute(
                'SELECT earthquake_id,occurred_at,payload FROM v1_earthquakes '
                f'{where} ORDER BY occurred_at DESC,earthquake_id DESC LIMIT ?',
                (*params, size + 1),
            ).fetchall()
        next_cursor = None
        if len(rows) > size:
            rows = rows[:size]
            next_cursor = cursors.encode(
                {'filters': filters, 'at': rows[-1]['occurred_at'], 'id': rows[-1]['earthquake_id']}
            )
        return {
            'items': [json.loads(r['payload']) for r in rows],
            'next_cursor': next_cursor,
            'last_complete_sync_at': utc_iso(datetime.fromtimestamp(completed, UTC)),
            'sync_status': 'stale' if clock() - completed > STALE_AFTER else 'fresh',
        }

    @router.get('/earthquakes/{earthquake_id}')
    def earthquake(earthquake_id: uuid.UUID):
        with closing(db.connect()) as conn:
            _require_complete(conn)
            row = conn.execute(
                'SELECT payload FROM v1_earthquakes WHERE earthquake_id=?', (str(earthquake_id),)
            ).fetchone()
        if row is None:
            raise ApiError(404, '找不到氣象署地震報告')
        return json.loads(row['payload'])

    return router
