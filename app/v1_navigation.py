"""B2 drill events and walking navigation under /api/v1."""

import json
import math
import re
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field, field_validator

from .api_v1 import PREFIX, ApiError, page_limit, parse_idempotency_key, parse_utc, utc_iso
from .models import Model, Needs
from .public_data import DISTRICTS

POLICY = {
    'crowd_level_5_threshold': 3,
    'crowd_window_seconds': 900,
    'rating_window_seconds': 1800,
    'route_lifetime_seconds': 3600,
    'congestion_ttl_seconds': 1800,
    'congestion_multiplier': 2,
    'route_poll_seconds': 15,
    'road_congestion_high_multiplier': 2.5,
    'road_congestion_reporter_threshold': 2,
    'road_congestion_level_threshold': 4,
    'arrival_radius_m': 75,
    'departure_radius_m': 120,
    'gps_max_accuracy_m': 30,
    'gps_max_age_seconds': 60,
    'gps_min_sample_gap_seconds': 5,
}
NOTICE = '演練中。路線與場所狀態為演練資料，不代表現場狀況。'
REAL_NOTICE = '依使用者回報，未經官方查證。請以官方指引、廣播與 119 指示為準。優先前往室外空曠處。'
OPEN_END = 253402300799.0
VERSION_PATTERN = re.compile(r'[A-Za-z0-9._:-]{1,120}')
WALKING = Needs()
ACTIVE_ROUTES = ('active', 'reroute_required')


class Coordinates(Model):
    lat: float = Field(ge=-90, le=90, strict=True)
    lon: float = Field(ge=-180, le=180, strict=True)


class RouteInput(Model):
    event_id: uuid.UUID
    origin: Coordinates
    destination_shelter_id: str | None = Field(None, pattern=r'^[A-Za-z0-9._:-]{1,120}$')
    previous_route_id: uuid.UUID | None = None

    @field_validator('destination_shelter_id', 'previous_route_id', mode='before')
    @classmethod
    def optional_not_null(cls, value):
        if value is None:
            raise ValueError('請省略未提供的欄位')
        return value


