"""演練路況回報、審核與通行權重。"""

import json
import math
import uuid
from collections import defaultdict
from contextlib import closing
from datetime import UTC, datetime
from threading import Lock
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator, model_validator

from .api_v1 import PREFIX, ApiError, page_limit, parse_idempotency_key, parse_utc, utc_iso
from .models import Model
from .osm_graph import edge_allowed
from .v1_auth import make_admin_dependency
from .v1_gps import GpsFix, validate_gps_fix
from .v1_navigation import POLICY, WALKING, _event_for_navigation, snapshot_versions
from .v1_notifications import send_route_notifications

EDGE_RANGE_M = 60
# 移除座標換算造成的浮點誤差，保留正好 60 公尺的路段。
EDGE_RANGE_LIMIT_M = EDGE_RANGE_M + 1e-8
METRES_PER_DEGREE = math.pi * 6_371_000 / 180
GRID_SCALE = 1000
DEDUPE_SECONDS = 5 * 60
RoadID = Annotated[str, Field(pattern=r'^[A-Za-z0-9._:-]{1,120}$')]
RoadStatus = Literal['pending', 'confirmed', 'rejected', 'resolved', 'expired']


class RoadReportInput(Model):
    event_id: uuid.UUID
    graph_version: RoadID
    edge_id: RoadID
    kind: Literal['closure', 'congestion']
    congestion_level: int | None = Field(None, strict=True, ge=1, le=5)
    gps_fix: GpsFix | None = None
    observed_at: str
    note: str | None = Field(None, min_length=1, max_length=280)

    @field_validator('congestion_level', 'gps_fix', 'note', mode='before')
    @classmethod
    def optional_not_null(cls, value):
        if value is None:
            raise ValueError('請省略未提供的欄位')
        return value

    @model_validator(mode='after')
    def check_level(self):
        if (self.kind == 'congestion') != (self.congestion_level is not None):
            raise ValueError('擁擠回報須填寫等級，封閉回報須省略等級')
        return self


class RoadReviewInput(Model):
    status: Literal['confirmed', 'rejected', 'resolved']
    expected_version: int = Field(ge=1, strict=True)
    reason: str = Field(min_length=1, max_length=200)


def create_tables(db):
    with db.transaction() as conn:
        conn.execute(
            'CREATE TABLE IF NOT EXISTS v1_road_reports ('
            'report_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES v1_drill_events(event_id), '
            'user_id TEXT NOT NULL REFERENCES v1_users(user_id), graph_version TEXT NOT NULL, '
            'edge_id TEXT NOT NULL, kind TEXT NOT NULL, congestion_level INTEGER, '
            'status TEXT NOT NULL, observed_at REAL NOT NULL, created_at REAL NOT NULL, '
            'confirmed_at REAL, expires_at REAL, version INTEGER NOT NULL, note TEXT, '
            'review_reason TEXT, reviewed_by TEXT REFERENCES v1_users(user_id), reviewed_at REAL)'
        )
        conn.execute(
            'CREATE INDEX IF NOT EXISTS v1_road_report_edge ON v1_road_reports(event_id, edge_id)'
        )
        conn.execute(
            'CREATE INDEX IF NOT EXISTS v1_road_report_status '
            'ON v1_road_reports(event_id, status, created_at, report_id)'
        )


def _cells(low, high):
    return range(math.floor(low * GRID_SCALE), math.floor(high * GRID_SCALE) + 1)


def _edge_geometry(graph, edge):
    return graph.geometry([edge['id']], [edge['a']])


def _edge_name(graph, edge):
    if edge['name'] and edge['name'] != edge.get('highway'):
        return graph.route_steps([edge['id']], [edge['a']])[0]['name'][:200]
    return '未命名道路'


def _project(lat, lon, geometry):
    lon_scale = METRES_PER_DEGREE * math.cos(math.radians(lat))
    best = (math.inf, None)
    for (a_lon, a_lat), (b_lon, b_lat) in zip(geometry, geometry[1:], strict=False):
        ax = (a_lon - lon) * lon_scale
        ay = (a_lat - lat) * METRES_PER_DEGREE
        dx = (b_lon - a_lon) * lon_scale
        dy = (b_lat - a_lat) * METRES_PER_DEGREE
        length_squared = dx * dx + dy * dy
        fraction = min(1, max(0, -(ax * dx + ay * dy) / length_squared)) if length_squared else 0
        distance = math.hypot(ax + fraction * dx, ay + fraction * dy)
        if distance < best[0]:
            best = (
                distance,
                {
                    'lat': a_lat + fraction * (b_lat - a_lat),
                    'lon': a_lon + fraction * (b_lon - a_lon),
                },
            )
    return best


