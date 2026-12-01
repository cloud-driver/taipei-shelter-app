import uuid
from contextlib import closing

import pytest
import test_v1_navigation as nav_tests
from test_v1_earthquakes import load
from test_v1_navigation import assert_error, post_route, sign_in
from test_v1_notifications import INBOX
from test_v1_presence import arrive, at

from app import v1_earthquakes as cwa
from app.v1_auth import grant_admin

nav = nav_tests.nav
clock = nav_tests.clock
snapshots = nav_tests.snapshots
PREFIX = '/api/v1'
ADMIN = PREFIX + '/admin/events'


@pytest.fixture
def operator(nav, clock):
    api, db = nav
    grant_admin(db, 'admin', clock=lambda: clock[0])
    return sign_in(api, 'admin')


def post(api, path, headers, payload, key=None):
    return api.post(
        path, json=payload, headers={**headers, 'Idempotency-Key': key or str(uuid.uuid4())}
    )


def start(api, operator, clock, **override):
    payload = {
        'mode': 'drill',
        'title': '臺北演練',
        'starts_at': at(clock[0]),
        'ends_at': at(clock[0] + 1800),
        'earthquake_id': None,
        'reason': '課程演練',
    }
    return post(api, ADMIN, operator, payload | override)


def test_drill_start_overlap_idempotency_and_end(nav, clock, operator):
    api, db = nav
    member = sign_in(api)
    assert_error(start(api, member, clock), 403, 'FORBIDDEN')
    assert_error(start(api, operator, clock, districts=['新北市']), 422, 'VALIDATION_ERROR')
    assert_error(start(api, operator, clock, shelter_ids=['unmapped']), 422, 'VALIDATION_ERROR')
    data = {
        'mode': 'drill',
        'title': '臺北演練',
        'starts_at': at(clock[0]),
        'ends_at': at(clock[0] + 1800),
        'earthquake_id': None,
        'reason': '課程演練',
        'districts': ['大安區'],
        'shelter_ids': ['outside-selection'],
    }
    key = str(uuid.uuid4())
    created = post(api, ADMIN, operator, data, key)
    assert created.status_code == 201, created.text
    event = created.json()
    assert post(api, ADMIN, operator, data, key).json() == event
    assert_error(
        post(api, ADMIN, operator, data | {'title': '變更'}, key), 409, 'IDEMPOTENCY_KEY_REUSED'
    )
    assert_error(start(api, operator, clock), 409, 'EVENT_ALREADY_ACTIVE')
    event_id = event['event_id']
    params = {'event_id': event_id}
    shelters = api.get(PREFIX + '/shelters', headers=member, params=params).json()['items']
    assert {site['shelter_id'] for site in shelters} == {
        'park-a',
        'shelter-b',
        'refuge-c',
        'outside-selection',
    }
    route = post_route(api, member, event_id).json()
    checkin = arrive(api, member, route['route_id']).json()
    walking = sign_in(api, 'walking')
    next_route = post_route(api, walking, event_id).json()
    clock[0] += 1
    url = f'{ADMIN}/{event_id}/end'
    closed = api.post(url, headers=operator, json={'reason': '演練完成'})
    assert closed.status_code == 200 and closed.json()['ends_at'] == at(clock[0])
    assert api.post(url, headers=operator, json={'reason': '重送'}).json() == closed.json()
    expired = api.get(f'{PREFIX}/routes/{next_route["route_id"]}', headers=walking).json()
    assert expired['status'] == 'expired'
    presence = api.get(f'{PREFIX}/check-ins/{checkin["check_in_id"]}', headers=member).json()
    assert presence['status'] == 'departed' and presence['departed_at'] == at(clock[0])
    assert presence['departure_method'] == 'event_ended'
    assert_error(api.get(f'{PREFIX}/events/active', headers=member), 404, 'NO_ACTIVE_EVENT')
    with closing(db.connect()) as conn:
        assert [
            r[0] for r in conn.execute('SELECT action FROM v1_event_audit ORDER BY change_id')
        ] == ['start', 'end']
    assert start(api, operator, clock).status_code == 201


