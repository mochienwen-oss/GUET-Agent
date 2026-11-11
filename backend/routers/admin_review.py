# routers/admin_review.py —— 数据审核工作台（仅管理员）：确定性信号 → 人工裁决
#
# 数据流（spec §3/§4）：
#   GET  /overview      培养方案 + 规章制度的待审统计（左栏徽章）
#   GET  /queue         可疑项流（培养方案 = 行级信号；规章制度 = 切块信号，惰性扫描）
#   POST /decide        裁决：先落人核 JSON（原子替换）→ 再落 DB（失败则 DB 不动）
#   GET  /corpus/{id}/report   文档级切块质量报告
#
# ★ 铁律（spec §0）：信号只报事实；verify/correct/reject 全部由人触发，
#   correct 的新值必须来自请求体，程序不预填不猜测。
import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Integer, func, select, cast as sa_cast
from sqlalchemy.orm import Session

from database.db import Document, get_db
from database.curriculum_models import (CourseTerm, CurriculumModule,
                                        CurriculumRule, CurriculumPlan,
                                        CurriculumStatistic, PlanCourse)
from documents.review import chunk_signals as CS
from documents.review import plan_signals as PS
from documents.review import rulings_store as RS
from security.auth import require_admin

router = APIRouter()
logger = logging.getLogger("uvicorn.error")

#: corpus 信号扫描的内存缓存：key=(document_id, uploaded_at)，扫描本身亚秒级，
#: 但 overview 一次要扫全部分组文档，缓存避免每次打开页面都重切。
_corpus_cache: dict[tuple[int, str], tuple[float, list[dict]]] = {}
_CORPUS_TTL = 300.0

VALID_PLAN_KINDS = set(PS._REASON_TEMPLATES)      # noqa: SLF001 — 同包白名单复用
VALID_CORPUS_KINDS = set(CS.signal_names)
CORPUS_CATEGORY = "规章制度"


# ---------------------------------------------------------------- helpers
def _scan_corpus_document(db: Session, document: Document) -> list[dict]:
    key = (document.id, str(document.uploaded_at))
    hit = _corpus_cache.get(key)
    if hit and time.monotonic() - hit[0] < _CORPUS_TTL:
        return hit[1]
    items = CS.scan_document_text(document.content or "")
    for it in items:
        it["document_id"] = document.id
        it["title"] = document.title
    _corpus_cache[key] = (time.monotonic(), items)
    return items


# ---------------------------------------------------------------- overview
@router.get("/overview")
def overview(user: object = Depends(require_admin), db: Session = Depends(get_db)):
    """左栏列表徽章：培养方案按 plan、规章制度按文档。"""
    # —— 培养方案：聚合各查一次，GROUP BY plan_id（63 份规模毫秒级）
    credit_rows = db.execute(
        select(PlanCourse.plan_id,
               func.sum(sa_cast(PlanCourse.credits.is_(None), Integer)),
               func.sum(sa_cast(PlanCourse.credits == 0, Integer)))
        .group_by(PlanCourse.plan_id)).all()
    module_rows = dict(db.execute(
        select(CurriculumModule.plan_id, func.count())
        .where(CurriculumModule.inheritance == "unresolved")
        .group_by(CurriculumModule.plan_id)).all())
    rule_rows = dict(db.execute(
        select(CurriculumRule.plan_id, func.count())
        .where(CurriculumRule.review_status == "pending")
        .group_by(CurriculumRule.plan_id)).all())
    stat_rows = dict(db.execute(
        select(CurriculumStatistic.plan_id, func.count())
        .where(CurriculumStatistic.review_status == "pending")
        .group_by(CurriculumStatistic.plan_id)).all())

    plans = []
    for plan in db.scalars(select(CurriculumPlan).order_by(CurriculumPlan.id)).all():
        null_credits, zero_credits = 0, 0
        for pid, n_null, n_zero in credit_rows:
            if pid == plan.id:
                null_credits, zero_credits = int(n_null or 0), int(n_zero or 0)
                break
        term_missing = db.scalar(
            select(func.count()).select_from(PlanCourse).where(
                PlanCourse.plan_id == plan.id,
                PlanCourse.credits.is_not(None),
                ~select(CourseTerm.id).where(
                    CourseTerm.plan_course_id == PlanCourse.id).exists()))
        pending = (null_credits + zero_credits + int(module_rows.get(plan.id, 0))
                   + int(rule_rows.get(plan.id, 0)) + int(stat_rows.get(plan.id, 0))
                   + int(term_missing or 0))
        plans.append({"plan_id": plan.id, "document_id": plan.document_id,
                      "major_name": plan.major_name,
                      "admission_year": plan.admission_year, "pending": pending})

    # —— 规章制度：惰性扫描（有 TTL 缓存）
    corpus = []
    docs = db.scalars(select(Document).where(
        Document.category == CORPUS_CATEGORY).order_by(Document.id)).all()
    for document in docs:
        pending = len(_scan_corpus_document(db, document))
        corpus.append({"document_id": document.id, "title": document.title,
                       "pending": pending})
    return {"plans": plans, "corpus": corpus}


# ---------------------------------------------------------------- queue
@router.get("/queue")
def queue(scope: str = Query(...), plan_id: int | None = None,
          document_id: int | None = None,
          kind: str | None = None,
          limit: int = Query(50, ge=1, le=200),
          user: object = Depends(require_admin), db: Session = Depends(get_db)):
    if scope == "plan":
        if plan_id is None:
            raise HTTPException(422, "scope=plan 需要 plan_id")
        items = PS.scan_plan(db, plan_id)
        valid = VALID_PLAN_KINDS
    elif scope == "corpus":
        if document_id is None:
            raise HTTPException(422, "scope=corpus 需要 document_id")
        document = db.get(Document, document_id)
        if document is None:
            raise HTTPException(404, "文档不存在")
        items = _scan_corpus_document(db, document)
        valid = VALID_CORPUS_KINDS
    else:
        raise HTTPException(422, "scope 必须是 plan 或 corpus")

    if kind is not None:
        if kind not in valid:
            raise HTTPException(422, f"未知信号类型：{kind}")
        items = [it for it in items if it["kind"] == kind]
    return {"items": items[:limit]}


# ---------------------------------------------------------------- report
@router.get("/corpus/{document_id}/report")
def corpus_report(document_id: int, user: object = Depends(require_admin),
                  db: Session = Depends(get_db)):
    """文档级切块质量报告：信号计数 + 块长分布 + 已剔除清单。"""
    document = db.get(Document, document_id)
    if document is None:
        raise HTTPException(404, "文档不存在")
    items = _scan_corpus_document(db, document)
    signals: dict[str, int] = {}
    for it in items:
        signals[it["kind"]] = signals.get(it["kind"], 0) + 1
    lengths = sorted(len(text) for text, _ in CS.document_units(document.content or ""))
    rejects = [row for row in RS.chunk_rejects().values()
               if row.get("document_id") == document_id]
    stats = ({"min": lengths[0], "median": lengths[len(lengths) // 2],
              "max": lengths[-1]} if lengths else {})
    return {"chunk_count": len(lengths), "signals": signals,
            "length_stats": stats, "rejected": rejects}
