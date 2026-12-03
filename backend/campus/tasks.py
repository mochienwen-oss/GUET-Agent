# -*- coding: utf-8 -*-
"""校园服务任务的持久化（轻量 JSON，不建表）。

对应实施计划 3.4：任务至少关联 task_id、用户、会话、服务类型与用户明确的条件。
状态由查询链回报真实情况，服务端与模型都不下发 URL / 选择器 / 脚本。
"""
from __future__ import annotations

import json
import os
from functools import wraps
from threading import RLock
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from core.paths import BACKEND_ROOT

ROOT = BACKEND_ROOT / "data" / "campus_tasks"
SERVICES = {"empty_classroom": "空教室查询"}
_lock = RLock()

# (user_id, conversation_id) -> {task_id: record}。latest() 是聊天热路径，
# 不能每次全量读盘；所有写入都经 _write，索引随写随新。
_index: dict[tuple[int, int], dict[str, dict]] = {}
_index_ready = False
#: 任务文件保留期：create 时顺手清理更旧的同用户任务，避免目录无界增长。
_RETENTION_DAYS = 90


def _synchronized(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return wrapped


STATUSES = {
    "awaiting_login": "等待用户登录",
    "navigating": "正在导航",
    "at_query_page": "已到达查询页面",
    "filled": "已按条件填写",
    "completed": "查询已完成",
    "needs_user": "需要用户接手",
    "paused": "已暂停自动导航",
    "failed": "未能完成",
}


class TaskNotAvailable(LookupError):
    """任务不存在或不属于当前用户。"""


def _path(task_id: str) -> Path:
    root = ROOT.resolve()
    target = (root / ("%s.json" % task_id)).resolve()
    if target.parent != root:
        raise TaskNotAvailable("校园服务任务不存在")
    return target


def _write(record: dict) -> None:
    """原子写，且临时文件名唯一。

    早先用固定的 `<task_id>.tmp`，客户端连续回传两个状态时会撞在同一个临时文件上，
    Windows 直接抛 PermissionError（写一个、替换另一个）。改成唯一名后不再互相踩。
    """
    target = _path(str(record["task_id"]))
    tmp = target.with_name("%s.%s.tmp" % (target.stem, uuid4().hex[:8]))
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    try:
        os.replace(tmp, target)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    with _lock:
        key = (int(record["user_id"]), int(record["conversation_id"]))
        _index.setdefault(key, {})[str(record["task_id"])] = record


def _build_index() -> None:
    global _index_ready
    _index.clear()
    if ROOT.exists():
        for path in ROOT.glob('*.json'):
            try:
                record = json.loads(path.read_text(encoding='utf-8'))
                key = (int(record['user_id']), int(record['conversation_id']))
                _index.setdefault(key, {})[str(record['task_id'])] = record
            except (ValueError, OSError, KeyError, TypeError):
                continue
    _index_ready = True


def _prune_old() -> None:
    cutoff = datetime.now(timezone.utc).timestamp() - _RETENTION_DAYS * 86400
    for key, tasks in list(_index.items()):
        for task_id, record in list(tasks.items()):
            try:
                created = datetime.fromisoformat(record['created_at']).timestamp()
            except (ValueError, KeyError, TypeError):
                continue
            if created < cutoff:
                _path(task_id).unlink(missing_ok=True)
                del tasks[task_id]
        if not tasks:
            del _index[key]


def create(*, user_id: int, conversation_id: int, service: str,
           conditions: list[str], query: dict | None = None) -> dict:
    ROOT.mkdir(parents=True, exist_ok=True)
    task_id = uuid4().hex[:12]
    record = {"task_id": task_id, "user_id": int(user_id),
              "conversation_id": int(conversation_id), "service": service,
              "conditions": [str(item)[:120] for item in conditions][:12],
              "status": "awaiting_login", "detail": "",
              "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if query:
        record["query"] = query
    _write(record)
    with _lock:
        if not _index_ready:
            _build_index()
        _prune_old()
    return record


def load(task_id: str, *, user_id: int | None = None) -> dict:
    path = _path(str(task_id or ""))
    if not path.is_file():
        raise TaskNotAvailable("校园服务任务不存在")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise TaskNotAvailable("校园服务任务不存在")
    if not isinstance(record, dict):
        raise TaskNotAvailable("校园服务任务不存在")
    if user_id is not None and int(record.get("user_id", 0)) != int(user_id):
        raise TaskNotAvailable("校园服务任务不存在")
    return record


@_synchronized
def update_status(task_id: str, *, user_id: int, status: str, detail: str = "") -> dict:
    if status not in STATUSES:
        raise ValueError("未知的校园服务状态：%s" % status)
    record = load(task_id, user_id=user_id)
    record["status"] = status
    record["detail"] = str(detail or "")[:300]
    record["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _write(record)
    return record


@_synchronized
def add_instruction(task_id: str, *, user_id: int, instruction: str) -> dict:
    record = load(task_id, user_id=user_id)
    text = str(instruction or '').strip()
    if not text:
        raise ValueError('请补充查询要求')
    record['conditions'] = (record.get('conditions', []) + [text[:500]])[-12:]
    _write(record)
    return record


@_synchronized
def set_query(task_id: str, *, user_id: int, query: dict) -> dict:
    """把翻译好的结构化查询条件写进任务（服务端据此代查学校接口）。"""
    record = load(task_id, user_id=user_id)
    record['query'] = query if isinstance(query, dict) else {}
    _write(record)
    return record


@_synchronized
def save_result(task_id: str, *, user_id: int, date: str, units: list, summary: dict, query: dict | None = None) -> dict:
    """学校查询成功后回传的结构化结果（不含任何凭据）。"""
    record = load(task_id, user_id=user_id)
    if query and query != record.get('query'):
        raise ValueError('查询条件已更新，请重新查询')
    record['result'] = {
        'date': str(date or '')[:10],
        'units': [str(u) for u in (units or [])][:12],
        'query': query or {},
        'summary': summary if isinstance(summary, dict) else {},
        'saved_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    record['status'] = 'completed'
    record['detail'] = '已查到 %d 间空闲教室' % int((summary or {}).get('total', 0))
    record['updated_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    _write(record)
    return record


def public(record: dict) -> dict:
    data = {"task_id": record["task_id"], "service": record["service"],
            "conversation_id": record['conversation_id'],
            "conditions": record.get("conditions", []), "status": record["status"],
            "status_text": STATUSES.get(record["status"], record["status"]),
            "detail": record.get("detail", "")}
    if record.get('query'):
        data['query'] = record['query']
    if record.get('result'):
        data['result'] = record['result']
    return data


def latest(*, user_id: int, conversation_id: int) -> dict | None:
    with _lock:
        if not _index_ready:
            _build_index()
        tasks = _index.get((int(user_id), int(conversation_id))) or {}
        return max(tasks.values(), key=lambda item: item['created_at']) if tasks else None
