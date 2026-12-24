"""Desktop-only, short-lived CAS continuation; no stored password or OTP."""
import httpx
from fastapi import Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.config import settings
from core.errors import ApiError
from database.db import get_db
from security import routes, school_auth
from security.auth import check_origin
from security.rate_limit import check_challenge, check_login, failed_login
from security.schemas import SchoolChallengeBody, SchoolLoginBody

CHALLENGE = '/api/auth/school/challenge'
LOGIN = '/api/auth/school/login'
SEND = '/api/auth/school/reauth-code'
CONTINUE = '/api/auth/school/continue'
CANCEL = '/api/auth/school/cancel'
ROUTES = {('POST', path) for path in (CHALLENGE, LOGIN, SEND, CONTINUE, CANCEL)}
ROUTES |= {('GET', '/api/auth/me'), ('POST', '/api/auth/logout')}


class Attempt(BaseModel):
    model_config = ConfigDict(extra='forbid')
    username: str = Field(min_length=1, max_length=64)
    challenge_id: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')


class Credentials(Attempt):
    password: str = Field(min_length=1, max_length=256)
    captcha: str = Field(default='', max_length=40)


class Continuation(Attempt):
    code: str = Field(min_length=1, max_length=40, pattern=r'^\S+$')


def register(app, challenge_seconds):
    @app.post(CHALLENGE)
    def challenge(body: SchoolChallengeBody, request: Request):
        return {**routes.school_challenge(body, request), 'expires_in': challenge_seconds}

    @app.post(LOGIN)
    def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
        result = routes.school_login(SchoolLoginBody(**body.model_dump()), request, response, db)
        from application.campus_desktop_profile import record_login
        if result.get('user'):record_login(db,result)
        return {**result, 'expires_in': challenge_seconds} if result.get('reauth_required') is True else result

    @app.post(SEND)
    def send_code(body: Attempt, request: Request):
        check_origin(request)
        check_challenge(request)
        check_login(request, body.username)
        try:
            school_auth.send_reauth_code(body.challenge_id, body.username)
        except school_auth.ReauthChallengeExpired:
            raise ApiError(410, 'challenge_expired') from None
        except school_auth.SchoolAuthError:
            raise ApiError(400, 'school_code_not_sent') from None
        except httpx.HTTPError:
            raise ApiError(503, 'school_code_not_sent') from None
        return {'ok': True}

    @app.post(CONTINUE)
    def continue_login(body: Continuation, request: Request, response: Response, db: Session = Depends(get_db)):
        check_origin(request)
        check_login(request, body.username)
        if body.username.strip() == settings.admin_username:
            raise ApiError(403, 'access_denied')
        try:
            username, cookies = school_auth.continue_reauth(body.challenge_id, body.username, body.code)
        except school_auth.ReauthChallengeExpired:
            raise ApiError(410, 'challenge_expired') from None
        except school_auth.ReauthCodeRejected:
            failed_login(request, body.username)
            raise ApiError(422, 'invalid_code') from None
        except school_auth.SchoolAuthError:
            failed_login(request, body.username)
            raise ApiError(401, 'authentication_failed') from None
        except httpx.HTTPError:
            raise ApiError(503, 'authentication_failed') from None
        from application.campus_desktop_profile import record_login
        result=routes._enter_school(db,request,response,username,cookies)
        record_login(db,result);return result

    @app.post(CANCEL)
    def cancel(body: Attempt, request: Request):
        check_origin(request)
        school_auth.cancel_challenge(body.challenge_id, body.username)
        return {'ok': True}

    app.add_api_route('/api/auth/me', routes.me, methods=['GET'])
    app.add_api_route('/api/auth/logout', routes.logout, methods=['POST'])
