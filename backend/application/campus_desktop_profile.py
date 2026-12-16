"""Limited desktop app profile fields in the isolated in-memory user store."""
from __future__ import annotations

import re
from unicodedata import category

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.errors import ApiError
from database.db import User, get_db
from security import school_auth
from security.auth import require_auth

ROUTES = {('GET', '/api/campus/profile'), ('PATCH', '/api/campus/profile')}


class DisplayName(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    displayName: str = Field(min_length=1, max_length=48)


def mask_account(username):
    if isinstance(username, str) and re.fullmatch(r'[A-Za-z0-9]{7,64}', username):
        return username[:2] + '****' + username[-2:]
    return '****'


def register(app, school_token, *, text):
    def profile(user, token):
        seconds = school_auth.session_remaining(token)
        # Original CAS users default to name == username. Never bypass the
        # school's identity mask by exposing that value as a nickname.
        label = text(user.name, 48)
        username = text(user.username, 128)
        if label and username and label.casefold() == username[:48].casefold():
            label = ''
        return {'displayName': label or '校园账号',
                'maskedAccount': mask_account(user.username),
                'sessionRemainingSeconds': min(259200, max(0, int(seconds))) if isinstance(seconds, (int, float)) else None}

    @app.get('/api/campus/profile')
    def identity(request: Request, user: User = Depends(require_auth)):
        return profile(user, school_token(request, user))

    @app.patch('/api/campus/profile')
    def rename(body: DisplayName, request: Request, user: User = Depends(require_auth), db: Session = Depends(get_db)):
        token = school_token(request, user)
        name = body.displayName.strip()
        if not name or any(category(c).startswith('C') or category(c) in {'Zl','Zp'} for c in name):
            raise ApiError(422, 'invalid_display_name')
        current = db.get(User, user.id)
        if not current or current.role != 'user' or current.auth_source != 'school':
            raise ApiError(403, 'school_student_required')
        # This DB exists only in the desktop service's memory. Never write to school, the Web DB or disk.
        current.name = name
        db.commit()
        return profile(current, token)
