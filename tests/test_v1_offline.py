import gzip
import hashlib
import json
from contextlib import closing

import pytest
from conftest import ADMIN
from fastapi.testclient import TestClient
from test_v1_navigation import TestVerifier, assert_error, sign_in, site

from app.api_v1 import parse_utc
from app.card import ATTRIBUTION, GUIDANCE, NOTICES
from app.main import create_app

CATALOG_VERSION = 'test-catalog-2027'
SNAPSHOT = '2027-01-02T08:00:00+08:00'
OFFLINE = '/api/v1/offline-bundle'
CARD = '/api/v1/evacuation-cards'
GRAPH_TIMESTAMP = '2026-07-15T15:22:01Z'
CARD_ORIGIN = {'lat': 25.04221, 'lon': 121.53541}
PARK = site('park-a', '公園', 25.0426, 121.5348, kind='park', outdoor=True, capacity=50)
SHELTER = site('shelter-b', '收容處所', 25.0422, 121.5354, address='臺北市測試路')


@pytest.fixture
def offline_clients(tmp_path):
    directory = tmp_path / 'public'
    directory.mkdir()
    catalog = [
        PARK,
        SHELTER,
        site('no-coords', '未定位場所', None, None),
        site('airraid', '防空場所', 25.0422, 121.5354, kind='airraid', earthquake=False),
        site('school', '測試學校', 25.0422, 121.5354, indoor=False, facility_type='學校'),
    ]
    (directory / 'catalog.json').write_text(json.dumps(catalog), encoding='utf-8')
    (directory / 'sources.json').write_text(
        json.dumps({'version': CATALOG_VERSION, 'snapshot_at': SNAPSHOT}), encoding='utf-8'
    )
    with gzip.open(directory / 'walking-graph.json.gz', 'wt', encoding='utf-8') as graph:
        json.dump(
            {
                'timestamp': GRAPH_TIMESTAMP,
                'nodes': [
                    {key: place[key] for key in ('id', 'lat', 'lon')} for place in (PARK, SHELTER)
                ],
                'edges': [{'id': 'walk', 'a': 'shelter-b', 'b': 'park-a', 'length': 120}],
            },
            graph,
        )

    def make_client(name):
        app = create_app(tmp_path / name, ADMIN, directory, google_verifier=TestVerifier())
        return TestClient(app)

    return make_client


