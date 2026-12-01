import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime

import pytest
import test_v1_navigation as navigation
from test_v1_navigation import END, assert_error, make_drill, post_route, sign_in
from test_v1_road import assert_schema_fields, at

from app.v1_auth import grant_admin
from app.v1_navigation import POLICY

nav = navigation.nav
clock = navigation.clock
snapshots = navigation.snapshots
PREFIX = '/api/v1'
CHECK_INS = PREFIX + '/check-ins'
PRESENCE = PREFIX + '/me/presence'
CENTER = {'lat': 25.0426, 'lon': 121.5348}
OUTSIDE_ZONE = {'lat': 25.0446, 'lon': 121.5348}


@pytest.fixture
def drill(nav, capsys):
    return make_drill(capsys, '--shelter-id', 'park-a', '--shelter-id', 'refuge-c')['event_id']


def route(api, headers, event_id, shelter_id='park-a'):
    fields = {} if shelter_id is None else {'destination_shelter_id': shelter_id}
    result = post_route(api, headers, event_id, **fields)
    assert result.status_code == 201, result.text
    assert_schema_fields(result.json(), 'Route')
    return result.json()


def arrive(api, headers, route_id, *, method='manual', key=None, **fields):
    return api.post(
        CHECK_INS,
        json={'route_id': route_id, 'method': method, **fields},
        headers={**headers, 'Idempotency-Key': key or str(uuid.uuid4())},
    )


def get_check_in(result, status=200):
    assert result.status_code == status, result.text
    body = result.json()
    assert_schema_fields(body, 'CheckIn')
    return body


def current(api, headers, event_id):
    result = api.get(PRESENCE, params={'event_id': event_id}, headers=headers)
    assert result.status_code == 200, result.text
    assert_schema_fields(result.json(), 'CurrentPresence')
    return result.json()['check_in']


def depart(api, headers, check_in, *, method='manual', **fields):
    return api.put(
        f'{CHECK_INS}/{check_in["check_in_id"]}/departure',
        json={'method': method, **fields},
        headers=headers,
    )


def rate(api, headers, check_in, level):
    return api.put(
        f'{CHECK_INS}/{check_in["check_in_id"]}/crowd-rating',
        json={'level': level},
        headers=headers,
    )


