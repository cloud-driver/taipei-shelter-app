"""Admin-managed events, official opening evidence, and in-app announcements."""

import math
import re
import unicodedata
import uuid
from contextlib import closing
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import Field, HttpUrl, StringConstraints

from .api_v1 import PREFIX, ApiError, page_limit, parse_idempotency_key, parse_utc, utc_iso
from .models import Model
from .public_data import DISTRICTS
from .v1_auth import make_admin_dependency
from .v1_navigation import (
    OPEN_END,
    _event,
    _event_for_navigation,
    _shelter_body,
    event_body,
    insert_event,
    opening_rows,
    shelter_kind,
)
from .v1_notifications import (
    close_event_notifications,
    enqueue_notification,
    send_route_notifications,
)
from .v1_presence import ShelterID, _site, refresh_crowd_state

SHORT_TEXT = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
SITE_ID = Annotated[str, StringConstraints(pattern=r'^[A-Za-z0-9._:-]{1,120}$')]
OFFICIAL_TERMS = (
    '警報',
    '警訊',
    '疏散令',
    '官方',
    '地震速報',
    '政府命令',
    '市府命令',
    '消防局命令',
    '請立即撤離',
)
SCHEMA = """
CREATE TABLE IF NOT EXISTS v1_event_audit (
 change_id INTEGER PRIMARY KEY, event_id TEXT NOT NULL REFERENCES v1_drill_events(event_id),
 operator_id TEXT NOT NULL REFERENCES v1_users(user_id), action TEXT NOT NULL,
 reason TEXT NOT NULL, changed_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS v1_shelter_opening_audit (
 event_id TEXT NOT NULL, shelter_id TEXT NOT NULL, version INTEGER NOT NULL,
 status TEXT NOT NULL, basis_source TEXT, basis_url TEXT, basis_published_at REAL,
 set_at REAL NOT NULL, operator_id TEXT NOT NULL REFERENCES v1_users(user_id), reason TEXT NOT NULL,
 PRIMARY KEY(event_id,shelter_id,version),
 FOREIGN KEY(event_id,shelter_id) REFERENCES v1_drill_shelters(event_id,shelter_id));
CREATE TABLE IF NOT EXISTS v1_event_announcements (
 announcement_id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES v1_drill_events(event_id),
 operator_id TEXT NOT NULL REFERENCES v1_users(user_id), title TEXT NOT NULL, body TEXT NOT NULL,
 published_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS v1_announcements_page
 ON v1_event_announcements(event_id,published_at,announcement_id);
"""


class EventEndInput(Model):
    reason: SHORT_TEXT


class EventStartInput(EventEndInput):
    mode: Literal['drill', 'real']
    title: SHORT_TEXT
    earthquake_id: uuid.UUID | None
    starts_at: str | None
    ends_at: str | None
    districts: list[SHORT_TEXT] = Field(
        default_factory=list, min_length=1, max_length=len(DISTRICTS)
    )
    shelter_ids: list[SITE_ID] = Field(default_factory=list, min_length=1)


class OpeningInput(EventEndInput):
    event_id: uuid.UUID
    status: Literal['open', 'closed', 'unknown']
    basis_source: SHORT_TEXT | None
    basis_url: HttpUrl | None
    basis_published_at: str | None
    expected_version: int | None = Field(ge=1, strict=True)


class AnnouncementInput(Model):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


def create_tables(db):
    with db.transaction() as conn:
        for statement in SCHEMA.split(';'):
            if statement.strip():
                conn.execute(statement)


def _start(conn, repository, operator, body, now):
    if body.mode == 'real':
        if body.earthquake_id is None or body.starts_at is not None or body.ends_at is not None:
            raise ApiError(422, '真實事件須指定地震報告，並立即開始，結束時間由管理員設定。')
        earthquake_id = str(body.earthquake_id)
        quake = conn.execute(
            'SELECT 1 FROM v1_earthquakes WHERE earthquake_id=? AND EXISTS ('
            "SELECT 1 FROM v1_earthquake_sync WHERE source='complete' AND last_complete_sync_at IS NOT NULL)",
            (earthquake_id,),
        ).fetchone()
        if quake is None:
            raise ApiError(404, '找不到已同步的氣象署地震報告。')
        start, end = now, OPEN_END
    else:
        if body.earthquake_id is not None or body.starts_at is None or body.ends_at is None:
            raise ApiError(422, '演練須設定開始與結束時間。')
        earthquake_id = None
        start = parse_utc(body.starts_at).timestamp()
        end = parse_utc(body.ends_at).timestamp()
        if not start < end or end <= now or end == OPEN_END:
            raise ApiError(422, '演練結束時間須晚於開始時間及目前時間。')
    if not set(body.districts).issubset(DISTRICTS) or len(set(body.districts)) != len(
        body.districts
    ):
        raise ApiError(422, '行政區須為臺北市且每區僅選一次。')
    if len(set(body.shelter_ids)) != len(body.shelter_ids):
        raise ApiError(422, '每個場所僅能選一次。')
    event = insert_event(
        conn,
        repository,
        title=body.title,
        mode=body.mode,
        start=start,
        end=end,
        now=now,
        earthquake_id=earthquake_id,
        districts=body.districts,
        shelter_ids=body.shelter_ids,
    )
    conn.execute(
        "INSERT INTO v1_event_audit(event_id,operator_id,action,reason,changed_at) VALUES (?,?,'start',?,?)",
        (event['event_id'], operator, body.reason, now),
    )
    return 201, event_body(event)


