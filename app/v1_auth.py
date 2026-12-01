"""B1: Google sign-in, App sessions and account roles under ``/api/v1``.

Contract: ``docs/api/ANXING-API-v0.4.md`` (第一人｜帳號) and the OpenAPI schemas ``GoogleLogin``,
``Session``, ``User``, ``AdminUser``, ``AccountAccessInput``.

* **Google ID token**: RS256 signature checked with Google's published keys (fetched over HTTPS
  and cached for the time Google's ``Cache-Control`` allows), issuer, audience (the configured
  OAuth client IDs), expiry and issued-at. Accounts use Google's ``sub`` as their identity.
  Verified email is stored with notification preferences.
* **Sessions** are bound to one app installation (``device_id``). The access token lives
  15 minutes; the refresh token rotates on every refresh and the session ends 30 days after
  sign-in. Only SHA-256 digests of tokens are stored. Re-using a rotated refresh token revokes the
  whole session (it may have been stolen). Signing in on a device revokes every earlier session
  on that device, including another account's.
* **Roles**: ``member`` or ``admin``; status ``active`` or ``disabled``. The first admin is
  set by the operator (``python -m app.cli v1-grant-admin <google-sub>``). Changes need the
  current ``version`` and a reason, are audited, revoke the target's sessions, and can never
  leave the service without an active admin.

There is no guest access in ``/api/v1`` (ROADMAP 11 月會議決定); the legacy ``/api`` keeps its
guest mode for the web prototype.
"""

import json
import re
import secrets
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

import jwt
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BeforeValidator, Field, StringConstraints

from .api_v1 import PREFIX, ApiError, page_limit, utc_iso
from .models import Model
from .security import client_ip, digest
from .v1_notifications import create_tables as create_notification_tables
from .v1_notifications import disable_email, update_account_email

ACCESS_TTL = 15 * 60
SESSION_LIFETIME = 30 * 24 * 3600
GOOGLE_ISSUERS = ('accounts.google.com', 'https://accounts.google.com')
GOOGLE_JWKS_URL = 'https://www.googleapis.com/oauth2/v3/certs'
CLOCK_LEEWAY = 60
JWKS_DEFAULT_TTL = 3600
JWKS_MAX_TTL = 24 * 3600
LOGIN_RATE = (20, 60)  # attempts per window (seconds) per client address
REFRESH_RATE = (30, 60)
UUID_PATTERN = r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'

SCHEMA = """
CREATE TABLE IF NOT EXISTS v1_users (
 user_id TEXT PRIMARY KEY, google_sub TEXT UNIQUE NOT NULL,
 role TEXT NOT NULL CHECK(role IN ('member','admin')),
 status TEXT NOT NULL CHECK(status IN ('active','disabled')),
 version INTEGER NOT NULL, created_at REAL NOT NULL, last_login_at REAL);
CREATE TABLE IF NOT EXISTS v1_sessions (
 session_id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES v1_users(user_id),
 device_id TEXT NOT NULL, access_hash TEXT UNIQUE NOT NULL, access_expires_at REAL NOT NULL,
 refresh_hash TEXT UNIQUE NOT NULL, previous_refresh_hash TEXT,
 expires_at REAL NOT NULL, created_at REAL NOT NULL, revoked_at REAL, revoked_reason TEXT);
CREATE INDEX IF NOT EXISTS v1_session_device ON v1_sessions(device_id);
CREATE INDEX IF NOT EXISTS v1_session_user ON v1_sessions(user_id);
CREATE INDEX IF NOT EXISTS v1_session_previous ON v1_sessions(previous_refresh_hash);
CREATE TABLE IF NOT EXISTS v1_retired_refresh (
 refresh_hash TEXT PRIMARY KEY, session_id TEXT NOT NULL, retired_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS v1_retired_refresh_session ON v1_retired_refresh(session_id);
CREATE TABLE IF NOT EXISTS v1_access_audit (
 id INTEGER PRIMARY KEY, actor TEXT NOT NULL, target_user_id TEXT NOT NULL,
 before TEXT NOT NULL, after TEXT NOT NULL, reason TEXT NOT NULL, created_at REAL NOT NULL);
"""


