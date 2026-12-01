import gzip
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from threading import Event
from types import SimpleNamespace

import pytest
from conftest import ADMIN
from fastapi.testclient import TestClient

from app import v1_navigation
from app.cli import main as cli_main
from app.cli import prune
from app.db import Database
from app.main import create_app
from app.models import Needs
from app.osm_graph import WalkingGraph
from app.v1_navigation import _maneuver

START = '2027-01-11T01:30:00Z'
END = '2027-01-11T05:00:00Z'
TIMESTAMP = '2026-07-15T15:22:01Z'
CATALOG_VERSION = 'test-catalog-2027'


class TestVerifier:
    __test__ = False

    def verify(self, token):
        return {'sub': token}


def site(shelter_id, name, lat, lon, **overrides):
    return {
        'id': shelter_id,
        'name': name,
        'district': '大安區',
        'kind': 'shelter',
        'earthquake': True,
        'status': 'unknown',
        'indoor': True,
        'outdoor': False,
        'entrance_verified': False,
        'lat': lat,
        'lon': lon,
        **overrides,
    }


@pytest.fixture
def snapshots(tmp_path):
    directory = tmp_path / 'public'
    directory.mkdir()
    catalog = [
        site('park-a', '演練公園', 25.0426, 121.5348, kind='park', indoor=False, outdoor=True),
        site('shelter-b', '演練場所 B', 25.0422, 121.5354, outdoor=True),
        site('refuge-c', '演練空曠處 C', 25.0426, 121.5354, indoor=False, outdoor=True),
        site('closed', '停用場所', 25.0422, 121.5354, status='closed'),
        site('unmapped', '座標未知場所', None, None),
        site('unclassified', '用途未知場所', 25.0422, 121.5354, indoor=False),
        site('ineligible', '非震災場所', 25.0422, 121.5354, earthquake=False),
        site('outside-selection', '其他行政區場所', 25.0422, 121.5354, district='中山區'),
        site('detached', '未接路網場所', 25.12, 121.52, district='北投區'),
    ]
    (directory / 'catalog.json').write_text(json.dumps(catalog), encoding='utf-8')
    (directory / 'sources.json').write_text(
        json.dumps({'version': CATALOG_VERSION}), encoding='utf-8'
    )
    with gzip.open(directory / 'walking-graph.json.gz', 'wt', encoding='utf-8') as graph:
        json.dump(
            {
                'timestamp': TIMESTAMP,
                'nodes': [
                    {'id': 'park', 'lat': 25.0426, 'lon': 121.5348},
                    {'id': 'shelter', 'lat': 25.0422, 'lon': 121.5354},
                    {'id': 'refuge', 'lat': 25.0426, 'lon': 121.5354},
                ],
                'edges': [
                    {
                        'id': 'a',
                        'a': 'shelter',
                        'b': 'refuge',
                        'length': 45,
                        'name': '演練步道',
                        'stairs': False,
                    },
                    {
                        'id': 'b',
                        'a': 'refuge',
                        'b': 'park',
                        'length': 60,
                        'name': '演練公園道',
                        'stairs': True,
                    },
                ],
            },
            graph,
        )
    return directory


@pytest.fixture
def clock():
    now = [datetime.fromisoformat(START).timestamp()]
    return now