def _end(conn, event_id, operator, reason, now):
    event = _event(conn, event_id)
    if event['ended_at'] is not None or event['ends_at'] <= now:
        return event_body(event)
    if event['starts_at'] > now:
        raise ApiError(409, '事件尚未開始。', code='EVENT_NOT_ACTIVE')
    conn.execute(
        'UPDATE v1_drill_events SET ends_at=?,ended_at=? WHERE event_id=?',
        (max(now, math.nextafter(event['starts_at'], math.inf)), now, event_id),
    )
    conn.execute(
        "UPDATE v1_routes SET status='expired',valid_until=MIN(valid_until,?) WHERE event_id=? "
        "AND status IN ('active','reroute_required')",
        (now, event_id),
    )
    conn.execute(
        "UPDATE v1_check_ins SET status='event_ended',departed_at=?,departure_method='event_ended' "
        "WHERE event_id=? AND status='present'",
        (now, event_id),
    )
    conn.execute(
        'UPDATE v1_check_ins SET rating_deadline=MIN(rating_deadline,?) WHERE event_id=?',
        (now, event_id),
    )
    close_event_notifications(conn, event_id, now)
    conn.execute(
        "INSERT INTO v1_event_audit(event_id,operator_id,action,reason,changed_at) VALUES (?,?,'end',?,?)",
        (event_id, operator, reason, now),
    )
    return event_body(_event(conn, event_id))


def _set_opening(conn, repository, shelter_id, body, operator, now):
    event_id = str(body.event_id)
    event = _event_for_navigation(conn, event_id, now)
    site = _site(conn, repository, event, shelter_id)
    if shelter_kind(site) != 'shelter':
        raise ApiError(422, '室外空曠處不需設定開設狀態。', code='OPENING_NOT_APPLICABLE')
    source, url, published_at = body.basis_source, body.basis_url, body.basis_published_at
    if body.status == 'unknown':
        if any(value is not None for value in (source, url, published_at)):
            raise ApiError(422, '清除開設依據時，來源、網址與發布時間必須為空值。')
    else:
        if source is None or published_at is None:
            raise ApiError(422, '請提供公告來源與發布時間。')
        published_at = parse_utc(published_at).timestamp()
        if published_at > now or (
            url is not None and (len(str(url)) > 500 or url.username or url.password)
        ):
            raise ApiError(422, '請提供已發布的公告時間與有效網址。')
    prior = opening_rows(conn, event).get(shelter_id)
    version = prior['version'] if prior else 0
    visible_version = version if prior and prior['status'] != 'unknown' else None
    if body.expected_version != visible_version:
        raise ApiError(409, '開設狀態已更新，請重新讀取。', code='VERSION_CONFLICT')
    conn.execute(
        'INSERT INTO v1_shelter_opening_audit VALUES (?,?,?,?,?,?,?,?,?,?)',
        (
            event_id,
            shelter_id,
            version + 1,
            body.status,
            source,
            str(url) if url else None,
            published_at,
            now,
            operator,
            body.reason,
        ),
    )
    conn.execute(
        'UPDATE v1_drill_events SET routing_revision=routing_revision+1 WHERE event_id=?',
        (event_id,),
    )
    if event['mode'] == 'real' and prior and prior['status'] == 'open' and body.status != 'open':
        routes = conn.execute(
            "UPDATE v1_routes SET status='reroute_required',reroute_reason='shelter_unavailable' "
            "WHERE event_id=? AND shelter_id=? AND status='active' AND valid_until>? "
            'RETURNING route_id,user_id',
            (event_id, shelter_id, now),
        ).fetchall()
        send_route_notifications(conn, routes, event_id, 'shelter_unavailable', now)
    states, _ = refresh_crowd_state(conn, event_id, now, bump_revision=False)
    opening = opening_rows(conn, event).get(shelter_id)
    return {
        'shelter': _shelter_body(
            repository, site, event, states.get(shelter_id, 'unknown'), opening
        ),
        'routing_revision': _event(conn, event_id)['routing_revision'],
    }


def _announcement_body(row):
    return {
        **{key: row[key] for key in ('announcement_id', 'event_id', 'title', 'body')},
        'published_at': utc_iso(datetime.fromtimestamp(row['published_at'], UTC)),
    }


