# -*- coding: utf-8 -*-
"""入库前预备区的文件清单持久化（轻量 JSON，不建表）。

解析结果（markdown）随文件登记落盘：切换页签、刷新、换设备都不丢。
块级裁决本身在 chunk-rulings（按块 sha），这里只存文件身份与原文，
裁决计数在读取时按 sha 现场汇总，两份数据永不漂移。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from uuid import uuid4

from core.paths import BACKEND_ROOT

PATH = BACKEND_ROOT / "data" / "staging_docs.json"
_lock = RLock()


def _load() -> list[dict]:
    if not PATH.exists():
        return []
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    docs = data.get("docs") if isinstance(data, dict) else None
    return docs if isinstance(docs, list) else []


def _save(docs: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_name("%s.%s.tmp" % (PATH.stem, uuid4().hex[:8]))
    tmp.write_text(json.dumps({"version": "staging-docs/1", "docs": docs},
                              ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, PATH)


def list_docs() -> list[dict]:
    with _lock:
        return _load()


def get(key: str) -> dict | None:
    with _lock:
        return next((d for d in _load() if d["key"] == key), None)


def register(doc: dict) -> tuple[dict, bool]:
    """按 asset_id（优先）或 标题+文件名 去重；重复登记刷新原文与元数据。

    返回 (记录, 是否新建)。新建 = 一次新的导入：调用方据此清除该文件的
    历史裁决，让块状态从零开始（删源文件重导不再继承旧剔除）。
    """
    with _lock:
        docs = _load()
        key = None
        for d in docs:
            if doc.get("asset_id") and d.get("asset_id") == doc["asset_id"]:
                key = d["key"]
                break
            if (d.get("title") == doc.get("title")
                    and d.get("source_filename") == doc.get("source_filename")):
                key = d["key"]
                break
        created = key is None
        old = next((d for d in docs if d["key"] == key), None) if key else None
        record = {
            "key": key or uuid4().hex[:12],
            "title": str(doc.get("title") or ""),
            "markdown": str(doc.get("markdown") or ""),
            "category": str(doc.get("category") or ""),
            "source_type": str(doc.get("source_type") or "md"),
            "source_filename": str(doc.get("source_filename") or ""),
            "asset_id": doc.get("asset_id"),
            "parse_issues": doc.get("parse_issues"),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "ingested": False,
            # 人工编辑：块 sha → 编辑后文本；入库时替代原文（身份仍用原 sha）
            "overrides": (old or {}).get("overrides", {}) if not created else {},
        }
        docs = [d for d in docs if d["key"] != record["key"]]
        docs.append(record)
        _save(docs)
        return record, created


def set_override(key: str, chunk_sha256: str, text: str) -> bool:
    with _lock:
        docs = _load()
        doc = next((d for d in docs if d["key"] == key), None)
        if doc is None:
            return False
        doc.setdefault("overrides", {})[chunk_sha256] = text
        _save(docs)
        return True


def clear_override(key: str, chunk_sha256: str) -> bool:
    with _lock:
        docs = _load()
        doc = next((d for d in docs if d["key"] == key), None)
        if doc is None or chunk_sha256 not in doc.get("overrides", {}):
            return False
        del doc["overrides"][chunk_sha256]
        _save(docs)
        return True


def remove(key: str) -> bool:
    with _lock:
        docs = _load()
        left = [d for d in docs if d["key"] != key]
        if len(left) == len(docs):
            return False
        _save(left)
        return True


def mark_ingested(*, asset_id: str | None = None, title: str = "") -> None:
    with _lock:
        docs = _load()
        changed = False
        for d in docs:
            if (asset_id and d.get("asset_id") == asset_id) or (title and d.get("title") == title):
                d["ingested"] = True
                changed = True
        if changed:
            _save(docs)