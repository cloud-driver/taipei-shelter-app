"""管理員手機使用的展示控制，僅在展示環境掛載。"""

import json
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field

from .api_v1 import PREFIX, ApiError, parse_idempotency_key, utc_iso
from .earthquake_intensity import DEMO_REPORT_PREFIX
from .models import Model
from .public_data import DISTRICTS
from .v1_auth import make_admin_dependency
from .v1_earthquakes import _last_complete, inject_record
from .v1_events import SHORT_TEXT, EventStartInput, _start
from .v1_navigation import Coordinates, RouteInput, _compute_route, _prepare_route, _save_route
from .v1_presence import (
    CheckInInput,
    DepartureInput,
    RatingInput,
    _arrive,
    _present,
    _site,
    depart_presence,
    rate_presence,
    refresh_crowd_state,
    shelter_occupancy,
)
from .v1_road import (
    EdgeIndex,
    RoadReportInput,
    RoadReviewInput,
    _active_graph,
    _review,
    _submit,
    refresh_road_state,
    routing_weights,
)

ACTORS = ('demo-actor-1', 'demo-actor-2', 'demo-actor-3')
REASON = '展示演練'
MAX_CLOSURE_EDGES = 40
SAMPLE = Path(__file__).with_name('fixtures') / 'demo-cwa-E-A0016-001.json'


class EmptyInput(Model):
    pass


class RealEventInput(Model):
    earthquake_id: uuid.UUID | None = None
    districts: list[SHORT_TEXT] = Field(
        default_factory=lambda: ['中正區', '中山區', '大安區'],
        min_length=1,
        max_length=len(DISTRICTS),
    )


class CrowdInput(Model):
    shelter_id: Annotated[str, Field(pattern=r'^[A-Za-z0-9._:-]{1,120}$')]
    level: int = Field(5, ge=1, le=5, strict=True)
    count: int = Field(3, ge=1, le=3, strict=True)


class ClosureInput(Coordinates):
    radius_m: float = Field(35, ge=10, le=80, strict=True)


def _active_event(conn, now, *, required=False):
    event = conn.execute(
        'SELECT * FROM v1_drill_events WHERE starts_at<=? AND ends_at>? AND ended_at IS NULL',
        (now, now),
    ).fetchone()
    if event is None and required:
        raise ApiError(404, '目前沒有進行中的事件。', code='NO_ACTIVE_EVENT')
    return event


def _latest_demo_quake(conn):
    row = conn.execute(
        'SELECT earthquake_id, occurred_at FROM v1_earthquakes '
        "WHERE json_extract(payload,'$.source_report_no') GLOB ? "
        'ORDER BY occurred_at DESC, rowid DESC LIMIT 1',
        (DEMO_REPORT_PREFIX + '*',),
    ).fetchone()
    if row is None:
        return None
    return {
        'earthquake_id': row['earthquake_id'],
        'origin_time': utc_iso(datetime.fromtimestamp(row['occurred_at'], UTC)),
    }


def _actor_ids(conn):
    return {
        row['google_sub']: row['user_id']
        for row in conn.execute(
            'SELECT google_sub,user_id FROM v1_users WHERE google_sub IN (?,?,?)', ACTORS
        )
    }


def _ensure_actor(conn, label, now):
    conn.execute(
        'INSERT INTO v1_users(user_id,google_sub,role,status,version,created_at) '
        "VALUES (?,?,'member','active',1,?) ON CONFLICT(google_sub) DO NOTHING",
        (str(uuid.uuid4()), label, now),
    )
    actor = conn.execute(
        'SELECT u.user_id,u.role,u.status,s.email FROM v1_users u '
        'LEFT JOIN v1_user_notification_settings s USING(user_id) WHERE google_sub=?',
        (label,),
    ).fetchone()
    if actor['role'] != 'member' or actor['status'] != 'active' or actor['email'] is not None:
        raise ApiError(409, '展示帳號須為啟用且未設定 Email 的一般會員。')
    return actor['user_id']


def _actors_status(conn, event_id):
    users = _actor_ids(conn)
    result = []
    for label in ACTORS:
        row = _present(conn, event_id, users[label]) if event_id and label in users else None
        result.append({'label': label, 'checked_in_shelter_id': row['shelter_id'] if row else None})
    return result