def _publish(conn, event_id, user_id, body, now):
    text = unicodedata.normalize('NFKC', body.title + '\n' + body.body)
    normalized = re.sub(r'[\W_]+', '', text)
    if any(term in normalized for term in OFFICIAL_TERMS) or re.search(
        r'(?:政府|市府|消防局).{0,16}(?:命令|指示|下令)', normalized
    ):
        raise ApiError(
            422, '公告含可能被誤認為官方警報或指示的文字。', code='ANNOUNCEMENT_LOOKS_OFFICIAL'
        )
    event = _event_for_navigation(conn, event_id, now)
    announcement_id = str(uuid.uuid4())
    conn.execute(
        'INSERT INTO v1_event_announcements VALUES (?,?,?,?,?,?)',
        (announcement_id, event_id, user_id, body.title, body.body, now),
    )
    users = conn.execute(
        "SELECT user_id FROM v1_routes WHERE event_id=? AND status IN ('active','reroute_required') "
        "AND valid_until>? UNION SELECT user_id FROM v1_check_ins WHERE event_id=? AND status='present'",
        (event_id, now, event_id),
    ).fetchall()
    enqueue_notification(
        conn,
        [u['user_id'] for u in users],
        'event_announcement',
        {'announcement_id': announcement_id},
        event_id,
        None if event['ends_at'] == OPEN_END else event['ends_at'],
        now=now,
    )
    row = conn.execute(
        'SELECT * FROM v1_event_announcements WHERE announcement_id=?', (announcement_id,)
    ).fetchone()
    return 201, _announcement_body(row)


def make_router(db, repository, current, cursors, clock):
    create_tables(db)
    router = APIRouter(prefix=PREFIX)
    admin = make_admin_dependency(current)

    async def run_idempotent(request, session, operation):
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

    @router.post('/admin/events', status_code=201, tags=['管理'])
    async def start_event(body: EventStartInput, request: Request, session=Depends(admin)):
        return await run_idempotent(
            request,
            session,
            lambda conn: _start(conn, repository, session['user_id'], body, clock()),
        )

    @router.post('/admin/events/{event_id}/end', tags=['管理'])
    def end_event(event_id: uuid.UUID, body: EventEndInput, session=Depends(admin)):
        with db.transaction() as conn:
            return _end(conn, str(event_id), session['user_id'], body.reason, clock())

    @router.put('/admin/shelters/{shelter_id}/opening', tags=['管理'])
    def set_opening(shelter_id: ShelterID, body: OpeningInput, session=Depends(admin)):
        with db.transaction() as conn:
            return _set_opening(conn, repository, shelter_id, body, session['user_id'], clock())

    @router.post('/admin/events/{event_id}/announcements', status_code=201, tags=['管理'])
    async def publish(
        event_id: uuid.UUID, body: AnnouncementInput, request: Request, session=Depends(admin)
    ):
        return await run_idempotent(
            request,
            session,
            lambda conn: _publish(conn, str(event_id), session['user_id'], body, clock()),
        )

    @router.get('/events/{event_id}/announcements', tags=['事件'], dependencies=[Depends(current)])
    def announcements(
        event_id: uuid.UUID,
        announcement_id: uuid.UUID | None = None,
        cursor: str | None = Query(None, max_length=512),
        limit: int | None = None,
    ):
        size = page_limit(limit)
        event = str(event_id)
        filters = {
            'resource': 'announcements',
            'event_id': event,
            'announcement_id': str(announcement_id) if announcement_id else None,
        }
        where, params = ['event_id=?'], [event]
        if announcement_id:
            where.append('announcement_id=?')
            params.append(str(announcement_id))
        if cursor is not None:
            decoded = cursors.decode(cursor)
            at, key = decoded.get('at'), decoded.get('id')
            if (
                decoded.get('filters') != filters
                or not isinstance(at, (int, float))
                or not isinstance(key, str)
            ):
                raise ApiError(400, '分頁游標無效，請從第一頁重新查詢')
            where.append('(published_at,announcement_id)<(?,?)')
            params.extend((at, key))
        with closing(db.connect()) as conn:
            _event(conn, event)
            rows = conn.execute(
                'SELECT * FROM v1_event_announcements WHERE '
                + ' AND '.join(where)
                + ' ORDER BY published_at DESC,announcement_id DESC LIMIT ?',
                (*params, size + 1),
            ).fetchall()
        if announcement_id and not rows:
            raise ApiError(404, '找不到事件公告。')
        next_cursor = None
        if len(rows) > size:
            rows = rows[:size]
            next_cursor = cursors.encode(
                {
                    'filters': filters,
                    'at': rows[-1]['published_at'],
                    'id': rows[-1]['announcement_id'],
                }
            )
        return {'items': [_announcement_body(row) for row in rows], 'next_cursor': next_cursor}

    return router
