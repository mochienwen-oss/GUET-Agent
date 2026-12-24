"""User-edited campus settings, not credentials, access grants or inferred profile facts."""
from fastapi import Depends, Request
from campus.schemas import Change, MemoryKey
from sqlalchemy import Column, ForeignKey, Integer, String, select
from sqlalchemy.orm import Session

from core.errors import ApiError
from database.base import Base
from security.models import User

OPTIONS = {"answer_style": ("brief", "detailed"), "timetable_view": ("day", "week"),
           "notification_view": ("all", "unread"), "permission_reminder": ("ask_each_time", "show_scope")}
ROUTES = {("GET", "/api/campus/memory"), ("PUT", "/api/campus/memory"), ("POST", "/api/campus/memory/forget")}


class Memory(Base):
    __tablename__ = "campus_preferences"
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    key = Column(String(32), primary_key=True)
    value = Column(String(32), nullable=False)


def list_values(db, owner):
    return {key: val for key, val in db.execute(select(Memory.key, Memory.value)
            .where(Memory.owner_id == owner).order_by(Memory.key)) if val in OPTIONS.get(key, ())}


def presentation(values):
    # Even a known permission note never becomes planner authorization. No arbitrary content.
    return {k: values[k] for k in OPTIONS if k != "permission_reminder" and values.get(k) in OPTIONS[k]}


def set_value(db, owner, key, value):
    if value not in OPTIONS.get(key, ()):
        raise ValueError("unknown campus setting")
    db.merge(Memory(owner_id=owner, key=key, value=value))
    db.commit()


def remove(db, owner, key):
    if key not in OPTIONS:
        raise ValueError("unknown campus setting")
    row = db.get(Memory, (owner, key))
    if row is not None:
        db.delete(row)
        db.commit()


def register(app, school_token):
    from database.db import get_db
    from security.auth import require_auth
    def own(request: Request, user: User = Depends(require_auth)):
        school_token(request, user)
        return int(user.id)

    def listed(db, owner):
        return {"items":[{"key":k,"value":v} for k,v in list_values(db,owner).items()]}

    app.state.campus_memory_enabled = True

    @app.get("/api/campus/memory")
    def get(owner = Depends(own), db: Session = Depends(get_db)):
        return listed(db, owner)

    @app.put("/api/campus/memory")
    def put(body: Change, owner = Depends(own), db: Session = Depends(get_db)):
        try: set_value(db, owner, body.key, body.value)
        except ValueError as exc: raise ApiError(422, "invalid_campus_preference") from exc
        return listed(db, owner)

    @app.post("/api/campus/memory/forget")
    def forget(body: MemoryKey, owner = Depends(own), db: Session = Depends(get_db)):
        try: remove(db, owner, body.key)
        except ValueError as exc: raise ApiError(422, "invalid_campus_preference") from exc
        return listed(db, owner)
