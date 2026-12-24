"""Review bounded campus digest drafts; a separate live adapter only sends reviewed content."""
from base64 import b64decode
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path
import re
from secrets import token_hex
import smtplib
import subprocess
import sys
from time import monotonic
from typing import Literal

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from core.errors import ApiError
from database.db import User
from security.auth import require_auth

from notifications.mail import render

FIXTURE_RECIPIENT = 'fixture@example.invalid'
FIXTURE_CODE = '135790'
_SENDER = 'guet-preview@example.invalid'


class PreviewConfirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sources: list[Literal['notification', 'todo', 'exam']] = Field(min_length=1, max_length=3)
    previewId: str = Field(pattern=r'^[a-f0-9]{32}$')


class FixtureAddress(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    email: str = Field(min_length=4, max_length=254)


class FixtureCode(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    code: str = Field(pattern=r'^[0-9]{6}$')


def campus_link(value, *, exam=False):
    if not isinstance(value, str) or len(value) > 180 or any(c.isspace() for c in value):
        return None
    if exam:
        return value if value == 'https://bkjwtest.guet.edu.cn/student/for-std/course-table' else None
    if value in ('https://courses.guet.edu.cn/bulletin-list/#/?type=course',
                 'https://courses.guet.edu.cn/user/index#/'):
        return value
    if re.fullmatch(r'https://courses\.guet\.edu\.cn/course/[0-9]{1,16}/(?:learning-activity|homework)', value):
        return value
    return None


def _iso(value):
    if not isinstance(value, str) or len(value) > 50:
        return None
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.isoformat() if parsed.tzinfo else None
    except ValueError:
        return None


def digest(template, grouped, clean):
    events = []
    for source, rows in grouped.items():
        if source not in ('notification', 'todo', 'exam'):
            continue
        for raw in rows[:20]:
            if not isinstance(raw, dict) or not (title := clean(raw.get('title'), 180)):
                continue
            events.append({'source': source, 'title': title, 'course': clean(raw.get('course'), 100),
                           'detail': clean(raw.get('detail'), 160), 'when': _iso(raw.get('when')),
                           'due': _iso(raw.get('due')),
                           'url': campus_link(raw.get('url'), exam=source == 'exam')})
    subject, body = render(template, events)
    if len(subject) > 160 or len(body) > 24000:
        raise ValueError('preview size')
    return subject, body, len(events)


def capture_synthetic(subject, body, *, synthetic):
    if synthetic is not True or '\n' in subject or '\r' in subject or len(body) > 24000:
        raise ValueError('synthetic route required')
    capture_script = Path(__file__).with_name('_campus_smtp_capture.py')
    message = EmailMessage()
    message['From'] = _SENDER
    message['To'] = FIXTURE_RECIPIENT
    message['Subject'] = subject
    message.set_content(body)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    with subprocess.Popen([sys.executable, '-I', '-B', str(capture_script)], creationflags=flags,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as child:
        try:
            ready = json.loads(child.stdout.readline(200))
            port = ready.get('port')
            if ready.get('kind') != 'ready' or type(port) is not int or not 1024 <= port <= 65535:
                raise ValueError('invalid capture listener')
            with smtplib.SMTP('127.0.0.1', port, local_hostname='localhost', timeout=5) as client:
                client.send_message(message, from_addr=_SENDER, to_addrs=[FIXTURE_RECIPIENT])
            raw, _ = child.communicate(timeout=6)
            captured = json.loads(raw)
            data = b64decode(captured['mime'], validate=True)
            if child.returncode or captured.get('kind') != 'captured' or len(data) > 131072:
                raise ValueError('SMTP capture refused')
            actual = BytesParser(policy=policy.default).parsebytes(data)
            recovered_body = actual.get_content().replace('\r\n', '\n')
            if (str(actual['From']) != _SENDER or str(actual['To']) != FIXTURE_RECIPIENT
                    or str(actual['Subject']) != subject or recovered_body != body):
                raise ValueError('capture did not match reviewed draft')
            return hashlib.sha256((subject + '\n' + body).encode('utf-8')).hexdigest()
        finally:
            if child.poll() is None:
                child.kill()

def register(app, *, synthetic, school_token, clean, school_read, exams, full=False):
    from campus.portal import tronclass
    from notifications import campus as original
    from notifications.mail import utcnow
    from application.campus_parity import Draft, Sources
    from application import campus_mail_live as live
    from pydantic import ValidationError
    use_live = full and not synthetic

    prefix = '/api/profile/email-notifications'
    drafts, deliveries, previews = {}, {}, {}
    verification, verified = {}, set()
    availability = 'simulation' if synthetic else 'unavailable'
    reason = None if synthetic else 'mail_not_configured'

    def settings(user_id, token):
        values = drafts.get(user_id) or {'enabled': False, 'mode': 'scheduled', 'send_time': '20:00',
                                         'template': 'compact', 'scheduled_sources': {
                                             'notification': True, 'todo': True, 'exam': True}}
        pending = verification.get(token)
        return {**values, 'verified_email': FIXTURE_RECIPIENT if token in verified else None,
                'pending_email': FIXTURE_RECIPIENT if pending and pending[0] > monotonic() else None,
                'mail_ready': False, 'school_login_required': False, 'availability': availability, 'reason': reason}

    @app.get(prefix)
    def get_mail(request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        return live.settings(user) if use_live else settings(user.id, token)

    @app.put(prefix)
    def save_mail(body: Draft, request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        if use_live:
            value=live.save(user,body);previews.pop(token,None);return value
        if body.enabled:
            raise ApiError(503, 'mail_not_configured')
        drafts[user.id] = body.model_dump()
        previews.pop(token, None)
        return settings(user.id, token)

    @app.get(prefix + '/deliveries')
    def get_deliveries(request: Request, user: User = Depends(require_auth)):
        school_token(request, user)
        return live.deliveries(user) if use_live else deliveries.get(user.id, [])

    def requested_sources(body):
        if len(set(body.sources)) != len(body.sources):
            raise ApiError(400, 'invalid_request')
        return body.sources

    @app.post(prefix + '/verification')
    def verify_start(body: FixtureAddress, request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        if use_live:
            try:
                return live.start(user,body.email)
            except ValidationError:
                raise ApiError(422,'invalid_email_address') from None
        if not synthetic:
            raise ApiError(503, 'mail_not_configured')
        if body.email != FIXTURE_RECIPIENT:
            raise ApiError(400, 'simulation_recipient_required')
        old = verification.get(token)
        now = monotonic()
        if old and old[0] - now > 540:
            raise ApiError(429, 'email_verification_throttled')
        try:
            capture_synthetic('合成校园邮箱校验', FIXTURE_CODE + '\n', synthetic=synthetic)
        except Exception:
            raise ApiError(503, 'email_capture_unavailable') from None
        verification[token] = (now + 600, 0)
        return {'pending_email': FIXTURE_RECIPIENT, 'expires_in': 600, 'simulation': True}

    @app.post(prefix + '/verify')
    def verify_fixture(body: FixtureCode, request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        if use_live:
            previews.pop(token,None)
            return live.verify(user,body.code)
        if not synthetic:
            raise ApiError(503, 'mail_not_configured')
        pending = verification.get(token)
        if not pending or pending[0] <= monotonic() or pending[1] >= 5:
            raise ApiError(400, 'email_verification_expired')
        if body.code != FIXTURE_CODE:
            verification[token] = (pending[0], pending[1] + 1)
            raise ApiError(400, 'email_verification_invalid')
        verification.pop(token, None)
        previews.pop(token, None)
        verified.add(token)
        return settings(user.id, token)

    @app.post(prefix + '/preview')
    def preview_mail(body: Sources, request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        sources = requested_sources(body)
        grouped, states = {}, {}
        for source in sources:
            if source == 'exam':
                events = exams(token)
                grouped[source], states[source] = (events or [], 'ok' if events is not None else 'not_synced')
                continue
            try:
                if source == 'todo':
                    rows = school_read(token, lambda t: [tronclass.todo_item(x) for x in tronclass.raw_todos(t)[:20]])
                else:
                    rows = school_read(token, lambda t: [tronclass.notification_item(x)
                                                         for x in tronclass.raw_notifications(t)[:20]])
                grouped[source] = original.portal_events(source, rows, None, utcnow())
                states[source] = 'ok'
            except ApiError as error:
                states[source] = original.school_error_status(error)
        options = live.settings(user) if use_live else settings(user.id,token)
        template = options['template']
        try:
            subject, content, event_count = digest(template, grouped, clean)
        except (ValueError, OSError, OverflowError):
            raise ApiError(502, 'email_preview_unavailable') from None
        ident = token_hex(16)
        sources_ready = any(state == 'ok' for state in states.values())
        recipient = options.get('verified_email')
        ready = bool((synthetic or (use_live and options['mail_ready'])) and recipient and sources_ready and event_count > 0)
        if ready:
            previews[token] = (ident, tuple(sources), monotonic() + 300, subject, content, states.copy(), recipient, user.id)
        else:
            previews.pop(token, None)
        return {'previewId': ident, 'sources': sources, 'template': template, 'subject': subject, 'body': content,
                'recipient': recipient, 'source_status': states,
                'simulation': synthetic, 'delivery_available': ready,
                'reason': (options.get('reason') if use_live else reason) or (None if ready else 'email_verification_required' if not recipient
                                     else 'email_no_content' if sources_ready else 'email_sources_unavailable')}

    @app.post(prefix + '/send', status_code=202)
    def simulate_mail(body: PreviewConfirmation, request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        if not (synthetic or use_live):
            raise ApiError(503, 'mail_not_configured')
        sources = requested_sources(body)
        prior = previews.get(token)
        if (not prior or prior[:2] != (body.previewId, tuple(sources)) or prior[2] <= monotonic()
                or prior[7]!=user.id or (not use_live and token not in verified)):
            raise ApiError(409, 'email_preview_required')
        previews.pop(token,None)
        if use_live:
            return live.send_reviewed(user,token,prior[6],prior[3],prior[4],sources)
        try:
            sha = capture_synthetic(prior[3], prior[4], synthetic=synthetic)
        except Exception:
            raise ApiError(503, 'email_capture_unavailable') from None
        ident = token_hex(12)
        delivery = {'id': ident, 'trigger': 'manual', 'status': 'simulated', 'sources': sources,
                    'updated_at': datetime.now(UTC).isoformat(), 'capture_sha256': sha,
                    'phase': 'captured', 'stages': ['queued', 'captured']}
        deliveries[user.id] = [delivery, *deliveries.get(user.id, [])][:30]
        return {**delivery, 'sources': prior[5]}

    def clear(token=None):
        if token:
            previews.pop(token, None)
            verification.pop(token, None)
            verified.discard(token)
        else:
            previews.clear()
            verification.clear()
            verified.clear()

    app.state.desktop_mail_settings = get_mail
    app.state.desktop_mail_preview = lambda request,user,src: preview_mail(Sources(sources=src),request,user)
    return clear
