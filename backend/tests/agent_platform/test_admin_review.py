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
    from sqlalchemy.pool import StaticPool
    from database import db as dbmod
    import database.curriculum_models  # noqa: F401 — 先注册表再 create_all

    # ★ StaticPool：内存库全测试共享同一连接（TestClient 请求会重新 checkout，
    #   默认池每个新连接都是一个空库——test_runtime_multiturn_context 同款写法）
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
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


# ---------------------------------------------------------------- Task 3
def _kind_set(text):
    from documents.review import chunk_signals as CS
    return {it["kind"] for it in CS.scan_document_text(text)}


def test_chunk_signal_mid_sentence_cut():
    text = "第一条　学生应当遵守考试纪律。" + "长句内容。" * 40 + "重修手续按学校有关规"
    assert "mid_sentence_cut" in _kind_set(text)


def test_chunk_signal_fragment_block():
    # 全文只有一行且 < 80 字：真实切块下唯一单元即碎片
    assert "fragment_block" in _kind_set("校长办公会审议通过。")


def test_chunk_signal_table_orphan():
    row = "| 课程代码 | 课程名称 | 学分 |\n|---|---|---|\n"
    body = "前言。" * 120
    # 孤表行：无表头分隔行的一行表格出现在块尾
    text = row + body + "\n| 030246 | 软件安全 | 2 |"
    assert "table_orphan" in _kind_set(text)


def test_chunk_signal_article_gap():
    text = "第五条　按时参加考试。" * 60 + "\n\n第七条　成绩按时公布。" * 40
    assert "article_gap" in _kind_set(text)


def test_chunk_signal_page_residue():
    text = "第一条　所有学生必须遵守。" * 80 + "\n\n— 3 —\n\n" + "第二条　成绩公布。" * 60
    assert "page_residue" in _kind_set(text)


def test_chunk_signal_near_duplicate():
    # build_chunks 结构优先、不硬切大段，near_duplicate 实际是哨兵信号：
    # 在单元级测试（两块内容几乎相同 → 命中；两块正常内容 → 不误报）
    from documents.review.chunk_signals import near_duplicate
    para = "学校对学生的奖励与处分依照规定执行并公示。" * 20
    assert near_duplicate([(para, ()), (para, ())]) is not None
    clean = ["第一条　内容甲关于奖励的执行标准与公示程序。" * 30, "第二条　内容乙关于处分的申诉。" * 30]
    assert near_duplicate([(clean[0], ()), (clean[1], ())]) is None


def test_chunk_signal_char_anomaly():
    text = "第一条　成绩以\ufffd公布为准。" * 90
    assert "char_anomaly" in _kind_set(text)


def test_chunk_signals_clean_text_no_false_positive():
    text = "".join(
        f"第{n}条　学校按照有关规定对学生的课程成绩进行评定、记载与公布，"
        f"学生对自己的成绩有异议的，可以在成绩公布后规定期限内申请核查。\n"
        for n in ("一", "二", "三", "四", "五"))
    assert _kind_set(text) == set()


# ---------------------------------------------------------------- Task 4/5/6
@pytest.fixture()
def review_client(review_db):
    """TestClient + 依赖覆盖（require_admin / get_db），仿 test_unified_api 既有写法。"""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database import db as dbmod
    from security import auth
    from routers import admin_review

    app = FastAPI()
    app.include_router(admin_review.router)  # 测试内无 prefix，直接打 /overview 等相对路径
    app.dependency_overrides[auth.require_admin] = lambda: dbmod.User(id=1)
    app.dependency_overrides[admin_review.get_db] = lambda: review_db
    with TestClient(app) as client:
        yield client


def test_overview_counts_pending_by_plan(review_db, review_client):
    from database.curriculum_models import CurriculumStatistic
    db, plan = review_db, None
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000001", name="空学分课", credits=None)
    db.add(CurriculumStatistic(plan_id=plan.id, category_path=["实践教学"]))
    db.commit()
    resp = review_client.get("/overview")
    assert resp.status_code == 200
    rows = [r for r in resp.json()["plans"] if r["plan_id"] == plan.id]
    assert rows and rows[0]["pending"] == 2
    assert rows[0]["major_name"] == "软件工程"


def test_queue_filters_by_kind_and_limit(review_db, review_client):
    db = review_db
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000001", name="空学分课", credits=None)
    _mk_course(db, plan, code="000002", name="零学分课", credits=0)
    db.commit()
    resp = review_client.get("/queue", params={"scope": "plan", "plan_id": plan.id,
                                               "kind": "course_zero_credit"})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert {it["kind"] for it in items} == {"course_zero_credit"}

    resp = review_client.get("/queue", params={"scope": "plan", "plan_id": plan.id,
                                               "limit": 1})
    assert len(resp.json()["items"]) == 1

    resp = review_client.get("/queue", params={"scope": "plan", "plan_id": plan.id,
                                               "limit": 999})
    assert resp.status_code == 422


def test_corpus_queue_scans_document_content(review_db, review_client):
    from database.db import Document
    db = review_db
    text = "第一条　学生应当遵守考试纪律。" + "长句内容。" * 40 + "重修手续按学校有关规"
    db.add(Document(id=7, title="考试管理规定", source_type="md",
                    category="规章制度", content=text))
    db.commit()
    resp = review_client.get("/queue", params={"scope": "corpus", "document_id": 7})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert items and all(it["scope"] == "corpus" for it in items)
    assert "mid_sentence_cut" in {it["kind"] for it in items}


def test_corpus_report_aggregates_signals(review_db, review_client):
    from database.db import Document
    db = review_db
    text = "第一条　学生应当遵守考试纪律。" + "长句内容。" * 40 + "重修手续按学校有关规"
    db.add(Document(id=8, title="考试管理规定", source_type="md",
                    category="规章制度", content=text))
    db.commit()
    resp = review_client.get("/corpus/8/report")
    assert resp.status_code == 200
    body = resp.json()
    assert body["signals"]["mid_sentence_cut"] >= 1
    assert body["chunk_count"] >= 1
    assert body["length_stats"]["max"] >= body["length_stats"]["min"]