def test_bundle_contract_registry_and_version(offline_clients):
    # 對照 OpenAPI v0.3 的 OfflineBundle 與 OfflineDestination 完整欄位。
    expected = {
        'catalog_version': CATALOG_VERSION,
        'destinations': [
            {
                'shelter_id': 'park-a',
                'name': '公園',
                'district': '大安區',
                'kind': 'refuge',
                'location': {'lat': 25.0426, 'lon': 121.5348},
                'address': None,
                'capacity': 50,
                'entrance': None,
            },
            {
                'shelter_id': 'shelter-b',
                'name': '收容處所',
                'district': '大安區',
                'kind': 'shelter',
                'location': {'lat': 25.0422, 'lon': 121.5354},
                'address': '臺北市測試路',
                'capacity': None,
                'entrance': None,
            },
        ],
        'guidance': GUIDANCE,
        'contacts': [{'label': '消防、救護', 'number': '119'}, {'label': '警察', 'number': '110'}],
        'notices': [*NOTICES.values(), '1 處名冊場所沒有座標未列入。'],
        'attribution': ATTRIBUTION,
    }
    content = json.dumps(expected, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    version = 'bundle-' + hashlib.sha256(content.encode('utf-8')).hexdigest()[:12]
    for filename in ('first.sqlite3', 'second.sqlite3'):
        with offline_clients(filename) as api:
            response = api.get(OFFLINE, headers=sign_in(api))
            assert response.status_code == 200, response.text
            assert response.json() == {
                'bundle_version': version,
                'generated_at': '2027-01-02T00:00:00Z',
                **expected,
            }
            assert response.headers['ETag'] == f'"{version}"'
            assert response.headers['Cache-Control'] == 'private, no-cache'


def test_bundle_etag_is_authenticated(offline_clients):
    with offline_clients('etag.sqlite3') as api:
        auth = sign_in(api)
        response = api.get(OFFLINE, headers=auth)
        etag = response.headers['ETag']
        assert_error(api.get(OFFLINE, headers={'If-None-Match': etag}), 401, 'AUTH_REQUIRED')
        cached = api.app.state.offline_bundle
        for validator in (etag, 'W/' + etag):
            response = api.get(OFFLINE, headers={**auth, 'If-None-Match': validator})
            assert response.status_code == 304
            assert response.content == b''
            assert response.headers['ETag'] == etag
            assert response.headers['Cache-Control'] == 'private, no-cache'
        response = api.get(OFFLINE, headers={**auth, 'If-None-Match': '"bundle-other"'})
        assert response.status_code == 200
        assert api.app.state.offline_bundle is cached
        with api.app.state.db.transaction() as conn:
            conn.execute("UPDATE v1_users SET status='disabled'")
        assert_error(
            api.get(OFFLINE, headers={**auth, 'If-None-Match': etag}), 403, 'ACCOUNT_DISABLED'
        )


def test_card_contract_and_privacy(offline_clients, caplog):
    caplog.set_level('DEBUG')
    with offline_clients('privacy.sqlite3') as api:
        auth = sign_in(api)
        db = api.app.state.db
        with closing(db.connect()) as conn:
            before = set(conn.iterdump())
        response = api.post(CARD, headers=auth, json={'location': CARD_ORIGIN})
        assert response.status_code == 200, response.text
        assert response.headers['Cache-Control'] == 'no-store'
        result = response.json()
        parse_utc(result['generated_at'])
        # 對照 OpenAPI v0.3 的 EvacuationCard 與 CardDestination 完整欄位。
        assert result == {
            'generated_at': result['generated_at'],
            'catalog_version': CATALOG_VERSION,
            'graph_version': 'osm-' + GRAPH_TIMESTAMP,
            'origin_snap_m': 2,
            'speed_mps': 1.2,
            'slow_speed_mps': 0.7,
            'refuge': [
                {
                    'shelter_id': 'park-a',
                    'name': '公園',
                    'district': '大安區',
                    'address': None,
                    'location': {'lat': 25.0426, 'lon': 121.5348},
                    'capacity': 50,
                    'distance_m': 122,
                    'minutes': 2,
                    'minutes_slow': 3,
                    'entrance_verified': False,
                }
            ],
            'shelter': [
                {
                    'shelter_id': 'shelter-b',
                    'name': '收容處所',
                    'district': '大安區',
                    'address': '臺北市測試路',
                    'location': {'lat': 25.0422, 'lon': 121.5354},
                    'capacity': None,
                    'distance_m': 2,
                    'minutes': 1,
                    'minutes_slow': 1,
                    'entrance_verified': False,
                }
            ],
        }
        with closing(db.connect()) as conn:
            changes = set(conn.iterdump()) - before
        assert len(changes) == 1
        assert next(iter(changes)).startswith('INSERT INTO "rate_limits" VALUES(\'v1-card:')
        for coordinate in map(str, CARD_ORIGIN.values()):
            assert coordinate not in response.text
            assert coordinate not in caplog.text
            assert all(coordinate not in row for row in changes)


def test_card_requires_active_session(offline_clients):
    with offline_clients('auth.sqlite3') as api:
        payload = {'location': CARD_ORIGIN}
        assert_error(api.post(CARD, json=payload), 401, 'AUTH_REQUIRED')
        auth = sign_in(api)
        with api.app.state.db.transaction() as conn:
            conn.execute("UPDATE v1_users SET status='disabled'")
        assert_error(api.post(CARD, headers=auth, json=payload), 403, 'ACCOUNT_DISABLED')


@pytest.mark.parametrize(
    ('payload', 'status', 'code'),
    [
        ({}, 422, 'VALIDATION_ERROR'),
        ({'location': {'lat': '25.04221', 'lon': 121.53541}}, 422, 'VALIDATION_ERROR'),
        ({'location': CARD_ORIGIN, 'title': '住家'}, 422, 'VALIDATION_ERROR'),
        ({'location': CARD_ORIGIN, '25.04221': 'extra'}, 422, 'VALIDATION_ERROR'),
        ({'location': {'lat': 25.0143, 'lon': 121.4672}}, 422, 'OUTSIDE_TAIPEI'),
        ({'location': {'lat': 25.0262, 'lon': 121.5434}}, 409, 'NO_ROUTE'),
    ],
)
def test_card_rejects_invalid_or_unsnappable_locations(offline_clients, payload, status, code):
    with offline_clients('invalid.sqlite3') as api:
        response = api.post(CARD, headers=sign_in(api), json=payload)
        assert_error(response, status, code)
        assert '25.04221' not in response.text
        for coordinate in payload.get('location', {}).values():
            assert str(coordinate) not in response.text


def test_card_rejects_empty_destination_sets(offline_clients, monkeypatch):
    with offline_clients('unreachable.sqlite3') as api:
        monkeypatch.setattr(api.app.state.public_repository, 'snaps', lambda site: [])
        response = api.post(CARD, headers=sign_in(api), json={'location': CARD_ORIGIN})
        assert_error(response, 409, 'NO_ROUTE')


def test_card_rate_limit_is_per_account(offline_clients):
    with offline_clients('rate.sqlite3') as api:
        member = sign_in(api, 'member')
        second = sign_in(api, 'second')
        for _ in range(20):
            response = api.post(CARD, headers=member, json={'location': CARD_ORIGIN})
            assert response.status_code == 200, response.text
        response = api.post(CARD, headers=member, json={'location': CARD_ORIGIN})
        assert_error(response, 429, 'RATE_LIMITED')
        response = api.post(CARD, headers=second, json={'location': CARD_ORIGIN})
        assert response.status_code == 200, response.text
