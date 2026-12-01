import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from threading import Event

import pytest
import test_v1_auth as auth
from test_v1_notifications import INBOX, OPTS, SETTINGS, jobs, login

from app import v1_earthquakes as cwa
from app.cli import main
from app.v1_email import work_once

app_db = auth.app_db
clock = auth.clock
google = auth.google
PATH = '/api/v1/earthquakes'
FIXTURES = Path(__file__).parent / 'fixtures' / 'cwa'


def load():
    return {name: json.loads((FIXTURES / f'{name}.json').read_text()) for name in cwa.DATASETS}


def fresh_record(record, now, report_no, *, age=120):
    record = deepcopy(record)
    record['EarthquakeNo'] = report_no
    record['Web'] = record['Web'] + str(report_no)
    issued = datetime.fromtimestamp(now, UTC)
    record['IssueTime'] = issued.isoformat()
    record['EarthquakeInfo']['OriginTime'] = (issued - timedelta(seconds=age)).isoformat()
    return record


def test_intensity_order():
    dataset = cwa.DATASETS[1]
    record = load()[dataset]['records']['Earthquake'][0]
    record['Intensity']['ShakingArea'] += [
        {'AreaDesc': f'測試{index}', 'AreaIntensity': intensity}
        for index, intensity in enumerate(('7級', '5弱', '6弱', '5強', '6強', '4級', None))
    ]
    body, _ = cwa._parse_record(dataset, record)
    areas = body['intensities']
    assert [a['intensity'] for a in areas] == [
        '7',
        '6強',
        '6弱',
        '5強',
        '5弱',
        '4',
        '2',
        '1',
        '1',
        '1',
        '1',
        None,
    ]
    assert [a['area'] for a in areas if a['intensity'] == '1'] == sorted(
        ['新北市地區', '臺北市地區', '桃園市地區', '新竹縣地區']
    )
    assert body['location_text'] == '宜蘭縣政府東南方 3.7 公里 (位於宜蘭縣五結鄉)'


@pytest.mark.parametrize('has_issue_time,replayed', [(True, True), (False, True), (True, False)])
def test_parser_upgrade_rewrites_stored_report_silently(
    app_db, google, clock, has_issue_time, replayed
):
    api, db = app_db
    _, headers = login(api, google)
    api.put(SETTINGS, headers=headers, json=OPTS).raise_for_status()
    fixtures = load()
    dataset = cwa.DATASETS[1]
    records = fixtures[dataset]['records']['Earthquake']
    records[0] = record = fresh_record(records[0], clock(), 115999)
    if not has_issue_time:
        del record['IssueTime']
    cwa.sync_once(db, fixtures.__getitem__, clock)
    current = api.get(PATH, headers=headers).json()['items'][0]
    quake_id = current['earthquake_id']
    legacy = {
        **current,
        'version': 3,
        'location_text': record['EarthquakeInfo']['Epicenter']['Location'],
        'intensities': [
            {
                'area': a['AreaDesc'],
                'county': a['CountyName'],
                'intensity': a['AreaIntensity'].removesuffix('級'),
            }
            for a in record['Intensity']['ShakingArea']
        ],
    }
    with db.transaction() as conn:
        conn.execute(
            'UPDATE v1_earthquakes SET digest=?, version=?, payload=? WHERE earthquake_id=?',
            ('a' * 64, legacy['version'], json.dumps(legacy), quake_id),
        )
    if not replayed:
        records.remove(record)
    clock.now += 60
    cwa.sync_once(db, fixtures.__getitem__, clock)
    rewritten = api.get(f'{PATH}/{quake_id}', headers=headers).json()
    assert rewritten == {
        **current,
        'version': 3,
        'synced_at': cwa.utc_iso(datetime.fromtimestamp(clock(), UTC)),
    }
    assert api.get(INBOX, headers=headers).json()['items'] == []
    assert jobs(db) == []
    with closing(db.connect()) as conn:
        stored = conn.execute(
            'SELECT digest FROM v1_earthquakes WHERE earthquake_id=?', (quake_id,)
        ).fetchone()
    prefix = cwa.DIGEST_PREFIX if replayed else cwa.STORED_DIGEST_PREFIX
    assert stored['digest'].startswith(prefix)
    if not replayed:
        records.append(record)
        clock.now += 60
        cwa.sync_once(db, fixtures.__getitem__, clock)
        with closing(db.connect()) as conn:
            stored = conn.execute(
                'SELECT digest,version FROM v1_earthquakes WHERE earthquake_id=?', (quake_id,)
            ).fetchone()
        assert stored['digest'].startswith(cwa.DIGEST_PREFIX) and stored['version'] == 3
        assert api.get(INBOX, headers=headers).json()['items'] == []
        assert jobs(db) == []


