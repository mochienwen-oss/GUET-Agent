"""Desktop-only read-only campus parity and isolated email drafts."""
from __future__ import annotations

from datetime import UTC, datetime
from secrets import token_hex
from time import monotonic
from typing import Literal
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from application import campus_mail_preview as mail_preview

from campus.portal import tronclass
from core.errors import ApiError
from database.db import User
from security import school_auth
from security.auth import require_auth

_EMAIL = '/api/profile/email-notifications'
PORTAL_ROUTES = {('GET', '/api/portal/' + name) for name in ('overview', 'todos', 'notifications', 'bulletins')} | {
    ('POST', '/api/portal/mfa/start'), ('POST', '/api/portal/mfa/verify')}
PARITY_ROUTES = PORTAL_ROUTES | {
    ('GET', '/api/campus/capabilities'),
    ('GET', _EMAIL), ('PUT', _EMAIL), ('GET', _EMAIL + '/deliveries'),
    ('POST', _EMAIL + '/preview'), ('POST', _EMAIL + '/send'),
    ('POST', _EMAIL + '/verification'), ('POST', _EMAIL + '/verify')}
_PORTAL = 'https://courses.guet.edu.cn'
_CAS = 'https://cas.guet.edu.cn'
Source = Literal['notification', 'todo', 'exam']