def create_tables(db):
    with db.transaction() as conn:
        for statement in SCHEMA.strip().split(';'):
            if statement.strip():
                conn.execute(statement)
        # Preserve the last retired token recorded by earlier versions.
        conn.execute(
            'INSERT OR IGNORE INTO v1_retired_refresh (refresh_hash, session_id, retired_at) '
            'SELECT previous_refresh_hash, session_id, ? FROM v1_sessions '
            'WHERE previous_refresh_hash IS NOT NULL',
            (time.time(),),
        )
        conn.execute(
            'UPDATE v1_sessions SET previous_refresh_hash=NULL WHERE previous_refresh_hash IS NOT NULL'
        )


# ---------------------------------------------------------------- Google ID tokens


def fetch_jwks(url: str = GOOGLE_JWKS_URL) -> tuple[dict, int]:
    """Download Google's signing keys; returns ``(jwks, seconds they may be cached)``."""
    request = urllib.request.Request(url, headers={'User-Agent': 'anxing-backend'})
    with urllib.request.urlopen(request, timeout=5) as response:
        body = json.load(response)
        match = re.search(r'max-age=(\d+)', response.headers.get('Cache-Control', ''))
    return body, int(match.group(1)) if match else JWKS_DEFAULT_TTL


class GoogleVerifier:
    """Verify Google ID tokens for the given OAuth client IDs (audiences)."""

    def __init__(self, client_ids, fetch=fetch_jwks, clock=time.time):
        self.client_ids = [c for c in client_ids if c]
        if not self.client_ids:
            raise ValueError('at least one Google OAuth client ID is required')
        self.fetch = fetch
        self.clock = clock
        self._keys = {}
        self._expires = 0.0

    def _load(self):
        try:
            jwks, ttl = self.fetch()
            keys = {k['kid']: jwt.PyJWK(k).key for k in jwks['keys'] if k.get('kid')}
        except Exception as error:  # noqa: BLE001 - any fetch/parse failure means unavailable
            raise ApiError(503, '暫時無法向 Google 確認登入，請稍後再試') from error
        self._keys = keys
        self._expires = self.clock() + min(max(ttl, 60), JWKS_MAX_TTL)

    def key_for(self, kid):
        if not self._keys or self.clock() >= self._expires:
            self._load()
        if kid not in self._keys:
            self._load()  # Google rotated its keys since we last looked
        return self._keys.get(kid)

    def verify(self, token: str) -> dict:
        invalid = ApiError(
            401, 'Google 登入憑證無效或已過期，請重新登入', code='GOOGLE_TOKEN_INVALID'
        )
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError:
            raise invalid from None
        if header.get('alg') != 'RS256' or not header.get('kid'):
            raise invalid
        key = self.key_for(header['kid'])
        if key is None:
            raise invalid
        try:
            claims = jwt.decode(
                token,
                key,
                algorithms=['RS256'],
                audience=self.client_ids,
                issuer=GOOGLE_ISSUERS,
                leeway=CLOCK_LEEWAY,
                options={'require': ['exp', 'iat', 'iss', 'aud', 'sub']},
            )
        except jwt.InvalidTokenError:
            raise invalid from None
        if claims['iat'] > self.clock() + CLOCK_LEEWAY or not str(claims['sub']).strip():
            raise invalid
        return claims


# ---------------------------------------------------------------- request bodies


def _lower_uuid(value):
    return value.lower() if isinstance(value, str) else value


_NormalizedUUID = Annotated[
    str, StringConstraints(pattern=UUID_PATTERN), BeforeValidator(_lower_uuid)
]


class GoogleLogin(Model):
    id_token: str = Field(min_length=1, max_length=8192)
    device_id: _NormalizedUUID


class RefreshRequest(Model):
    refresh_token: str = Field(min_length=1, max_length=8192)


class AccountAccessInput(Model):
    role: Literal['member', 'admin']
    status: Literal['active', 'disabled']
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=200)


# ---------------------------------------------------------------- helpers


def _iso(ts: float) -> str:
    return utc_iso(datetime.fromtimestamp(ts, UTC))


