import json
import time
import uuid

import jwt
import pytest
from conftest import ADMIN
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from app.cli import prune
from app.db import Database
from app.main import create_app
from app.security import digest
from app.v1_auth import ACCESS_TTL, SESSION_LIFETIME, GoogleVerifier, create_tables, grant_admin

CLIENT_ID = 'test-client.apps.googleusercontent.com'
DEVICE = str(uuid.uuid4())


class Clock:
    def __init__(self):
        self.now = time.time()

    def __call__(self):
        return self.now


def new_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwk(private_key, kid):
    data = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    return {**data, 'kid': kid, 'alg': 'RS256', 'use': 'sig'}


class Google:
    """A stand-in for Google: signs ID tokens and serves its public keys."""

    def __init__(self):
        self.key = new_key()
        self.kid = 'key-1'
        self.fetches = 0

    def jwks(self):
        self.fetches += 1
        return {'keys': [jwk(self.key, self.kid)]}, 3600

    def token(self, sub='google-sub-1', **overrides):
        now = int(time.time())
        claims = {
            'iss': 'https://accounts.google.com',
            'aud': CLIENT_ID,
            'sub': sub,
            'iat': now,
            'exp': now + 3600,
            'email': 'someone@example.com',  # present in real tokens; must never be stored
        }
        claims.update(overrides)
        key = overrides.pop('_key', None) if '_key' in overrides else self.key
        claims.pop('_key', None)
        headers = {'kid': overrides.pop('_kid', self.kid)}
        claims.pop('_kid', None)
        return jwt.encode(claims, key, algorithm='RS256', headers=headers)


@pytest.fixture
def google():
    return Google()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def app_db(tmp_path, google, clock):
    verifier = GoogleVerifier([CLIENT_ID], fetch=google.jwks, clock=clock)
    path = tmp_path / 'v1.sqlite3'
    app = create_app(path, ADMIN, google_verifier=verifier, clock=clock)
    with TestClient(app) as client:
        yield client, Database(path)


@pytest.fixture
def api(app_db):
    return app_db[0]


def sign_in(api, google, sub='google-sub-1', device=None):
    response = api.post(
        '/api/v1/auth/google',
        json={'id_token': google.token(sub), 'device_id': device or str(uuid.uuid4())},
    )
    assert response.status_code == 200, response.text
    return response.json()


def bearer(session):
    return {'Authorization': 'Bearer ' + session['access_token']}


def error_code(response):
    return response.json()['code']


# ---------------------------------------------------------------- sign-in


def test_sign_in_creates_a_member_and_a_session(api, google, clock, app_db):
    session = sign_in(api, google, device=DEVICE)
    assert session['token_type'] == 'Bearer'
    assert session['user']['role'] == 'member'
    uuid.UUID(session['user']['user_id'])
    assert session['access_expires_at'].endswith('Z') and session['refresh_expires_at'].endswith(
        'Z'
    )
    me = api.get('/api/v1/me', headers=bearer(session))
    assert me.json() == session['user']
    # Same Google account on another device: same user, both sessions work.
    other = sign_in(api, google, device=str(uuid.uuid4()))
    assert other['user']['user_id'] == session['user']['user_id']
    assert api.get('/api/v1/me', headers=bearer(session)).status_code == 200
    # Only the Google sub is kept; tokens are stored as digests.
    conn = app_db[1].connect()
    try:
        columns = [r[1] for r in conn.execute('PRAGMA table_info(v1_users)')]
        stored = json.dumps([dict(r) for r in conn.execute('SELECT * FROM v1_sessions')])
    finally:
        conn.close()
    assert 'email' not in columns
    assert session['access_token'] not in stored and session['refresh_token'] not in stored


def test_new_sign_in_on_a_device_replaces_the_earlier_session(api, google):
    first = sign_in(api, google, 'sub-a', DEVICE)
    second = sign_in(api, google, 'sub-b', DEVICE)  # someone else signs in on the same phone
    assert error_code(api.get('/api/v1/me', headers=bearer(first))) == 'AUTH_REQUIRED'
    assert (
        api.post('/api/v1/auth/refresh', json={'refresh_token': first['refresh_token']}).status_code
        == 401
    )
    assert api.get('/api/v1/me', headers=bearer(second)).status_code == 200