def create_tables(db):
    with db.transaction() as conn:
        conn.execute(
            'CREATE TABLE IF NOT EXISTS v1_drill_events ('
            'event_id TEXT PRIMARY KEY, title TEXT NOT NULL, starts_at REAL NOT NULL, '
            'ends_at REAL NOT NULL CHECK(ends_at>starts_at), created_at REAL NOT NULL, '
            'graph_version TEXT NOT NULL, catalog_version TEXT NOT NULL, '
            'routing_revision INTEGER NOT NULL DEFAULT 0)'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS v1_drill_shelters ('
            'event_id TEXT NOT NULL REFERENCES v1_drill_events(event_id), '
            'shelter_id TEXT NOT NULL, PRIMARY KEY(event_id, shelter_id))'
        )
        conn.execute(
            'CREATE TABLE IF NOT EXISTS v1_routes ('
            'route_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES v1_drill_events(event_id), '
            'user_id TEXT NOT NULL REFERENCES v1_users(user_id), shelter_id TEXT NOT NULL, '
            'status TEXT NOT NULL, created_at REAL NOT NULL, valid_until REAL NOT NULL, payload TEXT, '
            'FOREIGN KEY(event_id, shelter_id) REFERENCES v1_drill_shelters(event_id, shelter_id))'
        )
        conn.execute('CREATE INDEX IF NOT EXISTS v1_route_event ON v1_routes(event_id)')
        event_columns = {
            column['name'] for column in conn.execute('PRAGMA table_info(v1_drill_events)')
        }
        for name, definition in (
            ('mode', "TEXT NOT NULL DEFAULT 'drill' CHECK(mode IN ('drill','real'))"),
            ('earthquake_id', 'TEXT'),
            ('ended_at', 'REAL'),
        ):
            if name not in event_columns:
                conn.execute(f'ALTER TABLE v1_drill_events ADD COLUMN {name} {definition}')
        columns = {column['name'] for column in conn.execute('PRAGMA table_info(v1_routes)')}
        if 'reroute_reason' not in columns:
            conn.execute('ALTER TABLE v1_routes ADD COLUMN reroute_reason TEXT')
        if 'check_in_id' not in columns:
            conn.execute('ALTER TABLE v1_routes ADD COLUMN check_in_id TEXT')


def snapshot_versions(repository):
    try:
        _, metadata = repository.load()
        timestamp = repository.graph.meta['timestamp']
        catalog = metadata['version']
        if not isinstance(timestamp, str) or not timestamp:
            raise ValueError('missing graph timestamp')
        graph = 'osm-' + timestamp
        if not VERSION_PATTERN.fullmatch(graph) or not VERSION_PATTERN.fullmatch(catalog):
            raise ValueError('invalid snapshot version')
    except (HTTPException, OSError, TypeError, ValueError, KeyError) as error:
        raise ApiError(503, '無法讀取演練路網或名冊快照的版本。') from error
    return {'graph_version': graph, 'catalog_version': catalog}


def _check_snapshots(repository, event):
    loaded = snapshot_versions(repository)
    expected = {field: event[field] for field in loaded}
    if loaded != expected:
        raise ApiError(
            503,
            '目前的名冊或路網與事件指定的版本不符。',
            details={'event': expected, 'loaded': loaded},
        )


def shelter_kind(site):
    if site['kind'] == 'park':
        return 'refuge'
    if site.get('indoor') is True:
        return 'shelter'
    if site.get('outdoor') is True:
        return 'refuge'
    return None


def _drill_exclusion(site):
    if site is None:
        return '名冊無此場所'
    if not site['earthquake']:
        return '名冊未列為震災適用'
    if site['status'] == 'closed':
        return '名冊列為停用'
    if site['lat'] is None or site['lon'] is None:
        return '名冊缺少座標'
    if shelter_kind(site) is None:
        return '名冊未確認屬於室內或室外場所'
    return None


def _select_shelters(repository, districts, shelter_ids):
    catalog, _ = repository.load()
    selected = {
        site['id']
        for site in catalog
        if (districts and site['district'] in districts or not districts and not shelter_ids)
        and _drill_exclusion(site) is None
    }
    if shelter_ids:
        by_id = {site['id']: site for site in catalog}
        errors = []
        for shelter_id in sorted(set(shelter_ids)):
            reason = _drill_exclusion(by_id.get(shelter_id))
            if reason:
                errors.append(f'{shelter_id}（{reason}）')
        if errors:
            raise ValueError('無法納入事件的場所：' + '、'.join(errors))
        selected.update(shelter_ids)
    if not selected:
        raise ValueError('沒有符合條件的事件場所')
    return sorted(selected)


def event_body(event):
    end = event['ended_at'] if event['ended_at'] is not None else event['ends_at']
    return {
        'event_id': event['event_id'],
        'mode': event['mode'],
        'title': event['title'],
        'starts_at': utc_iso(datetime.fromtimestamp(event['starts_at'], UTC)),
        'ends_at': utc_iso(datetime.fromtimestamp(end, UTC)) if end != OPEN_END else None,
        'graph_version': event['graph_version'],
        'catalog_version': event['catalog_version'],
        'routing_revision': event['routing_revision'],
        'earthquake_id': event['earthquake_id'],
        'notice': REAL_NOTICE if event['mode'] == 'real' else NOTICE,
        'policy': POLICY,
    }


def _event(conn, event_id):
    event = conn.execute('SELECT * FROM v1_drill_events WHERE event_id=?', (event_id,)).fetchone()
    if event is None:
        raise ApiError(404, '找不到事件。')
    return event


def _event_for_navigation(conn, event_id, now):
    event = _event(conn, event_id)
    if event['ended_at'] is not None or not event['starts_at'] <= now < event['ends_at']:
        raise ApiError(409, '事件尚未開始或已結束。', code='EVENT_NOT_ACTIVE')
    return event


def _selected_shelters(conn, repository, event_id):
    catalog, _ = repository.load()
    by_id = {site['id']: site for site in catalog}
    rows = conn.execute(
        'SELECT shelter_id FROM v1_drill_shelters WHERE event_id=? ORDER BY shelter_id',
        (event_id,),
    )
    try:
        return [by_id[row['shelter_id']] for row in rows]
    except KeyError as error:
        raise ApiError(503, '名冊快照缺少已排定的演練場所。') from error


def opening_rows(conn, event):
    return {
        row['shelter_id']: row
        for row in conn.execute(
            'SELECT * FROM v1_shelter_opening_audit WHERE event_id=? '
            'AND (shelter_id,version) IN (SELECT shelter_id,MAX(version) '
            'FROM v1_shelter_opening_audit WHERE event_id=? GROUP BY shelter_id)',
            (event['event_id'], event['event_id']),
        )
    }


def _navigation_disabled_reason(repository, site, event, opening, *, crowd_paused):
    if event['mode'] == 'real' and shelter_kind(site) == 'shelter':
        if opening is None or opening['status'] == 'unknown':
            return 'opening_unconfirmed'
        if opening['status'] == 'closed':
            return 'closed'
    if crowd_paused:
        return 'crowd_paused'
    if site['lat'] is None or site['lon'] is None or not repository.snaps(site):
        return 'unmapped'
    return None


def _shelter_body(repository, site, event, crowd_status, opening=None):
    location = None
    if site['lat'] is not None and site['lon'] is not None:
        location = {'lat': site['lat'], 'lon': site['lon']}
    disabled_reason = _navigation_disabled_reason(
        repository, site, event, opening, crowd_paused=crowd_status == 'paused'
    )
    real = event['mode'] == 'real'
    published = opening is not None and opening['status'] != 'unknown'
    operational = 'open' if not real or shelter_kind(site) == 'refuge' else 'unknown'
    opening_body = None
    if published:
        operational = opening['status']
        opening_body = {
            'status': operational,
            'basis_source': opening['basis_source'],
            'basis_url': opening['basis_url'],
            'basis_published_at': utc_iso(
                datetime.fromtimestamp(opening['basis_published_at'], UTC)
            ),
            'set_at': utc_iso(datetime.fromtimestamp(opening['set_at'], UTC)),
            'version': opening['version'],
        }
    return {
        'shelter_id': site['id'],
        'name': site['name'],
        'district': site['district'],
        'kind': shelter_kind(site),
        'location': location,
        'operational_status': operational,
        'status_source': 'official_notice' if published else ('catalog' if real else 'drill'),
        'crowd_status': crowd_status,
        'navigation_enabled': disabled_reason is None,
        'navigation_disabled_reason': disabled_reason,
        'entrance_step_free': 'unknown',
        'entrance': None,
        'status_updated_at': utc_iso(
            datetime.fromtimestamp(opening['set_at'] if opening else event['created_at'], UTC)
        ),
        'opening': opening_body,
    }


def insert_event(
    conn, repository, *, title, mode, start, end, now, earthquake_id, districts, shelter_ids
):
    if conn.execute(
        'SELECT 1 FROM v1_drill_events WHERE starts_at<? AND COALESCE(ended_at,ends_at)>? LIMIT 1',
        (end, start),
    ).fetchone():
        raise ApiError(409, '事件時段與既有事件重疊', code='EVENT_ALREADY_ACTIVE')
    versions = snapshot_versions(repository)
    try:
        selected = _select_shelters(repository, districts, shelter_ids)
    except ValueError as error:
        raise ApiError(422, str(error)) from None
    event_id = str(uuid.uuid4())
    conn.execute(
        'INSERT INTO v1_drill_events '
        '(event_id,title,starts_at,ends_at,created_at,graph_version,catalog_version,mode,earthquake_id) '
        'VALUES (?,?,?,?,?,?,?,?,?)',
        (
            event_id,
            title,
            start,
            end,
            now,
            versions['graph_version'],
            versions['catalog_version'],
            mode,
            earthquake_id,
        ),
    )
    conn.executemany(
        'INSERT INTO v1_drill_shelters VALUES (?,?)',
        ((event_id, shelter_id) for shelter_id in selected),
    )
    return _event(conn, event_id)


def create_drill_event(db, repository, title, starts_at, ends_at, districts, shelter_ids):
    title = title.strip()
    if not 1 <= len(title) <= 200:
        raise ValueError('演練標題必須為 1 至 200 字元')
    start, end = parse_utc(starts_at), parse_utc(ends_at)
    if start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0):
        raise ValueError('演練時間必須是 UTC 日期與時間，並以 Z 結尾')
    start, end = start.timestamp(), end.timestamp()
    if start >= end:
        raise ValueError('演練結束時間必須晚於開始時間')
    with db.transaction() as conn:
        event = insert_event(
            conn,
            repository,
            title=title,
            mode='drill',
            start=start,
            end=end,
            now=time.time(),
            earthquake_id=None,
            districts=districts,
            shelter_ids=shelter_ids,
        )
    return event_body(event)


