"""演練報到、離場、擁擠評分及推薦狀態。"""

import json
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator

from .api_v1 import PREFIX, ApiError, parse_idempotency_key, parse_utc, utc_iso
from .models import Model
from .v1_auth import make_admin_dependency
from .v1_gps import GpsFix, validate_presence_fixes
from .v1_navigation import (
    ACTIVE_ROUTES,
    POLICY,
    _check_snapshots,
    _event,
    _event_for_navigation,
    _owned_route,
    _route_status,
    _selected_shelters,
    _shelter_body,
    opening_rows,
)
from .v1_notifications import enqueue_notification, send_route_notifications

ShelterID = Annotated[str, Path(pattern=r'^[A-Za-z0-9._:-]{1,120}$')]

SCHEMA = """
CREATE TABLE IF NOT EXISTS v1_check_ins (
  check_in_id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL,
  user_id TEXT NOT NULL REFERENCES v1_users(user_id),
  shelter_id TEXT NOT NULL,
  shelter_name TEXT NOT NULL,
  route_id TEXT NOT NULL UNIQUE REFERENCES v1_routes(route_id),
  method TEXT NOT NULL CHECK(method IN ('manual','gps')),
  status TEXT NOT NULL CHECK(status IN ('present','departed','event_ended')),
  arrived_at REAL NOT NULL,
  departed_at REAL,
  departure_method TEXT,
  rating INTEGER CHECK(rating BETWEEN 1 AND 5),
  rated_at REAL,
  rating_order INTEGER,
  rating_deadline REAL NOT NULL,
  FOREIGN KEY(event_id,shelter_id) REFERENCES v1_drill_shelters(event_id,shelter_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS v1_check_ins_present
  ON v1_check_ins(event_id,user_id) WHERE status='present';
CREATE INDEX IF NOT EXISTS v1_check_ins_ratings
  ON v1_check_ins(event_id,rated_at) WHERE rated_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS v1_check_ins_rating_order
  ON v1_check_ins(rating_order) WHERE rating_order IS NOT NULL;
CREATE TABLE IF NOT EXISTS v1_crowd_pauses (
  event_id TEXT NOT NULL,
  shelter_id TEXT NOT NULL,
  PRIMARY KEY(event_id,shelter_id),
  FOREIGN KEY(event_id,shelter_id) REFERENCES v1_drill_shelters(event_id,shelter_id)
);
CREATE TABLE IF NOT EXISTS v1_crowd_override_audit (
  change_id INTEGER PRIMARY KEY,
  event_id TEXT NOT NULL,
  shelter_id TEXT NOT NULL,
  operator_id TEXT NOT NULL REFERENCES v1_users(user_id),
  action TEXT NOT NULL CHECK(action IN ('auto','force_pause','force_allow')),
  expires_at REAL,
  reason TEXT NOT NULL,
  changed_at REAL NOT NULL,
  FOREIGN KEY(event_id,shelter_id) REFERENCES v1_drill_shelters(event_id,shelter_id)
);
CREATE INDEX IF NOT EXISTS v1_crowd_override_latest
  ON v1_crowd_override_audit(event_id,shelter_id,change_id DESC);
"""


class DepartureInput(Model):
    method: Literal['manual', 'gps']
    fixes: list[GpsFix] | None = None

    @field_validator('fixes', mode='before')
    @classmethod
    def omit_missing_fixes(cls, value):
        if value is None:
            raise ValueError('未提供定位樣本時請省略 fixes')
        return value


class CheckInInput(DepartureInput):
    route_id: uuid.UUID


class RatingInput(Model):
    level: int = Field(ge=1, le=5, strict=True)


class OverrideInput(Model):
    event_id: uuid.UUID
    action: Literal['auto', 'force_pause', 'force_allow']
    expires_at: str | None
    reason: str = Field(min_length=1, max_length=200)


def create_tables(db):
    with db.transaction() as conn:
        for statement in SCHEMA.strip().split(';'):
            if statement.strip():
                conn.execute(statement)


def _iso(timestamp):
    return utc_iso(datetime.fromtimestamp(timestamp, UTC))


def _body(row):
    return {
        'check_in_id': row['check_in_id'],
        'event_id': row['event_id'],
        'route_id': row['route_id'],
        'shelter_id': row['shelter_id'],
        'shelter_name': row['shelter_name'],
        'checked_in_at': _iso(row['arrived_at']),
        'arrival_method': row['method'],
        'status': 'present' if row['status'] == 'present' else 'departed',
        'departed_at': _iso(row['departed_at']) if row['departed_at'] is not None else None,
        'departure_method': row['departure_method'],
        'rating_deadline': _iso(row['rating_deadline']),
        'rating_level': row['rating'],
    }


