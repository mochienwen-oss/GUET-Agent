# -*- coding: utf-8 -*-
"""数据审核工作台：信号口径、裁决写回契约、端点行为。

全部离线（sqlite 内存库 + 假数据），不调模型、不连 Qdrant/pgvector。
"""
import hashlib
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

    def _get_db():
        # 仿真实 get_db：请求结束回滚未提交事务（decide 抛 503 时 DB 状态干净）
        try:
            yield review_db
        finally:
            review_db.rollback()
    app.dependency_overrides[admin_review.get_db] = _get_db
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



# ---------------------------------------------------------------- Task 5 decide
import json as _json  # noqa: E402

from documents.review import plan_signals as PS  # noqa: E402
from documents.review import chunk_signals as CS  # noqa: E402


def _tmp_rulings(tmp_path, monkeypatch):
    """把三个裁决 JSON 重定向到临时目录，返回各路径。"""
    r, f, c = tmp_path / "document_rulings.json", tmp_path / "plan_field_rulings.json", tmp_path / "document_chunk_rulings.json"
    r.write_text(_json.dumps({"version": "document-rulings/1", "decisions": []}), encoding="utf-8")
    f.write_text(_json.dumps({"version": "plan-field-rulings/1", "corrections": []}), encoding="utf-8")
    c.write_text(_json.dumps({"version": "chunk-rulings/1", "decisions": []}), encoding="utf-8")
    monkeypatch.setattr(RS, "RULINGS_PATH", r)
    monkeypatch.setattr(RS, "FIELD_RULINGS_PATH", f)
    monkeypatch.setattr(RS, "CHUNK_RULINGS_PATH", c)
    return r, f, c


def _plan_item(db, plan, *, kind="course_null_credit"):
    return PS.scan_plan(db, plan.id)[0] if kind != "course_zero_credit" else \
        [it for it in PS.scan_plan(db, plan.id) if it["kind"] == kind][0]


def test_decide_verify_only_touches_db(review_db, review_client, tmp_path, monkeypatch):
    r, f, c = _tmp_rulings(tmp_path, monkeypatch)
    db = review_db
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000009", name="已核课", credits=3)
    db.commit()
    item = _plan_item(db, plan, kind="term_missing")
    resp = review_client.post("/decide", json={"scope": "plan", "action": "verify",
                                               "items": [item], "reason": "对照原文一致"})
    assert resp.status_code == 200
    from database.curriculum_models import PlanCourse
    row = db.get(PlanCourse, item["pk"])
    assert row.review_status == "verified"
    assert _json.loads(r.read_text(encoding="utf-8"))["decisions"] == []
    assert _json.loads(f.read_text(encoding="utf-8"))["corrections"] == []


def test_decide_correct_course_writes_field_ruling(review_db, review_client, tmp_path, monkeypatch):
    r, f, c = _tmp_rulings(tmp_path, monkeypatch)
    db = review_db
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000001", name="空学分课", credits=None)
    db.commit()
    item = _plan_item(db, plan, kind="course_null_credit")
    resp = review_client.post("/decide", json={
        "scope": "plan", "action": "correct", "items": [item],
        "field": "credits", "value": 2, "reason": "原文第二行为 2 学分"})
    assert resp.status_code == 200
    from database.curriculum_models import PlanCourse
    row = db.get(PlanCourse, item["pk"])
    assert float(row.credits) == 2 and row.review_status == "corrected"
    corr = _json.loads(f.read_text(encoding="utf-8"))["corrections"][-1]
    assert corr["field"] == "credits" and corr["value"] == 2
    for key in ("file", "source_md_sha256", "course_code", "course_name",
                "source_value", "reviewed_by", "decision_date", "reason"):
        assert key in corr


