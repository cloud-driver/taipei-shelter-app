"""``/api/v1`` skeleton (B0): error format, request IDs, idempotency, cursors, UTC time, health.

Contract: ``docs/api/ANXING-API-v0.3.md`` (共通約定、錯誤與重試) and
``docs/api/anxing-openapi-v0.3.yaml``. Everything here uses the Python standard library only, so
it runs the same on macOS and Linux.

* Every request gets a UUID ``request_id`` (also sent as ``X-Request-ID``); every ``/api/v1``
  error body is ``{"code", "message", "request_id", "details"?}``.
* ``Idempotency`` replays a successful write for 24 hours. The business write and the stored
  result commit in one transaction; a failed operation leaves nothing behind, so the client can
  retry with the same key.
* ``CursorCodec`` makes opaque, HMAC-signed page cursors; a tampered cursor is ``400``.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter
from fastapi.responses import JSONResponse

PREFIX = '/api/v1'
CONTRACT_VERSION = '0.3.1'
IDEMPOTENCY_TTL = 24 * 3600
# An in-progress key older than this is treated as abandoned (the worker died mid-request).
IDEMPOTENCY_LEASE = 60
PAGE_DEFAULT, PAGE_MAX = 50, 100

STATUS_CODES = {
    400: 'BAD_REQUEST',
    401: 'AUTH_REQUIRED',
    403: 'FORBIDDEN',
    404: 'NOT_FOUND',
    405: 'METHOD_NOT_ALLOWED',
    409: 'CONFLICT',
    413: 'PAYLOAD_TOO_LARGE',
    422: 'VALIDATION_ERROR',
    429: 'RATE_LIMITED',
    500: 'INTERNAL_ERROR',
    503: 'SERVICE_UNAVAILABLE',
}
STATUS_MESSAGES = {
    400: '無法讀取 JSON 或查詢游標。',
    401: '請先登入或更新登入狀態。',
    403: '沒有權限執行此操作。',
    404: '找不到資料。',
    405: '不支援這個 HTTP 方法。',
    409: '資料狀態衝突，請重新讀取後再試。',
    413: '請求內容過大。',
    422: '欄位驗證失敗。',
    429: '操作過於頻繁，請稍後再試。',
    500: '伺服器發生錯誤，請稍後再試。',
    503: '服務暫時無法使用，請稍後再試。',
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS idempotency_keys (
 scope TEXT NOT NULL, method TEXT NOT NULL, path TEXT NOT NULL, key TEXT NOT NULL,
 request_hash TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('in_progress','done')),
 status_code INTEGER, body TEXT, created_at REAL NOT NULL, expires_at REAL NOT NULL,
 PRIMARY KEY(scope, method, path, key));
CREATE INDEX IF NOT EXISTS idempotency_expiry ON idempotency_keys(expires_at);
"""

_UUID = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


class ApiError(Exception):
    """An error rendered in the v1 format. ``code`` defaults from the HTTP status."""

    def __init__(self, status, message=None, code=None, details=None, headers=None):
        super().__init__(message or STATUS_MESSAGES.get(status, ''))
        self.status = status
        self.code = code or STATUS_CODES.get(status, 'ERROR')
        self.message = message or STATUS_MESSAGES.get(status, '發生錯誤。')
        self.details = details
        self.headers = headers or {}


def is_v1(path: str) -> bool:
    return path == PREFIX or path.startswith(PREFIX + '/')


def new_request_id() -> str:
    return str(uuid.uuid4())


def error_response(request_id, status, code, message, details=None, headers=None):
    body = {'code': code, 'message': message, 'request_id': request_id}
    if details:
        body['details'] = details
    return JSONResponse(
        body,
        status_code=status,
        headers={'Cache-Control': 'no-store', 'X-Request-ID': request_id, **(headers or {})},
    )


def api_error_response(request_id, error: ApiError):
    return error_response(
        request_id, error.status, error.code, error.message, error.details, error.headers
    )


# ---------------------------------------------------------------- time


