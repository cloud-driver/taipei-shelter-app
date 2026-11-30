import csv
import gzip
import hashlib
import json
from collections import Counter
from contextlib import closing

import pytest
from conftest import ADMIN, account
from fastapi.testclient import TestClient

from app.card_places import normalize_query
from app.main import create_app
from app.population import VillageIndex, read_boundaries, twd97_tm2
from scripts.build_address_index import build_index, check_geometry, derive_districts
from scripts.build_card_stations import build_snapshot

LOOKUP = '/api/card/places'
DAAN = (25.0262, 121.5434)
SONGSHAN = (25.056, 121.56)
BANQIAO = (25.0143, 121.4672)
STREET = '測試路二段12巷3弄'


def test_build_index_from_csv(tmp_path):
    raw = tmp_path / '臺北市門牌.CSV'
    output = tmp_path / 'addresses.json.gz'
    daan = '63000030'
    songshan = '63000010'
    rows = [
        (daan, '共用里', '１２巷', '３弄', '１０８號', DAAN),
        (daan, '共用里', '１２巷', '３弄', '１０８號二樓', DAAN),
        (daan, '共用里', '１２巷', '３弄', '１０８號三樓之５', (DAAN[0] + 0.0001, DAAN[1])),
        (daan, '共用里', '１２巷', '３弄', '１０８號四樓', (DAAN[0] + 0.0002, DAAN[1])),
        (daan, '大安專屬里', '１２巷', '３弄', '１０８之２號四樓', DAAN),
        (daan, '名冊缺漏里', '銀光巷', '', '１２號', DAAN),
        (songshan, '松山專屬里', '１２巷', '３弄', '１０８號', SONGSHAN),
        (songshan, '共用里', '１２巷', '３弄', '臨１０８號', SONGSHAN),
    ]
    with raw.open('w', encoding='utf-8-sig', newline='') as target:
        writer = csv.writer(target)
        writer.writerow(['鄉鎮市區代碼', '村里', '街路段', '巷', '弄', '號', '橫座標', '縱座標'])
        for code, village, lane, alley, number, (lat, lon) in rows:
            writer.writerow(
                [code, village, '測試路２段', lane, alley, number, *twd97_tm2(lon, lat)]
            )

    catalog = [
        {'district': '大安區', 'village': '共用里'},
        {'district': '松山區', 'village': '共用里'},
        {'district': '大安區', 'village': '大安專屬里'},
        {'district': '松山區', 'village': '松山專屬里'},
        {'district': '大安區'},
    ]
    mapping = {daan: '大安區', songshan: '松山區'}
    meta, size = build_index(
        raw, output, catalog, VillageIndex(read_boundaries()), mapping, sample_every=1
    )
    assert size == output.stat().st_size
    result = json.loads(gzip.decompress(output.read_bytes()))
    assert meta == result['meta']
    assert meta['raw_file'] == raw.name
    assert meta['sha256'] == hashlib.sha256(raw.read_bytes()).hexdigest()
    assert meta['raw_rows'] == len(rows)
    assert meta['base_addresses'] == 4
    assert meta['conflicts'] == 1
    assert meta['skipped_number_rows'] == 1
    assert meta['district_mapping'] == mapping
    assert meta['district_verification']['agreement'] == {
        daan: {'sampled': 6, 'matched': 6, 'percent': 100.0},
        songshan: {'sampled': 2, 'matched': 2, 'percent': 100.0},
    }
    assert result['streets'][STREET] == {
        '大安區': {'108': ['共用里', *DAAN], '108之2': ['大安專屬里', *DAAN]},
        '松山區': {'108': ['松山專屬里', *SONGSHAN]},
    }
    assert result['streets']['測試路二段銀光巷']['大安區']['12'] == ['名冊缺漏里', *DAAN]


