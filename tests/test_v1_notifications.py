import json
import smtplib
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
import test_v1_auth as auth

from app.cli import prune
from app.v1_earthquakes import inject_record
from app.v1_email import SmtpSender, smtp_sender, work_once
from app.v1_notifications import enqueue_notification

app_db = auth.app_db
clock = auth.clock
google = auth.google

INBOX = '/api/v1/me/notifications'
SETTINGS = '/api/v1/me/notification-settings'
EMAIL = 'person@example.test'
OPTS = {'email_earthquake': True, 'email_route_changed': False}


def login(client, google, *, sub='recipient', verified=True, address=EMAIL):
    response = client.post(
        '/api/v1/auth/google',
        json={
            'id_token': google.token(sub, email=address, email_verified=verified),
            'device_id': str(uuid.uuid4()),
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body['user']['user_id'], auth.bearer(body)


def enqueue(conn, ids, key, now, deadline=None):
    enqueue_notification(
        conn,
        ids,
        'earthquake_report',
        {'earthquake_id': key},
        None,
        deadline if deadline is not None else now + 60,
        now=now,
    )


def jobs(db):
    with closing(db.connect()) as conn:
        return [dict(row) for row in conn.execute('SELECT * FROM v1_email_outbox')]


def test_rollback_dedupe_inbox_isolation_and_read(app_db, google, clock):
    api, db = app_db
    user, headers = login(api, google)
    other, other_headers = login(api, google, sub='other')
    assert api.put(SETTINGS, headers=headers, json=OPTS).status_code == 200
    key = str(uuid.uuid4())
    with pytest.raises(RuntimeError), db.transaction() as conn:
        enqueue(conn, [user], key, clock())
        raise RuntimeError('test rollback')
    assert jobs(db) == [] and api.get(INBOX, headers=headers).json()['items'] == []
    with db.transaction() as conn:
        enqueue(conn, [user, user, other], key, clock())
        enqueue(conn, [user, other], key, clock())
        enqueue(conn, [user], str(uuid.uuid4()), clock())
    assert len(jobs(db)) == 2 and {job['user_id'] for job in jobs(db)} == {user}
    page = api.get(INBOX, headers=headers, params={'limit': 1, 'unread_only': True}).json()
    cursor = page['next_cursor']
    key = page['items'][0]['data']['notification_id']
    params = {'cursor': cursor, 'unread_only': True, 'limit': 1}
    assert api.get(INBOX, headers=other_headers, params=params).status_code == 400
    assert len(api.get(INBOX, headers=headers, params=params).json()['items']) == 1
    read = {'notification_ids': [key, key]}
    assert api.post(INBOX + '/read', headers=other_headers, json=read).status_code == 204
    assert api.get(INBOX, headers=headers).json()['items'][0]['read_at'] is None
    assert api.post(INBOX + '/read', headers=headers, json=read).status_code == 204
    read_at = api.get(INBOX, headers=headers).json()['items'][0]['read_at']
    clock.now += 5
    assert api.post(INBOX + '/read', headers=headers, json=read).status_code == 204
    assert api.get(INBOX, headers=headers).json()['items'][0]['read_at'] == read_at
    assert len(api.get(INBOX, headers=headers, params={'unread_only': True}).json()['items']) == 1
    assert len(api.get(INBOX, headers=other_headers).json()['items']) == 1


def test_verified_email_refresh_settings_and_disable(app_db, google, clock):
    api, db = app_db
    user, headers = login(api, google, verified=False)
    assert api.get('/api/v1/me', headers=headers).json()['email'] is None
    rejected = api.put(SETTINGS, headers=headers, json=OPTS)
    assert rejected.status_code == 409 and rejected.json()['code'] == 'EMAIL_UNAVAILABLE'
    _, headers = login(api, google)
    assert api.get('/api/v1/me', headers=headers).json()['email'] == EMAIL
    assert api.get(SETTINGS, headers=headers).json() == {
        'email': 'p***@example.test',
        'email_verified': True,
        'email_earthquake': False,
        'email_route_changed': False,
    }
    assert api.put(SETTINGS, headers=headers, json=OPTS).json()['email_earthquake']
    with db.transaction() as conn:
        enqueue(conn, [user], str(uuid.uuid4()), clock())
    _, newer = login(api, google, address='next@example.test')
    assert api.get('/api/v1/me', headers=newer).json()['email'] == 'next@example.test'
    auth.grant_admin(db, 'admin', clock=clock)
    _, admin = login(api, google, sub='admin')
    path = '/api/v1/admin/users'
    users = api.get(path, headers=admin).json()
    assert EMAIL not in str(users) and 'next@example.test' not in str(users)
    response = api.patch(
        f'{path}/{user}/access',
        headers=admin,
        json={
            'role': 'member',
            'status': 'disabled',
            'expected_version': 1,
            'reason': '測試停用',
        },
    )
    assert response.status_code == 200, response.text
    assert jobs(db)[0]['status'] == 'dropped'
    with closing(db.connect()) as conn:
        assert (
            conn.execute(
                'SELECT email FROM v1_user_notification_settings WHERE user_id=?', (user,)
            ).fetchone()
            is None
        )


def test_worker_retry_deadline_and_safe_logging(app_db, google, clock, caplog):
    api, db = app_db
    user, headers = login(api, google)
    api.put(SETTINGS, headers=headers, json=OPTS).raise_for_status()
    sent = []

    def sender(to, subject, body):
        sent.append((to, subject, body))
        if len(sent) == 1:
            raise smtplib.SMTPDataError(450, f'temporary error for {to}')

    sample = Path(__file__).parent / 'fixtures' / 'cwa' / 'E-A0016-001.json'
    record = json.loads(sample.read_text())['records']['Earthquake'][0]
    # Whole seconds like CWA OriginTime; isoformat rounds microseconds and could land after now.
    clock.now = float(int(clock.now))
    record['EarthquakeInfo']['OriginTime'] = datetime.fromtimestamp(clock(), UTC).isoformat()
    record['Web'] = None
    inject_record(db, record, clock)
    before = clock()
    assert work_once(db, sender, clock) == 1
    assert jobs(db)[0]['next_attempt_at'] == before + 10
    clock.now += 9
    assert work_once(db, sender, clock) == 0
    clock.now += 1
    assert work_once(db, sender, clock) == 1 and jobs(db)[0]['status'] == 'sent'
    assert sent[0] == sent[1]
    assert sent[0][0] == EMAIL and sent[0][1] == '安行：臺北市有感地震通知'
    assert '關閉' in sent[0][2]
    assert 'https://' not in sent[0][2]
    assert work_once(db, sender, clock) == 0
    with db.transaction() as conn:
        enqueue(conn, [user], str(uuid.uuid4()), clock(), clock() + 2)
    clock.now += 2
    assert work_once(db, sender, clock) == 0
    assert sorted(job['status'] for job in jobs(db)) == ['dropped', 'sent']
    assert EMAIL not in caplog.text
    prune(db, now=clock() + 31 * 86400)
    assert jobs(db) == []


@pytest.mark.parametrize(
    'reason,label,user_report',
    [
        ('road_closed', '道路封閉', True),
        ('road_congested', '道路擁擠', True),
        ('shelter_crowded', '場所擁擠暫停推薦', True),
        ('shelter_paused', '管理員暫停推薦此場所', False),
    ],
)
def test_route_email_reason(app_db, google, clock, reason, label, user_report):
    api, db = app_db
    user, headers = login(api, google)
    route_only = {'email_earthquake': False, 'email_route_changed': True}
    api.put(SETTINGS, headers=headers, json=route_only).raise_for_status()
    with db.transaction() as conn:
        enqueue_notification(
            conn,
            [user],
            'route_changed',
            {'route_id': str(uuid.uuid4()), 'reason': reason, 'routing_revision': '1'},
            str(uuid.uuid4()),
            clock() + 60,
            now=clock(),
        )
    sent = []
    assert work_once(db, lambda *args: sent.append(args), clock) == 1
    to, subject, body = sent[0]
    assert to == EMAIL and subject == '安行：避難參考路線已更新'
    assert body.splitlines() == [
        '你的避難參考路線有更新。',
        f'改道原因 {label}',
        *(['依使用者回報，未經官方查證'] if user_report else []),
        '請開啟安行 App 查看最新路線。',
        '',
        '如要關閉這類 Email，請在安行 App 的通知設定中關閉此項目。',
    ]


def test_smtp_submits_without_message_id():
    sender = SmtpSender('smtp.example.test', 587, 'test', 'test', 'test@example.test', '安行')
    with patch('app.v1_email.smtplib.SMTP') as smtp:
        sender(EMAIL, '安行 Email 測試', '測試內容')
    session = smtp.return_value.__enter__.return_value
    session.send_message.assert_called_once()
    message = session.send_message.call_args.args[0]
    assert 'Message-ID' not in message


def test_smtp_config_overrides_and_missing(tmp_path, caplog):
    config = tmp_path / 'smtp-config.txt'
    config.write_text(
        "# test\nSMTP_HOST='smtp.example.test'\nSMTP_USER=x\nSMTP_PASS=y\nMAIL_FROM=x@example.test\n"
    )
    sender = smtp_sender({'SHELTER_SMTP_ENV_FILE': str(config), 'SHELTER_SMTP_PORT': '2525'})
    assert sender.host == 'smtp.example.test' and sender.port == 2525
    assert smtp_sender({}) is None
    assert 'x@example.test' not in caplog.text
