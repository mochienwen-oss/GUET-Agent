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


# ---------------------------------------------------------------- Task 2
@pytest.fixture()
def review_db():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from database import db as dbmod
    import database.curriculum_models  # noqa: F401 — 先注册表再 create_all

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    dbmod.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    try:
        yield Session()
    finally:
        engine.dispose()


def _mk_plan(db, **kw):
    from database.curriculum_models import CurriculumPlan
    plan = CurriculumPlan(document_id=kw.pop("document_id", 1),
                          version_id=kw.pop("version_id", "v" * 8),
                          major_name=kw.pop("major_name", "软件工程"),
                          admission_year=kw.pop("admission_year", 2025),
                          plan_version=kw.pop("plan_version", "p1"), **kw)
    db.add(plan)
    db.flush()
    return plan


def _mk_course(db, plan, *, code, name, credits=None, status="pending"):
    from database.curriculum_models import PlanCourse
    row = PlanCourse(plan_id=plan.id, course_code=code, course_name=name,
                     credits=credits, raw_cells=[code, name],
                     table_id="T1", row_id=f"r{code}", source_page=3,
                     review_status=status)
    db.add(row)
    db.flush()
    return row


def test_scan_plan_hits_all_six_kinds(review_db):
    from database.curriculum_models import (CourseTerm, CurriculumModule,
                                            CurriculumRule, CurriculumStatistic)
    from documents.review import plan_signals as PS

    db = review_db
    plan = _mk_plan(db)

    _mk_course(db, plan, code="000001", name="空学分课", credits=None)      # null
    _mk_course(db, plan, code="000002", name="零学分课", credits=0)         # zero
    _mk_course(db, plan, code="000003", name="正常课", credits=2)           # 无学期 → term_missing

    db.add(CurriculumModule(plan_id=plan.id, name="待定模块", inheritance="unresolved"))
    db.add(CurriculumRule(plan_id=plan.id, rule_id=f"rule-{plan.id}-1",
                          document_id=plan.document_id, version_id=plan.version_id,
                          rule_type="cet4_course_recognition", raw_text="CET-4 说明"))
    db.add(CurriculumStatistic(plan_id=plan.id, category_path=["实践教学"]))
    db.flush()

    items = PS.scan_plan(db, plan.id)
    kinds = {it["kind"] for it in items}
    assert kinds == {"course_null_credit", "course_zero_credit", "term_missing",
                     "module_placeholder", "rule_pending", "stat_pending"}
    assert all(it["scope"] == "plan" and it["plan_id"] == plan.id for it in items)
    assert all(it["source_sha256"] == "v" * 8 for it in items)
    # human_reason 必须是含具体数值的中文整句，不是字段名罗列
    null_item = next(it for it in items if it["kind"] == "course_null_credit")
    assert "空学分课" in null_item["human_reason"]


def test_scan_plan_clean_plan_returns_empty(review_db):
    from database.curriculum_models import CourseTerm
    from documents.review import plan_signals as PS

    db = review_db
    plan = _mk_plan(db)
    course = _mk_course(db, plan, code="000009", name="已核课", credits=3,
                        status="verified")
    db.add(CourseTerm(plan_course_id=course.id, raw_text="第1学期",
                      term_number=1, term_type="regular"))
    db.flush()
    assert PS.scan_plan(db, plan.id) == []