def _rate(conn, key, limit, seconds, now):
    row = conn.execute('SELECT * FROM rate_limits WHERE key=?', (key,)).fetchone()
    if row and now - row['starts_at'] < seconds:
        if row['count'] >= limit:
            retry = max(1, int(seconds - (now - row['starts_at'])))
            raise ApiError(429, headers={'Retry-After': str(retry)})
        conn.execute('UPDATE rate_limits SET count=count+1 WHERE key=?', (key,))
    else:
        conn.execute('INSERT OR REPLACE INTO rate_limits VALUES (?,?,?)', (key, 1, now))


def _new_tokens(now, expires_at):
    access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    return access, refresh, min(now + ACCESS_TTL, expires_at)


def _session_body(user, access, refresh, access_expires, expires_at):
    return {
        'token_type': 'Bearer',
        'access_token': access,
        'access_expires_at': _iso(access_expires),
        'refresh_token': refresh,
        'refresh_expires_at': _iso(expires_at),
        'user': {'user_id': user['user_id'], 'role': user['role'], 'email': user['email']},
    }


def _admin_user(row):
    return {
        'user_id': row['user_id'],
        'role': row['role'],
        'status': row['status'],
        'version': row['version'],
    }


def revoke_sessions(conn, where, params, reason, now):
    conn.execute(
        f'UPDATE v1_sessions SET revoked_at=?, revoked_reason=? WHERE revoked_at IS NULL AND {where}',
        (now, reason, *params),
    )


def grant_admin(db, google_sub: str, clock=time.time) -> dict:
    """Operator bootstrap: make the account with this Google ``sub`` an active admin."""
    google_sub = google_sub.strip()
    if not google_sub:
        raise ValueError('Google sub 不能是空的')
    now = clock()
    with db.transaction() as conn:
        row = conn.execute('SELECT * FROM v1_users WHERE google_sub=?', (google_sub,)).fetchone()
        if row is None:
            user_id = str(uuid.uuid4())
            conn.execute(
                'INSERT INTO v1_users (user_id,google_sub,role,status,version,created_at,last_login_at) VALUES (?,?,?,?,?,?,?)',
                (user_id, google_sub, 'admin', 'active', 1, now, None),
            )
            before = None
        else:
            user_id = row['user_id']
            before = _admin_user(row)
            conn.execute(
                "UPDATE v1_users SET role='admin', status='active', version=version+1 "
                'WHERE user_id=?',
                (user_id,),
            )
        after = _admin_user(
            conn.execute('SELECT * FROM v1_users WHERE user_id=?', (user_id,)).fetchone()
        )
        conn.execute(
            'INSERT INTO v1_access_audit (actor, target_user_id, before, after, reason, created_at) '
            'VALUES (?,?,?,?,?,?)',
            (
                'operator-cli',
                user_id,
                json.dumps(before),
                json.dumps(after),
                '部署端初始化管理員',
                now,
            ),
        )
    return after


# ---------------------------------------------------------------- routes