def test_device_uuid_is_case_insensitive(api, google, app_db):
    device = 'abcdefab-cdef-4abc-abcd-efabcdefabcd'
    first = sign_in(api, google, 'sub-a', device)
    second = sign_in(api, google, 'sub-b', device.upper())
    assert api.get('/api/v1/me', headers=bearer(first)).status_code == 401
    assert api.get('/api/v1/me', headers=bearer(second)).status_code == 200
    conn = app_db[1].connect()
    try:
        assert {row['device_id'] for row in conn.execute('SELECT device_id FROM v1_sessions')} == {
            device
        }
    finally:
        conn.close()


@pytest.mark.parametrize(
    'change',
    [
        {'aud': 'someone-else'},
        {'iss': 'https://evil.example'},
        {'exp': int(time.time()) - 3600, 'iat': int(time.time()) - 7200},
        {'iat': int(time.time()) + 3600},
        {'sub': ''},
        {'_key': 'other-key'},
        {'_kid': 'unknown-kid'},
    ],
)
def test_invalid_google_tokens_are_rejected(api, google, change):
    if change.get('_key') == 'other-key':
        change = {'_key': new_key()}
    token = google.token(**change)
    response = api.post('/api/v1/auth/google', json={'id_token': token, 'device_id': DEVICE})
    assert response.status_code == 401
    assert error_code(response) == 'GOOGLE_TOKEN_INVALID'


def test_unsigned_and_hmac_tokens_are_rejected(api, google):
    claims = {
        'iss': 'accounts.google.com',
        'aud': CLIENT_ID,
        'sub': 'x',
        'iat': int(time.time()),
        'exp': int(time.time()) + 60,
    }
    for token in (
        jwt.encode(claims, None, algorithm='none'),
        jwt.encode(
            claims,
            'secret-secret-secret-secret-secret',
            algorithm='HS256',
            headers={'kid': 'key-1'},
        ),
        'not.a.token',
    ):
        response = api.post('/api/v1/auth/google', json={'id_token': token, 'device_id': DEVICE})
        assert error_code(response) == 'GOOGLE_TOKEN_INVALID'


def test_google_key_rotation_refetches_once(api, google):
    sign_in(api, google)
    fetches = google.fetches
    google.key, google.kid = new_key(), 'key-2'
    sign_in(api, google)
    assert google.fetches == fetches + 1


def test_sign_in_needs_a_configured_client_id(tmp_path, google):
    app = create_app(tmp_path / 'db.sqlite3', ADMIN)  # no SHELTER_GOOGLE_CLIENT_IDS
    with TestClient(app) as client:
        response = client.post(
            '/api/v1/auth/google', json={'id_token': google.token(), 'device_id': DEVICE}
        )
    assert response.status_code == 503 and error_code(response) == 'SERVICE_UNAVAILABLE'


def test_bad_request_bodies(api):
    response = api.post('/api/v1/auth/google', json={'id_token': 'x', 'device_id': 'not-a-uuid'})
    assert response.status_code == 422 and error_code(response) == 'VALIDATION_ERROR'
    assert 'x' not in json.dumps(response.json()['details'])  # never echo the token


def test_malformed_json_uses_400_only_in_v1(api):
    headers = {'Content-Type': 'application/json'}
    for path in ('/api/v1/auth/google', '/api/v1/auth/refresh'):
        response = api.post(path, content='{', headers=headers)
        assert response.status_code == 400 and error_code(response) == 'BAD_REQUEST'
        assert response.json()['request_id'] == response.headers['X-Request-ID']
    legacy = api.post('/api/auth/login', content='{', headers=headers)
    assert legacy.status_code == 422
    assert legacy.json()['detail']['fields']


def test_sign_in_is_rate_limited(api, google):
    for _ in range(20):
        api.post('/api/v1/auth/google', json={'id_token': 'bad', 'device_id': DEVICE})
    response = api.post('/api/v1/auth/google', json={'id_token': 'bad', 'device_id': DEVICE})
    assert response.status_code == 429 and response.headers['Retry-After']


# ---------------------------------------------------------------- sessions


