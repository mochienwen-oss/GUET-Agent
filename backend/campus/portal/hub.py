# -*- coding: utf-8 -*-
"""TronClass 实时通道（Atmosphere pub/sub）到项目 SSE 的桥。

门户自己用的是 Atmosphere 2.2.2 的发布订阅通道：
    wss://courses.guet.edu.cn/ntf/pubsub/{userId}?X-Atmosphere-...
它的消息体不带内容（门户前端收到后只是把铃铛计数 +1），所以我们同样只把它当
「有变化」的信号：收到帧就广播一次，前端据此重拉一次只读接口。因此这里不做轮询，
也不需要解析帧内容。

健壮性：
· 每帧都重置重连退避；断线后按 2→4→8→…→60 秒重连，并广播一次 resync
  让前端补拉，避免断连窗口里漏掉的条目一直缺着；
· 订阅者归零时主动断开，空闲用户不占服务端连接。
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone

import websockets
from websockets.exceptions import InvalidStatus

from campus.portal import tronclass

logger = logging.getLogger(__name__)

WS_URL = ('wss://courses.guet.edu.cn/ntf/pubsub/%s?X-Atmosphere-tracking-id=0'
          '&X-Atmosphere-Framework=2.2.2-javascript&X-Atmosphere-Transport=websocket'
          '&X-Atmosphere-TrackMessageSize=true&X-atmo-protocol=true')
MAX_BACKOFF = 60

_routes = {}   # session token -> {'queues': set[asyncio.Queue], 'task': Task, 'state': str}
_lock = None


def _guard():
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


def state(token):
    route = _routes.get(token) or {}
    return {'connected': route.get('state') == 'live',
            'subscribers': len(route.get('queues') or ()),
            'state': route.get('state') or 'idle'}


def _broadcast(token, payload):
    route = _routes.get(token) or {}
    for queue in list(route.get('queues') or ()):
        try:
            queue.put_nowait(payload)
        except asyncio.QueueFull:
            pass


async def _pump(token, cookie):
    backoff = 2
    first = True
    while True:
        route = _routes.get(token)
        if not route or not route['queues']:
            route and route.update(state='idle')
            return
        try:
            uid = await asyncio.to_thread(tronclass.user_id, token)
            async with websockets.connect(
                    WS_URL % uid,
                    additional_headers={'Cookie': cookie,
                                        'Origin': tronclass.BASE,
                                        'User-Agent': tronclass.USER_AGENT},
                    open_timeout=15, ping_interval=20, ping_timeout=20,
                    max_size=2 ** 20) as socket:
                route.update(state='live')
                _broadcast(token, {'kind': 'status', 'state': 'live'})
                if not first:
                    _broadcast(token, {'kind': 'resync'})
                first = False
                backoff = 2
                seen_handshake = False
                async for frame in socket:
                    if not seen_handshake:
                        # 第一帧是 Atmosphere 的握手回执，不含事件。
                        seen_handshake = True
                        continue
                    _broadcast(token, {'kind': 'portal'})
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # 网络/鉴权/协议异常统一重试，超过退避上限后继续
            logger.info('portal_ws_down reason=%s token=%s…', type(exc).__name__, token[:6])
            if isinstance(exc, InvalidStatus) and exc.response.status_code in (401, 403):
                # 会话失效：不再空转，交给前端提示重新登录。
                tronclass.drop_session(token)
                _broadcast(token, {'kind': 'expired'})
                route = _routes.get(token)
                route and route.update(state='expired')
                return
        if _routes.get(token) is not route:
            return
        if route['state'] != 'retry':
            route.update(state='retry')
            _broadcast(token, {'kind': 'status', 'state': 'retry'})
        await asyncio.sleep(backoff)
        backoff = min(MAX_BACKOFF, backoff * 2)


async def subscribe(token):
    """返回该会话专属队列，并在需要时拉起后台连接。"""
    queue = asyncio.Queue(maxsize=32)
    async with _guard():
        route = _routes.get(token)
        if not route:
            cookie = await asyncio.to_thread(tronclass.cookie_header, token)
            route = {'queues': set(), 'state': 'connecting', 'task': None}
            _routes[token] = route
            route['task'] = asyncio.create_task(_pump(token, cookie))
        route['queues'].add(queue)
    return queue


async def unsubscribe(token, queue):
    async with _guard():
        route = _routes.get(token)
        if not route:
            return
        route['queues'].discard(queue)
        if not route['queues']:
            task = route.get('task')
            _routes.pop(token, None)
            if task and not task.done():
                task.cancel()


def payload(kind, **extra):
    body = {'kind': kind, 'at': datetime.now(timezone.utc).isoformat()}
    body.update(extra)
    return 'event: portal\ndata: ' + json.dumps(body, ensure_ascii=False) + '\n\n'