def test_import_history_and_pagination(app_db, google, clock):
    api, db = app_db
    _, headers = login(api, google)
    response = api.get(PATH, headers=headers)
    assert response.status_code == 503 and response.json()['code'] == 'SERVICE_UNAVAILABLE'
    assert api.get(f'{PATH}/{uuid.uuid4()}', headers=headers).status_code == 503
    fixtures = load()
    historical = fixtures[cwa.DATASETS[1]]['records']['Earthquake'][0]
    clock.now = datetime.fromisoformat(historical['EarthquakeInfo']['OriginTime']).timestamp() + 120
    assert cwa.sync_once(db, fixtures.__getitem__, clock) == dict.fromkeys(cwa.DATASETS, True)
    assert api.get(INBOX, headers=headers).json()['items'] == []
    listing = api.get(PATH, headers=headers).json()
    rows = listing['items']
    assert len(rows) == 4 and listing['sync_status'] == 'fresh'
    shared = [row for row in rows if row['source_report_no'] == '115000']
    assert len(shared) == 2 and shared[0]['earthquake_id'] != shared[1]['earthquake_id']
    assert shared[0]['source_url'] != shared[1]['source_url']
    assert shared[0]['magnitude_type'] == 'ML'
    assert shared[0]['intensities'] and all(
        '級' not in (a['intensity'] or '') for a in shared[0]['intensities']
    )
    assert shared[0]['occurred_at'].endswith('Z')
    filtered = api.get(PATH, headers=headers, params={'taipei_only': True}).json()['items']
    assert [row['earthquake_id'] for row in filtered] == [shared[0]['earthquake_id']]
    assert api.get(f'{PATH}/{shared[0]["earthquake_id"]}', headers=headers).json() == shared[0]
    paged = api.get(PATH, headers=headers, params={'limit': 2}).json()
    params = {'limit': 2, 'cursor': paged['next_cursor']}
    later = api.get(PATH, headers=headers, params=params).json()
    assert paged['items'] + later['items'] == rows and later['next_cursor'] is None
    assert api.get(PATH, headers=headers, params={**params, 'taipei_only': True}).status_code == 400


def test_new_report_notifies_once_then_updates_version(app_db, google, clock, caplog):
    api, db = app_db
    user, headers = login(api, google)
    _, other = login(api, google, sub='other')
    api.put(SETTINGS, headers=headers, json=OPTS).raise_for_status()
    fixtures = load()
    cwa.sync_once(db, fixtures.__getitem__, clock)
    clock.now += 60
    dataset = cwa.DATASETS[1]
    records = fixtures[dataset]['records']['Earthquake']
    new = fresh_record(records[0], clock(), 115999)
    old = fresh_record(records[0], clock(), 115998, age=1801)
    no_taipei = fresh_record(records[1], clock(), 115997)
    records.extend((new, old, no_taipei))
    cwa.sync_once(db, fixtures.__getitem__, clock)
    items = [api.get(INBOX, headers=hdr).json()['items'] for hdr in (headers, other)]
    assert len(items[0]) == len(items[1]) == 1
    quake_id = items[0][0]['data']['earthquake_id']
    assert items[1][0]['data']['earthquake_id'] == quake_id
    assert jobs(db)[0]['user_id'] == user
    origin = datetime.fromisoformat(new['EarthquakeInfo']['OriginTime']).timestamp()
    assert jobs(db)[0]['deadline_at'] == origin + 1800
    url = f'{PATH}/{quake_id}'
    first = api.get(url, headers=headers).json()
    clock.now += 60
    new['IssueTime'] = datetime.fromtimestamp(clock(), UTC).isoformat()
    new['EarthquakeInfo']['EarthquakeMagnitude']['MagnitudeValue'] = 5.6
    cwa.sync_once(db, fixtures.__getitem__, clock)
    revised = api.get(url, headers=headers).json()
    assert revised['version'] == first['version'] + 1 and revised['magnitude'] == 5.6
    clock.now += 60
    new['EarthquakeInfo']['FocalDepth'] = 'invalid'
    cwa.sync_once(db, fixtures.__getitem__, clock)
    assert api.get(url, headers=headers).json() == revised
    assert 'cwa_record_invalid' in caplog.text
    assert api.get(INBOX, headers=headers).json()['items'] == [
        items[0][0] | {'summary': {'magnitude': 5.6, 'taipei_intensity': '1'}}
    ]
    assert len(jobs(db)) == 1
    assert api.get('/api/v1/events/active', headers=headers).status_code == 404

    sent = []
    assert work_once(db, lambda *args: sent.append(args), clock) == 1
    _, subject, body = sent[0]
    local = datetime.fromtimestamp(origin, timezone(timedelta(hours=8)))
    assert subject == '安行：臺北市有感地震通知'
    assert body.splitlines()[:7] == [
        '以下資料來源為中央氣象署地震報告，由安行 App 轉知，非官方發布。',
        f'發震時間（臺北時間） {local:%Y-%m-%d %H:%M:%S}',
        '規模 ML 5.6',
        '臺北市震度 1級',
        f'震央敘述 {revised["location_text"]}',
        revised['source_url'],
        '請開啟安行 App 查看完整報告',
    ]