def _demo_record(now):
    record = json.loads(SAMPLE.read_text(encoding='utf-8'))
    stamp = utc_iso(datetime.fromtimestamp(now, UTC))
    record['EarthquakeInfo']['OriginTime'] = stamp
    record['IssueTime'] = stamp
    record['EarthquakeNo'] = f'{DEMO_REPORT_PREFIX}{uuid.uuid4().hex}-000'
    record['ReportContent'] = '【展示用模擬資料】' + record['ReportContent']
    for field in ('Web', 'ReportImageURI', 'ShakemapImageURI', 'ValidTime'):
        record.pop(field, None)
    return record


def _actor_check_in(conn, repository, in_taipei, event, site, user, now):
    event_id = event['event_id']
    shelter_id = site['id']
    present = _present(conn, event_id, user)
    if present is not None:
        if present['shelter_id'] != shelter_id:
            raise ApiError(409, '你已在其他場所報到，請先離場。', code='ACTIVE_PRESENCE_EXISTS')
        return present['check_in_id']
    if site['lat'] is None or site['lon'] is None:
        raise ApiError(409, '指定場所目前無法導航。', code='DESTINATION_UNAVAILABLE')
    body = RouteInput(
        event_id=event_id,
        origin=Coordinates(lat=site['lat'], lon=site['lon']),
        destination_shelter_id=shelter_id,
    )
    event, destinations = _prepare_route(conn, repository, user, body, now, in_taipei)
    _, payload = _compute_route(
        repository, body.origin, destinations, *routing_weights(conn, event_id)
    )
    _, route = _save_route(conn, repository, user, None, now, event, shelter_id, payload)
    _, check_in = _arrive(
        conn,
        repository,
        in_taipei,
        user,
        CheckInInput(route_id=route['route_id'], method='manual'),
        now,
    )
    return check_in['check_in_id']


def _confirmed_closures(conn, event_id, user_id):
    return conn.execute(
        'SELECT report_id, edge_id, version FROM v1_road_reports '
        "WHERE event_id=? AND user_id=? AND kind='closure' AND status='confirmed' ORDER BY edge_id,report_id",
        (event_id, user_id),
    ).fetchall()