class EdgeIndex:
    def __init__(self, graph):
        self.graph = graph
        self.grid = defaultdict(set)
        for edge_id, edge in graph.edges.items():
            if not edge_allowed(edge, WALKING):
                continue
            geometry = _edge_geometry(graph, edge)
            for (a_lon, a_lat), (b_lon, b_lat) in zip(geometry, geometry[1:], strict=False):
                for y in _cells(min(a_lat, b_lat), max(a_lat, b_lat)):
                    for x in _cells(min(a_lon, b_lon), max(a_lon, b_lon)):
                        self.grid[y, x].add(edge_id)

    def nearby(self, lat, lon, limit, *, radius_m=EDGE_RANGE_M):
        radius_limit = radius_m + (EDGE_RANGE_LIMIT_M - EDGE_RANGE_M)
        dy = radius_limit / METRES_PER_DEGREE
        dx = dy / math.cos(math.radians(lat))
        edge_ids = set()
        for y in _cells(lat - dy, lat + dy):
            for x in _cells(lon - dx, lon + dx):
                edge_ids.update(self.grid.get((y, x), ()))
        hits = []
        for edge_id in edge_ids:
            edge = self.graph.edges[edge_id]
            geometry = _edge_geometry(self.graph, edge)
            distance, location = _project(lat, lon, geometry)
            if distance <= radius_limit:
                hits.append((distance, edge_id, location, geometry))
        items = []
        for distance, edge_id, location, geometry in sorted(hits)[:limit]:
            edge = self.graph.edges[edge_id]
            items.append(
                {
                    'edge_id': edge_id,
                    'name': _edge_name(self.graph, edge),
                    'distance_m': round(distance, 1),
                    'matched_location': location,
                    'geometry': {'type': 'LineString', 'coordinates': geometry},
                }
            )
        return items


def _iso(timestamp):
    return utc_iso(datetime.fromtimestamp(timestamp, UTC))


def _report_body(report, *, admin=False):
    body = {
        field: report[field]
        for field in (
            'report_id',
            'event_id',
            'graph_version',
            'edge_id',
            'kind',
            'congestion_level',
            'status',
            'version',
        )
    }
    for field in ('observed_at', 'created_at', 'expires_at'):
        timestamp = report[field]
        body[field] = _iso(timestamp) if timestamp is not None else None
    if admin:
        body.update(note=report['note'], review_reason=report['review_reason'])
    return body


def _event(conn, event_id):
    event = conn.execute('SELECT * FROM v1_drill_events WHERE event_id=?', (event_id,)).fetchone()
    if event is None:
        raise ApiError(404, '找不到演練事件。')
    return event


def _active_graph(conn, repository, event_id, graph_version, now):
    event = _event_for_navigation(conn, event_id, now)
    if graph_version != event['graph_version']:
        raise ApiError(409, '路網版本已變更，請重新選擇路段。', code='GRAPH_VERSION_MISMATCH')
    if snapshot_versions(repository)['graph_version'] != graph_version:
        raise ApiError(503, '目前的路網與演練指定的版本不符。')
    return event, repository.graph


def _traffic_states(conn, event_id, edge_ids):
    if not edge_ids:
        return {}
    # 使用 JSON 陣列傳入路段集合，避免大量到期路段超過 SQLite 參數數量上限。
    rows = conn.execute(
        'WITH ranked AS ('
        'SELECT edge_id, kind, congestion_level, ROW_NUMBER() OVER ('
        'PARTITION BY edge_id, kind, user_id ORDER BY created_at DESC, report_id DESC) AS latest '
        "FROM v1_road_reports WHERE event_id=? AND status='confirmed' "
        'AND edge_id IN (SELECT value FROM json_each(?))) '
        'SELECT edge_id, kind, congestion_level, COUNT(*) AS total FROM ranked '
        "WHERE kind='closure' OR latest=1 GROUP BY edge_id, kind, congestion_level",
        (event_id, json.dumps(sorted(edge_ids))),
    )
    states = {edge_id: [0, dict.fromkeys(range(1, 6), 0)] for edge_id in edge_ids}
    for row in rows:
        state = states[row['edge_id']]
        if row['kind'] == 'closure':
            state[0] = row['total']
        else:
            state[1][row['congestion_level']] = row['total']
    return {edge_id: _effective_traffic(*counts) for edge_id, counts in states.items()}