def test_district_join_rejects_ambiguous_villages():
    catalog = [
        {'district': '大安區', 'village': '共用里'},
        {'district': '松山區', 'village': '共用里'},
    ]
    with pytest.raises(ValueError, match='無法由名冊唯一判定'):
        derive_districts(catalog, {'63000030': {'共用里', '名冊缺漏里'}})


def test_geometry_rejects_agreement_below_threshold():
    mapping = {'63000030': '大安區'}
    counts = {'63000030': Counter({'大安區': 98, '松山區': 1, None: 1})}
    with pytest.raises(ValueError, match='98/100'):
        check_geometry(mapping, counts)


def landmark(key, name, point):
    lat, lon = point
    return {'id': key, 'name': name, 'lat': lat, 'lon': lon}


def test_build_station_snapshot_keeps_names_and_osm_points(tmp_path):
    raw = tmp_path / 'osm-subway.json'
    query = tmp_path / 'subway-wide.overpassql'
    raw.write_text(
        json.dumps(
            {
                'osm3s': {'timestamp_osm_base': '2026-11-30T02:21:06Z'},
                'elements': [
                    {
                        'type': 'way',
                        'id': 2,
                        'center': {'lat': SONGSHAN[0], 'lon': SONGSHAN[1]},
                        'tags': {'railway': 'station', 'station': 'light_rail', 'name': '測試輕軌'},
                    },
                    {
                        'type': 'node',
                        'id': 1,
                        'lat': DAAN[0],
                        'lon': DAAN[1],
                        'tags': {'railway': 'station', 'subway': 'yes', 'name': '測試捷運'},
                    },
                    {'type': 'node', 'id': 3, 'tags': {'railway': 'station', 'station': 'subway'}},
                ],
            }
        ),
        encoding='utf-8',
    )
    snapshot = build_snapshot(raw, query)
    assert snapshot['meta']['source_file'] == raw.name
    assert snapshot['meta']['source_query'] == query.name
    assert snapshot['meta']['element_count'] == 3
    assert snapshot['meta']['license'] == 'ODbL 1.0'
    assert snapshot['meta']['title'] == '© OpenStreetMap contributors'
    assert [
        (s['osm_type'], s['osm_id'], s['name'], s['station'], (s['lat'], s['lon']))
        for s in snapshot['stations']
    ] == [
        ('node', 1, '測試捷運', 'subway', DAAN),
        ('way', 2, '測試輕軌', 'light_rail', SONGSHAN),
    ]


@pytest.fixture
def places_client(tmp_path):
    catalog = [
        landmark('b', '查詢地標', (DAAN[0] + 0.0001, DAAN[1] + 0.004)),
        landmark('a', '查詢地標', DAAN),
        landmark('out', '查詢地標', BANQIAO) | {'district': '大安區'},
        landmark('unlocated', '查詢地標', (None, None)),
        landmark('prefix-long', '查詢地標文化館', DAAN),
        landmark('substring', '新查詢地標', DAAN),
        landmark('park', '臺北 示範公園', DAAN),
        landmark('station-namesake', '科技大樓', DAAN),
        *(landmark(f'other-{n}', f'其他查詢地標{n}', DAAN) for n in range(8)),
    ]
    osm_places = [
        landmark('ignored', '查詢地標館', SONGSHAN) | {'osm_type': 'node', 'osm_id': 123},
        landmark('ignored', '市外測試地標', BANQIAO) | {'osm_type': 'node', 'osm_id': 456},
        landmark('near', '台北示範公園', (DAAN[0] + 0.0001, DAAN[1]))
        | {'osm_type': 'node', 'osm_id': 300},
        landmark('far', '臺北 示範公園', SONGSHAN) | {'osm_type': 'way', 'osm_id': 301},
    ]
    streets = {
        STREET: {
            '大安區': {
                '105': ['群賢里', *DAAN],
                '108': ['群賢里', *DAAN],
                '108之2': ['群賢里', *DAAN],
                '130': ['群賢里', *DAAN],
            },
            '松山區': {'106': [None, *SONGSHAN], '108': ['龍田里', *SONGSHAN]},
        }
    }
    (tmp_path / 'catalog.json').write_text(json.dumps(catalog), encoding='utf-8')
    (tmp_path / 'sources.json').write_text('{}', encoding='utf-8')
    stations = [
        landmark('metro', '科技大樓', DAAN)
        | {'osm_type': 'node', 'osm_id': 1, 'station': 'subway'},
        landmark('light-rail', '測試輕軌站', SONGSHAN)
        | {'osm_type': 'way', 'osm_id': 2, 'station': 'light_rail'},
        landmark('outside', '市外輕軌', BANQIAO)
        | {'osm_type': 'node', 'osm_id': 3, 'station': 'light_rail'},
    ]
    (tmp_path / 'osm-stations.json').write_text(
        json.dumps({'stations': stations}), encoding='utf-8'
    )
    for file, content in [
        ('addresses.json.gz', {'streets': streets}),
        ('osm-places.json.gz', osm_places),
    ]:
        with gzip.open(tmp_path / file, 'wt', encoding='utf-8') as target:
            json.dump(content, target)
    with TestClient(create_app(tmp_path / 'test.sqlite3', ADMIN, tmp_path)) as client:
        yield client


