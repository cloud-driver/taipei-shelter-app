"""Account inbox and transactional email outbox."""

import json
import uuid
from contextlib import closing
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Response
from pydantic import Field

from .api_v1 import PREFIX, ApiError, page_limit, utc_iso
from .earthquake_intensity import DEMO_NOTICE_PREFIX, is_demo_report, taipei_intensity
from .models import Model

EMAIL_TYPES = {'earthquake_report': 'email_earthquake', 'route_changed': 'email_route_changed'}
DEDUPE_FIELDS = {
    'earthquake_report': ('earthquake_id',),
    'route_changed': ('route_id', 'routing_revision'),
    'crowd_rating_requested': ('check_in_id',),
    'event_announcement': ('announcement_id',),
}
RETENTION_SECONDS = 30 * 86400
SCHEMA = """
CREATE TABLE IF NOT EXISTS v1_user_notification_settings (
 user_id TEXT PRIMARY KEY REFERENCES v1_users(user_id),
 email TEXT, email_verified INTEGER NOT NULL DEFAULT 0, email_updated_at REAL,
 email_earthquake INTEGER NOT NULL DEFAULT 0, email_route_changed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS v1_notifications (
 notification_id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES v1_users(user_id),
 type TEXT NOT NULL, event_id TEXT, payload TEXT NOT NULL, dedupe_key TEXT NOT NULL,
 created_at REAL NOT NULL, read_at REAL, expires_at REAL, UNIQUE(user_id, type, dedupe_key));
CREATE INDEX IF NOT EXISTS v1_inbox_page ON v1_notifications(user_id, created_at, notification_id);
CREATE TABLE IF NOT EXISTS v1_email_outbox (
 notification_id TEXT PRIMARY KEY REFERENCES v1_notifications(notification_id) ON DELETE CASCADE,
 user_id TEXT NOT NULL REFERENCES v1_users(user_id), type TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','sent','failed','dropped')),
 attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at REAL NOT NULL, deadline_at REAL,
 sent_at REAL, last_error TEXT);
CREATE INDEX IF NOT EXISTS v1_email_due ON v1_email_outbox(status, next_attempt_at);
"""


def create_tables(db):
    with db.transaction() as conn:
        for statement in SCHEMA.split(';'):
            if statement.strip():
                conn.execute(statement)


def account_email(conn, user_id):
    row = conn.execute(
        'SELECT email FROM v1_user_notification_settings WHERE user_id=? AND email_verified=1',
        (user_id,),
    ).fetchone()
    return row['email'] if row else None


def update_account_email(conn, user_id, email, now):
    conn.execute(
        'INSERT INTO v1_user_notification_settings(user_id,email,email_verified,email_updated_at) '
        'VALUES (?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET email=excluded.email, '
        'email_verified=excluded.email_verified,email_updated_at=excluded.email_updated_at',
        (user_id, email, int(email is not None), now),
    )


def disable_email(conn, user_id):
    conn.execute('DELETE FROM v1_user_notification_settings WHERE user_id=?', (user_id,))
    conn.execute(
        "UPDATE v1_email_outbox SET status='dropped',last_error='account_disabled' "
        "WHERE user_id=? AND status='pending'",
        (user_id,),
    )


def enqueue_notification(conn, user_ids, type, payload, event_id, email_deadline, *, now):
    """Insert once per recipient and business object, in the caller's transaction."""
    dedupe_key = json.dumps([payload[key] for key in DEDUPE_FIELDS[type]], separators=(',', ':'))
    opted_in = EMAIL_TYPES.get(type)
    for user_id in set(user_ids):
        notification_id = str(uuid.uuid4())
        data = {**payload, 'type': type, 'notification_id': notification_id}
        if event_id is not None:
            data['event_id'] = event_id
        inserted = conn.execute(
            'INSERT INTO v1_notifications '
            '(notification_id,user_id,type,event_id,payload,dedupe_key,created_at,expires_at) '
            "SELECT ?,user_id,?,?,?,?,?,? FROM v1_users WHERE user_id=? AND status='active' "
            'ON CONFLICT(user_id,type,dedupe_key) DO NOTHING',
            (
                notification_id,
                type,
                event_id,
                json.dumps(data),
                dedupe_key,
                now,
                email_deadline,
                user_id,
            ),
        ).rowcount
        if inserted and opted_in and (email_deadline is None or now < email_deadline):
            conn.execute(
                'INSERT INTO v1_email_outbox '
                '(notification_id,user_id,type,status,next_attempt_at,deadline_at) '
                "SELECT ?,user_id,?,'pending',?,? FROM v1_user_notification_settings "
                f'WHERE user_id=? AND email_verified=1 AND email IS NOT NULL AND {opted_in}=1',
                (notification_id, type, now, email_deadline, user_id),
            )