def _effective_traffic(closures, counts):
    threshold = POLICY['road_congestion_level_threshold']
    eligible = {level: total for level, total in counts.items() if level >= threshold and total}
    level = None
    multiplier = 1
    if sum(eligible.values()) >= POLICY['road_congestion_reporter_threshold']:
        level = max(eligible)
        multiplier = POLICY[
            'road_congestion_high_multiplier' if level == 5 else 'congestion_multiplier'
        ]
    status = 'congested' if level is not None else 'clear'
    if closures:
        status = 'closed'
        multiplier = None
    return {
        'status': status,
        'confirmed_closure_count': closures,
        'congestion_counts': {f'level_{level}': count for level, count in counts.items()},
        'effective_congestion_level': level,
        'weight_multiplier': multiplier,
    }


def _expire_congestion(conn, event_id, now, edge_ids=()):
    due = "event_id=? AND status='confirmed' AND expires_at<=?"
    expired_edges = {
        row['edge_id']
        for row in conn.execute(
            f'SELECT DISTINCT edge_id FROM v1_road_reports WHERE {due}', (event_id, now)
        )
    }
    before = _traffic_states(conn, event_id, expired_edges.union(edge_ids))
    if expired_edges:
        conn.execute(
            f"UPDATE v1_road_reports SET status='expired', version=version+1 WHERE {due}",
            (event_id, now),
        )
    return before


def _apply_changes(conn, event_id, now, before):
    after = _traffic_states(conn, event_id, before.keys())
    changed = {}
    for edge, state in before.items():
        previous = state['weight_multiplier']
        current = after[edge]['weight_multiplier']
        if current != previous:
            changed[edge] = (previous, current)
    if changed:
        conn.execute(
            'UPDATE v1_drill_events SET routing_revision=routing_revision+1 WHERE event_id=?',
            (event_id,),
        )
        _mark_routes(conn, event_id, now, changed)
    return after


def _mark_routes(conn, event_id, now, changed):
    closed = [edge for edge, (_, current) in changed.items() if current is None]
    congested = [
        edge
        for edge, (previous, current) in changed.items()
        if previous is not None and current is not None and current > previous
    ]
    for reason, edges in (('road_closed', closed), ('road_congested', congested)):
        if edges:
            routes = conn.execute(
                "UPDATE v1_routes AS route SET status='reroute_required', reroute_reason=? "
                "WHERE event_id=? AND status='active' AND valid_until>? AND EXISTS ("
                "SELECT 1 FROM json_each(route.payload, '$.steps') AS step "
                "JOIN json_each(step.value, '$.edge_ids') AS edge "
                'WHERE edge.value IN (SELECT value FROM json_each(?))) RETURNING route_id,user_id',
                (reason, event_id, now, json.dumps(edges)),
            ).fetchall()
            send_route_notifications(conn, routes, event_id, reason, now)


def refresh_road_state(conn, event_id, now, edge_ids=()):
    return _apply_changes(conn, event_id, now, _expire_congestion(conn, event_id, now, edge_ids))


def routing_weights(conn, event_id):
    edges = [
        row['edge_id']
        for row in conn.execute(
            "SELECT DISTINCT edge_id FROM v1_road_reports WHERE event_id=? AND status='confirmed'",
            (event_id,),
        )
    ]
    blocked = set()
    multipliers = {}
    for edge, state in _traffic_states(conn, event_id, edges).items():
        weight = state['weight_multiplier']
        if weight is None:
            blocked.add(edge)
        elif weight > 1:
            multipliers[edge] = weight
    return blocked, multipliers


def _report(conn, report_id, user_id=None):
    report = conn.execute(
        'SELECT * FROM v1_road_reports WHERE report_id=?', (report_id,)
    ).fetchone()
    if report is None or (user_id is not None and report['user_id'] != user_id):
        raise ApiError(404, '找不到路況回報。')
    return report