def test_access_token_expires_and_refresh_rotates(api, google, clock):
    session = sign_in(api, google)
    clock.now += ACCESS_TTL + 1
    assert error_code(api.get('/api/v1/me', headers=bearer(session))) == 'SESSION_EXPIRED'
    renewed = api.post('/api/v1/auth/refresh', json={'refresh_token': session['refresh_token']})
    assert renewed.status_code == 200
    renewed = renewed.json()
    assert renewed['refresh_token'] != session['refresh_token']
    assert renewed['refresh_expires_at'] == session['refresh_expires_at']  # fixed 30-day end
    assert api.get('/api/v1/me', headers=bearer(renewed)).status_code == 200


def test_reusing_a_rotated_refresh_token_revokes_the_session(api, google):
    session = sign_in(api, google)
    renewed = api.post(
        '/api/v1/auth/refresh', json={'refresh_token': session['refresh_token']}
    ).json()
    replay = api.post('/api/v1/auth/refresh', json={'refresh_token': session['refresh_token']})
    assert replay.status_code == 401 and error_code(replay) == 'REFRESH_INVALID'
    assert error_code(api.get('/api/v1/me', headers=bearer(renewed))) == 'AUTH_REQUIRED'
    again = api.post('/api/v1/auth/refresh', json={'refresh_token': renewed['refresh_token']})
    assert error_code(again) == 'REFRESH_INVALID'


def refresh_with(api, session):
    return api.post('/api/v1/auth/refresh', json={'refresh_token': session['refresh_token']})


def test_reusing_a_refresh_token_from_two_rotations_ago_revokes_latest_tokens(api, google):
    first = sign_in(api, google)
    second = refresh_with(api, first).json()
    latest = refresh_with(api, second).json()
    replay = refresh_with(api, first)
    assert replay.status_code == 401 and error_code(replay) == 'REFRESH_INVALID'
    access = api.get('/api/v1/me', headers=bearer(latest))
    assert access.status_code == 401 and error_code(access) == 'AUTH_REQUIRED'
    refresh = refresh_with(api, latest)
    assert refresh.status_code == 401 and error_code(refresh) == 'REFRESH_INVALID'


def test_existing_session_keeps_replay_detection_after_migration(api, google, app_db):
    first = sign_in(api, google)
    latest = refresh_with(api, first).json()
    retired_hash = digest(first['refresh_token'])
    db = app_db[1]
    with db.transaction() as conn:
        conn.execute('DELETE FROM v1_retired_refresh WHERE refresh_hash=?', (retired_hash,))
        conn.execute(
            'UPDATE v1_sessions SET previous_refresh_hash=? WHERE access_hash=?',
            (retired_hash, digest(latest['access_token'])),
        )
    create_tables(db)
    create_tables(db)
    assert error_code(refresh_with(api, first)) == 'REFRESH_INVALID'
    assert error_code(api.get('/api/v1/me', headers=bearer(latest))) == 'AUTH_REQUIRED'


def test_prune_deletes_retired_tokens_only_for_expired_sessions(api, google, clock, app_db):
    expiring = sign_in(api, google)
    assert refresh_with(api, expiring).status_code == 200
    cutoff = clock.now + SESSION_LIFETIME
    clock.now += 60
    live = sign_in(api, google)
    assert refresh_with(api, live).status_code == 200
    db = app_db[1]
    prune(db, now=cutoff)
    conn = db.connect()
    try:
        hashes = {row['refresh_hash'] for row in conn.execute('SELECT * FROM v1_retired_refresh')}
    finally:
        conn.close()
    assert hashes == {digest(live['refresh_token'])}