def _bearing(first, last):
    lon1, lat1 = map(math.radians, first)
    lon2, lat2 = map(math.radians, last)
    delta = lon2 - lon1
    east = math.sin(delta) * math.cos(lat2)
    north = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta)
    return math.degrees(math.atan2(east, north))


def _maneuver(incoming, outgoing):
    """Compare the last incoming segment and first outgoing segment.

    Under 30° means straight, over 150° means a U-turn, and the range in between
    uses the sign of the turn. Bearings increase clockwise, so positive is right.
    """
    angle = (_bearing(*outgoing[:2]) - _bearing(*incoming[-2:]) + 180) % 360 - 180
    if abs(angle) < 30:
        return 'continue'
    if abs(angle) > 150:
        return 'u_turn'
    return 'turn_right' if angle > 0 else 'turn_left'


def _route_steps(graph, edge_ids, node_ids):
    steps = []
    offset = 0
    previous = None
    for step in graph.route_steps(edge_ids, node_ids):
        edges = step['edge_ids']
        node = graph.nodes[node_ids[offset]]
        first = graph.geometry(edges[:1], node_ids[offset : offset + 1])
        maneuver = 'depart' if previous is None else _maneuver(previous, first)
        offset += len(edges)
        previous = graph.geometry(edges[-1:], node_ids[offset - 1 : offset])
        named = any(
            edge['name'] and edge['name'] != edge.get('highway')
            for edge in (graph.edges[edge_id] for edge_id in edges)
        )
        steps.append(
            {
                'name': step['name'] if named else '未命名道路',
                'start': {'lat': node['lat'], 'lon': node['lon']},
                'maneuver': maneuver,
                'distance_m': step['distance_m'],
                'edge_ids': edges,
                'has_stairs': any(graph.edges[edge_id]['stairs'] for edge_id in edges),
            }
        )
    return steps


