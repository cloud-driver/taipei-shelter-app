import gzip
import json
import uuid
from contextlib import closing

import pytest
import test_v1_navigation as navigation
import test_v1_road as road
from test_v1_earthquakes import load
from test_v1_events import post
from test_v1_navigation import assert_error, post_route, sign_in
from test_v1_notifications import INBOX, OPTS, SETTINGS, jobs
from test_v1_presence import at, occupy

from app import v1_earthquakes as cwa
from app.v1_auth import grant_admin
from app.v1_email import work_once
from app.v1_navigation import POLICY
from app.v1_notifications import update_account_email

nav = navigation.nav
clock = navigation.clock
base_snapshots = navigation.snapshots
road_snapshots = road.snapshots
PREFIX = '/api/v1/demo'
POSTS = {
    '/earthquake': {},
    '/real-event': {},
    '/crowd': {'shelter_id': 'park-a'},
    '/road-closure': {'lat': 25.04245, 'lon': 121.5354, 'radius_m': 10},
    '/road-closure/clear': {},
    '/reset-actors': {},
}


@pytest.fixture
def snapshots(road_snapshots):
    path = road_snapshots / 'walking-graph.json.gz'
    with gzip.open(path, 'rt', encoding='utf-8') as stream:
        graph = json.load(stream)
    graph['edges'].append({**graph['edges'][0], 'id': 'a2', 'length': 55})
    with gzip.open(path, 'wt', encoding='utf-8') as stream:
        json.dump(graph, stream)
    return road_snapshots


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setenv('SHELTER_DEMO_CONTROLS', '1')
    monkeypatch.delenv('SHELTER_BACKGROUND_JOBS', raising=False)


@pytest.fixture
def demo(enabled, nav, clock):
    api, db = nav
    admin = grant_admin(db, 'demo-admin', clock=lambda: clock[0])
    return api, db, sign_in(api, 'demo-admin'), admin['user_id']


def call(api, admin, path, body=None, *, key=None, status=200):
    response = post(api, PREFIX + path, admin, body if body is not None else POSTS[path], key)
    assert response.status_code == status, response.text
    return response.json()


def start_real(api, db, admin, clock):
    call(api, admin, '/earthquake', status=201)
    cwa.sync_once(db, load().__getitem__, lambda: clock[0])
    return call(api, admin, '/real-event', status=201)


@pytest.fixture(params=[None, '0', 'true'])
def disabled_flag(request, monkeypatch):
    if request.param is None:
        monkeypatch.delenv('SHELTER_DEMO_CONTROLS', raising=False)
    else:
        monkeypatch.setenv('SHELTER_DEMO_CONTROLS', request.param)


def test_disabled_is_unknown_on_every_path(disabled_flag, nav):
    api, _ = nav
    assert_error(api.get(PREFIX + '/status'), 404, 'NOT_FOUND')
    for path, body in POSTS.items():
        assert_error(post(api, PREFIX + path, {}, body), 404, 'NOT_FOUND')


def test_requires_admin_on_every_path(demo, caplog):
    api, _, admin, _ = demo
    assert sum('展示控制已啟用' in record.message for record in caplog.get_records('setup')) == 1
    member = sign_in(api)
    for headers, status, code in [({}, 401, 'AUTH_REQUIRED'), (member, 403, 'FORBIDDEN')]:
        assert_error(api.get(PREFIX + '/status', headers=headers), status, code)
        for path, body in POSTS.items():
            assert_error(post(api, PREFIX + path, headers, body), status, code)
    assert api.get(PREFIX + '/status', headers=admin).json() == {
        'enabled': True,
        'actors': [
            {'label': f'demo-actor-{i}', 'checked_in_shelter_id': None} for i in range(1, 4)
        ],
        'cwa_first_sync_complete': False,
        'latest_demo_earthquake': None,
        'active_event': None,
    }
    for path, body in POSTS.items():
        assert_error(api.post(PREFIX + path, headers=admin, json=body), 422, 'VALIDATION_ERROR')