def test_prune_removes_expired_or_revoked_sessions_and_their_retired_tokens(
    api, google, clock, app_db
):
    db = app_db[1]
    now = clock.now
    revoked_cutoff = now - 7 * 86400
    cases = [
        ('expired', now, None),
        ('revoked', now + 60, revoked_cutoff),
        ('recent', now + 60, revoked_cutoff + 1),
        ('active', now + 1, None),
    ]
    kept_devices = set()
    kept_hashes = set()
    for name, expires_at, revoked_at in cases:
        device = str(uuid.uuid4())
        first = sign_in(api, google, name, device)
        latest = refresh_with(api, first).json()
        with db.transaction() as conn:
            conn.execute(
                'UPDATE v1_sessions SET expires_at=?, revoked_at=? WHERE access_hash=?',
                (expires_at, revoked_at, digest(latest['access_token'])),
            )
        if name in ('recent', 'active'):
            kept_devices.add(device)
            kept_hashes.add(digest(first['refresh_token']))

    prune(db, now=now)
    conn = db.connect()
    try:
        assert {
            row['device_id'] for row in conn.execute('SELECT device_id FROM v1_sessions')
        } == kept_devices
        assert {
            row['refresh_hash']
            for row in conn.execute('SELECT refresh_hash FROM v1_retired_refresh')
        } == kept_hashes
    finally:
        conn.close()


def test_session_ends_after_thirty_days(api, google, clock):
    session = sign_in(api, google)
    clock.now += SESSION_LIFETIME + 1
    response = api.post('/api/v1/auth/refresh', json={'refresh_token': session['refresh_token']})
    assert error_code(response) == 'REFRESH_INVALID'


def test_logout_revokes_the_session(api, google):
    session = sign_in(api, google)
    assert api.post('/api/v1/auth/logout', headers=bearer(session)).status_code == 204
    assert error_code(api.get('/api/v1/me', headers=bearer(session))) == 'AUTH_REQUIRED'
    response = api.post('/api/v1/auth/refresh', json={'refresh_token': session['refresh_token']})
    assert error_code(response) == 'REFRESH_INVALID'


@pytest.mark.parametrize('header', [None, 'Basic abc', 'Bearer ', 'Bearer nonsense'])
def test_missing_or_unknown_tokens(api, header):
    headers = {'Authorization': header} if header is not None else {}
    response = api.get('/api/v1/me', headers=headers)
    assert response.status_code == 401 and error_code(response) == 'AUTH_REQUIRED'
    assert response.json()['request_id'] == response.headers['X-Request-ID']


def test_legacy_guest_tokens_do_not_work_in_v1(api):
    guest = api.post('/api/guest').json()['token']
    response = api.get('/api/v1/me', headers={'Authorization': 'Bearer ' + guest})
    assert error_code(response) == 'AUTH_REQUIRED'


# ---------------------------------------------------------------- roles


def test_admin_endpoints_need_the_admin_role(api, google):
    member = sign_in(api, google, 'member-sub')
    response = api.get('/api/v1/admin/users', headers=bearer(member))
    assert response.status_code == 403 and error_code(response) == 'FORBIDDEN'


def make_admin(api, google, app_db, sub='admin-sub'):
    grant_admin(app_db[1], sub)
    return sign_in(api, google, sub)


def test_list_users_with_filters_and_pages(api, google, app_db):
    admin = make_admin(api, google, app_db)
    for i in range(3):
        sign_in(api, google, f'member-{i}')
    first = api.get('/api/v1/admin/users?role=member&limit=2', headers=bearer(admin)).json()
    assert len(first['items']) == 2 and first['next_cursor']
    second = api.get(
        f'/api/v1/admin/users?role=member&limit=2&cursor={first["next_cursor"]}',
        headers=bearer(admin),
    ).json()
    assert len(second['items']) == 1 and second['next_cursor'] is None
    ids = [u['user_id'] for u in first['items'] + second['items']]
    assert ids == sorted(ids) and len(set(ids)) == 3
    assert all(set(u) == {'user_id', 'role', 'status', 'version'} for u in first['items'])
    mixed = api.get(
        f'/api/v1/admin/users?role=admin&limit=2&cursor={first["next_cursor"]}',
        headers=bearer(admin),
    )
    assert mixed.status_code == 400 and error_code(mixed) == 'BAD_REQUEST'


def test_admin_users_rejects_empty_cursor(api, google, app_db):
    grant_admin(app_db[1], 'admin-sub')
    admin = sign_in(api, google, 'admin-sub')
    response = api.get('/api/v1/admin/users?cursor=', headers=bearer(admin))
    assert response.status_code == 400 and error_code(response) == 'BAD_REQUEST'


