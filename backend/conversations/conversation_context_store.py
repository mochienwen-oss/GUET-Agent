# -*- coding: utf-8 -*-
"""会话历史读取（runtime 专用）。

v1 上下文方案（context_json 乐观锁 + record_turn 收口）已废弃删除；
Message 表保存原始 user/assistant 文本，聊天链路只按窗口读历史。
"""
from __future__ import annotations

from database.db import Message


def recent_history(db, conversation_id, *, after_id=0, before_id=None):
    """按时间顺序读取会话消息，窗口由 Token 摘要逻辑决定。"""
    query = db.query(Message).filter(Message.conversation_id == conversation_id, Message.id > after_id)
    if before_id is not None:
        query = query.filter(Message.id < before_id)
    rows = query.order_by(Message.id).all()
    return [{"id": row.id, "role": row.role, "content": row.content} for row in rows]
