import gzip
import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
import test_v1_navigation as navigation
from test_v1_navigation import END, START, assert_error, make_drill, post_route, sign_in

from app import v1_road
from app.api_v1 import utc_iso
from app.cli import prune
from app.models import Needs
from app.v1_auth import grant_admin
from app.v1_navigation import POLICY, create_tables

nav = navigation.nav
clock = navigation.clock
base_snapshots = navigation.snapshots

PREFIX = '/api/v1'
REPORTS = PREFIX + '/road-reports'
NEARBY = PREFIX + '/road-segments/nearby'
ADMIN_REPORTS = PREFIX + '/admin/road-reports'
ORIGIN = {'lat': 25.0422, 'lon': 121.5354}
OUTSIDE = {'lat': 24.0, 'lon': 120.0}
OPENAPI = (Path(__file__).resolve().parents[1] / 'docs/api/anxing-openapi-v0.3.yaml').read_text(
    encoding='utf-8'
)


@pytest.fixture
def snapshots(base_snapshots):
    path = base_snapshots / 'walking-graph.json.gz'
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        graph = json.load(stream)
    graph['edges'].append(
        {
            'id': 'c',
            'a': 'shelter',
            'b': 'park',
            'length': 110,
            'name': 'footway',
            'highway': 'footway',
            'stairs': False,
            'geometry': [[121.5354, 25.0422], [121.5356, 25.0426], [121.5348, 25.0426]],
        }
    )
    with gzip.open(path, 'wt', encoding='utf-8') as stream:
        json.dump(graph, stream)
    return base_snapshots


@pytest.fixture
def road(nav, clock, capsys):
    api, db = nav
    event = make_drill(capsys, '--shelter-id', 'park-a', '--shelter-id', 'refuge-c')
    query = {key: event[key] for key in ('event_id', 'graph_version')}
    grant_admin(db, '審核員', clock=lambda: clock[0])
    return api, query, sign_in(api), sign_in(api, '第二位會員'), sign_in(api, '審核員')


def assert_schema_fields(body, name):
    # 依 OpenAPI 的 required 欄位檢查回應，維持 additionalProperties: false。
    match = re.search(rf'^    {name}:\n(.*?)(?=^    \w+:|\Z)', OPENAPI, re.M | re.S)
    assert match is not None, name
    schema = match[1]
    assert '      additionalProperties: false' in schema, name
    required = re.search(r'^      required:\n((?:      - \w+\n)+)', schema, re.M)
    assert required is not None, name
    assert set(body) == set(re.findall(r'- (\w+)', required[1])), name


def at(timestamp):
    return utc_iso(datetime.fromtimestamp(timestamp, UTC))


def payload(query, **fields):
    return {**query, 'kind': 'closure', 'edge_id': 'a', 'observed_at': START, **fields}


def submit(api, headers, data, *, status=201, key=None):
    response = api.post(
        REPORTS, json=data, headers={**headers, 'Idempotency-Key': key or str(uuid.uuid4())}
    )
    assert response.status_code == status, response.text
    if status not in (200, 201):
        return response
    report = response.json()
    assert_schema_fields(report, 'RoadReport')
    uuid.UUID(report['report_id'])
    return report


def review(api, admin, report, action, *, expected=None):
    return api.patch(
        f'{ADMIN_REPORTS}/{report["report_id"]}',
        headers=admin,
        json={
            'status': action,
            'expected_version': report['version'] if expected is None else expected,
            'reason': '演練查核',
        },
    )


def change(api, admin, report, action='confirmed'):
    response = review(api, admin, report, action)
    assert response.status_code == 200, response.text
    output = response.json()
    assert_schema_fields(output, 'AdminRoadReport')
    assert output['version'] == report['version'] + 1
    assert output['status'] == action
    return output


def traffic(api, query, headers, edge='a'):
    response = api.get(f'{PREFIX}/road-segments/{edge}/traffic', params=query, headers=headers)
    assert response.status_code == 200, response.text
    output = response.json()
    assert_schema_fields(output, 'RoadTraffic')
    assert_schema_fields(output['congestion_counts'], 'RatingCounts')
    assert all(type(count) is int and count >= 0 for count in output['congestion_counts'].values())
    return output


def owned_route(api, headers, route):
    response = api.get(f'{PREFIX}/routes/{route["route_id"]}', headers=headers)
    assert response.status_code == 200, response.text
    output = response.json()
    assert_schema_fields(output, 'Route')
    return output