def test_real_mode_opening_and_reroute(nav, clock, operator):
    api, db = nav
    member = sign_in(api)
    kwargs = {
        'mode': 'real',
        'earthquake_id': str(uuid.uuid4()),
        'starts_at': None,
        'ends_at': None,
        'districts': ['大安區'],
    }
    assert_error(start(api, operator, clock, **kwargs), 404, 'NOT_FOUND')
    fixtures = load()
    cwa.sync_once(db, fixtures.__getitem__, lambda: clock[0])
    report = api.get(PREFIX + '/earthquakes', headers=member).json()['items'][0]
    created = start(api, operator, clock, **(kwargs | {'earthquake_id': report['earthquake_id']}))
    assert created.status_code == 201, created.text
    event = created.json()
    assert event['ends_at'] is None and '119' in event['notice']
    event_id = event['event_id']
    params = {'event_id': event_id}
    rows = api.get(PREFIX + '/shelters', headers=member, params=params).json()['items']
    indoor = next(row for row in rows if row['kind'] == 'shelter')
    indoor_id = indoor['shelter_id']
    assert indoor['navigation_disabled_reason'] == 'opening_unconfirmed'
    assert all(row['navigation_enabled'] for row in rows if row['kind'] == 'refuge')
    assert post_route(api, member, event_id).json()['shelter_id'] != indoor_id
    assert_error(
        post_route(api, member, event_id, destination_shelter_id=indoor_id),
        409,
        'DESTINATION_UNAVAILABLE',
    )
    url = f'{PREFIX}/admin/shelters/{indoor_id}/opening'
    body = {
        'event_id': event_id,
        'status': 'open',
        'basis_source': '區公所公告',
        'basis_url': None,
        'basis_published_at': at(clock[0]),
        'reason': '記錄公告',
        'expected_version': None,
    }
    assert_error(api.put(url, headers=member, json=body), 403, 'FORBIDDEN')
    assert_error(
        api.put(url, headers=operator, json=body | {'basis_source': None}), 422, 'VALIDATION_ERROR'
    )
    assert_error(
        api.put(f'{PREFIX}/admin/shelters/park-a/opening', headers=operator, json=body),
        422,
        'OPENING_NOT_APPLICABLE',
    )
    opened = api.put(url, headers=operator, json=body)
    assert opened.status_code == 200, opened.text
    assert opened.json()['shelter']['navigation_enabled']
    assert opened.json()['shelter']['opening']['version'] == 1
    assert_error(api.put(url, headers=operator, json=body), 409, 'VERSION_CONFLICT')
    route = post_route(api, member, event_id, destination_shelter_id=indoor_id)
    assert route.status_code == 201, route.text
    cleared = api.put(
        url,
        headers=operator,
        json=body
        | {
            'status': 'unknown',
            'basis_source': None,
            'basis_published_at': None,
            'expected_version': 1,
        },
    )
    assert cleared.status_code == 200 and not cleared.json()['shelter']['navigation_enabled']
    assert cleared.json()['shelter']['opening'] is None
    inbox = api.get(INBOX, headers=member).json()['items']
    assert len(inbox) == 1 and inbox[0]['data']['reason'] == 'shelter_unavailable'
    assert inbox[0]['expires_at'] is None
    reopened = api.put(url, headers=operator, json=body)
    assert reopened.json()['shelter']['opening']['version'] == 3
    ended = api.post(f'{ADMIN}/{event_id}/end', headers=operator, json={'reason': '結束分流'})
    assert ended.status_code == 200 and ended.json()['ends_at'] == at(clock[0])
    assert api.get(INBOX, headers=member).json()['items'][0]['expires_at'] == at(clock[0])


def test_announcement_review_pagination_and_delivery(nav, operator, clock):
    api, _ = nav
    event = start(api, operator, clock).json()['event_id']
    member = sign_in(api, 'travelling')
    present = sign_in(api, 'present')
    outsider = sign_in(api, 'outsider')
    assert post_route(api, member, event).status_code == 201
    route = post_route(api, present, event).json()
    assert arrive(api, present, route['route_id']).status_code == 201
    publish = f'{ADMIN}/{event}/announcements'
    body = {'title': '場所更新', 'body': '請查看 App 內場所資訊。\n公告後續內容。'}
    assert_error(post(api, publish, member, body), 403, 'FORBIDDEN')
    assert_error(
        post(api, publish, operator, body | {'body': '消防局發布疏散命令'}),
        422,
        'ANNOUNCEMENT_LOOKS_OFFICIAL',
    )
    assert_error(
        post(api, publish, operator, body | {'title': '地震　速報'}),
        422,
        'ANNOUNCEMENT_LOOKS_OFFICIAL',
    )
    key = str(uuid.uuid4())
    created = post(api, publish, operator, body, key)
    assert created.status_code == 201, created.text
    assert post(api, publish, operator, body, key).json() == created.json()
    clock[0] += 1
    second = post(api, publish, operator, body).json()
    path = f'{PREFIX}/events/{event}/announcements'
    first_page = api.get(path, headers=outsider, params={'limit': 1}).json()
    assert first_page['items'] == [second]
    last = api.get(
        path, headers=member, params={'limit': 1, 'cursor': first_page['next_cursor']}
    ).json()
    assert last['items'] == [created.json()]
    direct = api.get(
        path, headers=member, params={'announcement_id': created.json()['announcement_id']}
    )
    assert direct.json()['items'] == [created.json()]
    for recipient in (member, present):
        inbox = api.get(INBOX, headers=recipient).json()['items']
        announcements = [item for item in inbox if item['data']['type'] == 'event_announcement']
        assert len(announcements) == 2
        assert all(
            item['summary'] == {'announcement_line': '請查看 App 內場所資訊。'}
            for item in announcements
        )
    assert api.get(INBOX, headers=outsider).json()['items'] == []
    assert (
        api.post(f'{ADMIN}/{event}/end', headers=operator, json={'reason': '結束'}).status_code
        == 200
    )
    assert_error(post(api, publish, operator, body), 409, 'EVENT_NOT_ACTIVE')
    assert api.get(path, headers=member).status_code == 200