def send_route_notifications(conn, routes, event_id, reason, now):
    if not routes:
        return
    event = conn.execute(
        "SELECT routing_revision,CASE WHEN mode='real' AND ended_at IS NULL THEN NULL "
        'ELSE ends_at END AS deadline FROM v1_drill_events WHERE event_id=?',
        (event_id,),
    ).fetchone()
    for route in routes:
        enqueue_notification(
            conn,
            [route['user_id']],
            'route_changed',
            {
                'route_id': route['route_id'],
                'reason': reason,
                'routing_revision': str(event['routing_revision']),
            },
            event_id,
            event['deadline'],
            now=now,
        )


def prune_notifications(conn, now):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='v1_notifications'").fetchone():
        conn.execute('DELETE FROM v1_notifications WHERE created_at<?', (now - RETENTION_SECONDS,))


def close_event_notifications(conn, event_id, now):
    conn.execute(
        "UPDATE v1_email_outbox SET status='dropped',last_error='event_ended',deadline_at=? "
        "WHERE status='pending' AND notification_id IN "
        '(SELECT notification_id FROM v1_notifications WHERE event_id=?)',
        (now, event_id),
    )
    conn.execute(
        'UPDATE v1_notifications SET expires_at=? WHERE event_id=? '
        'AND (expires_at IS NULL OR expires_at>?)',
        (now, event_id, now),
    )


class NotificationRead(Model):
    notification_ids: list[uuid.UUID] = Field(max_length=100)


class NotificationSettingsInput(Model):
    email_earthquake: bool = Field(strict=True)
    email_route_changed: bool = Field(strict=True)


def _settings(conn, user_id):
    row = conn.execute(
        'SELECT * FROM v1_user_notification_settings WHERE user_id=?', (user_id,)
    ).fetchone()
    email = row['email'] if row and row['email_verified'] else None
    masked = None
    if email:
        name, domain = email.rsplit('@', 1)
        masked = f'{name[:1]}***@{domain}'
    return {
        'email': masked,
        'email_verified': email is not None,
        'email_earthquake': bool(row and row['email_earthquake']),
        'email_route_changed': bool(row and row['email_route_changed']),
    }


def _iso(ts):
    return utc_iso(datetime.fromtimestamp(ts, UTC)) if ts is not None else None


def _inbox_item(row):
    item = {
        'data': json.loads(row['payload']),
        'created_at': _iso(row['created_at']),
        'read_at': _iso(row['read_at']),
        'expires_at': _iso(row['expires_at']),
    }
    if raw := row['earthquake_payload']:
        report = json.loads(raw)
        item['summary'] = {
            'magnitude': report['magnitude'],
            'taipei_intensity': taipei_intensity(report['intensities']),
        }
        if is_demo_report(report):
            item['summary']['title'] = DEMO_NOTICE_PREFIX + '氣象署地震報告'
    elif body := row['announcement_body']:
        item['summary'] = {'announcement_line': body.splitlines()[0]}
    elif shelter := row['shelter_name']:
        item['summary'] = {'shelter_name': shelter}
    return item


