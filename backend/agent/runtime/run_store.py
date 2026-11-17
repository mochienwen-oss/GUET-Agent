"""Agent 运行与调用记录：只做归属、用量和终止原因，不改执行行为。

设计边界：
- 记录失败绝不影响业务：所有写入都吞异常并降级为 warning。
- 不保存提示词正文、工具参数、Cookie 或认证头；只存 run_id、任务目的、token 与状态。
- 未配置数据库时（单测、纯离线）返回未持久化的 handle，调用方逻辑不变。
"""
from __future__ import annotations

import itertools
import logging
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from uuid import uuid4

from sqlalchemy import func

from core.config import settings
from llm import usage as usage_module

logger = logging.getLogger('uvicorn.error')
_CURRENT: ContextVar['RunHandle | None'] = ContextVar('agent_run', default=None)


@dataclass
class RunHandle:
    run_id: str
    task: str
    purpose: str
    started: float
    user_id: int | None = None
    conversation_id: int | None = None
    persisted: bool = False
    meta: dict = field(default_factory=dict)
    seq: itertools.count = field(default_factory=lambda: itertools.count(1))


def enabled() -> bool:
    return bool(settings.database_url)


def current() -> RunHandle | None:
    return _CURRENT.get()


@contextmanager
def bind(handle: RunHandle):
    token = _CURRENT.set(handle)
    try:
        yield handle
    finally:
        _CURRENT.reset(token)


def start_run(*, task: str, purpose: str, user_id=None, conversation_id=None, meta=None) -> RunHandle:
    handle = RunHandle(run_id=uuid4().hex, task=task, purpose=purpose, started=time.monotonic(),
                       user_id=user_id, conversation_id=conversation_id, meta=dict(meta or {}))
    if not enabled():
        return handle
    try:
        from database.db import AgentRun, SessionLocal
        with SessionLocal() as db:
            db.add(AgentRun(run_id=handle.run_id, user_id=user_id, conversation_id=conversation_id,
                            task=task, purpose=purpose, status='running', meta=handle.meta or None))
            db.commit()
        handle.persisted = True
    except Exception as error:  # pragma: no cover - 依赖真实数据库
        logger.warning('agent_run_start_failed task=%s kind=%s', task, type(error).__name__)
    return handle


def _record(handle, *, kind, name, status, latency_ms, purpose=None, attempt=1,
            raw_usage=None, error_code=None, meta=None):
    if handle is None or not handle.persisted:
        return None
    parsed = usage_module.normalize(raw_usage) if raw_usage is not None else usage_module.Usage()
    try:
        from database.db import AgentCall, SessionLocal
        with SessionLocal() as db:
            db.add(AgentCall(run_id=handle.run_id, seq=next(handle.seq), kind=kind, name=name,
                             purpose=purpose or handle.purpose, attempt=attempt, status=status,
                             error_code=error_code[:64] if error_code else None,
                             input_tokens=parsed.input_tokens, cached_tokens=parsed.cached_tokens,
                             output_tokens=parsed.output_tokens,
                             reasoning_tokens=parsed.reasoning_tokens,
                             usage_status=parsed.status, latency_ms=int(latency_ms),
                             meta=meta or None))
            db.commit()
    except Exception as error:  # pragma: no cover
        logger.warning('agent_call_record_failed kind=%s name=%s error=%s',
                       kind, name, type(error).__name__)
    return parsed


def record_llm_call(*, task, purpose, attempt, status, latency_ms, raw_usage=None,
                    error_code=None, meta=None):
    handle = current()
    return _record(handle, kind='llm', name=task, status=status, latency_ms=latency_ms,
                   purpose=purpose, attempt=attempt, raw_usage=raw_usage,
                   error_code=error_code, meta=meta)


def record_tool_call(*, name, status, latency_ms, error_code=None, meta=None):
    handle = current()
    return _record(handle, kind='tool', name=name, status=status, latency_ms=latency_ms,
                   error_code=error_code, meta=meta)