def _close_ended_presence(conn, event, now):
    if event['ends_at'] <= now:
        conn.execute(
            "UPDATE v1_check_ins SET status='event_ended', departed_at=?, "
            "departure_method='event_ended' WHERE event_id=? AND status='present'",
            (event['ends_at'], event['event_id']),
        )


def _check_in(conn, check_in_id, user_id, now):
    row = conn.execute(
        'SELECT * FROM v1_check_ins WHERE check_in_id=? AND user_id=?',
        (str(check_in_id), user_id),
    ).fetchone()
    if row is None:
        raise ApiError(404, '找不到報到紀錄。')
    event = _event(conn, row['event_id'])
    if row['status'] == 'present' and event['ends_at'] <= now:
        _close_ended_presence(conn, event, now)
        row = conn.execute(
            'SELECT * FROM v1_check_ins WHERE check_in_id=?', (row['check_in_id'],)
        ).fetchone()
    return row


def _present(conn, event_id, user_id):
    return conn.execute(
        "SELECT * FROM v1_check_ins WHERE event_id=? AND user_id=? AND status='present'",
        (event_id, user_id),
    ).fetchone()


def _site(conn, repository, event, shelter_id):
    _check_snapshots(repository, event)
    selected = _selected_shelters(conn, repository, event['event_id'])
    site = next((site for site in selected if site['id'] == shelter_id), None)
    if site is None:
        raise ApiError(404, '找不到這場演練的指定場所。')
    return site


def _validate_fix_shape(body):
    if body.method == 'manual' and body.fixes is not None:
        raise ApiError(422, '手動報到或離場請省略定位樣本。', code='GPS_FIX_INVALID')
    if body.method == 'gps' and (body.fixes is None or len(body.fixes) != 2):
        raise ApiError(422, '需要兩筆定位樣本。', code='GPS_FIX_INVALID')


def _arrive(conn, repository, in_taipei, user_id, body, now):
    route = _owned_route(conn, user_id, body.route_id)
    _validate_fix_shape(body)
    event_id = route['event_id']
    shelter_id = route['shelter_id']
    if route['check_in_id'] is not None:
        return 200, _body(_check_in(conn, route['check_in_id'], user_id, now))
    event = _event_for_navigation(conn, event_id, now)
    if _route_status(route, now) not in ACTIVE_ROUTES:
        raise ApiError(409, '路線已失效或被取代。', code='ROUTE_NOT_ACTIVE')
    present = _present(conn, event_id, user_id)
    if present is not None and present['shelter_id'] != shelter_id:
        raise ApiError(409, '你已在其他場所報到，請先離場。', code='ACTIVE_PRESENCE_EXISTS')
    if body.method == 'gps':
        site = _site(conn, repository, event, shelter_id)
        validate_presence_fixes(body.fixes, site, now, in_taipei, departing=False)
    status = 200
    if present is None:
        conn.execute(
            'INSERT INTO v1_check_ins '
            '(check_in_id,event_id,user_id,shelter_id,shelter_name,route_id,method,status,'
            "arrived_at,rating_deadline) VALUES (?,?,?,?,?,?,?,'present',?,?)",
            (
                str(uuid.uuid4()),
                event_id,
                user_id,
                shelter_id,
                json.loads(route['payload'])['shelter_name'],
                route['route_id'],
                body.method,
                now,
                min(now + POLICY['rating_window_seconds'], event['ends_at']),
            ),
        )
        present = _present(conn, event_id, user_id)
        enqueue_notification(
            conn,
            [user_id],
            'crowd_rating_requested',
            {'check_in_id': present['check_in_id']},
            event_id,
            present['rating_deadline'],
            now=now,
        )
        status = 201
    conn.execute(
        "UPDATE v1_routes SET status='completed',check_in_id=? WHERE route_id=?",
        (present['check_in_id'], route['route_id']),
    )
    return status, _body(present)


def _ratings(conn, event_id, now):
    rows = conn.execute(
        'WITH ranked AS (SELECT shelter_id,rating,ROW_NUMBER() OVER ('
        'PARTITION BY shelter_id,user_id ORDER BY rated_at DESC,rating_order DESC) AS latest '
        'FROM v1_check_ins WHERE event_id=? AND rated_at>? AND rated_at<=?) '
        'SELECT shelter_id,rating,COUNT(*) AS total FROM ranked '
        'WHERE latest=1 GROUP BY shelter_id,rating',
        (event_id, now - POLICY['crowd_window_seconds'], now),
    )
    counts = {}
    for row in rows:
        counts.setdefault(row['shelter_id'], {})[row['rating']] = row['total']
    return counts