def test_nearby_contract_geometry_and_limit(road):
    api, query, headers, _, _ = road
    params = {**query, **ORIGIN}
    response = api.get(NEARBY, params=params, headers=headers)
    assert response.status_code == 200, response.text
    body = response.json()
    assert_schema_fields(body, 'RoadSegments')
    assert body['graph_version'] == query['graph_version']
    assert [item['edge_id'] for item in body['items']] == ['a', 'c', 'b']
    assert [item['distance_m'] for item in body['items']] == sorted(
        item['distance_m'] for item in body['items']
    )
    for item in body['items']:
        assert_schema_fields(item, 'RoadSegment')
        assert_schema_fields(item['geometry'], 'LineString')
        assert_schema_fields(item['matched_location'], 'Coordinates')
        assert item['geometry']['type'] == 'LineString'
        assert 0 <= item['distance_m'] <= 60
    first, unnamed, _ = body['items']
    assert first['matched_location'] == ORIGIN
    assert first['name'] == '演練步道'
    assert unnamed['name'] == '未命名道路'
    assert len(unnamed['geometry']['coordinates']) == 3
    assert api.get(NEARBY, params={**params, 'limit': 1}, headers=headers).json()['items'] == [
        first
    ]
    outside_range = {**query, 'lat': 25.0416, 'lon': ORIGIN['lon']}
    assert api.get(NEARBY, params=outside_range, headers=headers).json()['items'] == []


def test_road_query_errors(road, clock):
    api, query, headers, _, _ = road
    params = {**query, **ORIGIN}
    assert_error(api.get(NEARBY, params=params), 401, 'AUTH_REQUIRED')
    assert_error(
        api.get(NEARBY, params={**query, **OUTSIDE}, headers=headers), 422, 'OUTSIDE_TAIPEI'
    )
    mismatch = {**params, 'graph_version': 'stale-version'}
    assert_error(api.get(NEARBY, params=mismatch, headers=headers), 409, 'GRAPH_VERSION_MISMATCH')
    assert_error(
        api.get(NEARBY, params={**params, 'limit': 11}, headers=headers), 422, 'VALIDATION_ERROR'
    )
    assert_error(
        api.get(f'{PREFIX}/road-segments/unknown/traffic', params=query, headers=headers),
        404,
        'NOT_FOUND',
    )
    clock[0] -= 1
    assert_error(api.get(NEARBY, params=params, headers=headers), 409, 'EVENT_NOT_ACTIVE')


@pytest.mark.parametrize(('edge_id', 'length'), [('a', 45), ('c', 110)])
def test_road_segment_detail_contract_matches_nearby(road, edge_id, length):
    api, query, headers, _, _ = road
    response = api.get(f'{PREFIX}/road-segments/{edge_id}', params=query, headers=headers)
    assert response.status_code == 200, response.text
    segment = response.json()
    assert_schema_fields(segment, 'RoadSegmentDetail')
    assert_schema_fields(segment['geometry'], 'LineString')
    assert segment['graph_version'] == query['graph_version']
    assert segment['edge_id'] == edge_id
    assert isinstance(segment['length_m'], (float, int)) and segment['length_m'] == length
    assert 1 <= len(segment['name']) <= 200
    geometry = segment['geometry']
    assert geometry['type'] == 'LineString'
    assert len(geometry['coordinates']) >= 2
    for lon, lat in geometry['coordinates']:
        assert -180 <= lon <= 180 and -90 <= lat <= 90

    # nearby 必須先匹配固定路徑，才能回傳候選。
    nearby = api.get(NEARBY, params={**query, **ORIGIN}, headers=headers)
    assert nearby.status_code == 200, nearby.text
    candidate = next(item for item in nearby.json()['items'] if item['edge_id'] == edge_id)
    assert segment['name'] == candidate['name']
    assert segment['geometry'] == candidate['geometry']


def test_road_segment_detail_rejects_unknown_or_non_walkable_edges(road, monkeypatch):
    api, query, headers, _, _ = road
    prefix = f'{PREFIX}/road-segments'
    assert_error(api.get(f'{prefix}/unknown', params=query, headers=headers), 404, 'NOT_FOUND')
    # OSM 匯入前已排除不可步行的道路。用禁止樓梯的條件測試路段資格檢查。
    monkeypatch.setattr(v1_road, 'WALKING', Needs(can_stairs=False))
    assert_error(api.get(f'{prefix}/b', params=query, headers=headers), 404, 'NOT_FOUND')