def _destination_pool(repository, selected, destination_id, paused, event, openings):
    def disabled_reason(site):
        return _navigation_disabled_reason(
            repository, site, event, openings.get(site['id']), crowd_paused=site['id'] in paused
        )

    if destination_id is None:
        return [site for site in selected if disabled_reason(site) is None]
    site = next((site for site in selected if site['id'] == destination_id), None)
    if site is None:
        raise ApiError(404, '找不到此事件的指定場所。')
    reason = disabled_reason(site)
    if reason is not None:
        raise ApiError(
            409,
            '指定場所目前無法導航。',
            code='DESTINATION_UNAVAILABLE',
            details={'reason': reason},
        )
    return [site]


def _compute_route(repository, origin, destinations, blocked=None, multipliers=None):
    graph = repository.graph
    starts = graph.nearest(origin.lat, origin.lon, WALKING, max_distance=150, limit=1)
    if not starts:
        raise ApiError(409, '起點 150 公尺內找不到可步行路網。', code='NO_ROUTE')
    _, start = starts[0]
    targets = [(repository.snaps(site)[0][1], site) for site in destinations]
    if not targets:
        raise ApiError(409, '找不到可導航的場所。', code='NO_ROUTE')
    distances, previous = graph.dijkstra(
        start,
        WALKING,
        blocked=blocked,
        targets={node for node, _ in targets},
        max_distance=math.inf,
        stop_at_first_target=not multipliers,
        multipliers=multipliers,
        prune_by_actual_distance=bool(multipliers),
    )
    actual = {}
    reachable = []
    for node, site in targets:
        if node not in distances:
            continue
        if node not in actual:
            if multipliers:
                _, edges = graph.path(start, node, previous)
                actual[node] = sum(graph.edges[edge_id]['length'] for edge_id in edges)
            else:
                actual[node] = distances[node]
        reachable.append((actual[node], site['id'], node, site))
    if not reachable:
        raise ApiError(409, '找不到可抵達場所的步行路線。', code='NO_ROUTE')
    distance, _, target, site = min(reachable)
    node_ids, edge_ids = graph.path(start, target, previous)
    return site, {
        'shelter_name': site['name'],
        'distance_m': round(distance, 1),
        'duration_seconds': math.ceil(distances[target] / WALKING.speed),
        'geometry': {'type': 'LineString', 'coordinates': graph.geometry(edge_ids, node_ids)},
        'steps': _route_steps(graph, edge_ids, node_ids),
        'warnings': [
            '場所座標不是入口，導航終點為附近路網節點。',
            '路線已避開管理員確認的封閉路段；路況來自使用者回報，未經官方查證。',
        ],
        'attribution': '© OpenStreetMap contributors · ODbL 1.0',
    }


def _route_status(route, now):
    status = route['status']
    if status in ACTIVE_ROUTES and route['valid_until'] <= now:
        return 'expired'
    return status