def test_earthquake_and_real_event_gates(demo, clock):
    api, db, admin, admin_id = demo
    with db.transaction() as conn:
        update_account_email(conn, admin_id, 'demo@example.test', clock[0])
    api.put(SETTINGS, headers=admin, json=OPTS).raise_for_status()
    assert_error(post(api, PREFIX + '/real-event', admin, {}), 404, 'NOT_FOUND')
    key = str(uuid.uuid4())
    quake = call(api, admin, '/earthquake', key=key, status=201)
    assert call(api, admin, '/earthquake', key=key, status=201) == quake
    items = api.get(INBOX, headers=admin).json()['items']
    assert len(items) == 1 and items[0]['data']['earthquake_id'] == quake['earthquake_id']
    assert items[0]['summary']['title'] == '【展示】氣象署地震報告'
    assert len(jobs(db)) == 1 and jobs(db)[0]['status'] == 'pending'
    outbox = []
    work_once(db, lambda *message: outbox.append(message), lambda: clock[0])
    [(address, subject, body)] = outbox
    assert address == 'demo@example.test' and subject == '【展示】安行：臺北市有感地震通知'
    assert body.splitlines()[0] == '這是安行展示演練的模擬地震報告，非真實地震。'
    status = api.get(PREFIX + '/status', headers=admin).json()
    assert status['latest_demo_earthquake'] == {**quake, 'origin_time': at(clock[0])}
    assert not status['cwa_first_sync_complete']
    assert_error(post(api, PREFIX + '/real-event', admin, {}), 404, 'NOT_FOUND')
    # A new key in the same second creates another report. Replay preserves the original.
    latest = call(api, admin, '/earthquake', status=201)
    assert latest != quake
    assert call(api, admin, '/earthquake', key=key, status=201) == quake
    cwa.sync_once(db, load().__getitem__, lambda: clock[0])
    assert_error(
        post(api, PREFIX + '/real-event', admin, {'districts': ['新北市']}),
        422,
        'VALIDATION_ERROR',
    )
    assert_error(
        post(api, PREFIX + '/real-event', admin, {'earthquake_id': str(uuid.uuid4())}),
        404,
        'NOT_FOUND',
    )
    event = call(api, admin, '/real-event', status=201)
    assert event['earthquake_id'] == latest['earthquake_id'] and event['mode'] == 'real'
    status = api.get(PREFIX + '/status', headers=admin).json()
    assert status['active_event'] == {'event_id': event['event_id'], 'mode': 'real'}
    assert status['cwa_first_sync_complete']
    assert_error(post(api, PREFIX + '/real-event', admin, {}), 409, 'EVENT_ALREADY_ACTIVE')
    with closing(db.connect()) as conn:
        audit = conn.execute('SELECT reason,operator_id FROM v1_event_audit').fetchone()
        assert tuple(audit) == ('展示演練', admin_id)
        report = json.loads(
            conn.execute(
                'SELECT payload FROM v1_earthquakes WHERE earthquake_id=?',
                (quake['earthquake_id'],),
            ).fetchone()[0]
        )
        assert report['source_url'] is None and report['source_dataset'] == 'E-A0016-001'


def test_crowd_and_reset_follow_normal_presence_rules(demo, clock):
    api, db, admin, _ = demo
    event = start_real(api, db, admin, clock)
    user = sign_in(api)
    route = post_route(api, user, event['event_id'], destination_shelter_id='park-a').json()
    for invalid in ({'count': 0}, {'count': 4}, {'level': 6}):
        assert_error(
            post(api, PREFIX + '/crowd', admin, POSTS['/crowd'] | invalid), 422, 'VALIDATION_ERROR'
        )
    key = str(uuid.uuid4())
    crowd = call(api, admin, '/crowd', key=key)
    assert (
        crowd['crowd_status'],
        crowd['active_app_users'],
        crowd['rating_counts']['level_5'],
    ) == ('paused', 3, 3)
    assert call(api, admin, '/crowd', key=key) == crowd
    assert_error(
        post(api, PREFIX + '/crowd', admin, POSTS['/crowd'] | {'count': 1}, key),
        409,
        'IDEMPOTENCY_KEY_REUSED',
    )
    changed = road.owned_route(api, user, route)
    assert (changed['status'], changed['reroute_reason']) == ('reroute_required', 'shelter_crowded')
    assert any(
        item['data'].get('reason') == 'shelter_crowded'
        for item in api.get(INBOX, headers=user).json()['items']
    )
    actors = api.get(PREFIX + '/status', headers=admin).json()['actors']
    assert {actor['checked_in_shelter_id'] for actor in actors} == {'park-a'}
    reset = call(api, admin, '/reset-actors')
    assert reset['count'] == 3
    assert {actor['checked_in_shelter_id'] for actor in reset['actors']} == {None}
    assert call(api, admin, '/reset-actors')['count'] == 0
    stats = occupy(api, user, event['event_id'])
    assert (stats['active_app_users'], stats['crowd_status']) == (0, 'paused')
    clock[0] += POLICY['crowd_window_seconds']
    stats = occupy(api, sign_in(api), event['event_id'])
    assert (stats['crowd_status'], stats['rating_counts']['level_5']) == ('unknown', 0)
    with closing(db.connect()) as conn:
        rows = conn.execute(
            'SELECT role,last_login_at,c.status,departure_method,rating FROM v1_users u '
            'JOIN v1_check_ins c USING(user_id) WHERE google_sub LIKE ?',
            ('demo-actor-%',),
        ).fetchall()
        assert [tuple(row) for row in rows] == [('member', None, 'departed', 'manual', 5)] * 3


