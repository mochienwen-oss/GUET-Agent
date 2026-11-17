"""Keep the active document identity catalog in step with online uploads."""
import hashlib
import json
import os
from pathlib import Path
from threading import Lock

from core.config import settings
from agent.core.scope import document_scope

_LOCK = Lock()

_ACTIVE_CACHE: tuple[str, int, int, dict] | None = None


def load_active_catalog() -> dict:
    """热路径共享的活动文档目录：按 路径+mtime+大小 失效，文件缺失返回 {}。

    每轮检索会多次读这份 55KB 清单（方案路由/命名文档/引号短语）；
    调用方只读，不得修改返回的 dict。写入仍走 record_document。
    """
    global _ACTIVE_CACHE
    path = Path(settings.active_documents_path)
    try:
        stat = path.stat()
    except OSError:
        return {}
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if _ACTIVE_CACHE is not None and _ACTIVE_CACHE[:3] == key:
        return _ACTIVE_CACHE[3]
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except (ValueError, OSError):
        return {}
    _ACTIVE_CACHE = (*key, data)
    return data


def record_document(document_id, title, content, category, chunks):
    path = Path(settings.active_documents_path)
    if not path.exists():
        return  # Legacy/local deployments without an active migration catalog.
    with _LOCK:
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = {x["document_id"]: x for x in data["documents"]}
        old = entries.get(document_id) or {}
        indexed_sha = hashlib.sha256(content.encode()).hexdigest()
        source_sha = indexed_sha
        same_source = old.get("title") == title and old.get("source_sha256") == source_sha
        scope = document_scope(title, metadata=old.get("scope") if same_source else None)
        entries[document_id] = {"document_id": document_id, "title": title,
                                "source_sha256": source_sha,
                                "indexed_source_sha256": indexed_sha,
                                "category": category, "chunks": chunks, "scope": scope}
        data.update(documents=list(entries.values()), points=sum(x["chunks"] for x in entries.values()))
        stage = path.with_suffix(".staging")
        stage.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(stage, path)


def forget_document(document_id):
    path = Path(settings.active_documents_path)
    if not path.exists():
        return
    with _LOCK:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["documents"] = [x for x in data["documents"] if x["document_id"] != document_id]
        data["points"] = sum(x["chunks"] for x in data["documents"])
        stage = path.with_suffix(".staging")
        stage.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(stage, path)