def utc_iso(moment: datetime | None = None) -> str:
    """RFC 3339 UTC with a ``Z`` suffix and whole seconds, e.g. ``2027-01-11T02:04:00Z``."""
    moment = (moment or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    return moment.strftime('%Y-%m-%dT%H:%M:%SZ')


def parse_utc(value: str) -> datetime:
    """Parse a contract timestamp; only UTC with a ``Z`` suffix is accepted."""
    if not isinstance(value, str) or not value.endswith('Z'):
        raise ApiError(422, '時間必須是 UTC，結尾為 Z', details={'value': value})
    try:
        return datetime.fromisoformat(value[:-1] + '+00:00')
    except ValueError:
        raise ApiError(422, '時間格式錯誤', details={'value': value}) from None


# ---------------------------------------------------------------- cursors


class CursorCodec:
    """Opaque page cursors: base64url(JSON) + '.' + base64url(HMAC-SHA256)."""

    def __init__(self, secret: bytes):
        self.secret = secret

    def _sign(self, payload: bytes) -> str:
        digest = hmac.new(self.secret, payload, hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b'=').decode()

    def encode(self, position: dict) -> str:
        payload = json.dumps(position, separators=(',', ':'), sort_keys=True).encode()
        return base64.urlsafe_b64encode(payload).rstrip(b'=').decode() + '.' + self._sign(payload)

    def decode(self, cursor: str) -> dict:
        try:
            data, signature = cursor.split('.', 1)
            payload = base64.urlsafe_b64decode(data + '=' * (-len(data) % 4))
            if not hmac.compare_digest(signature, self._sign(payload)):
                raise ValueError('signature')
            position = json.loads(payload)
            if not isinstance(position, dict):
                raise ValueError('shape')
            return position
        except (ValueError, UnicodeDecodeError):
            raise ApiError(400, '分頁游標無效，請從第一頁重新查詢', code='BAD_REQUEST') from None


def page_limit(limit: int | None) -> int:
    if limit is None:
        return PAGE_DEFAULT
    if not 1 <= limit <= PAGE_MAX:
        raise ApiError(422, f'limit 必須在 1 到 {PAGE_MAX} 之間', details={'field': 'limit'})
    return limit


# ---------------------------------------------------------------- idempotency


def parse_idempotency_key(value: str | None) -> str:
    if not value:
        raise ApiError(422, '缺少 Idempotency-Key', details={'field': 'Idempotency-Key'})
    value = value.strip().lower()
    if not _UUID.match(value):
        raise ApiError(422, 'Idempotency-Key 必須是 UUID', details={'field': 'Idempotency-Key'})
    return value


def request_hash(body) -> str:
    """Hash of the request content; JSON is canonicalised so key order does not matter."""
    if isinstance(body, bytes):
        try:
            body = json.loads(body) if body else None
        except ValueError:
            return hashlib.sha256(body).hexdigest()
    canonical = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Idempotency:
    """Run a write at most once per (scope, method, path, key) and replay its result."""

    def __init__(self, db, clock=time.time):
        self.db = db
        self.clock = clock
        with db.transaction() as conn:
            _create(conn)

    def run(self, scope, method, path, key, body, operation):
        """``operation(conn)`` returns ``(status_code, json_body)`` inside the transaction.

        Returns ``(status_code, json_body, replayed)``.
        """
        digest = request_hash(body)
        ident = (scope, method.upper(), path, key)
        now = self.clock()
        with self.db.transaction() as conn:
            conn.execute('DELETE FROM idempotency_keys WHERE expires_at<=?', (now,))
            row = conn.execute(
                'SELECT * FROM idempotency_keys WHERE scope=? AND method=? AND path=? AND key=?',
                ident,
            ).fetchone()
            if row is not None:
                if row['request_hash'] != digest:
                    raise ApiError(
                        409,
                        '這個 Idempotency-Key 已用於不同內容的請求，新操作請換新的 key',
                        code='IDEMPOTENCY_KEY_REUSED',
                    )
                if row['state'] == 'done':
                    return row['status_code'], json.loads(row['body']), True
                if now - row['created_at'] < IDEMPOTENCY_LEASE:
                    raise ApiError(
                        409,
                        '同一操作仍在處理中，請稍後沿用原 key 重試',
                        code='REQUEST_IN_PROGRESS',
                        headers={'Retry-After': '2'},
                    )
                conn.execute(
                    'DELETE FROM idempotency_keys WHERE scope=? AND method=? AND path=? AND key=?',
                    ident,
                )
            conn.execute(
                'INSERT INTO idempotency_keys VALUES (?,?,?,?,?,?,?,?,?,?)',
                (*ident, digest, 'in_progress', None, None, now, now + IDEMPOTENCY_TTL),
            )
        try:
            with self.db.transaction() as conn:
                status, result = operation(conn)
                conn.execute(
                    "UPDATE idempotency_keys SET state='done', status_code=?, body=? "
                    'WHERE scope=? AND method=? AND path=? AND key=?',
                    (status, json.dumps(result, ensure_ascii=False), *ident),
                )
        except BaseException:
            with self.db.transaction() as conn:
                conn.execute(
                    'DELETE FROM idempotency_keys WHERE scope=? AND method=? AND path=? AND key=? '
                    "AND state='in_progress'",
                    ident,
                )
            raise
        return status, result, False


def _create(conn):
    for statement in SCHEMA.strip().split(';'):
        if statement.strip():
            conn.execute(statement)


# ---------------------------------------------------------------- routes


def make_router(db, public_directory):
    router = APIRouter(prefix=PREFIX, tags=['v1'])

    @router.get('/health', tags=['部署'])
    def health():
        """Ready when the database answers and the configured snapshots are readable."""
        problems = []
        try:
            conn = db.connect()
            try:
                conn.execute('SELECT 1').fetchone()
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 - any database failure means not ready
            problems.append('database')
        for name in ('catalog.json', 'walking-graph.json.gz'):
            path = os.path.join(public_directory, name)
            if not (os.path.isfile(path) and os.access(path, os.R_OK)):
                problems.append(name)
        if problems:
            raise ApiError(
                503,
                '服務尚未就緒',
                details={'unavailable': problems},
                headers={'Retry-After': '30'},
            )
        return {'status': 'ready', 'api_version': CONTRACT_VERSION}

    return router
