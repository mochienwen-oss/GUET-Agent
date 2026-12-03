# routers/auth.py —— 注册 / 登录 / 登出 / 当前用户
import base64
import secrets
import time
import httpx
from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from sqlalchemy.orm import Session

from security.auth import (COOKIE_NAME, SCHOOL_SESSION_SECONDS, SESSION_SECONDS, check_origin,
                           create_token, csrf_for, require_auth, session_expiry)
from database.db import Session as SessionModel, User, get_db
from core.errors import ApiError
from core.config import settings
from security.schemas import LoginBody, ProfileBody, SchoolChallengeBody, SchoolLoginBody, SchoolReauthCodeBody
from security.passwords import hash_password, verify_password
from security import school_auth, school_store
from security.rate_limit import check_challenge, check_login, failed_login, successful_login

router = APIRouter()


def _user_dict(user: User) -> dict:
    return {"id": user.id, "username": user.username, "name": user.name, "role": user.role, "avatar": user.avatar}


def _login_response(response: Response, request: Request, token: str, user: User, ttl=SESSION_SECONDS):
    secure = request.url.scheme == 'https' or request.headers.get('origin', '').startswith('https://')
    response.set_cookie(COOKIE_NAME, token, max_age=ttl, httponly=True,
                        secure=secure, samesite='lax', path='/')
    response.headers['Cache-Control'] = 'no-store'
    return {'user': _user_dict(user), 'csrf_token': csrf_for(token)}


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db)):
    check_origin(request)
    check_login(request, body.username)
    if not body.username or not body.password:
        raise ApiError(400, "请输入用户名和密码")
    user = db.query(User).filter(User.username == body.username).first()
    if not user or user.username != settings.admin_username or user.role != 'admin' or not verify_password(body.password, user.password_hash):
        failed_login(request, body.username)
        raise ApiError(401, "用户名或密码错误")
    successful_login(request, body.username)
    token = create_token(db, user.id)
    return _login_response(response, request, token, user)


@router.post('/school/challenge')
def school_challenge(body: SchoolChallengeBody, request: Request):
    check_origin(request)
    check_challenge(request)
    if body.username.strip() == settings.admin_username:
        raise ApiError(403, '该账号保留给管理员，请使用管理员登录')
    try:
        return school_auth.begin(body.username)
    except school_auth.SchoolAuthError as error:
        raise ApiError(400, str(error))
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接学校认证系统')


@router.post('/school/login')
def school_login(body: SchoolLoginBody, request: Request, response: Response, db: Session = Depends(get_db)):
    check_origin(request)
    check_login(request, body.username)
    if body.username.strip() == settings.admin_username:
        raise ApiError(403, '该账号保留给管理员，请使用管理员登录')
    try:
        result = school_auth.finish(body.challenge_id, body.username, body.password, body.captcha, body.reauth_code)
    except school_auth.SchoolAuthError as error:
        failed_login(request, body.username)
        raise ApiError(401, str(error))
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接学校认证系统')
    if isinstance(result, dict):
        response.headers['Cache-Control'] = 'no-store'
        return result
    username, cookies = result
    return _enter_school(db, request, response, username, cookies)


def _enter_school(db: Session, request: Request, response: Response, username: str, cookies: list,
                  *, ttl=SCHOOL_SESSION_SECONDS):
    """学校账号通过验证后的统一收尾：建号、发令牌、记会话。"""
    successful_login(request, username)
    if username == settings.admin_username:
        raise ApiError(403, '该账号保留给管理员，请使用管理员登录')
    user = db.query(User).filter(User.username == username).first()
    if user and user.role == 'admin':
        raise ApiError(403, '管理员账号请使用管理员登录')
    if user and user.auth_source != 'school':
        raise ApiError(409, '旧账号尚未清理，暂时无法登录')
    if not user:
        user = User(username=username, name=username, password_hash=hash_password(secrets.token_urlsafe(32)),
                    role='user', auth_source='school')
        db.add(user)
        db.commit()
        db.refresh(user)
    token = create_token(db, user.id, ttl=ttl)
    school_auth.remember_session(token, cookies, username, expires_at=session_expiry(db.get(SessionModel, token)))
    previous_token = request.cookies.get(COOKIE_NAME)
    if previous_token:
        _revoke_session(db, previous_token)
    return _login_response(response, request, token, user, ttl)


