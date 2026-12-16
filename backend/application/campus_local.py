"""Synthetic loopback campus app. Only the standalone isolated runner imports this."""
from __future__ import annotations

import asyncio
import secrets
from threading import Lock
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from core.errors import ApiError
from security import school_auth

_PASSWORD = 'fixture-password'
_USERS = {'fixture-student', 'fixture-captcha', 'fixture-mfa'}
# Fixed, locally generated bitmap reading 3141 for manual synthetic exercise.
_CAPTCHA = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAGQAAAAkCAAAAABa0cDkAAAAVUlEQVR4nO3RMQoAIAxD0R7F'
            '+9/P3bWUtigEQfmdxEDeEJsXzkBA/kOGO/8X31UOokeysg6JOYge2Rm+y0H0SFV8moPokDhsNrQvrnIQHSI/EJDHkQXPrpa2'
            'HviACQAAAABJRU5ErkJggg==')
_MAX_BODY = 8192


class SyntheticCAS:
    """Only a fixed fixture identity can authenticate. Never accesses the network."""
    def __init__(self, ttl: int):
        self.ttl = ttl
        self.lock = Lock()
        self.challenges = {}

    def _new(self, username, stage):
        now = monotonic()
        self.challenges = {key: value for key, value in self.challenges.items() if value[2] > now}
        if len(self.challenges) >= 128:
            raise school_auth.SchoolAuthError('fixture_challenge_capacity')
        key = secrets.token_urlsafe(24)
        self.challenges[key] = (username, stage, now + self.ttl, False)
        return key

    def begin(self, username):
        username = username.strip()
        if username not in _USERS:
            raise school_auth.SchoolAuthError('fixture_identity_required')
        with self.lock:
            key = self._new(username, 'password')
        captcha = username != 'fixture-student'
        return {'challenge_id': key, 'captcha_required': captcha, 'captcha_image': _CAPTCHA if captcha else ''}

    def send(self, challenge_id, username):
        with self.lock:
            item = self.challenges.get(challenge_id)
            if not item or item[:2] != (username, 'reauth') or item[2] <= monotonic():
                raise school_auth.ReauthChallengeExpired('fixture_challenge_invalid')
            self.challenges[challenge_id] = (*item[:3], True)

    def continue_reauth(self, challenge_id, username, code):
        with self.lock:
            item = self.challenges.get(challenge_id)
            if not item or item[:2] != (username, 'reauth') or item[2] <= monotonic():
                raise school_auth.ReauthChallengeExpired('fixture_challenge_invalid')
            if not item[3] or code.strip() != '271828':
                raise school_auth.ReauthCodeRejected('fixture_code_invalid')
            del self.challenges[challenge_id]
            return username, []

    def cancel(self, challenge_id, username):
        with self.lock:
            item = self.challenges.get(challenge_id)
            if item and item[0] == username:
                self.challenges.pop(challenge_id)

    def clear(self):
        with self.lock:
            self.challenges.clear()

    def finish(self, challenge_id, username, password, captcha, reauth_code=''):
        with self.lock:
            item = self.challenges.get(challenge_id)
            if not item or item[0] != username or item[2] <= monotonic():
                raise school_auth.SchoolAuthError('fixture_challenge_invalid')
            del self.challenges[challenge_id]
            if password != _PASSWORD:
                raise school_auth.SchoolAuthError('fixture_credentials_invalid')
            if item[1] == 'reauth':
                if not item[3] or reauth_code.strip() != '271828':
                    raise school_auth.SchoolAuthError('fixture_code_invalid')
            elif username != 'fixture-student':
                if captcha.strip() != '3141':
                    raise school_auth.SchoolAuthError('fixture_captcha_invalid')
                if username == 'fixture-mfa':
                    return {'reauth_required': True, 'challenge_id': self._new(username, 'reauth'),
                            'channel': 'synthetic', 'can_send_code': True}
        return username, []


def create_app(*, catalog_path, challenge_seconds=120, audit=None):
    from database.db import Base, User, Session, engine
    from security import routes
    from knowledge.routes.campus_search import make_router
    from unittest.mock import patch
    from contextlib import asynccontextmanager, ExitStack

    fixture = SyntheticCAS(challenge_seconds)
    request_turn = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        # No real CAS, no school-ticket persistence, no main app lifespan or workers.
        with ExitStack() as stack:
            for key, handler in {
                'begin': fixture.begin, 'finish': fixture.finish, 'send_reauth_code': fixture.send,
                'remember_session': lambda *args, **kwargs: None,
                'clear_session': lambda token: '',
            }.items():
                stack.enter_context(patch.object(school_auth, key, handler))
            Base.metadata.create_all(engine, tables=[User.__table__, Session.__table__])
            try:
                yield
            finally:
                engine.dispose()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    auth_routes = {
        ('POST', '/api/auth/school/challenge'): routes.school_challenge,
        ('POST', '/api/auth/school/login'): routes.school_login,
        ('POST', '/api/auth/school/reauth-code'): routes.school_reauth_code,
        ('GET', '/api/auth/me'): routes.me, ('POST', '/api/auth/logout'): routes.logout,
    }
    for (method, path), handler in auth_routes.items():
        app.add_api_route(path, handler, methods=[method])
    app.include_router(make_router(catalog_path=catalog_path), prefix='/api/knowledge')

    @app.get('/api/health')
    def health():
        return {'status': 'ok', 'fixture': True}

    @app.exception_handler(ApiError)
    async def business_error(request, error):
        return JSONResponse({'error': error.message}, status_code=error.status_code)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        # The standard validation response can reflect invalid input, including credentials.
        return JSONResponse({'error': 'invalid_request'}, status_code=422)

    allowed = set(auth_routes) | {('POST', '/api/knowledge/search'), ('GET', '/api/health')}

    @app.middleware('http')
    async def fixture_boundary(request: Request, call_next):
        method_path = request.method, request.url.path
        if (request.scope['scheme'] != 'https' or not request.client or
                request.client.host != '127.0.0.1' or request.url.hostname != '127.0.0.1'):
            return JSONResponse({'error': 'local_https_required'}, status_code=403)
        if method_path not in allowed:
            return JSONResponse({'error': 'not_found'}, status_code=404)
        if request.url.query:
            return JSONResponse({'error': 'invalid_request'}, status_code=400)
        if request.method == 'POST':
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > _MAX_BODY:
                    return JSONResponse({'error': 'request_too_large'}, status_code=413)
                body.extend(chunk)
            request._body = bytes(body)
        try:
            # StaticPool supplies a single private SQLite connection across FastAPI threads.
            async with request_turn:
                response = await call_next(request)
        except Exception:
            response = JSONResponse({'error': 'fixture_failed'}, status_code=500)
        response.headers['Cache-Control'] = 'no-store'
        if audit:
            audit(*method_path, response.status_code)
        return response

    return app