def test_admin_user_lookups_accept_uppercase_uuid(api, google, app_db):
    grant_admin(app_db[1], 'admin-sub')
    admin = sign_in(api, google, 'admin-sub')
    member = sign_in(api, google, 'member-sub')
    user_id = member['user']['user_id']
    headers = bearer(admin)
    selected = api.get(f'/api/v1/admin/users?user_id={user_id.upper()}', headers=headers)
    assert selected.status_code == 200
    assert [item['user_id'] for item in selected.json()['items']] == [user_id]
    edited = api.patch(
        f'/api/v1/admin/users/{user_id.upper()}/access',
        headers=headers,
        json={'role': 'member', 'status': 'disabled', 'expected_version': 1, 'reason': '測試'},
    )
    assert edited.status_code == 200 and edited.json()['user_id'] == user_id


def test_access_changes_need_the_current_version_and_revoke_sessions(api, google, app_db):
    admin = make_admin(api, google, app_db)
    member = sign_in(api, google, 'member-sub')
    uid = member['user']['user_id']
    url = f'/api/v1/admin/users/{uid}/access'
    body = {'role': 'member', 'status': 'disabled', 'expected_version': 2, 'reason': '測試'}
    conflict = api.patch(url, json=body, headers=bearer(admin))
    assert conflict.status_code == 409 and error_code(conflict) == 'VERSION_CONFLICT'
    body['expected_version'] = 1
    changed = api.patch(url, json=body, headers=bearer(admin))
    assert changed.json() == {'user_id': uid, 'role': 'member', 'status': 'disabled', 'version': 2}
    assert error_code(api.get('/api/v1/me', headers=bearer(member))) == 'AUTH_REQUIRED'
    again = api.post(
        '/api/v1/auth/google', json={'id_token': google.token('member-sub'), 'device_id': DEVICE}
    )
    assert again.status_code == 403 and error_code(again) == 'ACCOUNT_DISABLED'
    missing = api.patch(
        f'/api/v1/admin/users/{uuid.uuid4()}/access', json=body, headers=bearer(admin)
    )
    assert missing.status_code == 404
    conn = app_db[1].connect()
    try:
        audit = conn.execute(
            'SELECT * FROM v1_access_audit WHERE target_user_id=?', (uid,)
        ).fetchall()
    finally:
        conn.close()
    assert len(audit) == 1 and audit[0]['reason'] == '測試'
    assert audit[0]['actor'] == admin['user']['user_id']


def test_the_last_active_admin_is_kept(api, google, app_db):
    admin = make_admin(api, google, app_db)
    me = admin['user']['user_id']
    version = api.get(f'/api/v1/admin/users?user_id={me}', headers=bearer(admin)).json()['items'][
        0
    ]['version']
    demote = {'role': 'member', 'status': 'active', 'expected_version': version, 'reason': '交接'}
    blocked = api.patch(f'/api/v1/admin/users/{me}/access', json=demote, headers=bearer(admin))
    assert blocked.status_code == 409 and error_code(blocked) == 'LAST_ACTIVE_ADMIN'
    other = sign_in(api, google, 'second-admin')
    promote = {'role': 'admin', 'status': 'active', 'expected_version': 1, 'reason': '新增'}
    assert (
        api.patch(
            f'/api/v1/admin/users/{other["user"]["user_id"]}/access',
            json=promote,
            headers=bearer(admin),
        ).status_code
        == 200
    )
    assert (
        api.patch(
            f'/api/v1/admin/users/{me}/access', json=demote, headers=bearer(admin)
        ).status_code
        == 200
    )


def test_cli_grants_the_first_admin(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('SHELTER_DATA_DIR', str(tmp_path))
    monkeypatch.delenv('SHELTER_ADMIN_TOKEN', raising=False)
    assert cli_main(['v1-grant-admin', 'operator-verified-sub']) == 0
    granted = json.loads(capsys.readouterr().out)
    assert granted['role'] == 'admin' and granted['status'] == 'active'
    db = Database(tmp_path / 'shelter.sqlite3')
    create_tables(db)
    again = grant_admin(db, 'operator-verified-sub')
    assert again['user_id'] == granted['user_id'] and again['version'] == 2