def make_router(db, current, cursors, clock):
    router = APIRouter(prefix=PREFIX, tags=['通知'])

    @router.get('/me/notifications')
    def notifications(
        unread_only: bool = False,
        limit: int | None = None,
        cursor: str | None = Query(None, max_length=512),
        session=Depends(current),
    ):
        user_id = session['user_id']
        size = page_limit(limit)
        filters = {'resource': 'notifications', 'user': user_id, 'unread_only': unread_only}
        where = ['n.user_id=?']
        params = [user_id]
        if unread_only:
            where.append('n.read_at IS NULL')
        if cursor is not None:
            decoded = cursors.decode(cursor)
            at, key = decoded.get('at'), decoded.get('id')
            if (
                decoded.get('filters') != filters
                or not isinstance(at, (int, float))
                or not isinstance(key, str)
            ):
                raise ApiError(400, '分頁游標無效，請從第一頁重新查詢')
            where.append('(n.created_at,n.notification_id)<(?,?)')
            params.extend([at, key])
        with closing(db.connect()) as conn:
            rows = conn.execute(
                'SELECT n.*,q.payload AS earthquake_payload,a.body AS announcement_body,c.shelter_name '
                'FROM v1_notifications n '
                "LEFT JOIN v1_earthquakes q ON n.type='earthquake_report' "
                "AND q.earthquake_id=json_extract(n.payload,'$.earthquake_id') "
                "LEFT JOIN v1_event_announcements a ON n.type='event_announcement' "
                "AND a.event_id=n.event_id AND a.announcement_id=json_extract(n.payload,'$.announcement_id') "
                "LEFT JOIN v1_check_ins c ON n.type='crowd_rating_requested' "
                'AND c.user_id=n.user_id AND c.event_id=n.event_id '
                "AND c.check_in_id=json_extract(n.payload,'$.check_in_id') WHERE "
                + ' AND '.join(where)
                + ' ORDER BY n.created_at DESC,n.notification_id DESC LIMIT ?',
                (*params, size + 1),
            ).fetchall()
        next_cursor = None
        if len(rows) > size:
            rows = rows[:size]
            next_cursor = cursors.encode(
                {
                    'filters': filters,
                    'at': rows[-1]['created_at'],
                    'id': rows[-1]['notification_id'],
                }
            )
        return {
            'items': [_inbox_item(row) for row in rows],
            'next_cursor': next_cursor,
        }

    @router.post('/me/notifications/read', status_code=204)
    def mark_read(body: NotificationRead, session=Depends(current)):
        with db.transaction() as conn:
            conn.executemany(
                'UPDATE v1_notifications SET read_at=? WHERE user_id=? '
                'AND notification_id=? AND read_at IS NULL',
                ((clock(), session['user_id'], str(key)) for key in set(body.notification_ids)),
            )
        return Response(status_code=204)

    @router.get('/me/notification-settings')
    def get_settings(session=Depends(current)):
        with closing(db.connect()) as conn:
            return _settings(conn, session['user_id'])

    @router.put('/me/notification-settings')
    def put_settings(body: NotificationSettingsInput, session=Depends(current)):
        user_id = session['user_id']
        with db.transaction() as conn:
            user = conn.execute(
                'SELECT status FROM v1_users WHERE user_id=?', (user_id,)
            ).fetchone()
            if user['status'] != 'active':
                raise ApiError(403, '帳號已停用', code='ACCOUNT_DISABLED')
            if (body.email_earthquake or body.email_route_changed) and not account_email(
                conn, user_id
            ):
                raise ApiError(409, 'Google 帳號未提供已驗證 Email', code='EMAIL_UNAVAILABLE')
            conn.execute(
                'INSERT INTO v1_user_notification_settings(user_id,email_earthquake,email_route_changed) '
                'VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET '
                'email_earthquake=excluded.email_earthquake,email_route_changed=excluded.email_route_changed',
                (user_id, body.email_earthquake, body.email_route_changed),
            )
            for email_type, setting in EMAIL_TYPES.items():
                if not getattr(body, setting):
                    conn.execute(
                        "UPDATE v1_email_outbox SET status='dropped',last_error='opted_out' "
                        "WHERE user_id=? AND type=? AND status='pending'",
                        (user_id, email_type),
                    )
            return _settings(conn, user_id)

    return router