def lookup(client, headers, query):
    response = client.post(LOOKUP, headers=headers, json={'query': query})
    assert response.status_code == 200, response.text
    assert response.headers['cache-control'] == 'no-store'
    return response.json()


@pytest.mark.parametrize(
    ('query', 'district', 'text'),
    [
        ('　台北市 大安區 測試路２段１２巷３弄１０８號　', '大安區', f'{STREET}108號'),
        ('臺北市台北車站', None, '臺北車站'),
        ('松山區測試路二段', '松山區', '測試路二段'),
        ('測試路二段一百零六號', None, '測試路二段一百零六號'),
    ],
)
def test_normalize_query(query, district, text):
    assert normalize_query(query) == (district, text)


@pytest.mark.parametrize('floor', ['', '５樓', '五樓', '5F', '樓之２', '四樓之３'])
def test_exact_address_drops_floor_but_keeps_subnumber(places_client, floor):
    result = lookup(
        places_client,
        account(places_client),
        f'台北市 大安區 測試路２段１２巷３弄１０８之２號{floor}',
    )
    assert result['items'] == [
        {
            'label': f'{STREET}108之2號',
            'match': 'exact',
            'kind': 'address',
            'district': '大安區',
            'village': '群賢里',
            'lat': DAAN[0],
            'lon': DAAN[1],
        }
    ]
    assert result['attribution']['address']['agency'] == '臺北市政府民政局'
    assert result['attribution']['osm']['license'] == 'ODbL 1.0'


def test_nearest_numbers_respect_requested_street_and_district(places_client):
    headers = account(places_client)
    exact = lookup(places_client, headers, f'{STREET}106號')['items']
    assert [(item['match'], item['district'], item['village']) for item in exact] == [
        ('exact', '松山區', None),
    ]
    nearest = lookup(places_client, headers, f'大安區{STREET}106號')['items']
    assert len(nearest) == 3
    assert all(
        item['match'] == 'nearest_number' and item['district'] == '大安區' for item in nearest
    )
    assert [item['label'] for item in nearest] == [
        f'找不到 106 號；最接近：{STREET}{number}號' for number in ['105', '108', '108之2']
    ]
    for query in [f'{STREET}一百零六號', '測試路二段12巷5弄106號']:
        result = lookup(places_client, headers, query)
        assert result['items'] == [] and result['hint']


def test_landmarks_rank_by_match_name_length_and_id_inside_taipei(places_client):
    headers = account(places_client)
    items = lookup(places_client, headers, '查詢地標')['items']
    assert len(items) == 8
    assert all(item['kind'] == 'landmark' and item['match'] == 'name' for item in items)
    assert [item['label'] for item in items[:5]] == [
        '查詢地標',
        '查詢地標',
        '查詢地標館',
        '查詢地標文化館',
        '新查詢地標',
    ]
    assert [item['lat'] for item in items[:2]] == [DAAN[0], DAAN[0] + 0.0001]
    district_items = lookup(places_client, headers, '台北市松山區 查詢地標')['items']
    assert [(item['label'], item['district']) for item in district_items] == [
        ('查詢地標館', '松山區')
    ]
    assert lookup(places_client, headers, '市外測試地標')['items'] == []