def occupy(api, headers, event_id, shelter_id='park-a'):
    result = api.get(
        f'{PREFIX}/shelters/{shelter_id}/occupancy',
        params={'event_id': event_id},
        headers=headers,
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert_schema_fields(body, 'ShelterOccupancy')
    assert_schema_fields(body['rating_counts'], 'RatingCounts')
    return body


def override(api, headers, event_id, action, expires_at):
    return api.patch(
        f'{PREFIX}/admin/shelters/park-a/crowd-override',
        json={
            'event_id': event_id,
            'action': action,
            'expires_at': expires_at,
            'reason': '測試演練分流',
        },
        headers=headers,
    )


def samples(now, ages=(6, 0), position=CENTER, accuracy=10):
    return [
        {'location': position, 'accuracy_m': accuracy, 'observed_at': at(now - age)} for age in ages
    ]


def test_manual_arrival_link_and_replay(nav, drill):
    api, _ = nav
    owner = sign_in(api)
    other = sign_in(api, '另一位')
    first = route(api, owner, drill)
    key = str(uuid.uuid4())
    path = CHECK_INS + '/' + str(uuid.uuid4())
    assert_error(api.get(path), 401, 'AUTH_REQUIRED')
    assert_error(arrive(api, other, first['route_id']), 404, 'NOT_FOUND')
    assert current(api, owner, drill) is None
    result = get_check_in(arrive(api, owner, first['route_id'], key=key), 201)
    assert result['arrival_method'] == 'manual'
    assert result['status'] == 'present'
    assert result['route_id'] == first['route_id']
    assert current(api, owner, drill) == result
    inbox = api.get(f'{PREFIX}/me/notifications', headers=owner).json()['items']
    assert inbox[0]['data']['type'] == 'crowd_rating_requested'
    assert inbox[0]['summary'] == {'shelter_name': result['shelter_name']}
    path = CHECK_INS + '/' + result['check_in_id']
    assert get_check_in(api.get(path, headers=owner)) == result
    assert_error(api.get(path, headers=other), 404, 'NOT_FOUND')
    assert_error(depart(api, other, result), 404, 'NOT_FOUND')
    assert_error(rate(api, other, result, 5), 404, 'NOT_FOUND')
    assert get_check_in(arrive(api, owner, first['route_id'], key=key), 201) == result
    assert get_check_in(arrive(api, owner, first['route_id'])) == result
    same = route(api, owner, drill)
    assert_error(arrive(api, owner, same['route_id'], key=key), 409, 'IDEMPOTENCY_KEY_REUSED')
    assert get_check_in(arrive(api, owner, same['route_id'])) == result
    for linked in (first, same):
        completed = api.get(f'{PREFIX}/routes/{linked["route_id"]}', headers=owner).json()
        assert_schema_fields(completed, 'Route')
        assert completed['status'] == 'completed'
        assert completed['check_in_id'] == result['check_in_id']
    elsewhere = route(api, owner, drill, 'refuge-c')
    assert_error(arrive(api, owner, elsewhere['route_id']), 409, 'ACTIVE_PRESENCE_EXISTS')
    assert occupy(api, owner, drill)['active_app_users'] == 1


def test_concurrent_arrival_records_one_presence(nav, drill):
    api, _ = nav
    owner = sign_in(api)
    ids = [route(api, owner, drill)['route_id'] for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda route_id: arrive(api, owner, route_id), ids))
    assert sorted(result.status_code for result in results) == [200, 201]
    assert results[0].json() == results[1].json()
    assert occupy(api, owner, drill)['active_app_users'] == 1


@pytest.mark.parametrize(
    ('ages', 'position', 'accuracy', 'code'),
    [
        ((6,), CENTER, 10, 'GPS_FIX_INVALID'),
        ((0, 6), CENTER, 10, 'GPS_FIX_INVALID'),
        ((4, 0), CENTER, 10, 'GPS_FIX_INVALID'),
        ((61, 0), CENTER, 10, 'GPS_FIX_INVALID'),
        ((0, -11), CENTER, 10, 'GPS_FIX_INVALID'),
        ((6, 0), CENTER, 31, 'GPS_FIX_INVALID'),
        ((6, 0), {'lat': 24, 'lon': 120}, 10, 'GPS_FIX_INVALID'),
        ((6, 0), OUTSIDE_ZONE, 10, 'GPS_OUTSIDE_ARRIVAL_ZONE'),
        ((6, 0), {'lat': 25.0431, 'lon': 121.5348}, 30, 'GPS_OUTSIDE_ARRIVAL_ZONE'),
    ],
)
def test_gps_arrival_rejects_bad_samples(nav, clock, drill, ages, position, accuracy, code):
    api, _ = nav
    owner = sign_in(api)
    route_id = route(api, owner, drill)['route_id']
    fixes = samples(clock[0], ages, position, accuracy)
    assert_error(arrive(api, owner, route_id, method='gps', fixes=fixes), 422, code)
    assert current(api, owner, drill) is None