def _check_previous_route(route, event_id, now):
    if route['event_id'] != event_id or _route_status(route, now) not in ACTIVE_ROUTES:
        raise ApiError(409, '原路線已失效或被取代。', code='ROUTE_NOT_ACTIVE')


def _owned_route(conn, user_id, route_id):
    route = conn.execute(
        'SELECT * FROM v1_routes WHERE route_id=? AND user_id=?', (str(route_id), user_id)
    ).fetchone()
    if route is None:
        raise ApiError(404, '找不到路線。')
    return route


def _route_body(route, payload, status):
    if route['check_in_id'] is not None:
        payload = {
            **payload,
            'warnings': [*payload['warnings'], 'GPS 報到與離場以名冊座標為參考中心。'],
        }
    return {
        **payload,
        'route_id': route['route_id'],
        'event_id': route['event_id'],
        'shelter_id': route['shelter_id'],
        'status': status,
        'reroute_reason': route['reroute_reason'],
        'check_in_id': route['check_in_id'],
        'created_at': utc_iso(datetime.fromtimestamp(route['created_at'], UTC)),
        'valid_until': utc_iso(datetime.fromtimestamp(route['valid_until'], UTC)),
    }


def _prepare_route(conn, repository, user_id, body, now, in_taipei):
    event_id = str(body.event_id)
    event = _event_for_navigation(conn, event_id, now)
    _check_snapshots(repository, event)
    if not in_taipei(body.origin.lat, body.origin.lon):
        raise ApiError(422, '起點不在臺北市內。', code='OUTSIDE_TAIPEI')
    if body.previous_route_id is not None:
        previous = _owned_route(conn, user_id, body.previous_route_id)
        _check_previous_route(previous, event_id, now)
    selected = _selected_shelters(conn, repository, event_id)
    paused = {
        row['shelter_id']
        for row in conn.execute(
            'SELECT shelter_id FROM v1_crowd_pauses WHERE event_id=?', (event_id,)
        )
    }
    destinations = _destination_pool(
        repository, selected, body.destination_shelter_id, paused, event, opening_rows(conn, event)
    )
    return event, destinations


def _save_route(conn, repository, user_id, previous_route_id, now, event, shelter_id, payload):
    event_id = event['event_id']
    latest = _event_for_navigation(conn, event_id, now)
    _check_snapshots(repository, latest)
    if any(
        latest[field] != event[field]
        for field in ('routing_revision', 'graph_version', 'catalog_version')
    ):
        raise ApiError(409, '導航狀態已變更，請重新規劃。', code='ROUTING_STATE_CHANGED')
    if previous_route_id is not None:
        previous = _owned_route(conn, user_id, previous_route_id)
        _check_previous_route(previous, event_id, now)
    route = {
        'route_id': str(uuid.uuid4()),
        'event_id': event_id,
        'shelter_id': shelter_id,
        'reroute_reason': None,
        'check_in_id': None,
        'created_at': now,
        'valid_until': min(now + POLICY['route_lifetime_seconds'], latest['ends_at']),
    }
    payload['graph_version'] = latest['graph_version']
    payload['routing_revision'] = latest['routing_revision']
    conn.execute(
        'INSERT INTO v1_routes '
        '(route_id, event_id, user_id, shelter_id, status, created_at, valid_until, payload) '
        "VALUES (?,?,?,?,'active',?,?,?)",
        (
            route['route_id'],
            event_id,
            user_id,
            route['shelter_id'],
            route['created_at'],
            route['valid_until'],
            json.dumps(payload, ensure_ascii=False),
        ),
    )
    if previous_route_id is not None:
        conn.execute(
            "UPDATE v1_routes SET status='superseded' WHERE route_id=?", (str(previous_route_id),)
        )
    return 201, _route_body(route, payload, 'active')


