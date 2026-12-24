"""Limited desktop app profile fields in the isolated in-memory user store."""
from __future__ import annotations

import re
from unicodedata import category

from fastapi import Depends, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from core.errors import ApiError
from database.db import User, get_db
from security import school_auth
from security.auth import require_auth

ROUTES = {('GET', '/api/campus/profile'), ('PATCH', '/api/campus/profile'), ('GET','/api/campus/profile/login-history')} | {(m,'/api/campus/profile/avatar') for m in ('GET','PUT','DELETE')}


class DisplayName(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    displayName: str = Field(min_length=1, max_length=48)


from database.base import Base
from sqlalchemy import Column,Integer,ForeignKey,DateTime
from datetime import datetime
class SchoolLoginStamp(Base):
    __tablename__='desktop_school_login_history'
    id=Column(Integer,primary_key=True)
    owner=Column(Integer,ForeignKey('users.id'),nullable=False,index=True)
    at=Column(DateTime,nullable=False,default=datetime.utcnow)

def record_login(db,result):
    user=result.get('user') if isinstance(result,dict) else None
    if not user or type(user.get('id')) is not int:return
    owner=user['id'];db.add(SchoolLoginStamp(owner=owner));db.flush()
    keep=db.query(SchoolLoginStamp.id).filter_by(owner=owner).order_by(SchoolLoginStamp.id.desc()).offset(20).all()
    if keep:db.query(SchoolLoginStamp).filter(SchoolLoginStamp.owner==owner,SchoolLoginStamp.id.in_([r[0] for r in keep])).delete(synchronize_session=False)
    db.commit()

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

    @app.get('/api/campus/profile/login-history')
    def recent_logins(request:Request,user:User=Depends(require_auth),db:Session=Depends(get_db)):
        school_token(request,user)
        rows=db.query(SchoolLoginStamp.at).filter(SchoolLoginStamp.owner==user.id).order_by(SchoolLoginStamp.id.desc()).limit(20)
        return {'items':[{'at':at.isoformat(timespec='seconds')+'Z'} for (at,) in rows]}

    @app.get('/api/campus/profile/avatar')
    def get_avatar(request:Request,user:User=Depends(require_auth)):
        school_token(request,user)
        return {'avatar':user.avatar}
    @app.put('/api/campus/profile/avatar')
    async def set_avatar(request:Request,file:UploadFile=File(...),user:User=Depends(require_auth),db:Session=Depends(get_db)):
        from PIL import Image
        import io,base64
        school_token(request,user)
        data=await file.read(262145)
        if len(data)>262144:raise ApiError(413,'avatar_too_large')
        try:
            with Image.open(io.BytesIO(data)) as im:
                if im.format not in ('JPEG','PNG') or im.width*im.height>4000000 or getattr(im,'n_frames',1)!=1:
                    raise ValueError()
                im.thumbnail((256,256));out=io.BytesIO()
                im.convert('RGB').save(out,format='JPEG',quality=86)
        except (OSError,ValueError):raise ApiError(422,'invalid_avatar') from None
        user.avatar='data:image/jpeg;base64,'+base64.b64encode(out.getvalue()).decode('ascii')
        db.commit();return {'avatar':user.avatar}
    @app.delete('/api/campus/profile/avatar')
    def clear_avatar(request:Request,user:User=Depends(require_auth),db:Session=Depends(get_db)):
        school_token(request,user);user.avatar=None;db.commit();return {'avatar':None}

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
