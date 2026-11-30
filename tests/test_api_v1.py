import re
from datetime import UTC, datetime

import pytest
from conftest import ADMIN
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.api_v1 import (
    IDEMPOTENCY_LEASE,
    IDEMPOTENCY_TTL,
    ApiError,
    CursorCodec,
    Idempotency,
    page_limit,
    parse_idempotency_key,
    parse_utc,
    utc_iso,
)
from app.db import Database
from app.main import create_app

UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')
KEY = '0b7f3c2e-3f4a-4d55-9b0e-6f1d2c3b4a59'


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert body['code'] == code
    assert body['message']
    assert UUID.match(body['request_id'])
    assert response.headers['X-Request-ID'] == body['request_id']
    assert response.headers['Cache-Control'] == 'no-store'
    assert 'Content-Security-Policy' in response.headers
    return body


# ---------------------------------------------------------------- health and error format


def test_health_is_public_and_matches_the_contract(client):
    response = client.get('/api/v1/health')
    assert response.status_code == 200
    assert response.json() == {'status': 'ready', 'api_version': '0.3.0'}
    assert UUID.match(response.headers['X-Request-ID'])
    assert response.headers['Cache-Control'] == 'no-store'


def test_health_is_503_without_the_snapshots(tmp_path):
    app = create_app(tmp_path / 'db.sqlite3', ADMIN, public_data_dir=tmp_path / 'empty')
    with TestClient(app) as client:
        body = assert_error(client.get('/api/v1/health'), 503, 'SERVICE_UNAVAILABLE')
    assert set(body['details']['unavailable']) == {'catalog.json', 'walking-graph.json.gz'}


def test_each_request_gets_its_own_request_id(client):
    ids = {client.get('/api/v1/health').headers['X-Request-ID'] for _ in range(3)}
    assert len(ids) == 3


def test_unknown_path_and_wrong_method_use_the_v1_error_format(client):
    assert_error(client.get('/api/v1/no-such-thing'), 404, 'NOT_FOUND')
    assert_error(client.post('/api/v1/health'), 405, 'METHOD_NOT_ALLOWED')


def test_guard_errors_use_the_v1_format_with_security_headers(client):
    cross = client.post('/api/v1/health', headers={'Origin': 'https://evil.example'})
    assert_error(cross, 403, 'FORBIDDEN')
    big = client.post(
        '/api/v1/health', content=b'x' * 40_000, headers={'Content-Type': 'application/json'}
    )
    assert_error(big, 413, 'PAYLOAD_TOO_LARGE')


def test_legacy_api_keeps_its_old_error_format(client):
    response = client.post('/api/public/route', headers={'Origin': 'https://evil.example'})
    assert response.status_code == 403
    assert response.json() == {'detail': {'message': '不允許跨來源寫入'}}
    assert 'Content-Security-Policy' in response.headers  # previously missing on early refusals
    assert 'X-Request-ID' not in response.headers


class Echo(BaseModel):
    count: int


@pytest.fixture
def echo_client(tmp_path):
    """The app plus throwaway v1 routes that exercise validation and unexpected errors."""
    app = create_app(tmp_path / 'db.sqlite3', ADMIN)

    @app.post('/api/v1/test-echo')
    def echo(body: Echo):
        return body

    @app.get('/api/v1/test-crash')
    def crash():
        raise RuntimeError('boom with a secret token abc123')

    @app.get('/api/v1/test-conflict')
    def conflict():
        raise ApiError(409, '目的地暫停導航', code='DESTINATION_UNAVAILABLE', details={'r': 1})

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_validation_errors_list_fields(echo_client):
    body = assert_error(
        echo_client.post('/api/v1/test-echo', json={'count': 'many'}), 422, 'VALIDATION_ERROR'
    )
    assert body['details']['fields'][0]['field'] == 'body.count'


def test_api_error_carries_code_and_details(echo_client):
    body = assert_error(echo_client.get('/api/v1/test-conflict'), 409, 'DESTINATION_UNAVAILABLE')
    assert body['details'] == {'r': 1}


def test_unexpected_errors_do_not_leak_internals(echo_client):
    response = echo_client.get('/api/v1/test-crash')
    body = assert_error(response, 500, 'INTERNAL_ERROR')
    assert 'abc123' not in response.text and 'boom' not in body['message']


# ---------------------------------------------------------------- time, cursors, page size


def test_utc_format_and_parsing():
    moment = datetime(2027, 1, 11, 2, 4, 0, 123456, tzinfo=UTC)
    assert utc_iso(moment) == '2027-01-11T02:04:00Z'
    assert parse_utc('2027-01-11T02:04:00Z') == moment.replace(microsecond=0)
    for bad in ('2027-01-11T10:04:00+08:00', '2027-01-11 02:04', 'yesterday Z'):
        with pytest.raises(ApiError) as error:
            parse_utc(bad)
        assert error.value.status == 422