def test_lookup_is_post_only_and_requires_an_account(places_client):
    guest = {'Authorization': 'Bearer ' + places_client.post('/api/guest').json()['token']}
    assert places_client.post(LOOKUP, json={'query': '查詢地標'}).status_code == 401
    assert places_client.post(LOOKUP, headers=guest, json={'query': '查詢地標'}).status_code == 401
    assert places_client.get(LOOKUP, headers=account(places_client)).status_code == 405


def test_landmarks_keep_catalog_over_nearby_osm_and_keep_distant_namesakes(places_client):
    items = lookup(places_client, account(places_client), '台北示範公園')['items']
    assert len(items) == 2
    assert {(item['lat'], item['lon']): (item['district'], item['village']) for item in items} == {
        DAAN: ('大安區', '群賢里'),
        SONGSHAN: ('松山區', '龍田里'),
    }


@pytest.mark.parametrize('query', ['科技大樓', '捷運科技大樓站', 'mRt 科技大樓站', '科技大樓站'])
def test_station_exact_match_precedes_other_landmarks(places_client, query):
    items = lookup(places_client, account(places_client), query)['items']
    assert items[0]['label'] == '捷運科技大樓站'
    assert items[0]['kind'] == 'landmark'
    if query == '科技大樓':
        assert items[1]['label'] == '科技大樓'


def test_light_rail_names_and_taipei_district_filter(places_client):
    headers = account(places_client)
    items = lookup(places_client, headers, '臺北市 松山區 輕軌測試輕軌站')['items']
    assert [item['label'] for item in items] == ['輕軌測試輕軌站']
    assert lookup(places_client, headers, '大安區輕軌測試輕軌站')['items'] == []
    assert lookup(places_client, headers, '輕軌市外輕軌站')['items'] == []


def test_older_snapshot_without_stations_still_supports_landmarks(places_client):
    directory = places_client.app.state.public_repository.directory
    (directory / 'osm-stations.json').unlink()
    items = lookup(places_client, account(places_client), '科技大樓')['items']
    assert [item['label'] for item in items] == ['科技大樓']


@pytest.mark.parametrize('query', ['', 'x' * 81, ' ' * 80 + 'x', 91])
def test_lookup_validates_query(places_client, query):
    response = places_client.post(LOOKUP, headers=account(places_client), json={'query': query})
    assert response.status_code == 422


def test_rate_limit_is_per_account_across_sessions(places_client):
    headers = account(places_client)
    for _ in range(30):
        lookup(places_client, headers, '查詢地標')
    login = places_client.post(
        '/api/auth/login', json={'username': 'tester', 'password': 'test-password-12345'}
    )
    assert login.status_code == 200
    new_headers = {'Authorization': 'Bearer ' + login.json()['token']}
    response = places_client.post(LOOKUP, headers=new_headers, json={'query': '查詢地標'})
    assert response.status_code == 429
    lookup(places_client, account(places_client, name='other'), '查詢地標')


def test_lookup_does_not_store_or_log_query(places_client, caplog):
    headers = account(places_client)
    db = places_client.app.state.db
    with closing(db.connect()) as conn:
        before = set(conn.iterdump())
    query = '不留存測試 sentinel-9fa850'
    assert lookup(places_client, headers, query)['items'] == []
    with closing(db.connect()) as conn:
        after = set(conn.iterdump())
    [added] = after - before
    assert added.startswith('INSERT INTO "rate_limits" VALUES(\'card-places:')
    assert before <= after
    assert all(query not in line for line in after)
    assert query not in caplog.text