def test_road_segment_detail_requires_login_active_event_and_matching_graph(road, clock):
    api, query, headers, _, _ = road
    path = f'{PREFIX}/road-segments/a'
    assert_error(api.get(path, params=query), 401, 'AUTH_REQUIRED')
    assert_error(api.get(path, headers=headers), 422, 'VALIDATION_ERROR')
    mismatch = {**query, 'graph_version': 'stale-version'}
    assert_error(api.get(path, params=mismatch, headers=headers), 409, 'GRAPH_VERSION_MISMATCH')
    clock[0] -= 1
    assert_error(api.get(path, params=query, headers=headers), 409, 'EVENT_NOT_ACTIVE')


def test_create_report_replay_dedupe_and_owner(road, nav):
    api, query, owner, other, admin = road
    key = str(uuid.uuid4())
    data = payload(
        query, note='演練回報', gps_fix={'location': ORIGIN, 'observed_at': START, 'accuracy_m': 10}
    )
    report = submit(api, owner, data, key=key)
    assert report == {
        **query,
        'report_id': report['report_id'],
        'edge_id': 'a',
        'kind': 'closure',
        'congestion_level': None,
        'status': 'pending',
        'observed_at': START,
        'created_at': START,
        'version': 1,
        'expires_at': None,
    }
    change(api, admin, report)
    assert submit(api, owner, data, key=key) == report
    different = submit(api, owner, {**data, 'note': '其他附註'}, status=409, key=key)
    assert_error(different, 409, 'IDEMPOTENCY_KEY_REUSED')
    deduped = submit(api, owner, data, status=200)
    assert (deduped['report_id'], deduped['status']) == (report['report_id'], 'confirmed')
    path = f'{REPORTS}/{report["report_id"]}'
    assert api.get(path, headers=owner).json() == deduped
    assert_error(api.get(path, headers=other), 404, 'NOT_FOUND')
    assert_error(api.get(path, headers=admin), 404, 'NOT_FOUND')
    _, db = nav
    with db.transaction() as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_road_reports').fetchone()[0] == 1
        columns = {row['name'] for row in conn.execute('PRAGMA table_info(v1_road_reports)')}
        assert 'gps_fix' not in columns


@pytest.mark.parametrize(
    ('fields', 'code'),
    [
        ({'kind': 'congestion'}, 'VALIDATION_ERROR'),
        ({'congestion_level': 4}, 'VALIDATION_ERROR'),
        ({'congestion_level': None}, 'VALIDATION_ERROR'),
        ({'kind': 'congestion', 'congestion_level': 6}, 'VALIDATION_ERROR'),
        ({'observed_at': '2027-01-10T01:29:59Z'}, 'VALIDATION_ERROR'),
        ({'observed_at': '2027-01-11T01:31:01Z'}, 'VALIDATION_ERROR'),
        ({'edge_id': 'unknown'}, 'VALIDATION_ERROR'),
        (
            {'gps_fix': {'location': ORIGIN, 'observed_at': START, 'accuracy_m': 31}},
            'GPS_FIX_INVALID',
        ),
        (
            {
                'gps_fix': {
                    'location': ORIGIN,
                    'observed_at': '2027-01-11T01:28:59Z',
                    'accuracy_m': 10,
                }
            },
            'GPS_FIX_INVALID',
        ),
        (
            {
                'gps_fix': {
                    'location': {'lat': 25.048, 'lon': 121.5354},
                    'observed_at': START,
                    'accuracy_m': 10,
                }
            },
            'GPS_EDGE_MISMATCH',
        ),
        (
            {'gps_fix': {'location': OUTSIDE, 'observed_at': START, 'accuracy_m': 10}},
            'OUTSIDE_TAIPEI',
        ),
    ],
)
def test_invalid_report(road, fields, code):
    api, query, owner, _, _ = road
    response = submit(api, owner, payload(query, **fields), status=422)
    assert_error(response, 422, code)
    if fields.get('edge_id') == 'unknown':
        assert response.json()['details'] == {'field': 'edge_id'}


