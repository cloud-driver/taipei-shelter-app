"""SMTP delivery for the transactional outbox. Log only fixed diagnostic codes."""

import json
import logging
import os
import smtplib
import ssl
import time
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from zoneinfo import ZoneInfo

from .api_v1 import parse_utc
from .earthquake_intensity import DEMO_NOTICE_PREFIX, is_demo_report, taipei_intensity
from .v1_notifications import EMAIL_TYPES

logger = logging.getLogger(__name__)
LEASE = 60
BATCH_SIZE = 20
SMTP_TIMEOUT = 20
CONFIG_KEYS = ('SMTP_HOST', 'SMTP_PORT', 'SMTP_USER', 'SMTP_PASS', 'MAIL_FROM', 'MAIL_FROM_NAME')
TAIPEI = ZoneInfo('Asia/Taipei')
FOOTER = '\n\n如要關閉這類 Email，請在安行 App 的通知設定中關閉此項目。'
ROUTE_REASONS = {
    'road_closed': '道路封閉',
    'road_congested': '道路擁擠',
    'shelter_crowded': '場所擁擠暫停推薦',
    'shelter_paused': '管理員暫停推薦此場所',
    'shelter_unavailable': '場所暫停推薦',
}
USER_REPORT_REASONS = frozenset(('road_closed', 'road_congested', 'shelter_crowded'))


@dataclass(frozen=True)
class SmtpSender:
    host: str
    port: int
    user: str
    password: str
    from_address: str
    from_name: str

    def __call__(self, recipient, subject, body):
        message = EmailMessage()
        message['From'] = formataddr((self.from_name, self.from_address))
        message['To'] = recipient
        message['Subject'] = subject
        message.set_content(body)
        with smtplib.SMTP(self.host, self.port, timeout=SMTP_TIMEOUT) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(self.user, self.password)
            smtp.send_message(message)


def smtp_sender(environ=None, *, log_unavailable=True):
    environ = os.environ if environ is None else environ
    values = {}
    if path := environ.get('SHELTER_SMTP_ENV_FILE'):
        try:
            for line in Path(path).read_text(encoding='utf-8').splitlines():
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                name, equals, value = line.partition('=')
                if equals and name.strip() in CONFIG_KEYS:
                    values[name.strip()] = value.strip().strip('"\'')
        except (OSError, UnicodeError):
            if log_unavailable:
                logger.warning('smtp_config_file_unavailable')
    for name in CONFIG_KEYS:
        override = 'SHELTER_' + (name if name.startswith('SMTP_') else 'SMTP_' + name)
        if override in environ:
            values[name] = environ[override]
    try:
        port = int(values.get('SMTP_PORT', '587'))
        host, user, password, address = (
            values[k] for k in ('SMTP_HOST', 'SMTP_USER', 'SMTP_PASS', 'MAIL_FROM')
        )
        if all((host, user, password, address)) and 0 < port < 65536:
            return SmtpSender(
                host, port, user, password, address, values.get('MAIL_FROM_NAME', '安行')
            )
    except (ValueError, KeyError):
        pass
    if log_unavailable:
        logger.warning('smtp_channel_disabled')
    return None


def _earthquake_message(conn, earthquake_id):
    row = conn.execute(
        'SELECT payload FROM v1_earthquakes WHERE earthquake_id=?', (earthquake_id,)
    ).fetchone()
    if row is None:
        return None
    report = json.loads(row['payload'])
    occurred = parse_utc(report['occurred_at']).astimezone(TAIPEI)
    magnitude = f'{report["magnitude"]:g}'
    if report['magnitude_type']:
        magnitude = f'{report["magnitude_type"]} {magnitude}'
    intensity = taipei_intensity(report['intensities']) or '未提供'
    if intensity.isdecimal():
        intensity += '級'
    lines = [
        '以下資料來源為中央氣象署地震報告，由安行 App 轉知，非官方發布。',
        f'發震時間（臺北時間） {occurred:%Y-%m-%d %H:%M:%S}',
        f'規模 {magnitude}',
        f'臺北市震度 {intensity}',
        f'震央敘述 {report["location_text"] or "未提供"}',
    ]
    if report['source_url']:
        lines.append(report['source_url'])
    lines.append('請開啟安行 App 查看完整報告')
    subject = '安行：臺北市有感地震通知'
    if is_demo_report(report):
        subject = DEMO_NOTICE_PREFIX + subject
        lines.insert(0, '這是安行展示演練的模擬地震報告，非真實地震。')
    return subject, '\n'.join(lines)