def make_router(db, repository, current, clock, in_taipei):
    from .v1_presence import refresh_crowd_state
    from .v1_road import refresh_road_state, routing_weights

    create_tables(db)
    router = APIRouter(prefix=PREFIX)

    def refresh_routing(conn, event_id, now):
        event = _event(conn, event_id)
        revision = event['routing_revision']
        if event['ended_at'] is not None or event['ends_at'] <= now:
            return revision
        refresh_road_state(conn, event_id, now)
        latest = _event(conn, event_id)['routing_revision']
        refresh_crowd_state(conn, event_id, now, bump_revision=revision == latest)
        return _event(conn, event_id)['routing_revision']

    @router.get('/events/active', tags=['事件'], dependencies=[Depends(current)])
    def active_event():
        now = clock()
        with db.transaction() as conn:
            event = conn.execute(
                'SELECT * FROM v1_drill_events WHERE starts_at<=? AND ends_at>? AND ended_at IS NULL',
                (now, now),
            ).fetchone()
            if event is None:
                raise ApiError(404, '目前沒有進行中的事件。', code='NO_ACTIVE_EVENT')
            refresh_crowd_state(conn, event['event_id'], now)
            return event_body(_event(conn, event['event_id']))

    @router.get('/shelters', tags=['場所'], dependencies=[Depends(current)])
    def list_shelters(
        request: Request,
        event_id: uuid.UUID,
        district: str | None = None,
        limit: int | None = None,
        cursor: str | None = Query(None, max_length=512),
    ):
        size = page_limit(limit)
        if district is not None and district not in DISTRICTS:
            raise ApiError(422, 'district 必須是臺北市行政區。', details={'field': 'district'})
        filters = {'event_id': str(event_id), 'district': district}
        cursors = request.app.state.cursors
        after = ''
        if cursor is not None:
            position = cursors.decode(cursor)
            if position.get('filters') != filters or not isinstance(position.get('after'), str):
                raise ApiError(400, '分頁游標和查詢條件不符，請從第一頁重新查詢。')
            after = position['after']
        with db.transaction() as conn:
            now = clock()
            event_id = str(event_id)
            event = _event_for_navigation(conn, event_id, now)
            _check_snapshots(repository, event)
            selected = _selected_shelters(conn, repository, event_id)
            openings = opening_rows(conn, event)
            states, _ = refresh_crowd_state(conn, event_id, now)
            revision = _event(conn, event_id)['routing_revision']
        page = [
            site
            for site in selected
            if site['id'] > after and (district is None or site['district'] == district)
        ][: size + 1]
        next_cursor = None
        if len(page) > size:
            next_cursor = cursors.encode({'after': page[size - 1]['id'], 'filters': filters})
        return {
            'items': [
                _shelter_body(
                    repository,
                    site,
                    event,
                    states.get(site['id'], 'unknown'),
                    openings.get(site['id']),
                )
                for site in page[:size]
            ],
            'next_cursor': next_cursor,
            'routing_revision': revision,
        }

    @router.post('/routes', tags=['導航'], status_code=201)
    async def create_route(body: RouteInput, request: Request, session=Depends(current)):
        key = parse_idempotency_key(request.headers.get('Idempotency-Key'))
        raw_body = await request.body()
        user_id = session['user_id']

        def save_idempotently():
            event_id = str(body.event_id)
            try:
                now = clock()
                with db.transaction() as conn:
                    refresh_routing(conn, event_id, now)
                with closing(db.connect()) as conn:
                    # 路況與事件版本來自同一份讀取快照；算路在交易結束後進行。
                    conn.execute('BEGIN')
                    event, destinations = _prepare_route(
                        conn, repository, user_id, body, now, in_taipei
                    )
                    weights = routing_weights(conn, event_id)
                site, payload = _compute_route(repository, body.origin, destinations, *weights)
                prepared = event, site['id'], payload
            except ApiError as error:
                # A replay must still win if the event or previous route has since expired.
                prepared = error

            def operation(conn):
                if isinstance(prepared, ApiError):
                    raise prepared
                now = clock()
                refresh_routing(conn, event_id, now)
                return _save_route(
                    conn, repository, user_id, body.previous_route_id, now, *prepared
                )

            return request.app.state.idempotency.run(
                user_id, 'POST', request.url.path, key, raw_body, operation
            )

        status, result, _ = await run_in_threadpool(save_idempotently)
        return JSONResponse(result, status_code=status)

    @router.get('/routes/{route_id}', tags=['導航'])
    def get_route(route_id: uuid.UUID, session=Depends(current)):
        with db.transaction() as conn:
            now = clock()
            route = _owned_route(conn, session['user_id'], route_id)
            if route['payload'] is None:
                raise ApiError(
                    404,
                    '這條路線的詳細內容已依保存期限刪除',
                    details={'reason': 'retention_expired'},
                )
            event_id = route['event_id']
            revision = refresh_routing(conn, event_id, now)
            route = _owned_route(conn, session['user_id'], route_id)
            payload = json.loads(route['payload'])
            payload['routing_revision'] = revision
        return _route_body(route, payload, _route_status(route, now))

    return router