def test_gps_arrival_departure_and_fix_privacy(nav, clock, drill):
    api, db = nav
    owner = sign_in(api)
    route_id = route(api, owner, drill)['route_id']
    fixes = samples(clock[0], (60, 55), accuracy=30)
    assert_error(arrive(api, owner, route_id, fixes=fixes), 422, 'GPS_FIX_INVALID')
    result = get_check_in(arrive(api, owner, route_id, method='gps', fixes=fixes), 201)
    assert result['arrival_method'] == 'gps'
    assert_error(
        depart(api, owner, result, method='gps', fixes=fixes), 422, 'GPS_INSIDE_DEPARTURE_ZONE'
    )
    near_threshold = samples(clock[0], (0, -10), {'lat': 25.0438, 'lon': 121.5348}, 30)
    assert_error(
        depart(api, owner, result, method='gps', fixes=near_threshold),
        422,
        'GPS_INSIDE_DEPARTURE_ZONE',
    )
    outside = samples(clock[0], (0, -10), OUTSIDE_ZONE)
    departed = get_check_in(depart(api, owner, result, method='gps', fixes=outside))
    assert departed['departure_method'] == 'gps'
    assert departed['departed_at'] == at(clock[0])
    assert get_check_in(depart(api, owner, result)) == departed
    assert occupy(api, owner, drill)['active_app_users'] == 0
    with closing(db.connect()) as conn:
        row = dict(conn.execute('SELECT * FROM v1_check_ins').fetchone())
        assert 'fixes' not in row
        replay = conn.execute(
            'SELECT body FROM idempotency_keys WHERE path=?', (CHECK_INS,)
        ).fetchone()['body']
        assert 'observed_at' not in replay
        assert 'accuracy_m' not in replay
        assert str(CENTER['lat']) not in replay
        assert str(OUTSIDE_ZONE['lat']) not in replay


def test_departure_reentry_and_event_end(nav, clock, drill):
    api, db = nav
    user = sign_in(api)
    first = route(api, user, drill)
    check_in = get_check_in(arrive(api, user, first['route_id']), 201)
    departed = get_check_in(depart(api, user, check_in))
    assert departed['departure_method'] == 'manual'
    assert get_check_in(arrive(api, user, first['route_id'])) == departed
    assert current(api, user, drill) is None
    clock[0] = datetime.fromisoformat(END).timestamp() - 10
    user = sign_in(api)
    next_route = route(api, user, drill, 'refuge-c')
    check_in = get_check_in(arrive(api, user, next_route['route_id']), 201)
    assert check_in['rating_deadline'] == END
    clock[0] += 10
    assert current(api, user, drill) is None
    ended = get_check_in(api.get(f'{CHECK_INS}/{check_in["check_in_id"]}', headers=user))
    assert (ended['status'], ended['departure_method'], ended['departed_at']) == (
        'departed',
        'event_ended',
        END,
    )
    assert get_check_in(depart(api, user, check_in)) == ended
    with closing(db.connect()) as conn:
        stored = conn.execute(
            'SELECT status FROM v1_check_ins WHERE check_in_id=?', (check_in['check_in_id'],)
        ).fetchone()
    assert stored['status'] == 'event_ended'


def test_expired_routes_and_events(nav, clock, drill):
    api, _ = nav
    user = sign_in(api)
    active = route(api, user, drill)
    clock[0] += POLICY['route_lifetime_seconds']
    user = sign_in(api)
    assert_error(arrive(api, user, active['route_id']), 409, 'ROUTE_NOT_ACTIVE')
    last = route(api, user, drill)
    clock[0] = datetime.fromisoformat(END).timestamp()
    user = sign_in(api)
    assert_error(arrive(api, user, last['route_id']), 409, 'EVENT_NOT_ACTIVE')


def test_rating_validation_and_deadline(nav, clock, drill):
    api, _ = nav
    user = sign_in(api)
    first = route(api, user, drill)
    check_in = get_check_in(arrive(api, user, first['route_id']), 201)
    assert check_in['rating_deadline'] == at(clock[0] + POLICY['rating_window_seconds'])
    assert_error(rate(api, user, check_in, True), 422, 'VALIDATION_ERROR')
    assert_error(rate(api, user, check_in, 6), 422, 'VALIDATION_ERROR')
    get_check_in(depart(api, user, check_in))
    rated = get_check_in(rate(api, user, check_in, 3))
    assert rated['rating_level'] == 3
    assert rated['status'] == 'departed'
    assert get_check_in(rate(api, user, check_in, 3)) == rated
    assert_error(rate(api, user, check_in, 4), 409, 'RATING_ALREADY_SUBMITTED')
    next_route = route(api, user, drill)
    unrated = get_check_in(arrive(api, user, next_route['route_id']), 201)
    clock[0] += POLICY['rating_window_seconds']
    user = sign_in(api)
    assert_error(rate(api, user, unrated, 5), 409, 'RATING_WINDOW_CLOSED')
    assert get_check_in(rate(api, user, check_in, 3)) == rated