def test_closure_radius_reroutes_and_clear_preserves_other_reports(demo, clock):
    api, db, admin, admin_id = demo
    event = start_real(api, db, admin, clock)
    query = {key: event[key] for key in ('event_id', 'graph_version')}
    user = sign_in(api)
    destination = {'destination_shelter_id': 'park-a'}
    route = post_route(api, user, event['event_id'], **destination).json()
    closed = call(api, admin, '/road-closure')
    assert closed['count'] == 2
    assert {edge['edge_id'] for edge in closed['edges']} == {'a', 'a2'}
    assert call(api, admin, '/road-closure') == closed
    marked = road.owned_route(api, user, route)
    assert (marked['status'], marked['reroute_reason']) == ('reroute_required', 'road_closed')
    replacement = post_route(api, user, event['event_id'], **destination).json()
    assert [edge for step in replacement['steps'] for edge in step['edge_ids']] == ['c']
    other = road.submit(api, user, road.payload(query, observed_at=at(clock[0])))
    road.change(api, admin, other)
    assert call(api, admin, '/road-closure/clear') == {'edge_ids': ['a', 'a2'], 'count': 2}
    assert road.traffic(api, query, user, edge='a')['confirmed_closure_count'] == 1
    assert road.traffic(api, query, user, edge='a2')['confirmed_closure_count'] == 0
    with closing(db.connect()) as conn:
        rows = conn.execute(
            'SELECT r.status,r.note,r.review_reason,r.reviewed_by FROM v1_road_reports r '
            "JOIN v1_users u USING(user_id) WHERE u.google_sub='demo-actor-1'"
        ).fetchall()
        assert [tuple(row) for row in rows] == [('resolved', '展示演練', '展示演練', admin_id)] * 2


def test_road_radius_cap_is_atomic(demo, clock, monkeypatch):
    api, db, admin, _ = demo
    start_real(api, db, admin, clock)
    fields = POSTS['/road-closure']
    for override, code in [
        ({'radius_m': 9}, 'VALIDATION_ERROR'),
        ({'radius_m': 81}, 'VALIDATION_ERROR'),
        ({'lat': 24}, 'OUTSIDE_TAIPEI'),
    ]:
        assert_error(post(api, PREFIX + '/road-closure', admin, fields | override), 422, code)
    edges = api.app.state.public_repository.graph.edges
    for index in range(39):
        edge_id = f'extra-{index}'
        monkeypatch.setitem(edges, edge_id, {**edges['a'], 'id': edge_id})
    assert_error(post(api, PREFIX + '/road-closure', admin, fields), 422, 'VALIDATION_ERROR')
    with closing(db.connect()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM v1_road_reports').fetchone()[0] == 0
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v1_users WHERE google_sub LIKE 'demo-actor-%'"
            ).fetchone()[0]
            == 0
        )


def test_crowd_checks_in_batch_before_existing_votes_pause_shelter(demo, clock):
    api, db, admin, _ = demo
    event_id = start_real(api, db, admin, clock)['event_id']
    for index in range(2):
        member = sign_in(api, f'member-{index}')
        route = post_route(api, member, event_id, destination_shelter_id='park-a').json()
        arrived = post(
            api, '/api/v1/check-ins', member, {'route_id': route['route_id'], 'method': 'manual'}
        )
        arrived.raise_for_status()
        check_in_id = arrived.json()['check_in_id']
        api.put(
            f'/api/v1/check-ins/{check_in_id}/crowd-rating', headers=member, json={'level': 5}
        ).raise_for_status()
    crowd = call(api, admin, '/crowd')
    assert (
        crowd['crowd_status'],
        crowd['active_app_users'],
        crowd['rating_counts']['level_5'],
    ) == ('paused', 5, 5)