def _submit(conn, repository, in_taipei, user_id, body, now):
    event_id = str(body.event_id)
    _, graph = _active_graph(conn, repository, event_id, body.graph_version, now)
    edge = graph.edges.get(body.edge_id)
    if edge is None or not edge_allowed(edge, WALKING):
        raise ApiError(422, '找不到可步行的路段。', details={'field': 'edge_id'})
    observed = parse_utc(body.observed_at).timestamp()
    if not now - 86400 <= observed <= now + 60:
        raise ApiError(422, '回報觀測時間超出允許範圍。', details={'field': 'observed_at'})
    if body.gps_fix is not None:
        point = validate_gps_fix(body.gps_fix, now, in_taipei)
        distance, _ = _project(point.lat, point.lon, _edge_geometry(graph, edge))
        if distance > EDGE_RANGE_LIMIT_M:
            raise ApiError(422, '定位點距離所選路段過遠，請重新選擇。', code='GPS_EDGE_MISMATCH')

    refresh_road_state(conn, event_id, now)
    duplicate = conn.execute(
        'SELECT * FROM v1_road_reports WHERE event_id=? AND edge_id=? AND user_id=? AND kind=? '
        "AND status IN ('pending','confirmed') AND created_at>=? "
        'ORDER BY created_at DESC, report_id DESC LIMIT 1',
        (event_id, body.edge_id, user_id, body.kind, now - DEDUPE_SECONDS),
    ).fetchone()
    if duplicate is not None:
        return 200, _report_body(duplicate)
    report_id = str(uuid.uuid4())
    conn.execute(
        'INSERT INTO v1_road_reports '
        '(report_id, event_id, user_id, graph_version, edge_id, kind, congestion_level, status, '
        "observed_at, created_at, version, note) VALUES (?,?,?,?,?,?,?,'pending',?,?,1,?)",
        (
            report_id,
            event_id,
            user_id,
            body.graph_version,
            body.edge_id,
            body.kind,
            body.congestion_level,
            observed,
            now,
            body.note,
        ),
    )
    return 201, _report_body(_report(conn, report_id))


def _review(conn, report_id, reviewer, body, now):
    report = _report(conn, report_id)
    event_id = report['event_id']
    event = _event_for_navigation(conn, event_id, now)
    before = _expire_congestion(conn, event_id, now, [report['edge_id']])
    report = _report(conn, report_id)
    if report['version'] != body.expected_version:
        raise ApiError(409, '回報已更新，請重新載入。', code='VERSION_CONFLICT')
    transitions = {'pending': {'confirmed', 'rejected'}, 'confirmed': {'resolved'}}
    if body.status not in transitions.get(report['status'], ()):
        raise ApiError(409, '目前的回報狀態不允許此操作。', code='INVALID_TRANSITION')

    confirmed_at = report['confirmed_at']
    expires_at = report['expires_at']
    if body.status == 'confirmed':
        confirmed_at = now
        if report['kind'] == 'congestion':
            expires_at = min(now + POLICY['congestion_ttl_seconds'], event['ends_at'])
    conn.execute(
        'UPDATE v1_road_reports SET status=?, version=version+1, confirmed_at=?, expires_at=?, '
        'review_reason=?, reviewed_by=?, reviewed_at=? WHERE report_id=?',
        (body.status, confirmed_at, expires_at, body.reason, reviewer, now, report_id),
    )
    _apply_changes(conn, event_id, now, before)
    return _report_body(_report(conn, report_id), admin=True)