def finish_run(handle: RunHandle | None, *, status: str, stop_reason=None,
               error_code=None, meta=None) -> None:
    if handle is None or not handle.persisted:
        return
    try:
        from database.db import AgentCall, AgentRun, SessionLocal
        with SessionLocal() as db:
            total = db.query(func.count(AgentCall.id)).filter(
                AgentCall.run_id == handle.run_id, AgentCall.kind == 'llm').scalar() or 0
            unknown = db.query(func.count(AgentCall.id)).filter(
                AgentCall.run_id == handle.run_id,
                AgentCall.kind == 'llm', AgentCall.usage_status != 'complete').scalar() or 0
            sums = db.query(func.sum(AgentCall.input_tokens), func.sum(AgentCall.cached_tokens),
                            func.sum(AgentCall.output_tokens),
                            func.sum(AgentCall.reasoning_tokens)).filter(
                AgentCall.run_id == handle.run_id).one()
            if not total:
                usage_status = 'unknown'
            elif not unknown:
                usage_status = 'complete'
            elif unknown == total and not any(value is not None for value in sums):
                usage_status = 'unknown'
            else:
                usage_status = 'partial'
            payload = {'status': status, 'stop_reason': stop_reason,
                       'error_code': error_code[:64] if error_code else None,
                       'input_tokens': sums[0], 'cached_tokens': sums[1],
                       'output_tokens': sums[2], 'reasoning_tokens': sums[3],
                       'usage_status': usage_status,
                       'finished_at': datetime.utcnow(),
                       'latency_ms': int((time.monotonic() - handle.started) * 1000)}
            if meta:
                payload['meta'] = {**(handle.meta or {}), **meta}
            db.query(AgentRun).filter(AgentRun.run_id == handle.run_id,
                                      AgentRun.status == 'running').update(payload)
            db.commit()
    except Exception as error:  # pragma: no cover
        logger.warning('agent_run_finish_failed run=%s kind=%s', handle.run_id, type(error).__name__)


def call_in_run(*, task, purpose, fn, user_id=None, conversation_id=None, meta=None):
    """给一次后台模型调用建立独立运行归属（摘要、标题、记忆整理）。"""
    parent = current()
    if parent is not None:
        user_id = user_id if user_id is not None else parent.user_id
        conversation_id = conversation_id if conversation_id is not None else parent.conversation_id
    handle = start_run(task=task, purpose=purpose, user_id=user_id,
                       conversation_id=conversation_id, meta=meta)
    try:
        with bind(handle):
            result = fn()
    except BaseException as error:
        finish_run(handle, status='cancelled' if isinstance(error, (InterruptedError, TimeoutError))
                   else 'failed', error_code=type(error).__name__)
        raise
    finish_run(handle, status='succeeded', stop_reason='answer')
    return result


async def call_in_run_async(*, task, purpose, fn, user_id=None, conversation_id=None, meta=None):
    parent = current()
    if parent is not None:
        user_id = user_id if user_id is not None else parent.user_id
        conversation_id = conversation_id if conversation_id is not None else parent.conversation_id
    handle = start_run(task=task, purpose=purpose, user_id=user_id,
                       conversation_id=conversation_id, meta=meta)
    try:
        with bind(handle):
            result = await fn()
    except BaseException as error:
        finish_run(handle, status='cancelled' if isinstance(error, (InterruptedError, TimeoutError))
                   else 'failed', error_code=type(error).__name__)
        raise
    finish_run(handle, status='succeeded', stop_reason='answer')
    return result


def recover_interrupted() -> int:
    """进程重启后把遗留的 running 标成 interrupted，不假装还在执行。"""
    if not enabled():
        return 0
    try:
        from database.db import AgentRun, SessionLocal
        with SessionLocal() as db:
            count = db.query(AgentRun).filter(AgentRun.status == 'running').update(
                {'status': 'interrupted', 'stop_reason': 'process_restart',
                 'finished_at': datetime.utcnow()})
            db.commit()
        return int(count or 0)
    except Exception as error:  # pragma: no cover
        logger.warning('agent_run_recover_failed kind=%s', type(error).__name__)
        return 0