def test_cross_source_merge_and_stale_backoff(app_db, google, clock, caplog):
    api, db = app_db
    _, headers = login(api, google)
    fixtures = load()
    first = fixtures[cwa.DATASETS[0]]['records']['Earthquake'][0]
    other = deepcopy(first)
    other['EarthquakeNo'] = 115000
    other['Web'] = None
    fixtures[cwa.DATASETS[1]]['records']['Earthquake'].append(other)
    cwa.sync_once(db, fixtures.__getitem__, clock)
    listing = api.get(PATH, headers=headers).json()
    assert len(listing['items']) == 4
    with closing(db.connect()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_earthquake_sources').fetchone()[0] == 5
    clock.now += 301
    calls = []

    def bad(dataset):
        calls.append(dataset)
        if dataset == cwa.DATASETS[1]:
            raise OSError('Authorization=private-example-key')
        return fixtures[dataset]

    assert cwa.sync_once(db, bad, clock) == {cwa.DATASETS[0]: True, cwa.DATASETS[1]: False}
    stale = api.get(PATH, headers=headers).json()
    assert stale['sync_status'] == 'stale'
    assert stale['last_complete_sync_at'] == listing['last_complete_sync_at']
    assert cwa.sync_once(db, bad, clock) == {}
    clock.now += 10
    assert cwa.sync_once(db, fixtures.__getitem__, clock) == {cwa.DATASETS[1]: True}
    assert api.get(PATH, headers=headers).json()['sync_status'] == 'fresh'
    assert 'private-example-key' not in caplog.text


def test_single_flight_for_each_source(app_db, clock):
    _, db = app_db
    fixtures = load()
    begun = Event()
    release = Event()

    def pause(dataset):
        if dataset == cwa.DATASETS[0]:
            begun.set()
            assert release.wait(3)
        return fixtures[dataset]

    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(cwa.sync_once, db, pause, clock)
        try:
            assert begun.wait(3)
            parallel = cwa.sync_once(db, fixtures.__getitem__, clock)
            assert parallel == {cwa.DATASETS[1]: True}
        finally:
            release.set()
        assert first.result() == {cwa.DATASETS[0]: True}


def test_fake_cli_sync_injection_and_smtp(app_db, google, clock, monkeypatch, tmp_path, capsys):
    api, _ = app_db
    _, headers = login(api, google)
    for method in ('get_api_key', 'make_fetcher'):
        monkeypatch.setattr(
            cwa,
            method,
            (lambda: 'fake') if method == 'get_api_key' else (lambda _: load().__getitem__),
        )
    monkeypatch.setenv('SHELTER_DATA_DIR', str(tmp_path))
    monkeypatch.setattr('app.cli.open_database', lambda _: app_db[1])
    assert main(['v1-cwa-sync', '--once']) == 0
    assert capsys.readouterr().out.strip() == '同步成功'
    sample = load()[cwa.DATASETS[1]]['records']['Earthquake'][0]
    record = fresh_record(sample, clock(), 115999)
    path = tmp_path / 'record.json'
    path.write_text(json.dumps(record))
    assert main(['v1-inject-earthquake', str(path)]) == 0
    quake_id = json.loads(capsys.readouterr().out)['earthquake_id']
    assert api.get(f'{PATH}/{quake_id}', headers=headers).status_code == 200
    assert api.get(INBOX, headers=headers).json()['items'][0]['data']['earthquake_id'] == quake_id
    sent = []
    monkeypatch.setattr('app.v1_email.smtp_sender', lambda **_: lambda *args: sent.append(args))
    assert main(['v1-send-test-email', 'fake@example.test']) == 0
    assert capsys.readouterr().out.strip() == '發送成功'
    assert len(sent) == 1
    assert main(['v1-notify-worker', '--once']) == 0
    assert json.loads(capsys.readouterr().out) == {'processed': 0}