def test_cursor_round_trip_and_tampering():
    codec = CursorCodec(b'k' * 32)
    cursor = codec.encode({'after': 'SA106-0033', 'n': 50})
    assert codec.decode(cursor) == {'after': 'SA106-0033', 'n': 50}
    other = CursorCodec(b'x' * 32)
    for bad in (cursor[:-2] + 'AA', 'not-a-cursor', '', other.encode({'after': 'x'})):
        with pytest.raises(ApiError) as error:
            codec.decode(bad)
        assert (error.value.status, error.value.code) == (400, 'BAD_REQUEST')


def test_page_limit_bounds():
    assert page_limit(None) == 50
    assert page_limit(100) == 100
    for bad in (0, 101):
        with pytest.raises(ApiError):
            page_limit(bad)


def test_idempotency_key_must_be_a_uuid():
    assert parse_idempotency_key(KEY.upper()) == KEY
    for bad in (None, '', 'abc', KEY + 'x'):
        with pytest.raises(ApiError) as error:
            parse_idempotency_key(bad)
        assert error.value.status == 422


# ---------------------------------------------------------------- idempotency store


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def store(tmp_path):
    db = Database(tmp_path / 'idem.sqlite3')
    with db.transaction() as conn:
        conn.execute('CREATE TABLE things (id INTEGER PRIMARY KEY, name TEXT)')
    clock = Clock()
    return db, Idempotency(db, clock=clock), clock


def insert(name):
    def operation(conn):
        cursor = conn.execute('INSERT INTO things (name) VALUES (?)', (name,))
        return 201, {'id': cursor.lastrowid, 'name': name}

    return operation


def count(db):
    conn = db.connect()
    try:
        return conn.execute('SELECT COUNT(*) FROM things').fetchone()[0]
    finally:
        conn.close()


def test_replay_returns_the_first_result_without_writing_again(store):
    db, idem, _ = store
    first = idem.run('user-1', 'post', '/api/v1/things', KEY, {'name': 'a', 'n': 1}, insert('a'))
    # Same content in a different key order is the same request.
    again = idem.run('user-1', 'POST', '/api/v1/things', KEY, {'n': 1, 'name': 'a'}, insert('a'))
    assert first == (201, {'id': 1, 'name': 'a'}, False)
    assert again == (201, {'id': 1, 'name': 'a'}, True)
    assert count(db) == 1


def test_same_key_with_different_content_is_rejected(store):
    _, idem, _ = store
    idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))
    with pytest.raises(ApiError) as error:
        idem.run('user-1', 'POST', '/p', KEY, {'name': 'b'}, insert('b'))
    assert (error.value.status, error.value.code) == (409, 'IDEMPOTENCY_KEY_REUSED')


def test_keys_are_scoped_by_user_and_path(store):
    db, idem, _ = store
    idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))
    idem.run('user-2', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))
    idem.run('user-1', 'POST', '/q', KEY, {'name': 'a'}, insert('a'))
    assert count(db) == 3


def test_failed_operation_rolls_back_and_allows_a_retry(store):
    db, idem, _ = store

    def half_done(conn):
        conn.execute("INSERT INTO things (name) VALUES ('partial')")
        raise ApiError(409, 'conflict', code='NO_ROUTE')

    with pytest.raises(ApiError):
        idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, half_done)
    assert count(db) == 0  # the write and the key share one transaction
    assert idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))[2] is False
    assert count(db) == 1


def test_in_progress_key_blocks_until_its_lease_ends(store):
    db, idem, clock = store
    with db.transaction() as conn:
        conn.execute(
            'INSERT INTO idempotency_keys VALUES (?,?,?,?,?,?,?,?,?,?)',
            ('user-1', 'POST', '/p', KEY, _hash({'name': 'a'}), 'in_progress', None, None,
             clock.now, clock.now + IDEMPOTENCY_TTL),
        )  # fmt: skip
    with pytest.raises(ApiError) as error:
        idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))
    assert error.value.code == 'REQUEST_IN_PROGRESS'
    assert error.value.headers['Retry-After']
    clock.now += IDEMPOTENCY_LEASE + 1  # the worker that held it is gone
    assert idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))[2] is False


def test_results_expire_after_24_hours(store):
    db, idem, clock = store
    idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))
    clock.now += IDEMPOTENCY_TTL + 1
    assert idem.run('user-1', 'POST', '/p', KEY, {'name': 'a'}, insert('a'))[2] is False
    assert count(db) == 2


def _hash(body):
    from app.api_v1 import request_hash

    return request_hash(body)
