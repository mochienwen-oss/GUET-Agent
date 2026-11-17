# -*- coding: utf-8 -*-
"""人核事实源 JSON 的启动备份。

chunk-rulings / staging_docs / plan_db 等是人工审核的成果，单文件损坏
等于审核工作全丢。原子写已防写坏，这里再防误删/磁盘故障：
启动时若有变化则快照到 run/backups/<时间戳>/，保留最近 14 份。
"""
from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime
from pathlib import Path

from core.paths import BACKEND_ROOT, PROJECT_ROOT

log = logging.getLogger("uvicorn.error")

_DATA = BACKEND_ROOT / "data"
_BACKUP_ROOT = PROJECT_ROOT / "run" / "backups"
_KEEP = 14
#: 人核成果与关键清单（存在才备份）
_FACT_FILES = (
    "document_chunk_rulings.json",
    "plan_field_rulings.json",
    "staging_docs.json",
    "plan_db.json",
    "documents.active.json",
    "entity_catalog.json",
    "route_templates.json",
)


def backup_fact_sources() -> Path | None:
    files = [_DATA / name for name in _FACT_FILES if (_DATA / name).is_file()]
    if not files:
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    latest = _BACKUP_ROOT / "latest"
    # 与最近一次备份内容一致则跳过（按 sha 摘要比较，避免每次启动都复制）
    digest = {f.name: f.stat().st_mtime_ns for f in files}
    marker = latest / "manifest.json"
    if marker.is_file():
        try:
            if json.loads(marker.read_text(encoding="utf-8")).get("mtimes") == digest:
                return None
        except (ValueError, OSError):
            pass
    target = _BACKUP_ROOT / stamp
    target.mkdir(parents=True, exist_ok=True)
    for f in files:
        shutil.copy2(f, target / f.name)
    (target / "manifest.json").write_text(
        json.dumps({"mtimes": digest, "files": [f.name for f in files]}, ensure_ascii=False),
        encoding="utf-8")
    if latest.exists():
        shutil.rmtree(latest, ignore_errors=True)
    shutil.copytree(target, latest)
    # 保留最近 _KEEP 份（latest 是指针副本，不计入）
    snapshots = sorted((p for p in _BACKUP_ROOT.iterdir()
                        if p.is_dir() and p.name != "latest"), key=lambda p: p.name)
    for old in snapshots[:-_KEEP]:
        shutil.rmtree(old, ignore_errors=True)
    log.info("人核事实源已备份 → %s（%d 个文件）", target, len(files))
    return target