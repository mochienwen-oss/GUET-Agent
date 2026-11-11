# -*- coding: utf-8 -*-
"""数据审核工作台：信号口径、裁决写回契约、端点行为。

全部离线（sqlite 内存库 + 假数据），不调模型、不连 Qdrant/pgvector。
"""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

from documents.review import rulings_store as RS  # noqa: E402

SAMPLE_CHUNK_DECISION = {
    "document_id": 12,
    "title": "考试管理规定",
    "source_sha256": "a" * 64,
    "chunk_sha256": "b" * 64,
    "chunk_index": 17,
    "action": "reject",
    "reason": "页眉残留",
    "reviewed_by": "human:admin:1",
    "decision_date": "2026-11-11",
}


# ---------------------------------------------------------------- Task 1
def test_append_decision_roundtrip(tmp_path):
    p = tmp_path / "chunk.json"
    p.write_text(json.dumps({"version": "chunk-rulings/1", "decisions": []}),
                 encoding="utf-8")
    out = RS.append_decision(p, SAMPLE_CHUNK_DECISION, list_key="decisions",
                             version="chunk-rulings/1",
                             require_fields=RS.CHUNK_FIELDS)
    assert out["decisions"][-1]["action"] == "reject"
    # 落盘内容与返回一致（原子替换成功）
    assert json.loads(p.read_text(encoding="utf-8"))["decisions"][-1] == SAMPLE_CHUNK_DECISION
    # 无临时文件残留
    assert list(tmp_path.glob("*.tmp*")) == []


def test_append_rejects_wrong_version_and_missing_fields(tmp_path):
    p = tmp_path / "chunk.json"
    p.write_text(json.dumps({"version": "other/9", "decisions": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="version"):
        RS.append_decision(p, SAMPLE_CHUNK_DECISION, list_key="decisions",
                           version="chunk-rulings/1", require_fields=RS.CHUNK_FIELDS)

    p.write_text(json.dumps({"version": "chunk-rulings/1", "decisions": []}), encoding="utf-8")
    bad = dict(SAMPLE_CHUNK_DECISION)
    bad.pop("chunk_sha256")
    with pytest.raises(ValueError, match="chunk_sha256"):
        RS.append_decision(p, bad, list_key="decisions",
                           version="chunk-rulings/1", require_fields=RS.CHUNK_FIELDS)
    # 失败不落盘
    assert json.loads(p.read_text(encoding="utf-8"))["decisions"] == []


def test_chunk_rulings_artifact_exists():
    """人核产物首版空结构必须随仓库提供（消费方依赖固定形状）。"""
    data = json.loads(RS.CHUNK_RULINGS_PATH.read_text(encoding="utf-8"))
    assert data["version"] == "chunk-rulings/1"
    assert isinstance(data["decisions"], list)