def test_admin_review_transitions_and_pagination(road):
    api, query, owner, other, admin = road
    first = submit(api, owner, payload(query, note='演練回報'))
    second = submit(api, other, payload(query))
    params = {'event_id': query['event_id'], 'limit': 1}
    assert_error(api.get(ADMIN_REPORTS, params=params, headers=owner), 403, 'FORBIDDEN')
    assert_error(review(api, owner, first, 'confirmed'), 403, 'FORBIDDEN')

    first_page = api.get(ADMIN_REPORTS, params=params, headers=admin).json()
    assert_schema_fields(first_page, 'AdminRoadReportPage')
    assert_schema_fields(first_page['items'][0], 'AdminRoadReport')
    next_page = api.get(
        ADMIN_REPORTS, params={**params, 'cursor': first_page['next_cursor']}, headers=admin
    ).json()
    assert next_page['next_cursor'] is None
    items = [first_page['items'][0], next_page['items'][0]]
    assert [item['report_id'] for item in items] == sorted(
        [first['report_id'], second['report_id']]
    )
    assert (
        next(item for item in items if item['report_id'] == first['report_id'])['note']
        == '演練回報'
    )
    assert_error(
        api.get(
            ADMIN_REPORTS,
            params={**params, 'cursor': first_page['next_cursor'], 'status': 'rejected'},
            headers=admin,
        ),
        400,
        'BAD_REQUEST',
    )
    assert_error(review(api, admin, first, 'resolved'), 409, 'INVALID_TRANSITION')
    rejected = change(api, admin, first, 'rejected')
    assert rejected['review_reason'] == '演練查核'
    assert traffic(api, query, owner)['routing_revision'] == 0
    confirmed = change(api, admin, second)
    assert_error(review(api, admin, second, 'resolved'), 409, 'VERSION_CONFLICT')
    assert_error(review(api, admin, confirmed, 'rejected'), 409, 'INVALID_TRANSITION')
    change(api, admin, confirmed, 'resolved')
    assert traffic(api, query, owner)['routing_revision'] == 2


def test_congestion_counts_weight_ttl_and_reroute(road, clock):
    api, query, owner, other, admin = road
    original = post_route(api, owner, query['event_id'], destination_shelter_id='refuge-c').json()
    reported = submit(api, owner, payload(query, kind='congestion', congestion_level=5))
    first = change(api, admin, reported)
    assert traffic(api, query, owner)['weight_multiplier'] == 1
    clock[0] += 301
    recent = change(
        api, admin, submit(api, owner, payload(query, kind='congestion', congestion_level=4))
    )
    two = change(
        api, admin, submit(api, other, payload(query, kind='congestion', congestion_level=4))
    )
    state = traffic(api, query, owner)
    assert state['congestion_counts']['level_4'] == 2
    assert state['congestion_counts']['level_5'] == 0
    assert (state['weight_multiplier'], state['routing_revision']) == (2, 1)
    marked = owned_route(api, owner, original)
    assert (marked['status'], marked['reroute_reason'], marked['routing_revision']) == (
        'reroute_required',
        'road_congested',
        1,
    )
    change(api, admin, recent, 'resolved')
    state = traffic(api, query, owner)
    assert (state['weight_multiplier'], state['routing_revision']) == (2.5, 2)
    assert state['congestion_counts']['level_5'] == 1
    assert state['effective_congestion_level'] == 5

    # 雖然公園的加權成本較小，仍依各目的地最佳路徑的實際距離選避險空地。
    weighted = post_route(api, owner, query['event_id'], previous_route_id=original['route_id'])
    assert weighted.status_code == 201, weighted.text
    route = weighted.json()
    assert (route['shelter_id'], route['distance_m'], route['duration_seconds']) == (
        'refuge-c',
        45,
        94,
    )
    assert owned_route(api, owner, original)['status'] == 'superseded'
    park = post_route(api, other, query['event_id'], destination_shelter_id='park-a').json()
    assert [edge for step in park['steps'] for edge in step['edge_ids']] == ['c']
    assert park['distance_m'] == 110

    clock[0] = datetime.fromisoformat(first['expires_at']).timestamp()
    owner = sign_in(api)
    # 路線查詢本身可觸發到期及增加事件修訂版本。
    fresh = owned_route(api, owner, route)
    assert fresh['routing_revision'] == 3
    assert traffic(api, query, owner)['weight_multiplier'] == 1
    expired = api.get(f'{REPORTS}/{first["report_id"]}', headers=owner).json()
    assert (expired['status'], expired['version']) == ('expired', first['version'] + 1)
    assert datetime.fromisoformat(two['expires_at']).timestamp() > clock[0]


