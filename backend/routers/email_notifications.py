"""Authenticated settings and verification for campus email reminders."""
from email.headerregistry import Address
import secrets
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.errors import ApiError
from database.db import EmailNotificationEvent, EmailNotificationPreference, User, get_db
from notifications import mail
from notifications.mail import next_digest, utcnow
from security.auth import require_auth
from security.passwords import hash_password, verify_password

router = APIRouter(prefix="/profile/email-notifications")


class ScheduledSources(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notification: bool = True
    todo: bool = True
    exam: bool = True


class EmailPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    mode: Literal["scheduled", "model"]
    send_time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    template: Literal["compact", "grouped", "deadline"]
    scheduled_sources: ScheduledSources

    @model_validator(mode="after")
    def require_source(self):
        if self.enabled and self.mode == "scheduled" and not any(self.scheduled_sources.model_dump().values()):
            raise ValueError("定时发送至少选择一类")
        return self


class VerificationAddress(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def valid_address(cls, value):
        value = value.strip()
        try:
            address = Address(addr_spec=value)
        except (ValueError, TypeError):
            raise ValueError("邮箱地址不合法") from None
        if (not value.isascii() or address.addr_spec != value or not address.username
                or len(address.username) > 64 or "." not in address.domain or any(
                    not part or part.startswith("-") or part.endswith("-")
                    or not part.replace("-", "").isalnum() for part in address.domain.split("."))):
            raise ValueError("邮箱地址不合法")
        return f"{address.username}@{address.domain.lower()}"


class VerificationCode(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")


def _preference(db, user_id):
    query = db.query(EmailNotificationPreference).filter_by(user_id=user_id).with_for_update()
    row = query.first()
    if row is None:
        row = EmailNotificationPreference(user_id=user_id)
        db.add(row)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            row = query.one()
    return row


def _view(row):
    return {
        "enabled": bool(row.enabled), "mode": row.mode or "scheduled",
        "send_time": row.send_time or "20:00", "template": row.template or "compact",
        "scheduled_sources": row.scheduled_sources or ScheduledSources().model_dump(),
        "verified_email": row.verified_email, "pending_email": row.pending_email,
        "mail_ready": mail.configured(),
        "school_login_required": "needs_login" in (row.school_status or {}).values(),
    }


@router.get("")
def get_settings(user: User = Depends(require_auth), db: Session = Depends(get_db)):
    return _view(db.get(EmailNotificationPreference, user.id) or EmailNotificationPreference())


@router.put("")
def save_settings(body: EmailPreferences, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    row = _preference(db, user.id)
    if body.enabled and not row.verified_email:
        raise ApiError(400, "请先验证收件邮箱")
    now = utcnow()
    changes = body.model_dump()
    if any(getattr(row, name) != value for name, value in changes.items()):
        if body.enabled and not row.enabled:
            row.enabled_at = now
            row.handled_collection = row.collection_version
            db.query(EmailNotificationEvent).filter_by(user_id=user.id, source="notification", active=True).update(
                {"active": False})
        if not body.enabled or body.mode != "scheduled":
            row.next_digest_at = None
        elif not row.enabled or row.mode != body.mode or row.send_time != body.send_time:
            row.next_digest_at = next_digest(now, body.send_time)
        for name, value in changes.items():
            setattr(row, name, value)
        row.revision += 1
    result = _view(row)
    db.commit()
    return result


@router.post("/verification")
def start_verification(body: VerificationAddress, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    if not mail.configured():
        raise ApiError(503, "邮件服务待配置")
    row = _preference(db, user.id)
    now = utcnow()
    if row.verification_at and (now - row.verification_at).total_seconds() < 60:
        raise ApiError(429, "请在 60 秒后重新发送验证码")
    code = f"{secrets.randbelow(1_000_000):06d}"
    row.pending_email = body.email
    row.verification_hash = hash_password(code)
    row.verification_at = now
    row.verification_attempts = 0
    db.commit()
    try:
        mail.send(body.email, "SAI 邮箱验证码", f"你的邮箱验证码是 {code}，10 分钟内有效。")
    except mail.MailFailure as error:
        if error.outcome != "unknown":
            row = _preference(db, user.id)
            if row.verification_at == now:
                row.pending_email = None
                row.verification_hash = None
            db.commit()
        raise ApiError(503, "邮件发送状态未确认，请稍后重试") from None
    return {"pending_email": body.email, "expires_in": 600}


@router.post("/verify")
def confirm_address(body: VerificationCode, user: User = Depends(require_auth), db: Session = Depends(get_db)):
    row = _preference(db, user.id)
    if (not row.pending_email or not row.verification_at or not row.verification_hash
            or (utcnow() - row.verification_at).total_seconds() >= 600 or row.verification_attempts >= 5):
        raise ApiError(400, "验证码已过期或尝试次数用尽，请重新获取")
    if not verify_password(body.code, row.verification_hash):
        row.verification_attempts += 1
        db.commit()
        raise ApiError(400, "验证码不正确")
    if row.verified_email and row.verified_email != row.pending_email:
        row.enabled = False
        row.next_digest_at = None
        row.revision += 1
    row.verified_email = row.pending_email
    row.pending_email = None
    row.verification_hash = None
    result = _view(row)
    db.commit()
    return result
