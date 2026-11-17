# -*- coding: utf-8 -*-
"""共享 Redis 缓存层（Redis 可选，无则优雅降级）。

Redis 在本项目的角色=共享临时状态（缓存/计数/排队/锁），不接请求、不做路由。
本模块给热路径提供带 TTL 的 JSON 缓存；Redis 缺失/宕机时一律返回 None/跳过，
调用方回退到真实计算，绝不因缓存故障影响主流程。
"""
from __future__ import annotations

import json
import random

from core.config import settings

_client = None


def _redis():
    global _client
    if _client is not None:
        return _client
    if not settings.redis_url:
        return None
    try:
        import redis
        _client = redis.Redis.from_url(settings.redis_url,
                                       socket_connect_timeout=0.3, socket_timeout=0.5)
        return _client
    except Exception:
        return None


def cache_get(key: str):
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(key)
        return json.loads(raw) if raw is not None else None
    except Exception:
        return None


def cache_set(key: str, value, ttl: int) -> None:
    client = _redis()
    if client is None:
        return
    try:
        # 随机抖动避免同批键同时过期（缓存雪崩）。
        client.set(key, json.dumps(value, ensure_ascii=False),
                   ex=int(ttl) + random.randint(0, 30))
    except Exception:
        pass