def test_closure_reroute_sticky_reason_and_multiple_reports(road, clock):
    api, query, owner, other, admin = road
    event_id = query['event_id']
    pinned = {'destination_shelter_id': 'park-a'}
    old = post_route(api, owner, event_id, **pinned).json()
    affected = post_route(api, owner, event_id, previous_route_id=old['route_id'], **pinned).json()
    unaffected = post_route(
        api, other, event_id, origin={'lat': 25.0426, 'lon': 121.5354}, **pinned
    ).json()
    assert [edge for step in affected['steps'] for edge in step['edge_ids']] == ['a', 'b']
    assert [edge for step in unaffected['steps'] for edge in step['edge_ids']] == ['b']
    one = change(api, admin, submit(api, owner, payload(query)))
    two = change(api, admin, submit(api, other, payload(query)))
    state = traffic(api, query, owner)
    assert (
        state['weight_multiplier'],
        state['confirmed_closure_count'],
        state['routing_revision'],
    ) == (None, 2, 1)
    marked = owned_route(api, owner, affected)
    assert (marked['status'], marked['reroute_reason'], marked['routing_revision']) == (
        'reroute_required',
        'road_closed',
        1,
    )
    still_active = owned_route(api, other, unaffected)
    assert (still_active['status'], still_active['routing_revision']) == ('active', 1)
    superseded = owned_route(api, owner, old)
    assert (superseded['status'], superseded['reroute_reason']) == ('superseded', None)
    detour = post_route(api, owner, event_id, **pinned).json()
    assert [edge for step in detour['steps'] for edge in step['edge_ids']] == ['c']

    last_exit = change(api, admin, submit(api, owner, payload(query, edge_id='c')))
    failed = post_route(api, owner, event_id, previous_route_id=affected['route_id'], **pinned)
    assert_error(failed, 409, 'NO_ROUTE')
    change(api, admin, last_exit, 'resolved')
    change(api, admin, one, 'resolved')
    still_closed = traffic(api, query, owner)
    assert (still_closed['confirmed_closure_count'], still_closed['routing_revision']) == (1, 3)
    change(api, admin, two, 'resolved')
    assert traffic(api, query, owner)['confirmed_closure_count'] == 0
    assert owned_route(api, owner, affected)['status'] == 'reroute_required'
    replacement = post_route(api, owner, event_id, previous_route_id=affected['route_id'], **pinned)
    assert replacement.status_code == 201, replacement.text
    after = owned_route(api, owner, affected)
    assert (after['status'], after['reroute_reason'], after['routing_revision']) == (
        'superseded',
        'road_closed',
        4,
    )

    clock[0] += POLICY['route_lifetime_seconds']
    owner, admin = sign_in(api), sign_in(api, '審核員')
    change(api, admin, submit(api, owner, payload(query, observed_at=at(clock[0]))))
    assert owned_route(api, owner, replacement.json())['status'] == 'expired'


def test_prune_redacts_note_at_event_retention_cutoff_and_preserves_stats(road, nav):
    api, query, owner, _, admin = road
    _, db = nav
    report = change(api, admin, submit(api, owner, payload(query, note='演練附註')))
    cutoff = datetime.fromisoformat(END).timestamp() + 86400
    prune(db, cutoff - 1)
    with db.transaction() as conn:
        note = conn.execute('SELECT note FROM v1_road_reports').fetchone()['note']
        assert note == '演練附註'
    prune(db, cutoff)
    prune(db, cutoff + 1)
    with db.transaction() as conn:
        row = conn.execute(
            'SELECT report_id, note, status, review_reason, version FROM v1_road_reports'
        ).fetchone()
        assert tuple(row) == (report['report_id'], None, 'confirmed', '演練查核', 2)


def test_old_route_table_migration_keeps_existing_route(road, nav):
    api, query, owner, _, _ = road
    _, db = nav
    route = post_route(api, owner, query['event_id']).json()
    with db.transaction() as conn:
        conn.execute('ALTER TABLE v1_routes DROP COLUMN reroute_reason')
    create_tables(db)
    create_tables(db)
    assert owned_route(api, owner, route) == route