def make_router(db, repository, current, clock, in_taipei):
    create_tables(db)
    router = APIRouter(prefix=PREFIX, tags=['路況'])
    admin = make_admin_dependency(current)
    index = None
    index_lock = Lock()

    @router.get('/road-segments/nearby', dependencies=[Depends(current)])
    def nearby(
        event_id: uuid.UUID,
        graph_version: Annotated[RoadID, Query()],
        lat: Annotated[float, Query(ge=-90, le=90)],
        lon: Annotated[float, Query(ge=-180, le=180)],
        limit: Annotated[int, Query(ge=1, le=10)] = 5,
    ):
        nonlocal index
        with closing(db.connect()) as conn:
            _, graph = _active_graph(conn, repository, str(event_id), graph_version, clock())
        if not in_taipei(lat, lon):
            raise ApiError(422, '查詢點不在臺北市內。', code='OUTSIDE_TAIPEI')
        with index_lock:
            if index is None:
                index = EdgeIndex(graph)
        return {'graph_version': graph_version, 'items': index.nearby(lat, lon, limit)}

    @router.get('/road-segments/{edge_id}', dependencies=[Depends(current)])
    def road_segment(
        edge_id: RoadID, event_id: uuid.UUID, graph_version: Annotated[RoadID, Query()]
    ):
        with closing(db.connect()) as conn:
            _, graph = _active_graph(conn, repository, str(event_id), graph_version, clock())
        edge = graph.edges.get(edge_id)
        if edge is None or not edge_allowed(edge, WALKING):
            raise ApiError(404, '找不到路段。')
        return {
            'graph_version': graph_version,
            'edge_id': edge_id,
            'name': _edge_name(graph, edge),
            'length_m': round(edge['length'], 1),
            'geometry': {'type': 'LineString', 'coordinates': _edge_geometry(graph, edge)},
        }

    @router.post('/road-reports', status_code=201)
    async def create_report(body: RoadReportInput, request: Request, session=Depends(current)):
        key = parse_idempotency_key(request.headers.get('Idempotency-Key'))
        raw_body = await request.body()
        user_id = session['user_id']

        def operation(conn):
            return _submit(conn, repository, in_taipei, user_id, body, clock())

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

    @router.get('/road-reports/{report_id}')
    def get_report(report_id: uuid.UUID, session=Depends(current)):
        report_id = str(report_id)
        with db.transaction() as conn:
            report = _report(conn, report_id, session['user_id'])
            event_id = report['event_id']
            refresh_road_state(conn, event_id, clock())
            return _report_body(_report(conn, report_id))

    @router.get('/road-segments/{edge_id}/traffic', dependencies=[Depends(current)])
    def traffic(edge_id: RoadID, event_id: uuid.UUID, graph_version: Annotated[RoadID, Query()]):
        event_id = str(event_id)
        with db.transaction() as conn:
            now = clock()
            _, graph = _active_graph(conn, repository, event_id, graph_version, now)
            edge = graph.edges.get(edge_id)
            if edge is None or not edge_allowed(edge, WALKING):
                raise ApiError(404, '找不到路段。')
            state = refresh_road_state(conn, event_id, now, [edge_id])[edge_id]
            return {
                'event_id': event_id,
                'graph_version': graph_version,
                'edge_id': edge_id,
                **state,
                'routing_revision': _event(conn, event_id)['routing_revision'],
                'as_of': _iso(now),
            }

    @router.get('/admin/road-reports', tags=['管理'], dependencies=[Depends(admin)])
    def list_reports(
        request: Request,
        event_id: uuid.UUID,
        status: RoadStatus = 'pending',
        limit: int | None = None,
        cursor: Annotated[str | None, Query(min_length=1, max_length=512)] = None,
    ):
        size = page_limit(limit)
        event_id = str(event_id)
        filters = {'event_id': event_id, 'status': status}
        cursors = request.app.state.cursors
        after = [float('-inf'), '']
        if cursor is not None:
            position = cursors.decode(cursor)
            after = position.get('after')
            if (
                position.get('filters') != filters
                or not isinstance(after, list)
                or len(after) != 2
                or not isinstance(after[0], (int, float))
                or not isinstance(after[1], str)
            ):
                raise ApiError(400, '分頁游標和查詢條件不符，請從第一頁重新查詢。')
        with db.transaction() as conn:
            _event(conn, event_id)
            refresh_road_state(conn, event_id, clock())
            page = conn.execute(
                'SELECT * FROM v1_road_reports WHERE event_id=? AND status=? '
                'AND (created_at, report_id)>(?,?) ORDER BY created_at, report_id LIMIT ?',
                (event_id, status, *after, size + 1),
            ).fetchall()
        next_cursor = None
        if len(page) > size:
            last = page[size - 1]
            next_cursor = cursors.encode(
                {'filters': filters, 'after': [last['created_at'], last['report_id']]}
            )
        return {
            'items': [_report_body(report, admin=True) for report in page[:size]],
            'next_cursor': next_cursor,
        }

    @router.patch('/admin/road-reports/{report_id}', tags=['管理'])
    def review(report_id: uuid.UUID, body: RoadReviewInput, session=Depends(admin)):
        with db.transaction() as conn:
            return _review(conn, str(report_id), session['user_id'], body, clock())

    return router
