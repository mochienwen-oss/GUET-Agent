"""Cookie-based project authentication and request validation."""
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets

from fastapi import Depends, Request
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from database.db import Session as SessionModel, User, get_db
from core.errors import ApiError
from core.config import settings

COOKIE_NAME = 'sai_session'
SESSION_SECONDS = 24 * 60 * 60
SCHOOL_SESSION_SECONDS = 3 * SESSION_SECONDS
SAFE_METHODS = {'GET', 'HEAD', 'OPTIONS'}


def utcnow():
    return datetime.now(UTC).replace(tzinfo=None)


def session_expiry(session):
    return session.expires_at or session.created_at + timedelta(seconds=SESSION_SECONDS)


def active_sessions(now):
    return or_(SessionModel.expires_at > now,
               and_(SessionModel.expires_at.is_(None),
                    SessionModel.created_at > now - timedelta(seconds=SESSION_SECONDS)))


def create_token(db: Session, user_id: int, *, ttl: int = SESSION_SECONDS) -> str:
    # 登录时顺手清理过期会话，避免 sessions 表只增不减。
    now = utcnow()
    expired = db.query(SessionModel).filter(~active_sessions(now)).all()
    if expired:
        from security import school_auth
        for row in expired:
            school_auth.clear_session(row.token)
            db.delete(row)
    token = secrets.token_hex(32)
    db.add(SessionModel(token=token, user_id=user_id, created_at=now, expires_at=now + timedelta(seconds=ttl)))
    db.commit()
    return token


def csrf_for(token: str) -> str:
    return hmac.new(token.encode('ascii'), b'sai-csrf-v1', hashlib.sha256).hexdigest()


def check_origin(request: Request) -> None:
    origin = request.headers.get('origin')
    if origin and origin not in settings.allowed_origins:
        raise ApiError(403, '请求来源不允许')
    if not origin and request.headers.get('sec-fetch-site', '').lower() == 'cross-site':
        raise ApiError(403, '请求来源不允许')


def _get_user(db: Session, token: str) -> User:
    if not token:
        raise ApiError(401, '未登录')
    session = db.query(SessionModel).filter(SessionModel.token == token).first()
    if not session or not session.created_at or session_expiry(session) <= utcnow():
        if session:
            from security import school_auth
            school_auth.clear_session(token)
        raise ApiError(401, '登录已失效，请重新登录')
    user = db.query(User).filter(User.id == session.user_id).first()
    if not user:
        raise ApiError(401, '用户不存在')
    if user.auth_source != 'school' and not (user.username == settings.admin_username and user.role == 'admin'):
        raise ApiError(401, '旧账号已停用，请使用学校账号登录')
    return user


def require_session_token(request: Request) -> str:
    # Shared precondition for actual capability calls and the cookie-free
    # guest composer. Rejects before looking up a user or fetching any data.
    token=request.cookies.get(COOKIE_NAME, '')
    if not token:
        raise ApiError(401, '未登录')
    return token


def require_auth(request: Request, db: Session = Depends(get_db)) -> User:
    token = require_session_token(request)
    user = _get_user(db, token)
    if request.method.upper() not in SAFE_METHODS:
        check_origin(request)
        provided = request.headers.get('x-csrf-token', '')
        if not hmac.compare_digest(provided, csrf_for(token)):
            raise ApiError(403, '请求校验失败，请刷新页面后重试')
    request.state.sai_session_token = token
    return user


def require_admin(user: User = Depends(require_auth)) -> User:
    if user.role != 'admin':
        raise ApiError(403, '无权限执行此操作')
    return user