def make_current_session(db, clock=time.time):
    def current(authorization: str | None = Header(None)):
        if not authorization or not authorization.startswith('Bearer '):
            raise ApiError(401, '請先登入', code='AUTH_REQUIRED')
        now = clock()
        conn = db.connect()
        try:
            row = conn.execute(
                'SELECT s.*, u.role, u.status, p.email FROM v1_sessions s JOIN v1_users u USING(user_id) '
                'LEFT JOIN v1_user_notification_settings p ON p.user_id=u.user_id AND p.email_verified=1 '
                'WHERE s.access_hash=? AND s.revoked_at IS NULL',
                (digest(authorization[7:].strip()),),
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise ApiError(401, '請先登入', code='AUTH_REQUIRED')
        if row['access_expires_at'] <= now or row['expires_at'] <= now:
            raise ApiError(401, '登入已過期，請更新登入狀態', code='SESSION_EXPIRED')
        if row['status'] != 'active':
            raise ApiError(403, '帳號已停用', code='ACCOUNT_DISABLED')
        return dict(row)

    return current


def make_admin_dependency(current):
    def admin(session=Depends(current)):
        if session['role'] != 'admin':
            raise ApiError(403, '需要管理員權限', code='FORBIDDEN')
        return session

    return admin


def make_router(db, verifier: GoogleVerifier | None, cursors, clock=time.time):
    """``verifier`` is None when no Google client ID is configured: sign-in answers 503."""
    create_tables(db)
    create_notification_tables(db)
    router = APIRouter(prefix=PREFIX, tags=['帳號'])
    current = make_current_session(db, clock)
    admin = make_admin_dependency(current)

    @router.post('/auth/google')
    def google_login(body: GoogleLogin, request: Request):
        now = clock()
        with db.transaction() as conn:
            _rate(conn, 'v1-google:' + client_ip(request), *LOGIN_RATE, now)
        if verifier is None:
            raise ApiError(503, '伺服器尚未設定 Google 登入', headers={'Retry-After': '3600'})
        claims = verifier.verify(body.id_token)
        sub = str(claims['sub'])
        email = claims.get('email')
        if (
            claims.get('email_verified') is not True
            or not isinstance(email, str)
            or not re.fullmatch(r'[^@\s]+@[^@\s]+', email)
        ):
            email = None
        with db.transaction() as conn:
            user = conn.execute('SELECT * FROM v1_users WHERE google_sub=?', (sub,)).fetchone()
            if user is None:
                user_id = str(uuid.uuid4())
                conn.execute(
                    'INSERT INTO v1_users (user_id,google_sub,role,status,version,created_at,last_login_at) VALUES (?,?,?,?,?,?,?)',
                    (user_id, sub, 'member', 'active', 1, now, now),
                )
                user = conn.execute('SELECT * FROM v1_users WHERE user_id=?', (user_id,)).fetchone()
            if user['status'] != 'active':
                raise ApiError(403, '帳號已停用', code='ACCOUNT_DISABLED')
            conn.execute(
                'UPDATE v1_users SET last_login_at=? WHERE user_id=?', (now, user['user_id'])
            )
            update_account_email(conn, user['user_id'], email, now)
            # One installation, one session: a new sign-in replaces any earlier one on the device.
            revoke_sessions(conn, 'device_id=?', (body.device_id,), 'new_sign_in_on_device', now)
            expires_at = now + SESSION_LIFETIME
            access, refresh, access_expires = _new_tokens(now, expires_at)
            conn.execute(
                'INSERT INTO v1_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (
                    str(uuid.uuid4()),
                    user['user_id'],
                    body.device_id,
                    digest(access),
                    access_expires,
                    digest(refresh),
                    None,
                    expires_at,
                    now,
                    None,
                    None,
                ),
            )
        return _session_body(
            dict(user) | {'email': email}, access, refresh, access_expires, expires_at
        )

    @router.post('/auth/refresh')
    def refresh(body: RefreshRequest, request: Request):
        now = clock()
        invalid = ApiError(401, '登入已失效，請重新用 Google 登入', code='REFRESH_INVALID')
        token_hash = digest(body.refresh_token)
        with db.transaction() as conn:
            _rate(conn, 'v1-refresh:' + client_ip(request), *REFRESH_RATE, now)
        with db.transaction() as conn:
            row = conn.execute(
                'SELECT s.*, u.role, u.status, p.email FROM v1_sessions s JOIN v1_users u USING(user_id) '
                'LEFT JOIN v1_user_notification_settings p ON p.user_id=u.user_id AND p.email_verified=1 '
                'WHERE s.refresh_hash=? AND s.revoked_at IS NULL',
                (token_hash,),
            ).fetchone()
            if row is None:
                # A rotated token used again: treat the session as compromised.
                retired = conn.execute(
                    'SELECT session_id FROM v1_retired_refresh WHERE refresh_hash=?', (token_hash,)
                ).fetchone()
                if retired is not None:
                    revoke_sessions(
                        conn, 'session_id=?', (retired['session_id'],), 'refresh_token_reused', now
                    )
            elif row['expires_at'] <= now or row['status'] != 'active':
                revoke_sessions(conn, 'session_id=?', (row['session_id'],), 'expired', now)
                row = None
            else:
                access, new_refresh, access_expires = _new_tokens(now, row['expires_at'])
                conn.execute(
                    'INSERT INTO v1_retired_refresh VALUES (?,?,?)',
                    (token_hash, row['session_id'], now),
                )
                conn.execute(
                    'UPDATE v1_sessions SET access_hash=?, access_expires_at=?, refresh_hash=? '
                    'WHERE session_id=?',
                    (digest(access), access_expires, digest(new_refresh), row['session_id']),
                )
        if row is None:
            raise invalid
        return _session_body(row, access, new_refresh, access_expires, row['expires_at'])

    @router.post('/auth/logout', status_code=204)
    def logout(session=Depends(current)):
        with db.transaction() as conn:
            revoke_sessions(conn, 'session_id=?', (session['session_id'],), 'logout', clock())
        return Response(status_code=204)

    @router.get('/me')
    def me(session=Depends(current)):
        return {'user_id': session['user_id'], 'role': session['role'], 'email': session['email']}

    @router.get('/admin/users')
    def list_users(
        _admin=Depends(admin),
        user_id: _NormalizedUUID | None = None,
        role: Literal['member', 'admin'] | None = None,
        status: Literal['active', 'disabled'] | None = None,
        limit: int | None = None,
        cursor: str | None = Query(None, max_length=512),
    ):
        size = page_limit(limit)
        filters = {'user_id': user_id, 'role': role, 'status': status}
        after = ''
        if cursor is not None:
            position = cursors.decode(cursor)
            if position.get('filters') != filters or not isinstance(position.get('after'), str):
                raise ApiError(400, '分頁游標和查詢條件不符，請從第一頁重新查詢')
            after = position['after']
        clauses, params = ['user_id > ?'], [after]
        for column, value in filters.items():
            if value is not None:
                clauses.append(f'{column} = ?')
                params.append(value)
        conn = db.connect()
        try:
            rows = conn.execute(
                f'SELECT * FROM v1_users WHERE {" AND ".join(clauses)} ORDER BY user_id LIMIT ?',
                (*params, size + 1),
            ).fetchall()
        finally:
            conn.close()
        items = [_admin_user(r) for r in rows[:size]]
        next_cursor = (
            cursors.encode({'after': items[-1]['user_id'], 'filters': filters})
            if len(rows) > size
            else None
        )
        return {'items': items, 'next_cursor': next_cursor}

    @router.patch('/admin/users/{user_id}/access')
    def set_access(user_id: str, body: AccountAccessInput, session=Depends(admin)):
        user_id = user_id.lower()
        if not re.match(UUID_PATTERN, user_id):
            raise ApiError(404, '找不到帳號')
        now = clock()
        with db.transaction() as conn:
            row = conn.execute('SELECT * FROM v1_users WHERE user_id=?', (user_id,)).fetchone()
            if row is None:
                raise ApiError(404, '找不到帳號')
            if row['version'] != body.expected_version:
                raise ApiError(409, '帳號資料已被更新，請重新讀取', code='VERSION_CONFLICT')
            was_active_admin = row['role'] == 'admin' and row['status'] == 'active'
            stays_active_admin = body.role == 'admin' and body.status == 'active'
            if was_active_admin and not stays_active_admin:
                others = conn.execute(
                    "SELECT COUNT(*) FROM v1_users WHERE role='admin' AND status='active' "
                    'AND user_id<>?',
                    (user_id,),
                ).fetchone()[0]
                if others == 0:
                    raise ApiError(
                        409,
                        '這是最後一位有效管理員；請先設定另一位管理員',
                        code='LAST_ACTIVE_ADMIN',
                    )
            conn.execute(
                'UPDATE v1_users SET role=?, status=?, version=version+1 WHERE user_id=?',
                (body.role, body.status, user_id),
            )
            if body.status == 'disabled':
                disable_email(conn, user_id)
            after = conn.execute('SELECT * FROM v1_users WHERE user_id=?', (user_id,)).fetchone()
            conn.execute(
                'INSERT INTO v1_access_audit (actor, target_user_id, before, after, reason, '
                'created_at) VALUES (?,?,?,?,?,?)',
                (
                    session['user_id'],
                    user_id,
                    json.dumps(_admin_user(row)),
                    json.dumps(_admin_user(after)),
                    body.reason,
                    now,
                ),
            )
            if (row['role'], row['status']) != (body.role, body.status):
                revoke_sessions(conn, 'user_id=?', (user_id,), 'access_changed', now)
        return _admin_user(after)

    return router