def test_decide_json_failure_leaves_db_untouched(review_db, review_client, tmp_path, monkeypatch):
    r, f, c = _tmp_rulings(tmp_path, monkeypatch)
    db = review_db
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000001", name="空学分课", credits=None)
    db.commit()
    item = _plan_item(db, plan, kind="course_null_credit")

    def boom(*a, **kw):
        raise OSError("disk full")
    monkeypatch.setattr("routers.admin_review.RS.append_decision", boom)
    resp = review_client.post("/decide", json={
        "scope": "plan", "action": "correct", "items": [item],
        "field": "credits", "value": 2, "reason": "x"})
    assert resp.status_code >= 500 or resp.status_code == 503
    from database.curriculum_models import PlanCourse
    row = db.get(PlanCourse, item["pk"])
    assert row.credits is None and row.review_status == "pending"  # ★ DB 未动


def test_decide_rejects_sha_drift(review_db, review_client, tmp_path, monkeypatch):
    _tmp_rulings(tmp_path, monkeypatch)
    db = review_db
    plan = _mk_plan(db, version_id="old" * 8)
    _mk_course(db, plan, code="000001", name="空学分课", credits=None)
    db.commit()
    item = _plan_item(db, plan, kind="course_null_credit")
    item["source_sha256"] = "new" * 8  # 队列项的指纹与库内版本不符
    resp = review_client.post("/decide", json={"scope": "plan", "action": "verify",
                                               "items": [item]})
    assert resp.status_code == 409


def test_decide_batch_requires_same_content_hash(review_db, review_client, tmp_path, monkeypatch):
    _tmp_rulings(tmp_path, monkeypatch)
    db = review_db
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000001", name="空学分课A", credits=None)
    _mk_course(db, plan, code="000002", name="空学分课B", credits=None)
    db.commit()
    items = PS.scan_plan(db, plan.id)
    resp = review_client.post("/decide", json={
        "scope": "plan", "action": "verify", "by_content_hash": True, "items": items})
    assert resp.status_code == 422  # 两行 raw_cells 不同 → 拒绝整批

    resp = review_client.post("/decide", json={
        "scope": "plan", "action": "verify", "by_content_hash": True, "items": items[:1]})
    assert resp.status_code == 200


def test_decide_corpus_reject_writes_chunk_ruling(review_db, review_client, tmp_path, monkeypatch):
    r, f, c = _tmp_rulings(tmp_path, monkeypatch)
    from database.db import Document
    db = review_db
    text = "第一条　学生应当遵守考试纪律。" + "长句内容。" * 40 + "重修手续按学校有关规"
    db.add(Document(id=9, title="考试管理规定", source_type="md",
                    category="规章制度", content=text))
    db.commit()
    item = CS.scan_document_text(text)[0]
    item.update(document_id=9, title="考试管理规定")
    called = {}
    monkeypatch.setattr("routers.admin_review._reindex_document_later",
                        lambda did: called.setdefault("doc", did))
    resp = review_client.post("/decide", json={
        "scope": "corpus", "action": "reject", "items": [item], "reason": "页眉残留"})
    assert resp.status_code == 200
    row = _json.loads(c.read_text(encoding="utf-8"))["decisions"][-1]
    assert row["chunk_sha256"] == item["chunk_sha256"] and row["action"] == "reject"
    assert called.get("doc") == 9