def refresh_crowd_state(conn, event_id, now, *, bump_revision=True):
    checked = _ratings(conn, event_id, now)
    paused = {
        shelter_id
        for shelter_id, counts in checked.items()
        if counts.get(5, 0) >= POLICY['crowd_level_5_threshold']
    }
    # 只讀每個場所最後一筆設定。最後一筆到期時，舊覆寫不會重新生效。
    overrides = conn.execute(
        'SELECT shelter_id,action,expires_at FROM v1_crowd_override_audit '
        'WHERE event_id=? AND change_id IN (SELECT MAX(change_id) FROM v1_crowd_override_audit '
        'WHERE event_id=? GROUP BY shelter_id) AND expires_at>?',
        (event_id, event_id, now),
    )
    forced_pauses = set()
    for row in overrides:
        if row['action'] == 'force_pause':
            forced_pauses.add(row['shelter_id'])
            paused.add(row['shelter_id'])
        else:
            paused.discard(row['shelter_id'])
    previous = {
        row['shelter_id']
        for row in conn.execute(
            'SELECT shelter_id FROM v1_crowd_pauses WHERE event_id=?', (event_id,)
        )
    }
    if previous != paused:
        conn.executemany(
            'DELETE FROM v1_crowd_pauses WHERE event_id=? AND shelter_id=?',
            ((event_id, shelter_id) for shelter_id in previous - paused),
        )
        newly_paused = paused - previous
        conn.executemany(
            'INSERT INTO v1_crowd_pauses VALUES (?,?)',
            ((event_id, shelter_id) for shelter_id in newly_paused),
        )
        if bump_revision:
            conn.execute(
                'UPDATE v1_drill_events SET routing_revision=routing_revision+1 WHERE event_id=?',
                (event_id,),
            )
        for reason, sites in (
            ('shelter_paused', newly_paused & forced_pauses),
            ('shelter_crowded', newly_paused - forced_pauses),
        ):
            if not sites:
                continue
            routes = conn.execute(
                "UPDATE v1_routes SET status='reroute_required',reroute_reason=? "
                "WHERE event_id=? AND status='active' AND valid_until>? "
                'AND shelter_id IN (SELECT value FROM json_each(?)) RETURNING route_id,user_id',
                (reason, event_id, now, json.dumps(sorted(sites))),
            ).fetchall()
            send_route_notifications(conn, routes, event_id, reason, now)
    return {site: 'reported' for site in checked} | {site: 'paused' for site in paused}, checked


def _override_expiry(body, event, now):
    if body.action == 'auto' and body.expires_at is None:
        return None
    if body.action != 'auto' and body.expires_at is not None:
        expires_at = parse_utc(body.expires_at).timestamp()
        if now < expires_at <= event['ends_at']:
            return expires_at
    raise ApiError(422, '人工設定的期限須晚於現在且不晚於演練結束，自動設定須使用空值。')