def test_crowd_pause_reroute_destination_and_expiry(nav, clock, drill):
    api, _ = nav
    in_transit = sign_in(api, '導航中')
    active = route(api, in_transit, drill)
    for index in range(3):
        user = sign_in(api, f'評分帳號 {index}')
        session_route = route(api, user, drill)
        check_in = get_check_in(arrive(api, user, session_route['route_id']), 201)
        get_check_in(rate(api, user, check_in, 5))
        state = occupy(api, user, drill)
        assert state['rating_counts']['level_5'] == index + 1
        assert state['active_app_users'] == index + 1
        assert state['routing_revision'] == (1 if index == 2 else 0)
        assert state['crowd_status'] == ('paused' if index == 2 else 'reported')
    get_route = f'{PREFIX}/routes/{active["route_id"]}'
    marked = api.get(get_route, headers=in_transit).json()
    assert (marked['status'], marked['reroute_reason']) == ('reroute_required', 'shelter_crowded')
    assert marked['routing_revision'] == 1
    response = post_route(api, in_transit, drill, destination_shelter_id='park-a')
    assert_error(response, 409, 'DESTINATION_UNAVAILABLE')
    assert response.json()['details']['reason'] == 'crowd_paused'
    listing = api.get(f'{PREFIX}/shelters', params={'event_id': drill}, headers=in_transit).json()
    site = next(site for site in listing['items'] if site['shelter_id'] == 'park-a')
    assert_schema_fields(site, 'Shelter')
    assert (site['crowd_status'], site['navigation_enabled']) == ('paused', False)
    assert site['operational_status'] == 'open' and site['opening'] is None
    assert route(api, in_transit, drill, None)['shelter_id'] == 'refuge-c'
    clock[0] += POLICY['crowd_window_seconds']
    in_transit = sign_in(api, '導航中')
    state = occupy(api, in_transit, drill)
    assert state['crowd_status'] == 'unknown'
    assert state['navigation_enabled'] is True
    assert state['routing_revision'] == 2
    assert state['rating_counts']['level_5'] == 0
    assert api.get(get_route, headers=in_transit).json()['reroute_reason'] == 'shelter_crowded'
    assert route(api, in_transit, drill)['shelter_id'] == 'park-a'


def test_only_latest_rating_counts_even_with_equal_receipt_time(nav, drill):
    api, _ = nav
    user = sign_in(api)
    before = get_check_in(arrive(api, user, route(api, user, drill)['route_id']), 201)
    get_check_in(depart(api, user, before))
    after = get_check_in(arrive(api, user, route(api, user, drill)['route_id']), 201)
    get_check_in(rate(api, user, after, 5))
    get_check_in(rate(api, user, before, 2))
    stats = occupy(api, user, drill)
    assert stats['active_app_users'] == 1
    assert stats['rating_counts'] == dict(level_1=0, level_2=1, level_3=0, level_4=0, level_5=0)