# ---------------------------------------------------------------- Task 6
def test_source_locates_anchor(review_db, review_client):
    from database.db import Document
    db = review_db
    content = "第一章 总则\n\n学校规定如下。\n\n030246　软件安全　2　32　考查　第5学期\n\n第二章 附则"
    plan = _mk_plan(db, document_id=21)
    db.add(Document(id=21, title="培养方案A", source_type="md", content=content))
    db.commit()
    resp = review_client.get("/plan/21/source".replace("21", str(plan.id)),
                             params={"anchor": "030246"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["content"] == content
    assert body["offset"] == content.index("030246")
    assert body["title"] == "培养方案A"


def _make_pdf(tmp_path):
    import fitz
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text((72, 72), "第一章 总则")
    page2 = doc.new_page()
    page2.insert_text((72, 100), "030246  软件安全  2  32")
    path = tmp_path / "plan.pdf"
    doc.save(str(path))
    doc.close()
    return path


def test_page_image_renders_and_locates_bbox(review_db, review_client, tmp_path):
    from database.db import Document
    pdf = _make_pdf(tmp_path)
    db = review_db
    plan = _mk_plan(db, document_id=22)
    db.add(Document(id=22, title="培养方案B", source_type="pdf", content="转写文本",
                    source_metadata={"pdf_path": str(pdf)}))
    db.commit()
    resp = review_client.get(f"/plan/{plan.id}/page-image", params={"page": 2})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content[:4] == b"\x89PNG"

    resp = review_client.get(f"/plan/{plan.id}/page-image", params={"page": 2,
                                                                    "code": "030246"})
    assert resp.status_code == 200
    bbox = resp.json()["bbox"]
    assert bbox and bbox[2] > bbox[0] and bbox[3] > bbox[1]  # x1>x0, y1>y0


def test_page_image_404_without_pdf(review_db, review_client):
    from database.db import Document
    db = review_db
    plan = _mk_plan(db, document_id=23)
    db.add(Document(id=23, title="培养方案C", source_type="md", content="x"))
    db.commit()
    resp = review_client.get(f"/plan/{plan.id}/page-image", params={"page": 1})
    assert resp.status_code == 404
    assert "PDF" in resp.json()["detail"]


# ---------------------------------------------------------------- Task 7
def test_filter_rejected_units(tmp_path, monkeypatch):
    from documents.review import chunk_signals as CS
    from documents.review import rulings_store as RS

    units = [("甲块" * 30, ()), ("乙块" * 30, ()), ("丙块" * 30, ())]
    bad_sha = hashlib.sha256(("乙块" * 30).encode()).hexdigest()
    ruling = {"document_id": 1, "title": "t", "source_sha256": "a" * 64,
              "chunk_sha256": bad_sha, "chunk_index": 1, "action": "reject",
              "reason": "页眉", "reviewed_by": "human:admin:1",
              "decision_date": "2026-11-11"}
    p = tmp_path / "chunk.json"
    p.write_text(_json.dumps({"version": "chunk-rulings/1", "decisions": [ruling]}),
                 encoding="utf-8")
    monkeypatch.setattr(RS, "CHUNK_RULINGS_PATH", p)
    keep, excluded = CS.filter_rejected_units(units, RS.chunk_rejects())
    assert [u[0] for u in keep] == ["甲块" * 30, "丙块" * 30]
    assert len(excluded) == 1 and excluded[0][0] == "乙块" * 30


# ---------------------------------------------------------------- ocr_unverified
def test_chunk_signal_ocr_unverified_flagged_blocks_enter_queue():
    """铁律 §0.2：预处理打标的未核验块必须进审核队列（闭环缺口修复）。"""
    marked = ("<!-- page 1 kind=scan unverified -->\n"
              + "第一条　学生考试成绩按百分制评定。" * 40)
    kinds = _kind_set(marked)
    assert "ocr_unverified" in kinds

    # 人工核验后（verified= 指纹匹配）→ 不再进队列
    import sys as _sys
    from documents.catalog import document_chunks as DC
    from documents.review import chunk_signals as CS
    text = "第一条　学生考试成绩按百分制评定。" * 40
    fp = DC._page_fingerprint(text)
    verified = f"<!-- page 1 kind=scan verified={fp} -->\n" + text
    units = CS._split_units(verified)
    assert all("ocr_unverified" != it["kind"] for it in CS.scan_document_text(verified))


def test_filter_rejected_reports_unmatched(tmp_path, monkeypatch):
    """chunk-rulings 里的 sha 在语料中找不到时必须可见（重传后指纹漂移）。"""
    from documents.review import rulings_store as RS
    ruling = {"document_id": 1, "title": "t", "source_sha256": "a" * 64,
              "chunk_sha256": "e" * 64, "chunk_index": 0, "action": "reject",
              "reason": "x", "reviewed_by": "human:admin:1", "decision_date": "2026-11-11"}
    p = tmp_path / "chunk.json"
    p.write_text(_json.dumps({"version": "chunk-rulings/1", "decisions": [ruling]}),
                 encoding="utf-8")
    monkeypatch.setattr(RS, "CHUNK_RULINGS_PATH", p)
    units = [("只有这一块" * 40, ())]
    keep, excluded, unmatched = CS.filter_rejected_units(
        units, RS.chunk_rejects(), with_unmatched=True)
    assert len(keep) == 1 and not excluded
    assert unmatched == ["e" * 64]


# ---------------------------------------------------------------- 闭环 e2e
def test_full_loop_entry_preprocess_review_build_filter(
        review_db, review_client, tmp_path, monkeypatch):
    """闭环全流程：数据入口 → 预处理 → 审核入口 → 裁决 → 建库过滤。

    ① 入口   POST /admin/documents/parse（真实 md 上传解析）
             POST /admin/documents（入库；向量化打桩——它不属于审核闭环前半段）
    ② 预处理 build_chunks 产块 + review_flags 打标（OCR 未核验页）
    ③ 审核入口 GET /admin/review/queue 扫出信号（含 ocr_unverified）
    ④ 裁决   POST /admin/review/decide reject → chunk-rulings 落盘
    ⑤ 建库   filter_rejected_units 剔除该块 + unmatched 可见
    """
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from database import db as dbmod
    from database.db import Document
    from security import auth
    from routers import admin as admin_router
    from routers import admin_review

    r_path, f_path, c_path = _tmp_rulings(tmp_path, monkeypatch)

    app = FastAPI()
    app.include_router(admin_router.router, prefix="/api/admin")
    app.include_router(admin_review.router, prefix="/api/admin/review")
    app.dependency_overrides[auth.require_admin] = lambda: dbmod.User(id=1)

    def _get_db():
        try:
            yield review_db
        finally:
            review_db.rollback()
    app.dependency_overrides[admin_router.get_db] = _get_db
    app.dependency_overrides[admin_review.get_db] = _get_db

    client = TestClient(app)

    # —— 数据入口：构造含「OCR 扫描页标记 + 句中截断」的规章 md
    good = "".join(
        f"第{n}条　学校按照有关规定对学生的课程成绩进行评定、记载与公布，"
        f"学生对自己的成绩有异议的，可以在成绩公布后规定期限内申请核查。\n"
        for n in ("一", "二", "三", "四", "五"))
    body = ("# 考试管理规定\n\n" + good
            + "\n<!-- page 2 kind=scan unverified -->\n\n"
            + "第六条　缓考手续应当在考试前办理完毕，因急病等特殊原因未能及时办理的，"
              "应当在开学后两周内补办，重修手续按学校有关规")
    files = {"file": ("考试管理规定.md", body.encode("utf-8"), "text/markdown")}

    parsed = client.post("/api/admin/documents/parse", files=files)
    assert parsed.status_code == 200, parsed.text
    markdown = parsed.json()["markdown"]
    # 预处理①：parse 层不吞页标记（核验状态必须保留到切块）
    assert "kind=scan unverified" in markdown

    # 入库 = create 的同一质量门（quality_reasons + build_chunks）+ 落库。
    # create 的向量化租约段（prepare_add_document → SessionLocal/写生产库）不属于
    # 审核闭环前半段，此处按其语义在内存库等价落库。
    from documents.ingest import mdify
    from documents.catalog.document_chunks import build_chunks
    reasons = mdify.quality_reasons(markdown)
    assert not reasons, reasons
    units = build_chunks(markdown, "规章制度")
    assert units, "质量门通过但切块为空"

    doc = Document(title="考试管理规定", source_type="md",
                   category="规章制度", content=markdown, status="ready")
    review_db.add(doc)
    review_db.commit()
    review_db.refresh(doc)
    assert doc.content == markdown

    # —— 人工审核入口：队列扫出信号
    queue = client.get("/api/admin/review/queue",
                       params={"scope": "corpus", "document_id": doc.id})
    assert queue.status_code == 200, queue.text
    items = queue.json()["items"]
    kinds = {it["kind"] for it in items}
    # 预处理②+③：OCR 未核验块进队列（铁律 §0.2）+ 句中截断命中
    assert "ocr_unverified" in kinds
    assert "mid_sentence_cut" in kinds

    # —— 裁决：剔除 OCR 未核验块
    target = next(it for it in items if it["kind"] == "ocr_unverified")
    decided = client.post("/api/admin/review/decide", json={
        "scope": "corpus", "action": "reject", "items": [target], "reason": "扫描页待核验"})
    assert decided.status_code == 200, decided.text

    # ⑤ JSON 落盘
    rulings = _json.loads(c_path.read_text(encoding="utf-8"))
    assert rulings["decisions"][-1]["chunk_sha256"] == target["chunk_sha256"]

    # ⑤ 建库过滤：同一 sha 的单元被剔除；裁决无漂移（unmatched 为空）
    from documents.review import chunk_signals as CS
    units = CS.document_units(doc.content)
    keep, excluded, unmatched = CS.filter_rejected_units(
        units, RS.chunk_rejects(), text_of=lambda u: u[0], with_unmatched=True)
    # 文档切 2 块：剔除裁决的未核验块，保留核验状态干净的第一块；无指纹漂移
    assert len(excluded) == 1 and len(keep) == 1 and not unmatched
    assert excluded[0][0] == target["chunk_text"]
    assert target["chunk_text"] not in keep[0][0]


# ---------------------------------------------------------------- plan 删除
def test_delete_plan_cascades_and_cleans_rule_points(review_db, review_client, tmp_path, monkeypatch):
    db = review_db
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000001", name="空学分课", credits=None)
    from database.curriculum_models import CurriculumRule
    db.add(CurriculumRule(plan_id=plan.id, rule_id=f"rule-{plan.id}-1",
                          document_id=plan.document_id, version_id=plan.version_id,
                          rule_type="cet4_course_recognition", raw_text="x"))
    db.commit()

    removed = {}
    monkeypatch.setattr("routers.admin_review._delete_plan_rule_points",
                        lambda session, pid: removed.setdefault("plan", pid) or 1)
    resp = review_client.delete(f"/plan/{plan.id}")
    assert resp.status_code == 200, resp.text
    assert removed["plan"] == plan.id
    assert db.get(type(plan), plan.id) is None  # plan 行已删（PG 端 FK 级联子表）

    # overview 不再出现该 plan
    resp = review_client.get("/overview")
    assert all(r["plan_id"] != plan.id for r in resp.json()["plans"])


def test_delete_plan_404(review_client):
    assert review_client.delete("/plan/9999").status_code == 404


# ---------------------------------------------------------------- assets（方案 B）
def test_assets_unifies_plan_and_corpus(review_db, review_client, tmp_path, monkeypatch):
    _tmp_rulings(tmp_path, monkeypatch)
    db = review_db
    plan = _mk_plan(db)
    _mk_course(db, plan, code="000001", name="空学分课", credits=None)
    from database.db import Document
    text = "第一条　学生应当遵守考试纪律。" + "长句内容。" * 40 + "重修手续按学校有关规"
    db.add(Document(id=31, title="考试管理规定", source_type="md",
                    category="规章制度", content=text))
    db.commit()
    resp = review_client.get("/assets")
    assert resp.status_code == 200
    rows = resp.json()["assets"]
    plan_row = next(r for r in rows if r["kind"] == "plan")
    corpus_row = next(r for r in rows if r["kind"] == "corpus")
    assert plan_row["id"] == plan.id and plan_row["pending"] >= 1
    assert corpus_row["id"] == 31 and corpus_row["pending"] >= 1
    assert corpus_row["verified"] == 0 and corpus_row["rejected"] == 0


def test_queue_hides_decided_chunks(review_db, review_client, tmp_path, monkeypatch):
    """verify/reject 过的块不再回到队列（否则审核永远做不完）。"""
    r_path, f_path, c_path = _tmp_rulings(tmp_path, monkeypatch)
    from database.db import Document
    db = review_db
    text = "第一条　学生应当遵守考试纪律。" + "长句内容。" * 40 + "重修手续按学校有关规"
    db.add(Document(id=41, title="考试管理规定", source_type="md",
                    category="规章制度", content=text))
    db.commit()
    first = review_client.get("/queue", params={"scope": "corpus", "document_id": 41}).json()["items"]
    assert first
    target = first[0]
    resp = review_client.post("/decide", json={
        "scope": "corpus", "action": "verify", "items": [target]})
    assert resp.status_code == 200
    again = review_client.get("/queue", params={"scope": "corpus", "document_id": 41}).json()["items"]
    assert target["chunk_sha256"] not in {it["chunk_sha256"] for it in again}


# ---------------------------------------------------------------- staging（入库前预备区）
def test_staging_scan_decide_ingest_only_verified(review_db, review_client, tmp_path, monkeypatch):
    """严格模式闭环：扫描（不入库）→ 裁决 → 入库只收 verify 块。"""
    r_path, f_path, c_path = _tmp_rulings(tmp_path, monkeypatch)

    clean = "第一条　学校按照有关规定对学生的课程成绩进行评定、记载与公布，学生对自己的成绩有异议的，可以在成绩公布后规定期限内申请核查。" * 8
    bad = "重修手续按学校有关规"  # 句中截断块
    # build_chunks 按结构单元切分：用 heading 让坏段独立成块
    markdown = "# 考试管理规定\n\n" + clean + "\n\n## 附则\n\n" + bad

    scan = review_client.post("/staging/scan", json={"markdown": markdown, "category": "规章制度"})
    assert scan.status_code == 200, scan.text
    blocks = scan.json()["blocks"]
    assert len(blocks) == 2
    assert blocks[1]["signals"]  # 第二块有信号

    # 裁决：块0 verify、块1 reject（document_id=0——staging 块尚未入库）
    for blk, action in ((blocks[0], "verify"), (blocks[1], "reject")):
        resp = review_client.post("/decide", json={
            "scope": "corpus", "action": action, "document_id": 0, "items": [{
                "scope": "corpus", "kind": "staging", "document_id": 0,
                "chunk_sha256": blk["chunk_sha256"], "chunk_index": blk["chunk_index"],
                "title": "考试管理规定"}]})
        assert resp.status_code == 200, resp.text

    # 入库：只收 verify 块
    ingested = {}
    monkeypatch.setattr("routers.admin_review._ingest_staging",
                        lambda title, task: ingested.setdefault("title", title))
    from agent.tools.search_regulations.scripts.index_ops import indexing as _indexing
    captured = {}
    real_prepare = _indexing.prepare_add_document
    def fake_prepare(title, text, source_type, category, **kw):
        captured["units"] = kw.get("units")
        return real_prepare  # 不会走到这里（_ingest_staging 被打桩）——直接返回占位
    resp = review_client.post("/staging/ingest", json={
        "title": "考试管理规定", "markdown": markdown, "category": "规章制度"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["verified_chunks"] == 1 and body["skipped_chunks"] == 1

    # 全未核时拒绝入库
    resp = review_client.post("/staging/ingest", json={
        "title": "另一份", "markdown": "全新未审文本" * 60, "category": "规章制度"})
    assert resp.status_code == 400
