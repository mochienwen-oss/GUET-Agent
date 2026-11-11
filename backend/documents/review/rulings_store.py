# -*- coding: utf-8 -*-
"""人核裁决 JSON 的读写层。

三个既有事实源（document_rulings / plan_field_rulings）与本次新增的
document_chunk_rulings 都走同一套读-改-写：**先落 JSON 后落 DB** 是
decide 的硬顺序，所以这里的写必须原子——写同目录临时文件再
`os.replace`（Windows 上也是原子的），任何一步失败都不碰原文件。

★ 不提供任何"跳过校验/强制覆盖"参数：version 不符、必填字段缺失一律拒绝。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

BACKEND_DATA = Path(__file__).resolve().parents[2] / "data"

RULINGS_PATH = BACKEND_DATA / "document_rulings.json"
FIELD_RULINGS_PATH = BACKEND_DATA / "plan_field_rulings.json"
CHUNK_RULINGS_PATH = BACKEND_DATA / "document_chunk_rulings.json"

CHUNK_VERSION = "chunk-rulings/1"
#: document_chunk_rulings.decisions 行的固定字段（写入口逐个校验）
CHUNK_FIELDS = ("document_id", "title", "source_sha256", "chunk_sha256",
                "chunk_index", "action", "reason", "reviewed_by", "decision_date")


def append_decision(path: Path, decision: dict, *, list_key: str, version: str,
                    require_fields: tuple[str, ...]) -> dict:
    """向裁决 JSON 追加一条人核记录（读-校验-追加-原子替换）。

    失败（version 不符 / 缺字段 / 磁盘错误）抛 ValueError 或 OSError，
    原文件保证不被破坏。
    """
    path = Path(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != version:
        raise ValueError(f"裁决文件 version 不符：期望 {version}，实际 {data.get('version')!r}")

    missing = [key for key in require_fields if key not in decision]
    if missing:
        raise ValueError("裁决记录缺必填字段：" + "、".join(missing))

    rows = data.setdefault(list_key, [])
    rows.append(decision)

    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return data


def chunk_rejects() -> dict[str, dict]:
    """chunk_sha256 → 已剔除裁决行。供建库侧过滤与索引清理消费。"""
    if not CHUNK_RULINGS_PATH.exists():
        return {}
    data = json.loads(CHUNK_RULINGS_PATH.read_text(encoding="utf-8"))
    if data.get("version") != CHUNK_VERSION:
        raise ValueError(f"chunk-rulings version 不符：{data.get('version')!r}")
    return {row["chunk_sha256"]: row
            for row in data.get("decisions", []) if row.get("action") == "reject"}


def chunk_decisions() -> dict[str, dict]:
    """chunk_sha256 → 裁决行（verify 与 reject 全量）。审核队列用它过滤已裁决块。"""
    if not CHUNK_RULINGS_PATH.exists():
        return {}
    data = json.loads(CHUNK_RULINGS_PATH.read_text(encoding="utf-8"))
    if data.get("version") != CHUNK_VERSION:
        raise ValueError(f"chunk-rulings version 不符：{data.get('version')!r}")
    return {row["chunk_sha256"]: row for row in data.get("decisions", [])
            if row.get("action") in ("verify", "reject")}
