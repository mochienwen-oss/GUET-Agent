# -*- coding: utf-8 -*-
"""门户（公告 / 待办 / 通知）只读接口 + 实时推送 + 教学平台二次认证。

前端用法：进页面拉一次 /api/portal/overview，然后挂 /api/portal/stream；
收到 portal / resync 事件就重拉 overview；错误 428 分两种——「教学平台要求二次
认证」走 /api/portal/mfa/start + /mfa/verify 补一次动态码，「登录已失效」才提示
重新登录学校账号。

除 SSE 与二次认证两条 POST 外全部为 GET，不写学校侧任何状态（二次认证只是完成
学校自己的登录校验，不改学校业务数据）。
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from database.db import SessionLocal, User
from portal import hub, mfa, tronclass
from security.auth import require_auth

router = APIRouter()

PING_SECONDS = 20


def _stream_token(request: Request) -> str:
    with SessionLocal() as db:
        require_auth(request, db)
    return request.state.sai_session_token


class MfaCode(BaseModel):
    code: str = Field('', max_length=12)


@router.get('/portal/overview')
def portal_overview(request: Request, user: User = Depends(require_auth)):
    return tronclass.overview(request.state.sai_session_token)


@router.get('/portal/todos')
def portal_todos(request: Request, user: User = Depends(require_auth)):
    token = request.state.sai_session_token
    return {'todos': [tronclass.todo_item(item) for item in tronclass.raw_todos(token)]}


@router.get('/portal/bulletins')
def portal_bulletins(request: Request, page: int = Query(1, ge=1),
                     page_size: int = Query(20, ge=1, le=50),
                     user: User = Depends(require_auth)):
    token = request.state.sai_session_token
    body = tronclass.raw_bulletins(token, page=page, page_size=page_size)
    return {'bulletins': [tronclass.bulletin_item(item)
                          for item in (body.get('bulletins') or [])
                          if isinstance(item, dict)],
            'page': body.get('page') or page,
            'total': body.get('total') or 0}


@router.get('/portal/notifications')
def portal_notifications(request: Request, limit: int = Query(20, ge=1, le=50),
                         user: User = Depends(require_auth)):
    token = request.state.sai_session_token
    return {'notifications': [tronclass.notification_item(item)
                              for item in tronclass.raw_notifications(token, limit=limit)]}


@router.get('/portal/status')
def portal_status(request: Request, user: User = Depends(require_auth)):
    token = request.state.sai_session_token
    return {'session_ready': bool(tronclass.session_cookies(token)),
            'push': hub.state(token),
            'identity': tronclass.identity(token)}


@router.post('/portal/mfa/start')
def portal_mfa_start(request: Request, user: User = Depends(require_auth)):
    """发一条教学平台二次认证动态码；本设备已被信任时返回 required=false。"""
    return mfa.start(request.state.sai_session_token)


@router.post('/portal/mfa/verify')
def portal_mfa_verify(payload: MfaCode, request: Request, user: User = Depends(require_auth)):
    """回填动态码：通过后学校会记住本设备，之后的静默换票不再被拦截。"""
    return mfa.verify(request.state.sai_session_token, payload.code)


@router.get('/portal/stream')
async def portal_stream(request: Request, token: str = Depends(_stream_token)):
    queue = await hub.subscribe(token)

    async def events():
        try:
            yield 'retry: 3000\n\n'
            yield hub.payload('status', state=hub.state(token)['state'])
            while True:
                if await request.is_disconnected():
                    break
                try:
                    message = await asyncio.wait_for(queue.get(), timeout=PING_SECONDS)
                except asyncio.TimeoutError:
                    yield ': ping\n\n'
                    continue
                yield hub.payload(**message)
        finally:
            await hub.unsubscribe(token, queue)

    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-cache',
                                      'X-Accel-Buffering': 'no',
                                      'Connection': 'keep-alive'})
