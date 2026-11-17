"""个人中心：长期记忆的只读列表与删除。

记忆条目由后台抽取任务写入 LangGraph Store，Agent 侧已有 `list_memories` /
`forget_memories` 工具。这里只加一层最小的 HTTP 适配，鉴权仍走项目会话，
归属只认 `user.id`，不接受请求体里的用户标识。

安全边界：
- 只读列表只返回文本、类型、状态、有效期与来源消息 ID，不返回向量或内部 key 以外的字段；
- 删除必须明确给 `ids`，全部清除必须带 `confirm="FORGET"`，避免误触；
- 删除失败按条目返回，不吞掉部分失败。
"""
from __future__ import annotations

from types import SimpleNamespace

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from database.db import User
from security.auth import require_auth

router = APIRouter()


class ForgetRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=100)
    all: bool = False
    confirm: str | None = Field(default=None, max_length=16)


def _context(user: User):
    return SimpleNamespace(user_id=int(user.id))


@router.get('/memories')
def list_memories(offset: int = Query(0, ge=0),
                  limit: int = Query(50, ge=1, le=100),
                  user: User = Depends(require_auth)):
    from agent.runtime import user_memory
    return user_memory.list_memories(runtime_context=_context(user), offset=offset, limit=limit)


@router.post('/memories/forget')
def forget_memories(body: ForgetRequest, user: User = Depends(require_auth)):
    from agent.runtime import user_memory
    if body.all and body.confirm != 'FORGET':
        return {'status': 'error',
                'error': {'code': 'confirm_required',
                          'detail': '清除全部长期记忆需要 confirm=FORGET'}}
    if not body.all and not body.ids:
        return {'status': 'error',
                'error': {'code': 'missing_ids', 'detail': '请先选择需要删除的记忆'}}
    return user_memory.forget_memories(runtime_context=_context(user),
                                       ids=None if body.all else list(dict.fromkeys(body.ids)),
                                       all_memories=body.all)