def make_router(db, repository, current, clock, in_taipei):
    create_tables(db)
    router = APIRouter(prefix=PREFIX)
    admin = make_admin_dependency(current)

    @router.post('/check-ins', tags=['報到'], status_code=201)
    async def arrive(body: CheckInInput, request: Request, session=Depends(current)):
        key = parse_idempotency_key(request.headers.get('Idempotency-Key'))
        raw_body = await request.body()
        user_id = session['user_id']

        def operation(conn):
            return _arrive(conn, repository, in_taipei, user_id, body, clock())

        status, result, _ = await run_in_threadpool(
            request.app.state.idempotency.run,
            user_id,
            'POST',
            request.url.path,
            key,
            raw_body,
            operation,
        )
        return JSONResponse(result, status_code=status)

    @router.get('/me/presence', tags=['報到'])
    def current_presence(event_id: uuid.UUID, session=Depends(current)):
        event_id = str(event_id)
        with db.transaction() as conn:
            _close_ended_presence(conn, _event(conn, event_id), clock())
            row = _present(conn, event_id, session['user_id'])
            return {'check_in': _body(row) if row is not None else None}

    @router.get('/check-ins/{check_in_id}', tags=['報到'])
    def check_in(check_in_id: uuid.UUID, session=Depends(current)):
        with db.transaction() as conn:
            return _body(_check_in(conn, check_in_id, session['user_id'], clock()))

    @router.put('/check-ins/{check_in_id}/departure', tags=['報到'])
    def depart(check_in_id: uuid.UUID, body: DepartureInput, session=Depends(current)):
        user_id = session['user_id']
        with db.transaction() as conn:
            now = clock()
            row = _check_in(conn, check_in_id, user_id, now)
            _validate_fix_shape(body)
            if row['status'] == 'present':
                if body.method == 'gps':
                    event = _event(conn, row['event_id'])
                    site = _site(conn, repository, event, row['shelter_id'])
                    validate_presence_fixes(body.fixes, site, now, in_taipei, departing=True)
                conn.execute(
                    "UPDATE v1_check_ins SET status='departed',departed_at=?,departure_method=? "
                    'WHERE check_in_id=?',
                    (now, body.method, row['check_in_id']),
                )
                row = _check_in(conn, check_in_id, user_id, now)
            return _body(row)

    @router.put('/check-ins/{check_in_id}/crowd-rating', tags=['報到'])
    def rate(check_in_id: uuid.UUID, body: RatingInput, session=Depends(current)):
        user_id = session['user_id']
        with db.transaction() as conn:
            now = clock()
            row = _check_in(conn, check_in_id, user_id, now)
            if row['rating'] is not None:
                if row['rating'] != body.level:
                    raise ApiError(409, '這筆報到已經評分。', code='RATING_ALREADY_SUBMITTED')
            elif now >= row['rating_deadline']:
                raise ApiError(409, '評分時間已截止。', code='RATING_WINDOW_CLOSED')
            else:
                conn.execute(
                    'UPDATE v1_check_ins SET rating=?,rated_at=?,rating_order=('
                    'SELECT COALESCE(MAX(rating_order),0)+1 FROM v1_check_ins '
                    'WHERE rating_order IS NOT NULL) WHERE check_in_id=?',
                    (body.level, now, row['check_in_id']),
                )
                row = _check_in(conn, check_in_id, user_id, now)
            refresh_crowd_state(conn, row['event_id'], now)
            return _body(row)

    @router.get('/shelters/{shelter_id}/occupancy', tags=['場所'], dependencies=[Depends(current)])
    def occupancy(shelter_id: ShelterID, event_id: uuid.UUID):
        event_id = str(event_id)
        with db.transaction() as conn:
            now = clock()
            event = _event_for_navigation(conn, event_id, now)
            site = _site(conn, repository, event, shelter_id)
            states, counts = refresh_crowd_state(conn, event_id, now)
            crowd_status = states.get(shelter_id, 'unknown')
            shelter = _shelter_body(
                repository, site, event, crowd_status, opening_rows(conn, event).get(shelter_id)
            )
            active = conn.execute(
                'SELECT COUNT(*) AS total FROM v1_check_ins '
                "WHERE event_id=? AND shelter_id=? AND status='present'",
                (event_id, shelter_id),
            ).fetchone()['total']
            return {
                'event_id': event_id,
                'shelter_id': shelter_id,
                'active_app_users': active,
                'rating_counts': {
                    f'level_{level}': counts.get(shelter_id, {}).get(level, 0)
                    for level in range(1, 6)
                },
                'rating_window_started_at': _iso(now - POLICY['crowd_window_seconds']),
                'crowd_status': crowd_status,
                'navigation_enabled': shelter['navigation_enabled'],
                'routing_revision': _event(conn, event_id)['routing_revision'],
                'as_of': _iso(now),
            }

    @router.patch('/admin/shelters/{shelter_id}/crowd-override', tags=['管理'])
    def override(shelter_id: ShelterID, body: OverrideInput, session=Depends(admin)):
        event_id = str(body.event_id)
        with db.transaction() as conn:
            now = clock()
            event = _event_for_navigation(conn, event_id, now)
            site = _site(conn, repository, event, shelter_id)
            expires_at = _override_expiry(body, event, now)
            conn.execute(
                'INSERT INTO v1_crowd_override_audit '
                '(event_id,shelter_id,operator_id,action,expires_at,reason,changed_at) '
                'VALUES (?,?,?,?,?,?,?)',
                (
                    event_id,
                    shelter_id,
                    session['user_id'],
                    body.action,
                    expires_at,
                    body.reason,
                    now,
                ),
            )
            states, _ = refresh_crowd_state(conn, event_id, now)
            return {
                'shelter': _shelter_body(
                    repository,
                    site,
                    event,
                    states.get(shelter_id, 'unknown'),
                    opening_rows(conn, event).get(shelter_id),
                ),
                'action': body.action,
                'expires_at': _iso(expires_at) if expires_at is not None else None,
                'routing_revision': _event(conn, event_id)['routing_revision'],
            }

    return router