def test_admin_override_expiry_and_audit(nav, clock, drill):
    api, db = nav
    user = sign_in(api)
    prior = route(api, user, drill)
    grant_admin(db, '管理員', clock=lambda: clock[0])
    admin = sign_in(api, '管理員')
    expiry = at(clock[0] + 120)
    assert_error(override(api, user, drill, 'force_pause', expiry), 403, 'FORBIDDEN')
    assert_error(override(api, admin, drill, 'force_pause', at(clock[0])), 422, 'VALIDATION_ERROR')
    assert_error(
        override(api, admin, drill, 'force_allow', at(datetime.fromisoformat(END).timestamp() + 1)),
        422,
        'VALIDATION_ERROR',
    )
    assert_error(override(api, admin, drill, 'auto', expiry), 422, 'VALIDATION_ERROR')
    with db.transaction() as conn:
        conn.execute(
            "UPDATE v1_routes SET status='reroute_required',reroute_reason='road_closed' "
            'WHERE route_id=?',
            (prior['route_id'],),
        )
    paused = override(api, admin, drill, 'force_pause', expiry)
    assert paused.status_code == 200, paused.text
    assert_schema_fields(paused.json(), 'CrowdOverride')
    assert paused.json()['routing_revision'] == 1
    assert paused.json()['shelter']['crowd_status'] == 'paused'
    allowed = override(api, admin, drill, 'force_allow', at(clock[0] + 60)).json()
    assert allowed['routing_revision'] == 2
    assert allowed['shelter']['navigation_enabled'] is True
    clock[0] += 60
    assert occupy(api, user, drill)['crowd_status'] == 'unknown'
    again = override(api, admin, drill, 'force_pause', expiry).json()
    assert again['routing_revision'] == 3
    clock[0] += 60
    active = api.get(f'{PREFIX}/events/active', headers=admin).json()
    assert active['routing_revision'] == 4
    assert occupy(api, user, drill)['navigation_enabled'] is True
    assert override(api, admin, drill, 'auto', None).json()['routing_revision'] == 4
    marked = api.get(f'{PREFIX}/routes/{prior["route_id"]}', headers=user).json()
    assert marked['reroute_reason'] == 'road_closed'
    with closing(db.connect()) as conn:
        audit = conn.execute('SELECT * FROM v1_crowd_override_audit ORDER BY change_id').fetchall()
    assert [row['action'] for row in audit] == ['force_pause', 'force_allow', 'force_pause', 'auto']
    assert all(row['operator_id'] and row['reason'] == '測試演練分流' for row in audit)


def test_force_allow_temporarily_overrides_rating_threshold(nav, drill, clock):
    api, db = nav
    grant_admin(db, '管理員', clock=lambda: clock[0])
    admin = sign_in(api, '管理員')
    result = override(api, admin, drill, 'force_allow', at(clock[0] + 60))
    assert result.status_code == 200
    for index in range(3):
        user = sign_in(api, f'評分帳號 {index}')
        check_in = get_check_in(arrive(api, user, route(api, user, drill)['route_id']), 201)
        get_check_in(rate(api, user, check_in, 5))
    assert occupy(api, admin, drill)['crowd_status'] == 'reported'
    clock[0] += 60
    state = occupy(api, admin, drill)
    assert (state['crowd_status'], state['routing_revision']) == ('paused', 1)


def test_check_in_and_manual_pause_inbox(nav, drill, clock):
    api, db = nav
    inbox = PREFIX + '/me/notifications'

    arrived = sign_in(api, 'arrived')
    travelling = sign_in(api, 'travelling')
    grant_admin(db, 'admin')
    admin = sign_in(api, 'admin')
    completed = route(api, arrived, drill)
    active = route(api, travelling, drill)
    for status in (201, 200):
        assert arrive(api, arrived, completed['route_id']).status_code == status
    arrival_items = api.get(inbox, headers=arrived).json()['items']
    assert len(arrival_items) == 1 and arrival_items[0]['data']['type'] == 'crowd_rating_requested'
    expires = clock[0] + 120
    response = override(api, admin, drill, 'force_pause', at(expires - 1))
    assert response.status_code == 200, response.text
    response = override(api, admin, drill, 'force_pause', at(expires - 1))
    assert response.status_code == 200, response.text
    items = api.get(inbox, headers=travelling).json()['items']
    assert len(items) == 1
    assert items[0]['data'] | {'notification_id': ''} == {
        'type': 'route_changed',
        'notification_id': '',
        'route_id': active['route_id'],
        'reason': 'shelter_paused',
        'event_id': drill,
        'routing_revision': '1',
    }