def make_router(db, repository, current, clock, in_taipei):
    router = APIRouter(prefix=f'{PREFIX}/demo', tags=['展示'], include_in_schema=False)
    admin = make_admin_dependency(current)
    index = None

    async def write(request, session, operation):
        key = parse_idempotency_key(request.headers.get('Idempotency-Key'))
        status, result, _ = await run_in_threadpool(
            request.app.state.idempotency.run,
            session['user_id'],
            'POST',
            request.url.path,
            key,
            await request.json(),
            operation,
        )
        return JSONResponse(result, status_code=status)

    @router.get('/status', dependencies=[Depends(admin)])
    def status():
        with closing(db.connect()) as conn:
            conn.execute('BEGIN')
            event = _active_event(conn, clock())
            return {
                'enabled': True,
                'actors': _actors_status(conn, event['event_id'] if event else None),
                'cwa_first_sync_complete': _last_complete(conn) is not None,
                'latest_demo_earthquake': _latest_demo_quake(conn),
                'active_event': dict(event_id=event['event_id'], mode=event['mode'])
                if event
                else None,
            }

    @router.post('/earthquake', status_code=201)
    async def earthquake(body: EmptyInput, request: Request, session=Depends(admin)):
        def operation(conn):
            now = clock()
            earthquake_id = inject_record(db, _demo_record(now), lambda: now, conn=conn)
            return 201, {'earthquake_id': earthquake_id}

        return await write(request, session, operation)

    @router.post('/real-event', status_code=201)
    async def real_event(body: RealEventInput, request: Request, session=Depends(admin)):
        def operation(conn):
            earthquake_id = body.earthquake_id
            if earthquake_id is None:
                latest = _latest_demo_quake(conn)
                if latest is None:
                    raise ApiError(404, '找不到展示地震報告。')
                earthquake_id = latest['earthquake_id']
            event = EventStartInput(
                mode='real',
                title='安行展示演練（真實事件模式）',
                reason=REASON,
                earthquake_id=earthquake_id,
                districts=body.districts,
                starts_at=None,
                ends_at=None,
            )
            return _start(conn, repository, session['user_id'], event, clock())

        return await write(request, session, operation)

    @router.post('/crowd')
    async def crowd(body: CrowdInput, request: Request, session=Depends(admin)):
        def operation(conn):
            now = clock()
            event = _active_event(conn, now, required=True)
            event_id = event['event_id']
            site = _site(conn, repository, event, body.shelter_id)
            refresh_road_state(conn, event_id, now)
            refresh_crowd_state(conn, event_id, now)
            check_ins = []
            for label in ACTORS[: body.count]:
                actor = _ensure_actor(conn, label, now)
                check_in = _actor_check_in(conn, repository, in_taipei, event, site, actor, now)
                check_ins.append((actor, check_in))
            # 同批帳號先完成報到，避免第一筆評分暫停推薦後擋住同批其餘報到。
            for actor, check_in in check_ins:
                rate_presence(conn, check_in, actor, RatingInput(level=body.level), now)
            return 200, shelter_occupancy(conn, repository, event_id, body.shelter_id, now)

        return await write(request, session, operation)

    @router.post('/road-closure')
    async def close_roads(body: ClosureInput, request: Request, session=Depends(admin)):
        def operation(conn):
            nonlocal index
            if not in_taipei(body.lat, body.lon):
                raise ApiError(422, '選點不在臺北市內。', code='OUTSIDE_TAIPEI')
            now = clock()
            event = _active_event(conn, now, required=True)
            event_id, version = event['event_id'], event['graph_version']
            _, graph = _active_graph(conn, repository, event_id, version, now)
            if index is None or index.graph is not graph:
                index = EdgeIndex(graph)
            hits = index.nearby(body.lat, body.lon, MAX_CLOSURE_EDGES + 1, radius_m=body.radius_m)
            if len(hits) > MAX_CLOSURE_EDGES:
                raise ApiError(422, '半徑涵蓋超過 40 個路段，請縮小半徑。')
            if hits:
                actor = _ensure_actor(conn, ACTORS[0], now)
                already_closed = {
                    row['edge_id'] for row in _confirmed_closures(conn, event_id, actor)
                }
                for hit in hits:
                    if hit['edge_id'] in already_closed:
                        continue
                    report = RoadReportInput(
                        event_id=event_id,
                        graph_version=version,
                        edge_id=hit['edge_id'],
                        kind='closure',
                        observed_at=utc_iso(datetime.fromtimestamp(now, UTC)),
                        note=REASON,
                    )
                    _, submitted = _submit(conn, repository, in_taipei, actor, report, now)
                    review = RoadReviewInput(
                        status='confirmed', expected_version=submitted['version'], reason=REASON
                    )
                    _review(conn, submitted['report_id'], session['user_id'], review, now)
            edges = [{'edge_id': hit['edge_id'], 'name': hit['name']} for hit in hits]
            return 200, {'edges': edges, 'count': len(edges)}

        return await write(request, session, operation)

    @router.post('/road-closure/clear')
    async def clear_roads(body: EmptyInput, request: Request, session=Depends(admin)):
        def operation(conn):
            now = clock()
            event_id = _active_event(conn, now, required=True)['event_id']
            cleared = set()
            for actor in _actor_ids(conn).values():
                for report in _confirmed_closures(conn, event_id, actor):
                    review = RoadReviewInput(
                        status='resolved', expected_version=report['version'], reason=REASON
                    )
                    _review(conn, report['report_id'], session['user_id'], review, now)
                    cleared.add(report['edge_id'])
            return 200, {'edge_ids': sorted(cleared), 'count': len(cleared)}

        return await write(request, session, operation)

    @router.post('/reset-actors')
    async def reset_actors(body: EmptyInput, request: Request, session=Depends(admin)):
        def operation(conn):
            now = clock()
            event_id = _active_event(conn, now, required=True)['event_id']
            count = 0
            for actor in _actor_ids(conn).values():
                if row := _present(conn, event_id, actor):
                    depart_presence(
                        conn,
                        repository,
                        in_taipei,
                        row['check_in_id'],
                        actor,
                        DepartureInput(method='manual'),
                        now,
                    )
                    count += 1
            refresh_crowd_state(conn, event_id, now)
            return 200, {'actors': _actors_status(conn, event_id), 'count': count}

        return await write(request, session, operation)

    return router