class DigestSources(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    notification: bool
    todo: bool
    exam: bool


class Draft(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    enabled: bool
    mode: Literal['scheduled', 'model']
    send_time: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    template: Literal['compact', 'grouped', 'deadline']
    scheduled_sources: DigestSources


class Sources(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sources: list[Source] = Field(min_length=1, max_length=3)


class PortalCode(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    code: str = Field(pattern=r'^[0-9]{4,8}$')


class PortalClient(httpx.Client):
    def __init__(self, transport=None, **kwargs):
        kwargs.update(trust_env=False, verify=True, follow_redirects=False)
        super().__init__(transport=transport, **kwargs)

    def send(self, request, *args, **kwargs):
        target = urlsplit(str(request.url))
        if (target.scheme != 'https' or target.hostname not in {'courses.guet.edu.cn', 'cas.guet.edu.cn'}
                or target.username or target.password or target.port not in (None, 443)):
            raise httpx.RequestError('unverified_portal_redirect')
        # CAS accepts only the two original explicit second-factor form actions.
        if request.method != 'GET' and (target.hostname != 'cas.guet.edu.cn' or
                request.method != 'POST' or target.path not in (
                    '/authserver/dynamicCode/getDynamicCodeByReauth.do',
                    '/authserver/reAuthCheck/reAuthSubmit.do')):
            raise httpx.RequestError('unverified_portal_method')
        kwargs['follow_redirects'] = False
        return super().send(request, *args, **kwargs)


class Portal:
    def __init__(self, *, synthetic=False):
        self.synthetic = synthetic
        self.cookies = {}
        self.challenges = {}
        self.fixture_verified = set()
        if tronclass.BASE != _PORTAL:
            raise RuntimeError('unexpected_school_portal')

    def client(self, **kwargs):
        return PortalClient(transport=httpx.MockTransport(self.mock) if self.synthetic else None, **kwargs)

    def __getattr__(self, name):
        return getattr(httpx, name)

    def Client(self, **kwargs):
        return self.client(**kwargs)

    def clear(self, token=None):
        candidates = set(self.cookies) | set(self.challenges) | set(self.fixture_verified)
        for key in candidates if token is None else (token,):
            self.cookies.pop(key, None)
            self.fixture_verified.discard(key)
            item = self.challenges.pop(key, None)
            if item:
                item[0].close()
            tronclass.drop_session(key)

    def _purge(self):
        now = monotonic()
        for token, (_, _, expires) in list(self.challenges.items()):
            if expires <= now:
                self.challenges.pop(token)[0].close()
        for token, (_, expires) in list(self.cookies.items()):
            if expires <= now:
                self.clear(token)

    def _mint_client(self, token):
        base = ([{'name': 'GUET_SYNTHETIC', 'value': 'only-asgi-test', 'domain': 'cas.guet.edu.cn', 'path': '/'}]
                if self.synthetic else school_auth.session_cookies(token))
        if not base:
            raise ApiError(428, 'portal_school_login_required')
        client = self.client(cookies=tronclass._jar(base), timeout=20, headers={'User-Agent': tronclass.USER_AGENT})
        if self.synthetic and token in self.fixture_verified:
            client.cookies.set('fixture_verified', 'yes', domain='cas.guet.edu.cn')
        return client

    def _flow(self, client):
        try:
            return school_auth.follow(client, 'GET', _PORTAL + '/login')
        except (school_auth.SchoolAuthError, httpx.HTTPError):
            raise ApiError(503, 'portal_origin_unavailable') from None

    @staticmethod
    def _is_mfa(page):
        return (page.url.host == 'cas.guet.edu.cn'
                and page.url.path.rstrip('/') == '/authserver/reAuthCheck/reAuthLoginView.do')

    def _accept(self, token, client, page):
        cookies = tronclass._portal_cookies(client)
        if page.status_code == 200 and page.url.host == 'courses.guet.edu.cn' and any(
                item['name'] == 'role_token' for item in cookies):
            self.cookies[token] = (cookies, monotonic() + 1800)
            return cookies
        return None

    def session_cookies(self, token):
        self._purge()
        entry = self.cookies.get(token)
        if entry:
            return entry[0]
        with self._mint_client(token) as client:
            page = self._flow(client)
            if self._is_mfa(page):
                raise ApiError(428, 'portal_mfa_required')
            cookies = self._accept(token, client, page)
            if not cookies:
                raise ApiError(428, 'portal_school_login_required')
            return cookies

    def start(self, token):
        self._purge()
        previous = self.challenges.get(token)
        if previous:
            raise ApiError(429, 'portal_mfa_challenge_active')
        client = self._mint_client(token)
        keep = False
        try:
            page = self._flow(client)
            if not self._is_mfa(page):
                if self._accept(token, client, page):
                    return {'required': False}
                raise ApiError(428, 'portal_school_login_required')
            params = school_auth.read_reauth_params(page.text)
            channel = school_auth.dynamic_channel(params['reAuthType'])
            service = urlsplit(params.get('service') or '')
            if (not channel or service.scheme != 'https' or service.hostname != 'courses.guet.edu.cn'
                    or service.username or service.password or service.port not in (None, 443)):
                raise ApiError(503, 'portal_mfa_method_unavailable')
            school_auth.send_dynamic_code(client, params)
            self.challenges[token] = (client, params, monotonic() + 300)
            keep = True
            return {'required': True, 'channel': channel, 'kind': str(params['reAuthType'])}
        except (school_auth.SchoolAuthError, httpx.HTTPError, ValueError):
            raise ApiError(503, 'portal_mfa_method_unavailable') from None
        finally:
            if not keep:
                client.close()

    def verify(self, token, code):
        self._purge()
        stored = self.challenges.pop(token, None)
        if not stored:
            raise ApiError(428, 'portal_mfa_required')
        client, params, _ = stored
        try:
            try:
                page = school_auth.submit_reauth(client, params, code=code, service=params['service'],
                                                 trust_device=False)
            except (school_auth.SchoolAuthError, httpx.HTTPError):
                raise ApiError(428, 'portal_mfa_required') from None
            if not self._accept(token, client, page):
                raise ApiError(503, 'portal_mfa_method_unavailable')
            if self.synthetic:
                self.fixture_verified.add(token)
            return {'ok': True}
        finally:
            client.close()

    @staticmethod
    def mock(request):
        """Exercise the original CAS parsing and submit functions using no sockets."""
        host, path = request.url.host, request.url.path
        if path == '/login' and host == 'courses.guet.edu.cn':
            return httpx.Response(302, headers={'Location': _CAS + '/authserver/login'})
        if path == '/authserver/login' and host == 'cas.guet.edu.cn':
            next_page = (_PORTAL + '/user/index' if 'fixture_verified=yes' in request.headers.get('cookie', '')
                         else _CAS + '/authserver/reAuthCheck/reAuthLoginView.do')
            return httpx.Response(302, headers={'Location': next_page})
        if path.endswith('reAuthLoginView.do') and host == 'cas.guet.edu.cn':
            return httpx.Response(200, text='<script>var reAuthParams = {"reAuthType":"3","isMultifactor":"true",'
                                  '"reAuthUserId":"fixture","isSleepAccount":"0",'
                                  '"service":"https://courses.guet.edu.cn/login"};</script>')
        if path.endswith('getDynamicCodeByReauth.do') and host == 'cas.guet.edu.cn':
            return httpx.Response(200, json={'res': 'success'})
        if path.endswith('reAuthSubmit.do') and host == 'cas.guet.edu.cn':
            data = parse_qs(request.read().decode('ascii'))
            if data.get('skipTmpReAuth') != ['false'] or data.get('dynamicCode') != ['271828']:
                return httpx.Response(200, json={'code': 'reAuth_failed'})
            return httpx.Response(200, json={'code': 'success'}, headers={
                'Set-Cookie': 'fixture_verified=yes; Path=/; Secure; HttpOnly'})
        if path == '/user/index' and host == 'courses.guet.edu.cn':
            return httpx.Response(200, text='<div>userId=1</div>', headers={
                'Set-Cookie': 'role_token=fixture-portal-role; Path=/; Secure; HttpOnly'})
        if host == 'courses.guet.edu.cn' and 'role_token=fixture-portal-role' in request.headers.get('cookie', ''):
            if path == '/api/todos':
                return httpx.Response(200, json={'todo_list': [{'id': 1, 'title': '合成作业待办',
                                                                  'course_name': '合成课程'}]})
            if path == '/api/course-bulletins':
                return httpx.Response(200, json={'bulletins': [{'id': 2, 'title': '合成课程公告'}]})
            if path == '/ntf/users/1/notifications':
                return httpx.Response(200, json={'notifications': [
                    {'id': 3, 'type': 'activity_opened', 'unread': True, 'payload': {'title': '合成教学通知'}}]})
        return httpx.Response(404)


def register(app, portal, *, synthetic, school_token, text, exams=lambda token: None):
    availability = 'simulation' if synthetic else 'unavailable'

    def clean_items(values, source):
        items = []
        for item in values[:20]:
            if not isinstance(item, dict):
                continue
            ident = text(item.get('id'), 80)
            title = text(item.get('title'), 180)
            if not ident or not title:
                continue
            kind = item.get('kind')
            items.append({'id': ident, 'title': title, 'kind': kind if kind in (
                'homework', 'bulletin', 'activity', 'grade') else 'other', 'source': source,
                'course_name': text(item.get('course_name'), 120) or None,
                'at': text(item.get('at'), 45) or None, 'due': text(item.get('due'), 45) or None,
                'unread': item.get('unread') is True, 'link': mail_preview.campus_link(item.get('url'))})
        return items

    def school_read(token, reader):
        # Establish the separate portal session before reusing the original mappers.
        portal.session_cookies(token)
        try:
            return reader(token)
        except ApiError as incident:
            if incident.status_code == 428:
                portal.clear(token)
                raise ApiError(428, 'portal_school_login_required') from None
            if incident.status_code == 403 and incident.message == 'portal_resource_denied':
                raise
            raise ApiError(incident.status_code, 'portal_read_unavailable') from None
        except (AttributeError, TypeError, ValueError, OverflowError):
            raise ApiError(502, 'portal_read_unavailable') from None

    @app.get('/api/campus/capabilities')
    def capabilities(request: Request, user: User = Depends(require_auth)):
        school_token(request, user)
        return {'portal': True, 'classrooms': synthetic, 'timetable': True, 'grades': False,
                'emailDelivery': availability}

    def read_portal(token, requested):
        portal.session_cookies(token)  # Preserve separate portal verification and upstream TLS checks.
        values, sources, incidents = {}, {}, {}
        readers = {
            'todo': lambda key: [tronclass.todo_item(x) for x in tronclass.raw_todos(key, require_shape=True)],
            'bulletin': lambda key: [tronclass.bulletin_item(x)
                for x in tronclass.raw_bulletins(key, require_shape=True)['bulletins'] if isinstance(x, dict)],
            'notification': lambda key: [tronclass.notification_item(x) for x in tronclass.raw_notifications(key, require_shape=True)],
        }
        for source in requested:
            try:
                values[source] = clean_items(school_read(token, readers[source]), source)
                sources[source] = 'ok'
            except ApiError as error:
                incidents[source], values[source] = error, []
                sources[source] = 'needs_login' if error.status_code in (401, 403, 428) else 'failed'
        if sources and 'ok' not in sources.values():
            first = next(iter(incidents.values()))
            raise first
        return values, sources

    def chat_alerts(request, user, requested):
        token = school_token(request, user)
        result = read_portal(token, requested)
        school_token(request, user)
        return result

    app.state.desktop_chat_alerts = chat_alerts

    @app.get('/api/portal/overview')
    def overview(request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        values, sources = read_portal(token, ('todo', 'bulletin', 'notification'))
        todos, bulletins, notifications = values['todo'], values['bulletin'], values['notification']
        return {'identity': {}, 'todos': todos, 'bulletins': bulletins, 'notifications': notifications,
                'counts': {'todos': len(todos), 'bulletins': len(bulletins),
                           'unread_notifications': sum(item['unread'] for item in notifications)},
                **({'sources': sources} if any(v != 'ok' for v in sources.values()) else {}),
                'fetched_at': datetime.now(UTC).isoformat()}

    @app.get('/api/portal/todos')
    def todos(request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        values = school_read(token, lambda key: [tronclass.todo_item(x) for x in tronclass.raw_todos(key)[:20]])
        return {'todos': clean_items(values, 'todo')}

    @app.get('/api/portal/notifications')
    def notifications(request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)
        values = school_read(token, lambda key: [tronclass.notification_item(item)
                                                for item in tronclass.raw_notifications(key)[:20]])
        return {'notifications': clean_items(values, 'notification')}

    @app.get('/api/portal/bulletins')
    def bulletins(request: Request, user: User = Depends(require_auth)):
        token = school_token(request, user)

        def get_items(key):
            items = tronclass.raw_bulletins(key).get('bulletins') or []
            return [tronclass.bulletin_item(x) for x in items[:20] if isinstance(x, dict)]

        return {'bulletins': clean_items(school_read(token, get_items), 'bulletin')}

    @app.post('/api/portal/mfa/start')
    def mfa_start(request: Request, user: User = Depends(require_auth)):
        return portal.start(school_token(request, user))

    @app.post('/api/portal/mfa/verify')
    def mfa_verify(body: PortalCode, request: Request, user: User = Depends(require_auth)):
        return portal.verify(school_token(request, user), body.code)

    return mail_preview.register(app, synthetic=synthetic, school_token=school_token, clean=text,
                                 school_read=school_read, exams=exams)