def _local_request(request: Request) -> bool:
    if not settings.school_resume_local_only:
        return True
    host = (request.client.host if request.client else '') or ''
    return host in {'127.0.0.1', '::1', 'localhost'} or host.startswith('127.')


@router.post('/school/resume')
def school_resume(body: SchoolChallengeBody, request: Request, response: Response,
                  db: Session = Depends(get_db)):
    """用落盘的学校票据恢复登录，避免每次都做二次验证。

    只允许本机调用：落盘票据等价于该账号的教务访问权，不能变成“知道学号即可登录”。
    """
    check_origin(request)
    if not _local_request(request):
        raise ApiError(403, '仅允许在本机恢复学校登录')
    check_challenge(request)
    if body.username.strip() == settings.admin_username:
        raise ApiError(403, '该账号保留给管理员，请使用管理员登录')
    try:
        result = school_auth.resume(body.username)
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接学校认证系统')
    if not result:
        raise ApiError(401, '没有可复用的学校登录状态')
    username, cookies, saved_at = result
    remaining = int(saved_at + SCHOOL_SESSION_SECONDS - time.time())
    if remaining <= 0:
        raise ApiError(401, '没有可复用的学校登录状态')
    return _enter_school(db, request, response, username, cookies, ttl=remaining)


@router.post('/school/reauth-code')
def school_reauth_code(body: SchoolReauthCodeBody, request: Request, response: Response):
    check_origin(request)
    check_challenge(request)
    check_login(request, body.username)
    try:
        school_auth.send_reauth_code(body.challenge_id, body.username)
    except school_auth.SchoolAuthError as error:
        raise ApiError(400, str(error))
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接学校认证系统')
    response.headers['Cache-Control'] = 'no-store'
    return {'ok': True}


def _revoke_session(db: Session, token: str):
    s = db.query(SessionModel).filter(SessionModel.token == token).first()
    if not s:
        return ""
    db.delete(s)
    db.commit()
    username = school_auth.clear_session(token)
    from campus.portal import tronclass
    tronclass.drop_session(token)
    return username


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    username = _revoke_session(db, request.state.sai_session_token)
    if username:
        school_store.clear(username)
    response.delete_cookie(COOKIE_NAME, path='/')
    return {"ok": True}


@router.get("/me")
def me(request: Request, response: Response, user: User = Depends(require_auth)):
    response.headers['Cache-Control'] = 'no-store'
    return {**_user_dict(user), 'csrf_token': csrf_for(request.state.sai_session_token)}


@router.patch('/profile')
def update_profile(body: ProfileBody, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    name = body.name.strip()
    if not name:
        raise ApiError(400, '昵称不能为空')
    user.name = name
    db.commit()
    return _user_dict(user)


@router.put('/profile/avatar')
async def update_avatar(file: UploadFile = File(...), user: User = Depends(require_auth), db: Session = Depends(get_db)):
    content = await file.read(256 * 1024 + 1)
    if len(content) > 256 * 1024:
        raise ApiError(400, '头像文件不能超过 256 KB')
    mime = 'image/png' if content.startswith(b'\x89PNG\r\n\x1a\n') else (
        'image/jpeg' if content.startswith(b'\xff\xd8\xff') else '')
    if not mime:
        raise ApiError(400, '请使用 PNG 或 JPEG 头像')
    user.avatar = 'data:' + mime + ';base64,' + base64.b64encode(content).decode('ascii')
    db.commit()
    return _user_dict(user)


@router.delete('/profile/avatar')
def remove_avatar(user: User = Depends(require_auth), db: Session = Depends(get_db)):
    user.avatar = None
    db.commit()
    return _user_dict(user)