@pytest.fixture
def nav(tmp_path, snapshots, clock, monkeypatch):
    monkeypatch.setenv('SHELTER_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('SHELTER_PUBLIC_DATA_DIR', str(snapshots))
    path = tmp_path / 'shelter.sqlite3'
    app = create_app(path, ADMIN, snapshots, google_verifier=TestVerifier(), clock=lambda: clock[0])
    with TestClient(app) as api:
        yield api, Database(path)


def sign_in(api, name='測試會員'):
    response = api.post(
        '/api/v1/auth/google', json={'id_token': name, 'device_id': str(uuid.uuid4())}
    )
    assert response.status_code == 200, response.text
    return {'Authorization': 'Bearer ' + response.json()['access_token']}


def drill_args(*places, start=START, end=END):
    return [
        'v1-drill-event',
        '--title',
        '臺北市避難演練',
        '--starts-at',
        start,
        '--ends-at',
        end,
        *places,
    ]


def make_drill(capsys, *places):
    assert cli_main(drill_args(*places)) == 0
    return json.loads(capsys.readouterr().out)


def test_active_event_requires_login_and_reports_when_empty(nav):
    api, _ = nav
    denied = api.get('/api/v1/events/active')
    assert denied.status_code == 401 and denied.json()['code'] == 'AUTH_REQUIRED'
    empty = api.get('/api/v1/events/active', headers=sign_in(api))
    assert empty.status_code == 404 and empty.json()['code'] == 'NO_ACTIVE_EVENT'


def test_active_event_contract_and_time_boundaries(nav, clock, capsys):
    api, _ = nav
    created = make_drill(capsys, '--district', '大安區')
    headers = sign_in(api)
    expected = {
        'event_id': created['event_id'],
        'mode': 'drill',
        'title': '臺北市避難演練',
        'starts_at': START,
        'ends_at': END,
        'graph_version': f'osm-{TIMESTAMP}',
        'catalog_version': CATALOG_VERSION,
        'routing_revision': 0,
        'earthquake_id': None,
        'notice': '演練中。路線與場所狀態為演練資料，不代表現場狀況。',
        'policy': {
            'crowd_level_5_threshold': 3,
            'crowd_window_seconds': 900,
            'rating_window_seconds': 1800,
            'route_lifetime_seconds': 3600,
            'congestion_ttl_seconds': 1800,
            'congestion_multiplier': 2,
            'route_poll_seconds': 15,
            'road_congestion_high_multiplier': 2.5,
            'road_congestion_reporter_threshold': 2,
            'road_congestion_level_threshold': 4,
            'arrival_radius_m': 75,
            'departure_radius_m': 120,
            'gps_max_accuracy_m': 30,
            'gps_max_age_seconds': 60,
            'gps_min_sample_gap_seconds': 5,
        },
    }
    uuid.UUID(created['event_id'])
    assert created == expected
    clock[0] -= 1
    assert api.get('/api/v1/events/active', headers=headers).status_code == 404
    clock[0] += 1
    active = api.get('/api/v1/events/active', headers=headers)
    assert active.status_code == 200
    assert active.json() == expected
    # Sign in again before the end to avoid testing the access-token timeout here.
    clock[0] = datetime.fromisoformat(END).timestamp() - 1
    headers = sign_in(api)
    assert api.get('/api/v1/events/active', headers=headers).status_code == 200
    clock[0] += 1
    assert api.get('/api/v1/events/active', headers=headers).status_code == 404


def test_drill_cli_rejects_overlap_but_allows_an_adjacent_event(nav, capsys):
    make_drill(capsys, '--shelter-id', 'shelter-b')
    assert cli_main(drill_args('--shelter-id', 'shelter-b')) == 1
    assert '重疊' in capsys.readouterr().err
    assert (
        cli_main(drill_args('--shelter-id', 'shelter-b', start=END, end='2027-01-11T05:01:00Z'))
        == 0
    )


def test_drill_cli_rejects_invalid_explicit_sites_atomically(nav, capsys):
    _, db = nav
    requested = ('shelter-b', 'closed', 'unmapped', 'unclassified', 'ineligible', 'missing')
    places = [part for shelter_id in requested for part in ('--shelter-id', shelter_id)]
    assert cli_main(drill_args(*places)) == 1
    error = capsys.readouterr().err
    for reason in ('名冊列為停用', '名冊缺少座標', '室內或室外', '震災適用', '名冊無此場所'):
        assert reason in error
    with closing(db.connect()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_drill_events').fetchone()[0] == 0


def test_drill_cli_selects_only_eligible_sites_from_each_requested_district(nav, capsys):
    _, db = nav
    created = make_drill(capsys, '--district', '大安區', '--district', '中山區')
    with closing(db.connect()) as conn:
        rows = conn.execute(
            'SELECT shelter_id FROM v1_drill_shelters WHERE event_id=?', (created['event_id'],)
        )
        assert {row['shelter_id'] for row in rows} == {
            'park-a',
            'shelter-b',
            'refuge-c',
            'outside-selection',
        }


def test_shelters_requires_login_and_an_active_event(nav, clock, capsys):
    api, _ = nav
    created = make_drill(capsys, '--district', '大安區')
    params = {'event_id': created['event_id']}
    denied = api.get('/api/v1/shelters', params=params)
    assert denied.status_code == 401 and denied.json()['code'] == 'AUTH_REQUIRED'
    headers = sign_in(api)
    unknown = api.get('/api/v1/shelters', params={'event_id': str(uuid.uuid4())}, headers=headers)
    assert unknown.status_code == 404 and unknown.json()['code'] == 'NOT_FOUND'
    clock[0] -= 1
    future = api.get('/api/v1/shelters', params=params, headers=headers)
    assert future.status_code == 409 and future.json()['code'] == 'EVENT_NOT_ACTIVE'
    clock[0] = datetime.fromisoformat(END).timestamp()
    ended = api.get('/api/v1/shelters', params=params, headers=sign_in(api))
    assert ended.status_code == 409 and ended.json()['code'] == 'EVENT_NOT_ACTIVE'


def test_shelter_schema_categories_and_unknown_entrances(nav, capsys):
    api, db = nav
    created = make_drill(capsys, '--district', '大安區', '--district', '北投區')
    event_id = created['event_id']
    response = api.get('/api/v1/shelters', params={'event_id': event_id}, headers=sign_in(api))
    assert response.status_code == 200
    page = response.json()
    with closing(db.connect()) as conn:
        row = conn.execute('SELECT created_at FROM v1_drill_events WHERE event_id=?', (event_id,))
        configured_at = datetime.fromtimestamp(row.fetchone()[0], UTC).strftime(
            '%Y-%m-%dT%H:%M:%SZ'
        )
    assert page.keys() == {'items', 'next_cursor', 'routing_revision'}
    assert page['next_cursor'] is None and page['routing_revision'] == 0
    items = {item['shelter_id']: item for item in page['items']}
    assert items['park-a'] == {
        'shelter_id': 'park-a',
        'name': '演練公園',
        'district': '大安區',
        'kind': 'refuge',
        'location': {'lat': 25.0426, 'lon': 121.5348},
        'operational_status': 'open',
        'status_source': 'drill',
        'crowd_status': 'unknown',
        'navigation_enabled': True,
        'navigation_disabled_reason': None,
        'entrance_step_free': 'unknown',
        'entrance': None,
        'status_updated_at': configured_at,
        'opening': None,
    }
    assert {key: item['kind'] for key, item in items.items()} == {
        'park-a': 'refuge',
        'refuge-c': 'refuge',
        'shelter-b': 'shelter',
        'detached': 'shelter',
    }
    assert items['detached']['navigation_enabled'] is False
    assert items['detached']['navigation_disabled_reason'] == 'unmapped'


def test_shelters_cursor_paginates_and_binds_filters(nav, capsys):
    api, _ = nav
    created = make_drill(capsys, '--district', '大安區', '--district', '北投區')
    params = {'event_id': created['event_id'], 'district': '大安區', 'limit': 2}
    headers = sign_in(api)
    response = api.get('/api/v1/shelters', params=params, headers=headers)
    assert response.status_code == 200
    page = response.json()
    assert [item['shelter_id'] for item in page['items']] == ['park-a', 'refuge-c']
    assert page['next_cursor']
    params['cursor'] = page['next_cursor']
    next_page = api.get('/api/v1/shelters', params=params, headers=headers).json()
    assert [item['shelter_id'] for item in next_page['items']] == ['shelter-b']
    assert next_page['next_cursor'] is None
    for changes in ({'district': '北投區'}, {'cursor': ''}):
        invalid = api.get('/api/v1/shelters', params={**params, **changes}, headers=headers)
        assert invalid.status_code == 400 and invalid.json()['code'] == 'BAD_REQUEST'


def test_shelters_rejects_a_different_snapshot_version(nav, snapshots, capsys):
    api, _ = nav
    created = make_drill(capsys, '--district', '大安區')
    (snapshots / 'sources.json').write_text(
        json.dumps({'version': 'new-catalog'}), encoding='utf-8'
    )
    headers = sign_in(api)
    response = api.get(
        '/api/v1/shelters', params={'event_id': created['event_id']}, headers=headers
    )
    assert response.status_code == 503
    assert response.json()['code'] == 'SERVICE_UNAVAILABLE'
    assert response.json()['details'] == {
        'event': {'graph_version': created['graph_version'], 'catalog_version': CATALOG_VERSION},
        'loaded': {'graph_version': created['graph_version'], 'catalog_version': 'new-catalog'},
    }
    assert api.get('/api/v1/events/active', headers=headers).json() == created


ROUTE_ORIGIN = {'lat': 25.04219, 'lon': 121.53541}


def post_route(api, headers, event_id, *, key=None, **fields):
    headers = {**headers, 'Idempotency-Key': str(uuid.uuid4()) if key is None else key}
    return api.post(
        '/api/v1/routes',
        json={'event_id': event_id, 'origin': ROUTE_ORIGIN, **fields},
        headers=headers,
    )


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()['code'] == code
    assert response.json()['request_id'] == response.headers['X-Request-ID']


def test_create_route_schema_and_only_snapped_origin_is_stored(nav, clock, capsys):
    api, db = nav
    event = make_drill(capsys, '--shelter-id', 'park-a')
    clock[0] = datetime.fromisoformat(END).timestamp() - 1800
    response = post_route(api, sign_in(api), event['event_id'])
    assert response.status_code == 201, response.text
    route = response.json()
    uuid.UUID(route['route_id'])
    assert route == {
        'route_id': route['route_id'],
        'event_id': event['event_id'],
        'shelter_id': 'park-a',
        'shelter_name': '演練公園',
        'graph_version': f'osm-{TIMESTAMP}',
        'routing_revision': 0,
        'status': 'active',
        'reroute_reason': None,
        'check_in_id': None,
        'distance_m': 105,
        'duration_seconds': 88,
        'geometry': {
            'type': 'LineString',
            'coordinates': [[121.5354, 25.0422], [121.5354, 25.0426], [121.5348, 25.0426]],
        },
        'steps': [
            {
                'name': '演練步道',
                'start': {'lat': 25.0422, 'lon': 121.5354},
                'maneuver': 'depart',
                'distance_m': 45,
                'edge_ids': ['a'],
                'has_stairs': False,
            },
            {
                'name': '演練公園道',
                'start': {'lat': 25.0426, 'lon': 121.5354},
                'maneuver': 'turn_left',
                'distance_m': 60,
                'edge_ids': ['b'],
                'has_stairs': True,
            },
        ],
        'warnings': [
            '場所座標不是入口，導航終點為附近路網節點。',
            '路線已避開管理員確認的封閉路段；路況來自使用者回報，未經官方查證。',
        ],
        'attribution': '© OpenStreetMap contributors · ODbL 1.0',
        'created_at': '2027-01-11T04:30:00Z',
        'valid_until': END,
    }
    with closing(db.connect()) as conn:
        saved = conn.execute('SELECT payload FROM v1_routes').fetchone()[0]
        replay = conn.execute('SELECT body FROM idempotency_keys').fetchone()[0]
    for coordinate in ROUTE_ORIGIN.values():
        assert str(coordinate) not in saved
        assert str(coordinate) not in replay


def test_create_route_picks_nearest_and_breaks_distance_ties_by_shelter_id(nav, capsys):
    api, _ = nav
    event = make_drill(capsys, '--shelter-id', 'park-a', '--shelter-id', 'refuge-c')
    headers = sign_in(api)
    route = post_route(api, headers, event['event_id']).json()
    assert route['shelter_id'] == 'refuge-c'
    assert route['duration_seconds'] == 38
    assert route['valid_until'] == '2027-01-11T02:30:00Z'
    route = post_route(api, headers, event['event_id'], destination_shelter_id='park-a').json()
    assert route['shelter_id'] == 'park-a'

    with closing(nav[1].connect()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_routes').fetchone()[0] == 2


def test_create_route_breaks_an_equal_distance_tie_by_shelter_id(nav, capsys):
    api, _ = nav
    event = make_drill(capsys, '--shelter-id', 'shelter-b', '--shelter-id', 'outside-selection')
    route = post_route(api, sign_in(api), event['event_id']).json()
    assert route['distance_m'] == 0
    assert route['shelter_id'] == 'outside-selection'


@pytest.fixture
def graph_with_equal_targets():
    nodes = [
        {'id': 'origin', 'lat': 25.0422, 'lon': 121.5354},
        {'id': 'a-node', 'lat': 25.0423, 'lon': 121.5354},
        {'id': 'z-node', 'lat': 25.0422, 'lon': 121.5355},
        {'id': 'far', 'lat': 25.043, 'lon': 121.5354},
        {'id': 'detached', 'lat': 25.044, 'lon': 121.5354},
    ]
    edges = [
        {
            'id': target,
            'a': source,
            'b': target,
            'length': distance,
            'name': '演練步道',
            'stairs': False,
        }
        for source, target, distance in (
            ('origin', 'a-node', 12),
            ('origin', 'z-node', 12),
            ('a-node', 'far', 80),
        )
    ]
    return WalkingGraph({'nodes': nodes, 'edges': edges})


def test_dijkstra_stops_after_nearest_targets_even_with_disconnected_destination(
    graph_with_equal_targets,
):
    graph = graph_with_equal_targets
    targets = {'a-node', 'z-node', 'far', 'detached'}
    closest, paths = graph.dijkstra('origin', Needs(), targets=targets, stop_at_first_target=True)
    full, _ = graph.dijkstra('origin', Needs(), targets=targets)
    assert closest == {'origin': 0, 'a-node': 12, 'z-node': 12}
    assert set(paths) == {'a-node', 'z-node'}
    assert full == {**closest, 'far': 92}


def test_nearest_route_tie_between_distinct_graph_nodes_uses_shelter_id(graph_with_equal_targets):
    repository = SimpleNamespace(
        graph=graph_with_equal_targets, snaps=lambda place: [(0, place['node'])]
    )
    sites = [
        {'id': 'shelter-z', 'node': 'a-node', 'name': '甲'},
        {'id': 'shelter-a', 'node': 'z-node', 'name': '乙'},
        {'id': 'detached', 'node': 'detached', 'name': '丙'},
    ]
    result, _ = v1_navigation._compute_route(
        repository, v1_navigation.Coordinates(**ROUTE_ORIGIN), sites
    )
    assert result['id'] == 'shelter-a'


def test_create_route_access_input_and_destination_errors(nav, capsys):
    api, _ = nav
    event_id = make_drill(capsys, '--shelter-id', 'park-a', '--shelter-id', 'detached')['event_id']
    assert_error(post_route(api, {}, event_id), 401, 'AUTH_REQUIRED')
    headers = sign_in(api)
    assert_error(
        api.post(
            '/api/v1/routes', headers=headers, json={'event_id': event_id, 'origin': ROUTE_ORIGIN}
        ),
        422,
        'VALIDATION_ERROR',
    )
    assert_error(post_route(api, headers, str(uuid.uuid4())), 404, 'NOT_FOUND')
    assert_error(
        post_route(api, headers, event_id, destination_shelter_id=None), 422, 'VALIDATION_ERROR'
    )
    assert_error(
        post_route(api, headers, event_id, destination_shelter_id='closed'), 404, 'NOT_FOUND'
    )
    response = post_route(api, headers, event_id, destination_shelter_id='detached')
    assert_error(response, 409, 'DESTINATION_UNAVAILABLE')
    assert response.json()['details'] == {'reason': 'unmapped'}
    assert_error(
        post_route(api, headers, event_id, origin={'lat': 25.0143, 'lon': 121.4672}),
        422,
        'OUTSIDE_TAIPEI',
    )
    assert_error(
        post_route(api, headers, event_id, origin={'lat': 25.0340, 'lon': 121.5645}),
        409,
        'NO_ROUTE',
    )


def test_create_route_requires_current_event_and_its_snapshot(nav, clock, snapshots, capsys):
    api, _ = nav
    event_id = make_drill(capsys, '--shelter-id', 'park-a')['event_id']
    headers = sign_in(api)
    clock[0] -= 1
    assert_error(post_route(api, headers, event_id), 409, 'EVENT_NOT_ACTIVE')
    clock[0] += 1
    (snapshots / 'sources.json').write_text(
        json.dumps({'version': 'changed-catalog'}), encoding='utf-8'
    )
    response = post_route(api, headers, event_id)
    assert_error(response, 503, 'SERVICE_UNAVAILABLE')
    assert response.json()['details']['loaded']['catalog_version'] == 'changed-catalog'


def test_route_idempotency_replays_original_and_rejects_changed_body(nav, capsys):
    api, db = nav
    event = make_drill(capsys, '--district', '大安區')
    key = str(uuid.uuid4())
    headers = sign_in(api)
    original = post_route(api, headers, event['event_id'], key=key)
    replay = post_route(api, headers, event['event_id'], key=key)
    assert original.status_code == replay.status_code == 201
    assert original.json() == replay.json()
    conflict = post_route(api, headers, event['event_id'], key=key, destination_shelter_id='park-a')
    assert_error(conflict, 409, 'IDEMPOTENCY_KEY_REUSED')
    with closing(db.connect()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_routes').fetchone()[0] == 1


def test_route_idempotency_replays_after_event_ends(nav, clock, capsys):
    api, _ = nav
    event_id = make_drill(capsys, '--district', '大安區')['event_id']
    key = str(uuid.uuid4())
    original = post_route(api, sign_in(api), event_id, key=key)
    clock[0] = datetime.fromisoformat(END).timestamp()
    headers = sign_in(api)
    replay = post_route(api, headers, event_id, key=key)
    assert original.status_code == replay.status_code == 201
    assert original.json() == replay.json()
    conflict = post_route(api, headers, event_id, key=key, destination_shelter_id='park-a')
    assert_error(conflict, 409, 'IDEMPOTENCY_KEY_REUSED')


def test_route_calculation_leaves_sqlite_available_for_writes(nav, capsys, monkeypatch):
    api, db = nav
    event_id = make_drill(capsys, '--district', '大安區')['event_id']
    headers = sign_in(api)
    entered, resume = Event(), Event()
    compute = v1_navigation._compute_route

    def pause_calculation(*args):
        entered.set()
        assert resume.wait(timeout=10), '未收到繼續算路訊號'
        return compute(*args)

    def write_to_database():
        with db.transaction() as conn:
            conn.execute("INSERT INTO meta (key, value) VALUES ('write-during-routing','ok')")

    monkeypatch.setattr(v1_navigation, '_compute_route', pause_calculation)
    with ThreadPoolExecutor(max_workers=2) as pool:
        route = pool.submit(post_route, api, headers, event_id)
        try:
            assert entered.wait(timeout=5)
            pool.submit(write_to_database).result(timeout=5)
        finally:
            resume.set()
        assert route.result(timeout=5).status_code == 201


def test_route_store_rejects_revision_changed_during_calculation(nav, capsys, monkeypatch):
    api, db = nav
    event_id = make_drill(capsys, '--district', '大安區')['event_id']
    compute = v1_navigation._compute_route

    def change_revision(*args):
        route = compute(*args)
        with db.transaction() as conn:
            conn.execute(
                'UPDATE v1_drill_events SET routing_revision=1 WHERE event_id=?', (event_id,)
            )
        return route

    monkeypatch.setattr(v1_navigation, '_compute_route', change_revision)
    response = post_route(api, sign_in(api), event_id)
    assert_error(response, 409, 'ROUTING_STATE_CHANGED')
    with closing(db.connect()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_routes').fetchone()[0] == 0


def test_route_recalculation_failure_keeps_old_route_and_success_replaces_it(nav, capsys):
    api, db = nav
    event_id = make_drill(capsys, '--district', '大安區')['event_id']
    headers = sign_in(api)
    old = post_route(api, headers, event_id).json()
    previous_id = old['route_id']
    failed = post_route(
        api, headers, event_id, previous_route_id=previous_id, destination_shelter_id='missing'
    )
    assert_error(failed, 404, 'NOT_FOUND')
    other = post_route(api, sign_in(api, '另一位會員'), event_id, previous_route_id=previous_id)
    assert_error(other, 404, 'NOT_FOUND')
    with closing(db.connect()) as conn:
        assert conn.execute('SELECT status FROM v1_routes').fetchone()[0] == 'active'
    new = post_route(api, headers, event_id, previous_route_id=previous_id)
    assert new.status_code == 201
    assert new.json()['route_id'] != previous_id
    assert_error(
        post_route(api, headers, event_id, previous_route_id=previous_id), 409, 'ROUTE_NOT_ACTIVE'
    )


def test_only_one_concurrent_recalculation_replaces_the_route(nav, capsys):
    api, db = nav
    event_id = make_drill(capsys, '--district', '大安區')['event_id']
    headers = sign_in(api)
    previous_id = post_route(api, headers, event_id).json()['route_id']

    def recalculate():
        return post_route(api, headers, event_id, previous_route_id=previous_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(recalculate)
        second = pool.submit(recalculate)
        responses = sorted(
            [first.result(), second.result()], key=lambda response: response.status_code
        )
    assert responses[0].status_code == 201
    assert_error(responses[1], 409, 'ROUTE_NOT_ACTIVE')
    with closing(db.connect()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_routes').fetchone()[0] == 2


def test_get_route_requires_login_and_only_returns_the_owners_route(nav, capsys):
    api, _ = nav
    event_id = make_drill(capsys, '--district', '大安區')['event_id']
    owner = sign_in(api)
    route = post_route(api, owner, event_id).json()
    path = f'/api/v1/routes/{route["route_id"]}'
    assert_error(api.get(path), 401, 'AUTH_REQUIRED')
    found = api.get(path, headers=owner)
    assert found.status_code == 200
    assert found.json() == route
    other = api.get(path, headers=sign_in(api, '另一位會員'))
    missing = api.get(f'/api/v1/routes/{uuid.uuid4()}', headers=owner)
    for response in (other, missing):
        assert_error(response, 404, 'NOT_FOUND')
        assert response.json()['message'] == '找不到路線。'
        assert 'details' not in response.json()


def test_get_route_displays_expiry_and_preserves_terminal_states(nav, clock, capsys):
    api, db = nav
    event_id = make_drill(capsys, '--district', '大安區')['event_id']
    owner = sign_in(api)
    old = post_route(api, owner, event_id).json()
    new = post_route(api, owner, event_id, previous_route_id=old['route_id']).json()
    completed = post_route(api, owner, event_id).json()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE v1_routes SET status='completed' WHERE route_id=?", (completed['route_id'],)
        )

    new_path = f'/api/v1/routes/{new["route_id"]}'
    clock[0] = datetime.fromisoformat(new['valid_until']).timestamp() - 1
    owner = sign_in(api)
    assert api.get(new_path, headers=owner).json() == new
    clock[0] += 1
    assert api.get(new_path, headers=owner).json() == {**new, 'status': 'expired'}

    # The event has ended and the retention cutoff has passed, but prune has not run.
    clock[0] = datetime.fromisoformat(END).timestamp() + 86400 + 1
    owner = sign_in(api)
    for route, status in ((old, 'superseded'), (new, 'expired'), (completed, 'completed')):
        response = api.get(f'/api/v1/routes/{route["route_id"]}', headers=owner)
        assert response.status_code == 200
        assert response.json() == {**route, 'status': status}


def test_prune_route_retention_and_replay_cleanup(nav, clock, capsys):
    api, db = nav
    ended = make_drill(capsys, '--district', '大安區')
    headers = sign_in(api)
    original = post_route(api, headers, ended['event_id']).json()
    later_args = drill_args(
        '--district', '大安區', start='2027-01-12T04:00:00Z', end='2027-01-12T06:00:00Z'
    )
    assert cli_main(later_args) == 0
    later = json.loads(capsys.readouterr().out)
    cutoff = datetime.fromisoformat(END).timestamp() + 86400
    clock[0] = cutoff - 1
    headers = sign_in(api)
    later_key = str(uuid.uuid4())
    active = post_route(api, headers, later['event_id'], key=later_key).json()

    with db.transaction() as conn:
        rows = (
            ('late-route-replay', '/api/v1/routes', cutoff + 60),
            ('expired-unrelated', '/api/v1/example', cutoff),
            ('live-unrelated', '/api/v1/example', cutoff + 60),
        )
        conn.executemany(
            'INSERT INTO idempotency_keys '
            '(scope, method, path, key, request_hash, state, status_code, body, created_at, expires_at) '
            "VALUES ('test','POST',?,?,'test','done',201,?,0,?)",
            (
                (path, key, json.dumps({'route_id': original['route_id']}), expiry)
                for key, path, expiry in rows
            ),
        )

    old_path = f'/api/v1/routes/{original["route_id"]}'
    prune(db, now=clock[0])
    before = api.get(old_path, headers=headers)
    assert before.status_code == 200
    assert before.json() == {**original, 'status': 'expired'}
    with closing(db.connect()) as conn:
        before_rows = {
            row['route_id']: dict(row) for row in conn.execute('SELECT * FROM v1_routes')
        }
        assert {row['key'] for row in conn.execute('SELECT key FROM idempotency_keys')} == {
            'late-route-replay',
            'expired-unrelated',
            'live-unrelated',
            later_key,
        }

    clock[0] = cutoff
    prune(db, now=clock[0])
    removed = api.get(old_path, headers=headers)
    assert_error(removed, 404, 'NOT_FOUND')
    assert removed.json()['message'] == '這條路線的詳細內容已依保存期限刪除'
    assert removed.json()['details'] == {'reason': 'retention_expired'}
    prune(db, now=clock[0] + 1)
    other = api.get(old_path, headers=sign_in(api, '另一位會員'))
    assert_error(other, 404, 'NOT_FOUND')
    assert other.json()['message'] == '找不到路線。'
    assert 'details' not in other.json()
    kept = api.get(f'/api/v1/routes/{active["route_id"]}', headers=headers)
    assert kept.status_code == 200 and kept.json() == active
    with closing(db.connect()) as conn:
        after_rows = {row['route_id']: dict(row) for row in conn.execute('SELECT * FROM v1_routes')}
        assert after_rows == {
            **before_rows,
            original['route_id']: {**before_rows[original['route_id']], 'payload': None},
        }
        assert {row['key'] for row in conn.execute('SELECT key FROM idempotency_keys')} == {
            'live-unrelated',
            later_key,
        }


def test_prune_accepts_a_database_without_v1_tables(tmp_path):
    db = Database(tmp_path / 'legacy.sqlite3')
    assert prune(db, now=0) == {
        'deleted_inactive_allocations': 0,
        'redacted_reports': 0,
        'closed_edges_retained': True,
    }


@pytest.mark.parametrize(
    ('outgoing', 'maneuver'),
    [
        ([[0, 0], [0, 1]], 'continue'),
        ([[0, 0], [-1, 0]], 'turn_left'),
        ([[0, 0], [1, 0]], 'turn_right'),
        ([[0, 0], [0, -1]], 'u_turn'),
    ],
)
def test_maneuver_uses_last_incoming_and_first_outgoing_segments(outgoing, maneuver):
    assert _maneuver([[-1, -1], [0, -1], [0, 0]], [*outgoing, [1, 1]]) == maneuver