def _route_message(reason):
    lines = ['你的避難參考路線有更新。', f'改道原因 {ROUTE_REASONS.get(reason, "未確認")}']
    if reason in USER_REPORT_REASONS:
        lines.append('依使用者回報，未經官方查證')
    lines.append('請開啟安行 App 查看最新路線。')
    return '安行：避難參考路線已更新', '\n'.join(lines)


def _lease_one(conn, now):
    conn.execute(
        "UPDATE v1_email_outbox SET status='dropped',last_error='deadline_passed' "
        "WHERE status='pending' AND deadline_at<=?",
        (now,),
    )
    return conn.execute(
        'UPDATE v1_email_outbox SET next_attempt_at=?,attempts=attempts+1 WHERE notification_id=('
        "SELECT notification_id FROM v1_email_outbox WHERE status='pending' AND next_attempt_at<=? "
        'ORDER BY next_attempt_at,notification_id LIMIT 1) RETURNING *',
        (now + LEASE, now),
    ).fetchone()


def _send_one(db, sender, job, clock):
    notification_id, attempt = job['notification_id'], job['attempts']
    setting = EMAIL_TYPES[job['type']]
    with db.transaction() as conn:
        target = conn.execute(
            f'SELECT p.email,p.{setting} AS opted_in,u.status,p.email_verified,o.deadline_at,n.payload '
            'FROM v1_email_outbox o JOIN v1_users u USING(user_id) '
            'LEFT JOIN v1_user_notification_settings p USING(user_id) '
            'JOIN v1_notifications n USING(notification_id) '
            "WHERE o.notification_id=? AND o.status='pending' AND o.attempts=?",
            (notification_id, attempt),
        ).fetchone()
        if target is None:
            return
        if not (
            target['status'] == 'active'
            and target['email']
            and target['email_verified']
            and target['opted_in']
        ):
            conn.execute(
                "UPDATE v1_email_outbox SET status='dropped',last_error='recipient_unavailable' "
                'WHERE notification_id=?',
                (notification_id,),
            )
            return
        data = json.loads(target['payload'])
        message = (
            _earthquake_message(conn, data['earthquake_id'])
            if job['type'] == 'earthquake_report'
            else _route_message(data.get('reason'))
        )
    if target['deadline_at'] is not None and clock() >= target['deadline_at']:
        status, reason = 'dropped', 'deadline_passed'
    elif message is None:
        status, reason = 'dropped', 'report_unavailable'
    else:
        subject, body = message
        try:
            sender(target['email'], subject, body + FOOTER)
        except smtplib.SMTPRecipientsRefused as error:
            transient = any(400 <= reply[0] < 500 for reply in error.recipients.values())
            status, reason = ('pending' if transient else 'failed'), 'smtp_recipient_refused'
        except smtplib.SMTPResponseException as error:
            status = 'failed' if 500 <= error.smtp_code < 600 else 'pending'
            reason = 'smtp_response_error'
        except (OSError, ValueError):
            status, reason = 'pending', 'smtp_delivery_error'
        else:
            status, reason = 'sent', None
    now = clock()
    next_attempt = now + min(10 * 2 ** min(attempt - 1, 6), 600)
    if (
        status == 'pending'
        and target['deadline_at'] is not None
        and next_attempt >= target['deadline_at']
    ):
        status, reason = 'dropped', 'deadline_passed'
    if reason:
        logger.warning('email_outbox_%s', reason)
    with db.transaction() as conn:
        conn.execute(
            'UPDATE v1_email_outbox SET status=?,last_error=?,next_attempt_at=?,sent_at=? '
            "WHERE notification_id=? AND status='pending' AND attempts=?",
            (
                status,
                reason,
                next_attempt,
                now if status == 'sent' else None,
                notification_id,
                attempt,
            ),
        )


def work_once(db, sender, clock=time.time):
    if sender is None:
        return 0
    processed = 0
    for _ in range(BATCH_SIZE):
        with db.transaction() as conn:
            job = _lease_one(conn, clock())
        if job is None:
            break
        _send_one(db, sender, job, clock)
        processed += 1
    return processed
