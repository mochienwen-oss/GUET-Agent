"""Ownership validation shared by conversation-scoped endpoints."""
from sqlalchemy.orm import Session

from core.errors import ApiError
from conversations.models import Conversation
from security.models import User


def owned_conversation(db: Session, user: User, conversation_id: int) -> Conversation:
    row = (db.query(Conversation)
           .filter(Conversation.id == conversation_id, Conversation.user_id == user.id)
           .first())
    if not row:
        raise ApiError(404, "会话不存在")
    return row
