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
import hashlib
import logging
import time
from datetime import date as _date
from functools import lru_cache
import json
import os
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import Integer, func, select, text, cast as sa_cast
from sqlalchemy.orm import Session

from database.db import Document, FactCell, User, get_db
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
    items = CS.scan_document_text(document.content or "", document.category or "")
    # ★ 已裁决块（verify=已核放行 / reject=已剔除）不再进队列——否则人核一遍
    #   之后每次刷新都原样回来，审核永远做不完。
    decided = RS.chunk_decisions()
    items = [it for it in items if decided.get(it.get("chunk_sha256"), {}).get("action") is None]
    # 块全文 + heading 上移进队列项（铁律 §0.3：审核卡必须显示原文）
    units = CS.document_units(document.content or "", document.category or "")
    for it in items:
        it["document_id"] = document.id
        it["title"] = document.title
        unit = units[it["chunk_index"]] if it["chunk_index"] < len(units) else ("", (), (), "paragraph", (0, 0))
        it["chunk_text"] = unit[0]
        it["content_type"] = CS.content_type(unit[0], unit[3])
        if unit[1]:
            it["anchor"] = {"heading": " / ".join(unit[1])}
    _corpus_cache[key] = (time.monotonic(), items)
    return items


# ---------------------------------------------------------------- overview
def _overview_data(db: Session) -> dict:
    """培养方案（按 plan）+ 规章制度（按文档）的待审统计。overview 与 /assets 共用。"""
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
    term_missing_rows = dict(db.execute(
        select(PlanCourse.plan_id, func.count())
        .where(PlanCourse.credits.is_not(None),
               ~select(CourseTerm.id).where(
                   CourseTerm.plan_course_id == PlanCourse.id).exists())
        .group_by(PlanCourse.plan_id)).all())

    plans = []
    for plan in db.scalars(select(CurriculumPlan).order_by(CurriculumPlan.id)).all():
        null_credits, zero_credits = 0, 0
        for pid, n_null, n_zero in credit_rows:
            if pid == plan.id:
                null_credits, zero_credits = int(n_null or 0), int(n_zero or 0)
                break
        pending = (null_credits + zero_credits + int(module_rows.get(plan.id, 0))
                   + int(rule_rows.get(plan.id, 0)) + int(stat_rows.get(plan.id, 0))
                   + int(term_missing_rows.get(plan.id, 0)))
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
                       "category": document.category or "", "pending": pending})
    return {"plans": plans, "corpus": corpus}


@router.get("/overview")
def overview(user: object = Depends(require_admin), db: Session = Depends(get_db)):
    """左栏列表徽章：培养方案按 plan、规章制度按文档。"""
    return _overview_data(db)


# ---------------------------------------------------------------- assets
@router.get("/assets")
def assets(user: object = Depends(require_admin), db: Session = Depends(get_db)):
    """★ 统一资产清单（方案 B）：培养方案与规章文档共用一份身份。

    知识库（资产视图）与审核台（工作视图）都从这里取数——
    两边显示、删除、跳转基于同一个 kind/id，不再有「这边删了那边还在」。
    """
    data = _overview_data(db)
    decisions = RS.chunk_decisions()

    # corpus：verify/reject 按 document_id 计数（verify 落 JSON 不落 DB）
    decided_by_doc: dict[int, dict[str, int]] = {}
    for row in decisions.values():
        per = decided_by_doc.setdefault(row.get("document_id") or 0, {"verified": 0, "rejected": 0})
        per["verified" if row["action"] == "verify" else "rejected"] += 1

    rows = []
    for plan in data["plans"]:
        rows.append({
            "kind": "plan", "id": plan["plan_id"], "document_id": plan["document_id"],
            "title": f"{plan['major_name']}（{plan['admission_year']}级）",
            "category": "培养方案", "pending": plan["pending"],
            "verified": None, "rejected": None,
        })
    for document in data["corpus"]:
        per = decided_by_doc.get(document["document_id"], {"verified": 0, "rejected": 0})
        rows.append({
            "kind": "corpus", "id": document["document_id"], "document_id": document["document_id"],
            "title": document["title"], "category": document["category"] or "规章制度",
            "pending": document["pending"],
            "verified": per["verified"], "rejected": per["rejected"],
        })
    return {"assets": rows}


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
        for it in items:
            it["content_type"] = "table"  # 培养方案队列全是结构化表格行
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
    lengths = sorted(len(unit[0]) for unit in
                     CS.document_units(document.content or "", document.category or ""))
    rejects = [row for row in RS.chunk_rejects().values()
               if row.get("document_id") == document_id]
    stats = ({"min": lengths[0], "median": lengths[len(lengths) // 2],
              "max": lengths[-1]} if lengths else {})
    return {"chunk_count": len(lengths), "signals": signals,
            "length_stats": stats, "rejected": rejects}


# ---------------------------------------------------------------- decide
#: plan/correct 允许写入的列白名单（表名 → {字段: 转换器}）——铁律 §0.4，
#: 不在白名单里的字段一律拒绝，杜绝请求体越权写列。
_CORRECTABLE = {
    "plan_courses": {
        "credits": float, "total_hours": float, "theory_hours": float,
        "experiment_hours": float, "practice_hours": float,
        "course_name": str, "semester_raw": str,
    },
    "curriculum_statistics": {"reported_credits": float, "reported_hours": float},
}

_PLAN_TABLE_MODELS = {
    "plan_courses": PlanCourse, "curriculum_modules": CurriculumModule,
    "curriculum_rules": CurriculumRule, "curriculum_statistics": CurriculumStatistic,
}


class DecideItem(BaseModel):
    scope: str = "plan"
    kind: str
    severity: str = "mid"
    plan_id: int | None = None
    document_id: int | None = None
    table: str | None = None
    #: 行主键（decide 定位 DB 行用）；row_id 是锚点字符串（r17），不是主键
    pk: int | None = None
    row_id: int | str | None = None
    anchor: dict = {}
    extracted: dict = {}
    content_hash: str | None = None
    source_sha256: str | None = None
    chunk_index: int | None = None
    chunk_sha256: str | None = None
    asset_id: str | None = None
    human_reason: str = ""
    title: str | None = None


class DecideBody(BaseModel):
    scope: str
    action: str  # verify / correct / reject
    items: list[DecideItem]
    field: str | None = None
    value: float | str | None = None
    reason: str | None = None
    by_content_hash: bool = False


def _reindex_document_later(document_id: int) -> None:
    """corpus/reject 后增量重建该文档索引（剔除块经 build 侧过滤生效）。"""
    try:
        from agent.tools.search_regulations import tool as vector
        vector.reindex_document(document_id)
    except Exception as exc:  # 日志告警但不回滚裁决——下次重建同样会过滤
        logger.error("review: 文档 %s 重索引失败（剔除已在 JSON 生效）：%s", document_id, exc)


def _check_batch(items: list[DecideItem]) -> None:
    hashes = {it.content_hash for it in items}
    if len(hashes) != 1:
        raise HTTPException(422, "批量裁决要求全部条目内容逐字一致（content_hash 不同，已拒绝整批）")


def _append(path, decision, *, list_key, version, require_fields):
    """JSON 落盘失败 → 503（DB 尚未动，保证「先 JSON 后 DB」顺序不破）。"""
    try:
        return RS.append_decision(path, decision, list_key=list_key,
                                  version=version, require_fields=require_fields)
    except OSError as exc:
        raise HTTPException(503, f"裁决文件写入失败，未生效，请稍后重试：{exc}") from exc


def _plan_sha_ok(db: Session, plan_id: int, item: DecideItem) -> bool:
    plan = db.get(CurriculumPlan, plan_id)
    return plan is not None and plan.version_id == item.source_sha256


def _row_int(item: DecideItem) -> int:
    if item.pk is None:
        raise HTTPException(422, "队列项缺少行主键（pk），请刷新队列")
    return int(item.pk)


def _verify_row(db: Session, item: DecideItem, who: str) -> None:
    model = _PLAN_TABLE_MODELS[item.table]
    row = db.get(model, _row_int(item))
    if row is None:
        raise HTTPException(404, f"行不存在：{item.table}#{item.row_id}")
    row.review_status = "verified"
    if hasattr(row, "review_reason"):
        row.review_reason = f"verified by {who} @ {_date.today().isoformat()}"


def _reject_row(db: Session, item: DecideItem, who: str, reason: str) -> None:
    model = _PLAN_TABLE_MODELS[item.table]
    row = db.get(model, _row_int(item))
    if row is None:
        raise HTTPException(404, f"行不存在：{item.table}#{item.row_id}")
    row.review_status = "rejected"
    if hasattr(row, "review_reason"):
        row.review_reason = f"rejected by {who} @ {_date.today().isoformat()}：{reason or ''}"


def _correct_row(db: Session, item: DecideItem, field: str, value, who: str,
                 reason: str) -> tuple[str, dict]:
    table = item.table or "plan_courses"
    converters = _CORRECTABLE.get(table)
    if not converters or field not in converters:
        raise HTTPException(422, f"字段不可纠正：{table}.{field}")
    model = _PLAN_TABLE_MODELS[table]
    row = db.get(model, _row_int(item))
    if row is None:
        raise HTTPException(404, f"行不存在：{table}#{item.row_id}")
    setattr(row, field, converters[field](value))
    row.review_status = "corrected"
    if hasattr(row, "review_reason"):
        row.review_reason = f"corrected by {who} @ {_date.today().isoformat()}：{reason or ''}"

    source_value = item.extracted.get(field)
    document = db.get(Document, db.get(CurriculumPlan, item.plan_id).document_id)
    if table == "plan_courses":
        decision = {
            "file": (document.title if document else "") + ".md",
            "source_md_sha256": item.source_sha256 or "",
            "course_code": item.extracted.get("course_code", ""),
            "course_name": item.extracted.get("course_name", ""),
            "field": field, "source_value": str(source_value),
            "value": converters[field](value),
            "reviewed_by": who, "decision_date": _date.today().isoformat(),
            "reason": reason or "",
        }
        _append(RS.FIELD_RULINGS_PATH, decision, list_key="corrections",
                version=_field_rulings_version(), require_fields=tuple(decision))
        decision["target"] = "plan_field_rulings"
    else:
        decision = {
            "document_title": document.title if document else "",
            "field": field, "value": converters[field](value),
            "level": "undergraduate",
            "source_md_sha256": item.source_sha256 or "",
            "reviewed_by": who, "decision_date": _date.today().isoformat(),
            "note": f"审核台纠正（{table}#{item.pk}）：{reason or ''}",
        }
    return table, decision


@lru_cache(maxsize=1)
def _field_rulings_version() -> str:
    """plan_field_rulings.json 的 version 字面值（读一次，契约固定）。"""
    data = json.loads(RS.FIELD_RULINGS_PATH.read_text(encoding="utf-8"))
    return data["version"]


@router.post("/decide")
def decide(body: DecideBody, background: BackgroundTasks,
           user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """裁决入口：**先落 JSON（事实源）→ 成功后才动 DB**（spec §4，失败则 DB 不动）。"""
    if body.action not in ("verify", "correct", "reject"):
        raise HTTPException(422, "action 必须是 verify/correct/reject")
    if not body.items:
        raise HTTPException(422, "items 不能为空")
    if body.action == "correct" and (body.field is None or body.value is None):
        raise HTTPException(422, "correct 必须人工提供 field 与 value（程序不预填）")
    if body.by_content_hash:
        _check_batch(body.items)

    who = f"human:admin:{user.id}"
    plan_items = [it for it in body.items if it.scope == "plan"]
    corpus_items = [it for it in body.items if it.scope == "corpus"]
    if len(plan_items) + len(corpus_items) != len(body.items):
        raise HTTPException(422, "scope 只能是 plan 或 corpus")
    if plan_items and corpus_items:
        raise HTTPException(422, "一次裁决不能混用两种 scope")
    if body.action == "correct" and corpus_items:
        # 铁律 §0.6：语料文本修订走「文档替换重传」，审核台只裁决切块/入库。
        # 此前该组合会落一条无 field/value 的裁决行并被队列过滤忽略，修正值静默丢失。
        raise HTTPException(422, "corpus 块不支持 correct：原文有误请走知识库文档替换重传")

    applied: list[dict] = []

    if body.action == "correct":
        if plan_items:
            table, decision = _correct_row(db, plan_items[0], body.field, body.value,
                                           who, body.reason or "")
            applied.append(decision)
    elif plan_items:
        for it in plan_items:
            if not _plan_sha_ok(db, it.plan_id, it):
                raise HTTPException(409, "源文档已变更（sha256 漂移），请刷新队列后重试")
        for it in plan_items:
            if body.action == "verify":
                _verify_row(db, it, who)
            else:
                _reject_row(db, it, who, body.reason or "")
    if corpus_items:
        _corpus_cache.clear()  # 裁决（含 verify）后信号缓存必须失效
        for it in corpus_items:
            # corpus 块无 DB 行，verify/reject 的唯一记录都在 chunk-rulings——
            # 不写 verify 队列就会永远重复出现（本轮测试抓到的设计缺口）。
            decision = {
                "document_id": it.document_id or 0, "title": it.title or "",
                "source_sha256": it.source_sha256 or "",
                "chunk_sha256": it.chunk_sha256 or "",
                "chunk_index": it.chunk_index or 0,
                "asset_id": it.asset_id or "",
                "action": body.action, "reason": body.reason or "",
                "reviewed_by": who, "decision_date": _date.today().isoformat(),
            }
            _append(RS.CHUNK_RULINGS_PATH, decision, list_key="decisions",
                    version=RS.CHUNK_VERSION, require_fields=RS.CHUNK_FIELDS)
            applied.append(decision)
        if body.action == "reject":
            for doc_id in dict.fromkeys(it.document_id for it in corpus_items if it.document_id):
                background.add_task(_reindex_document_later, doc_id)

    db.commit()
    return {"ok": True, "applied": len(applied)}



# ---------------------------------------------------------------- source / page-image
from fastapi import Response  # noqa: E402

_PAGE_CACHE_DIR = RS.BACKEND_DATA / "document_assets" / "page_cache"


def _plan_document(db: Session, plan_id: int) -> Document:
    plan = db.get(CurriculumPlan, plan_id)
    if plan is None:
        raise HTTPException(404, "培养方案不存在")
    document = db.get(Document, plan.document_id)
    if document is None:
        raise HTTPException(404, "方案文档不存在")
    return document


def _delete_plan_rule_points(db: Session, plan_id: int) -> int:
    """删除该 plan 的规则向量点（RULE_COLLECTION）。测试打桩点。

    ★ 直接按 point_id 原生 SQL 删：index.delete 只收 qdrant 风格 selector，
      而这里是精确 id 列表；knowledge_bm25 对 chunks 有 ON DELETE CASCADE。
    """
    from documents.curriculum.rule_index import _point_id, RULE_COLLECTION
    rule_ids = db.scalars(select(CurriculumRule.rule_id).where(
        CurriculumRule.plan_id == plan_id)).all()
    if not rule_ids:
        return 0
    point_ids = [_point_id(r) for r in rule_ids]
    db.execute(text("DELETE FROM knowledge_chunks "
                    "WHERE collection = :collection AND point_id = ANY(:ids)"),
              {"collection": RULE_COLLECTION, "ids": point_ids})
    return len(point_ids)


@router.delete("/plan/{plan_id}")
def delete_plan(plan_id: int, user: object = Depends(require_admin),
                db: Session = Depends(get_db)):
    """移除一份培养方案：级联删 7 表数据 + 清理规则向量点。

    ★ 培养方案的 `curriculum_plans.document_id` 只是引用编号，
      documents 表里不一定有对应行——不能走 DELETE /admin/documents/{id}（404）。
    """
    plan = db.get(CurriculumPlan, plan_id)
    if plan is None:
        raise HTTPException(404, "培养方案不存在")
    rules_removed = _delete_plan_rule_points(db, plan_id)
    db.delete(plan)   # FK ondelete=CASCADE 带走 modules/courses/terms/requirements/statistics/rules
    db.commit()
    _corpus_cache.clear()
    return {"ok": True, "rules_removed": rules_removed}


@router.get("/plan/{plan_id}/source")
def plan_source(plan_id: int, anchor: str = "",
                user: object = Depends(require_admin), db: Session = Depends(get_db)):
    """md 转写全文 + anchor 偏移（前端滚动定位/高亮）。"""
    document = _plan_document(db, plan_id)
    content = document.content or ""
    offset = content.find(anchor) if anchor else 0
    return {"content": content, "offset": max(offset, 0), "title": document.title}


@router.get("/plan/{plan_id}/page-image")
def plan_page_image(plan_id: int, page: int = Query(1, ge=1),
                    code: str | None = None,
                    user: object = Depends(require_admin), db: Session = Depends(get_db)):
    """PDF 原页渲染（pymupdf，磁盘缓存）；`code` 给出时用词级坐标定位行 bbox
    （复用 curriculum.validate 的同源实现），供前端叠加高亮框。"""
    document = _plan_document(db, plan_id)
    pdf_path = None
    from database.db import DocumentAsset
    asset = (db.query(DocumentAsset)
             .filter(DocumentAsset.document_id == document.id)
             .order_by(DocumentAsset.created_at.desc()).first())
    if asset is not None:
        from documents.catalog.document_repository import _asset_dir
        candidate = _asset_dir() / asset.asset_id
        if candidate.is_file():
            pdf_path = candidate
    if pdf_path is None:
        legacy = (document.source_metadata or {}).get("pdf_path")
        if legacy and Path(legacy).exists():
            pdf_path = Path(legacy)
    if pdf_path is None:
        raise HTTPException(404, "该方案未关联 PDF 原件，无法渲染原页")

    import fitz
    from documents.curriculum.validate import _locate_code, page_words as _page_words

    cache_key = f"{hashlib.sha256(str(pdf_path).encode()).hexdigest()[:16]}_p{page}.png"
    _PAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = _PAGE_CACHE_DIR / cache_key
    if not cache_file.exists():
        with fitz.open(pdf_path) as doc:
            if page > doc.page_count:
                raise HTTPException(404, f"页码超界：共 {doc.page_count} 页")
            pix = doc[page - 1].get_pixmap(matrix=fitz.Matrix(2, 2))
            tmp = cache_file.with_suffix(".png.tmp")  # pymupdf 按后缀识别格式
            tmp.write_bytes(pix.tobytes("png"))
            os.replace(tmp, cache_file)

    if code:
        words = (_page_words(pdf_path) or {}).get(page, [])
        window = _locate_code(words, code)
        if window:
            xs0, ys0, xs1, ys1 = zip(*[(w[0], w[1], w[2], w[3]) for w in window])
            return {"bbox": [min(xs0), min(ys0), max(xs1), max(ys1)], "page": page}
        return {"bbox": None, "page": page}

    return Response(content=cache_file.read_bytes(), media_type="image/png")


# ---------------------------------------------------------------- staging（入库前预备区，严格模式）
from documents.review import staging_store as SS


@router.get("/staging/docs")
def staging_docs(user: object = Depends(require_admin), db: Session = Depends(get_db)):
    """预备区文件清单（持久化）：身份 + 原文 + 按块 sha 现场汇总的裁决计数。

    切换页签/刷新后前端从这里恢复，不再依赖组件内存。
    """
    decided = RS.chunk_decisions()
    failed_titles = {d.title for d in db.query(Document).filter(Document.status == "failed").all()}
    out = []
    for d in SS.list_docs():
        counts = {"pending": 0, "verified": 0, "rejected": 0}
        by_type = {"table": 0, "text": 0, "image": 0}
        for chunk_text, _heading, _flags, btype, _span in CS.document_units(
                d["markdown"], d.get("category") or ""):
            action = decided.get(hashlib.sha256(chunk_text.encode("utf-8")).hexdigest(), {}).get("action")
            if action == "verify":
                counts["verified"] += 1
            elif action == "reject":
                counts["rejected"] += 1
            else:
                counts["pending"] += 1
                by_type[CS.content_type(chunk_text, btype)] += 1
        out.append({**d, **counts, "by_type": by_type,
                    "failed": (not d["ingested"]) and d["title"] in failed_titles})
    return {"docs": out}


class StagingRegisterBody(BaseModel):
    title: str
    markdown: str
    category: str = ""
    source_type: str = "md"
    source_filename: str = ""
    asset_id: str | None = None
    parse_issues: dict | None = None


@router.post("/staging/docs")
def staging_register(body: StagingRegisterBody, user: object = Depends(require_admin)):
    """登记一份解析完成的文件进预备区（按 asset_id/标题去重，重复登记刷新原文）。

    ★ 新建登记 = 一次新导入：清除该文件的历史块裁决（删源文件重导后
    块状态从零开始，不再继承旧的剔除/确认）。
    """
    if not body.title.strip() or not body.markdown.strip():
        raise HTTPException(422, "标题和内容不能为空")
    record, created = SS.register(body.model_dump())
    purged = RS.purge_chunk_decisions(title=record["title"], asset_id=record["asset_id"]) if created else 0
    return {**record, "purged_decisions": purged}


class StagingBlockEditBody(BaseModel):
    chunk_sha256: str
    text: str


@router.post("/staging/docs/{key}/block")
def staging_block_edit(key: str, body: StagingBlockEditBody,
                       user: object = Depends(require_admin)):
    """人工编辑块文本：以原块 sha 为身份存 override，入库时替代原文。"""
    doc = SS.get(key)
    if doc is None:
        raise HTTPException(404, "预备区没有这份文件")
    if not body.text.strip():
        raise HTTPException(422, "编辑后的块文本不能为空（要剔除请用剔除裁决）")
    shas = {hashlib.sha256(t.encode("utf-8")).hexdigest()
            for t, _h, _f, _b, _s in CS.document_units(doc["markdown"],
                                                       doc.get("category") or "")}
    if body.chunk_sha256 not in shas:
        raise HTTPException(422, "块身份不存在——文档可能已变更，请刷新")
    SS.set_override(key, body.chunk_sha256, body.text)
    return {"ok": True}


@router.delete("/staging/docs/{key}/block/{chunk_sha256}")
def staging_block_revert(key: str, chunk_sha256: str,
                         user: object = Depends(require_admin)):
    """还原文块的人工编辑，回到解析原文。"""
    if not SS.clear_override(key, chunk_sha256):
        raise HTTPException(404, "没有这份文件或该块没有编辑记录")
    return {"ok": True}


@router.get("/staging/docs/{key}/page-image")
def staging_page_image(key: str, page: int = Query(1, ge=1),
                       user: object = Depends(require_admin)):
    """预备区文件的 PDF 原页渲染（与方案页同源缓存），供块级原文对照。"""
    doc = SS.get(key)
    if doc is None:
        raise HTTPException(404, "预备区没有这份文件")
    asset_id = doc.get("asset_id")
    if not asset_id:
        raise HTTPException(404, "该文件没有保存原件（非 PDF 或上传时未留存）")
    from documents.catalog.document_repository import _asset_dir
    asset_dir = _asset_dir().resolve()
    pdf_path = (asset_dir / asset_id).resolve()
    if not pdf_path.is_relative_to(asset_dir) or not pdf_path.is_file():
        raise HTTPException(404, "原件文件缺失")
    import fitz
    cache_key = f"{hashlib.sha256(str(pdf_path).encode()).hexdigest()[:16]}_p{page}.png"
    _PAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file = _PAGE_CACHE_DIR / cache_key
    if not cache_file.exists():
        try:
            with fitz.open(pdf_path) as pdf:
                if page > pdf.page_count:
                    raise HTTPException(404, f"页码超界：共 {pdf.page_count} 页")
                pix = pdf[page - 1].get_pixmap(matrix=fitz.Matrix(2, 2))
                tmp = cache_file.with_suffix(".png.tmp")
                tmp.write_bytes(pix.tobytes("png"))
                os.replace(tmp, cache_file)
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(415, "原件不是可渲染的 PDF")
    return Response(content=cache_file.read_bytes(), media_type="image/png")


@router.delete("/staging/docs/{key}")
def staging_remove(key: str, user: object = Depends(require_admin)):
    if not SS.remove(key):
        raise HTTPException(404, "预备区没有这份文件")
    return {"ok": True}


class StagingScanBody(BaseModel):
    markdown: str
    category: str = ""
    staging_key: str = ""


@router.post("/staging/scan")
def staging_scan(body: StagingScanBody, user: object = Depends(require_admin)):
    """预备区扫描：**不入库**。对解析出的 markdown 现场切块 + 七类信号，
    返回块清单与逐块信号——人在②页签裁决后，verify 的块才允许入库。

    带 staging_key 时回显人工编辑（overrides）与原文定位（source_span/页码）。
    """
    units = CS.document_units(body.markdown, body.category)
    signals = CS.scan_document_text(body.markdown, body.category)
    from agent.tools.search_regulations.scripts.index_ops import indexing as _indexing
    full_units = _indexing._build_index_units(body.markdown, body.category)
    by_index: dict[int, list[dict]] = {}
    for sig in signals:
        by_index.setdefault(sig["chunk_index"], []).append(sig)
    decided = RS.chunk_decisions()
    overrides = (SS.get(body.staging_key) or {}).get("overrides", {}) if body.staging_key else {}
    blocks = []
    for index, (chunk_text, heading, flags, btype, span) in enumerate(units):
        sha = hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()
        override = overrides.get(sha)
        fu = full_units[index] if index < len(full_units) else {}
        blocks.append({
            "chunk_index": index, "chunk_sha256": sha,
            "text": override if override else chunk_text,
            "original_text": chunk_text if override else "",
            "edited": bool(override),
            "heading": " / ".join(heading) if heading else "",
            "char_count": len(override if override else chunk_text),
            "block_type": btype,
            "content_type": CS.content_type(chunk_text, btype),
            "source_span": list(span),
            "page": CS.page_at(body.markdown, span[0]),
            "review_flags": list(flags),
            "signals": by_index.get(index, []),
            # 已裁决状态（verify/reject）直接带回——重复上传同一文件不丢历史裁决
            "decided": decided.get(sha, {}).get("action"),
            # 判别 schema 父级锚点：text 只带 section，table 才带 table/row/group，
            # 供审核台按类型展示「父集」（模型实际回读的对象）。
            "parent_id": fu.get("parent_id") or "",
            "section_parent_id": fu.get("section_parent_id") or "",
            "table_id": fu.get("table_id") or "",
            "row_id": fu.get("row_id") or "",
            "group_path": fu.get("group_path") or [],
            "entity_type": fu.get("entity_type") or "",
        })
    return {"blocks": blocks,
            "pending": sum(1 for b in blocks if not b["decided"]),
            "verified": sum(1 for b in blocks if b["decided"] == "verify"),
            "rejected": sum(1 for b in blocks if b["decided"] == "reject")}


def _persist_overrides(markdown: str, category: str, applied: dict) -> tuple[str, list[dict]]:
    """把人工编辑写回入库正文，返回 (新正文, 未能写回的块及原因)。

    重索引从 doc.content 重新切块（队列里每次剔除都会自动触发一次），编辑不
    写回正文，人刚改好的内容就会被下一次重索引静默改回解析原文。
    正文块按 span 直接替换；表格行块是逐格投影，交给 table_edit 定点反写。
    """
    from agent.tools.search_regulations.scripts.index_ops.indexing import _build_index_units
    from documents.review.table_edit import apply_row_edit

    edits: list[tuple[int, int, str]] = []
    rows: dict[str, str] = {}
    for unit in _build_index_units(markdown, category):
        text = unit["text"]
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        override = applied.get(sha)
        if override is None:
            continue
        start, end = unit["source_span"]
        if markdown[start:end] == text:
            # 块 span 含尾部分隔空行；丢掉它会把下一节标题黏到本段末尾，
            # 标题不再是行首 → 别处的切块跟着变。保留原有尾部空白。
            tail = text[len(text.rstrip()):]
            replacement = override if override.endswith(tail) else override.rstrip() + tail
            edits.append((start, end, replacement))
        else:
            rows[sha] = override
    # 从后往前替换，前面的区间偏移才不失效。
    for start, end, override in sorted(edits, reverse=True):
        markdown = markdown[:start] + override + markdown[end:]

    refused: list[dict] = []
    for sha, override in rows.items():
        # 每写回一格就重切：同表其它行的文本不变，sha 仍能对上，偏移则必须重算。
        units = _build_index_units(markdown, category)
        index = next((i for i, u in enumerate(units)
                      if hashlib.sha256(u["text"].encode("utf-8")).hexdigest() == sha), None)
        if index is None:
            refused.append({"chunk_sha256": sha, "reason": "块身份已变化，请刷新后重试"})
            continue
        new_markdown, reason = apply_row_edit(markdown, category, units, index, override)
        if new_markdown is None:
            logger.warning("review: 表格行编辑未写回 sha=%s 原因=%s", sha[:12], reason)
            refused.append({"chunk_sha256": sha, "reason": reason})
            continue
        markdown = new_markdown
    return markdown, refused


class StagingIngestBody(BaseModel):
    title: str
    markdown: str
    category: str = ""
    source_type: str = "md"
    source_filename: str = ""
    asset_id: str | None = None
    parse_issues: dict | None = None
    staging_key: str = ""


@router.post("/staging/ingest")
def staging_ingest(body: StagingIngestBody, background: BackgroundTasks,
                   user: User = Depends(require_admin)):
    """确认入库：**只收 verify 块**（铁律 §0——未核块永不进检索索引）。

    prepare_add_document 的 `units` 参数允许调用方提供自定义切分单元，
    这里传入「块级审核中 verify 通过」的单元；0 个 verify 块则拒绝入库。
    """
    # 用生产完整切块单元（含 chunk_idx/block_type/category 等入库必需字段），
    # 只保留 verify 块；人工编辑过的块以 override 文本入库（身份仍用原 sha）。
    from agent.tools.search_regulations.scripts.index_ops import indexing as _indexing
    full_units = _indexing._build_index_units(body.markdown, body.category)
    decided = RS.chunk_decisions()
    overrides = (SS.get(body.staging_key) or {}).get("overrides", {}) if body.staging_key else {}
    verified_units = []
    applied: dict[str, str] = {}
    for u in full_units:
        sha = hashlib.sha256(u["text"].encode("utf-8")).hexdigest()
        if decided.get(sha, {}).get("action") != "verify":
            continue
        u = dict(u)
        override = overrides.get(sha)
        if override:
            u["text"] = override
            u.pop("display_html", None)  # 编辑后表格 html 快照失效，回退文本展示
            applied[sha] = override
        verified_units.append(u)
    if not verified_units:
        raise HTTPException(400, "没有任何已核（verify）的块——请先在「数据审核」页签完成块级审核")
    # 编辑写回正文：doc.content 必须与已入库文本一致，否则重索引会还原人工编辑。
    content, unpersisted = _persist_overrides(body.markdown, body.category, applied)
    if unpersisted:
        logger.warning("review: %d 处编辑未能写回正文（重索引会还原）title=%s",
                       len(unpersisted), body.title)
    # units 直接复用生产切分结构；入库侧不会重新切分
    task = _indexing.prepare_add_document(
        body.title, content, body.source_type, body.category,
        source_filename=body.source_filename, asset_id=body.asset_id,
        parse_issues=body.parse_issues, units=verified_units)
    background.add_task(_ingest_staging, body.title, task)
    SS.mark_ingested(asset_id=body.asset_id, title=body.title)
    return {"status": "processing", "verified_chunks": len(verified_units),
            "skipped_chunks": len(full_units) - len(verified_units),
            "unpersisted_edits": unpersisted}


def _ingest_staging(title: str, task) -> None:
    try:
        task()
    except Exception as exc:
        logger.error("review: staging 入库失败 title=%s err=%s", title, exc)


@router.get("/plan/{plan_id}/rows")
def plan_rows(plan_id: int, user: object = Depends(require_admin),
              db: Session = Depends(get_db)):
    """程序数据视图（只读）：培养方案 7 表中人工可读的三张核心表。"""
    plan = db.get(CurriculumPlan, plan_id)
    if plan is None:
        raise HTTPException(404, "培养方案不存在")
    courses = db.scalars(select(PlanCourse).where(PlanCourse.plan_id == plan_id)
                         .order_by(PlanCourse.id)).all()
    rules = db.scalars(select(CurriculumRule).where(CurriculumRule.plan_id == plan_id)
                       .order_by(CurriculumRule.id)).all()
    stats = db.scalars(select(CurriculumStatistic).where(CurriculumStatistic.plan_id == plan_id)
                       .order_by(CurriculumStatistic.id)).all()
    return {
        "courses": [{"course_code": c.course_code, "course_name": c.course_name,
                     "credits": float(c.credits) if c.credits is not None else None,
                     "total_hours": float(c.total_hours) if c.total_hours is not None else None,
                     "semester_raw": c.semester_raw, "review_status": c.review_status,
                     "source_page": c.source_page} for c in courses],
        "rules": [{"rule_type": r.rule_type, "title": r.title,
                   "raw_text": (r.raw_text or "")[:200],
                   "review_status": r.review_status} for r in rules],
        "statistics": [{"category_path": s.category_path,
                        "reported_credits": float(s.reported_credits) if s.reported_credits is not None else None,
                        "review_status": s.review_status} for s in stats],
    }


@router.get("/plan/{plan_id}/facts")
def plan_facts(plan_id: int, user: object = Depends(require_admin),
               db: Session = Depends(get_db)):
    """类型化事实单元（P4）：verify 节点只信 SQL 事实，故人核闸门必须覆盖它们。"""
    plan = db.get(CurriculumPlan, plan_id)
    if plan is None:
        raise HTTPException(404, "培养方案不存在")
    facts = db.scalars(select(FactCell).where(FactCell.plan_id == plan_id)
                       .order_by(FactCell.id)).all()
    return {"facts": [{
        "id": f.id, "fact_type": f.fact_type, "subject": f.subject,
        "value": float(f.value) if f.value is not None else None,
        "unit": f.unit, "conditions": f.conditions or {},
        "table_id": f.table_id, "row_id": f.row_id,
        "verification_status": f.verification_status,
    } for f in facts]}


class FactDecideBody(BaseModel):
    ids: list[int]
    action: str  # verify / reject，全部由人触发


@router.post("/facts/decide")
def facts_decide(body: FactDecideBody, user: object = Depends(require_admin),
                 db: Session = Depends(get_db)):
    if body.action not in ("verify", "reject"):
        raise HTTPException(422, "action 必须是 verify/reject")
    updated = 0
    for fid in body.ids:
        fact = db.get(FactCell, fid)
        if fact is None:
            continue
        fact.verification_status = "verified" if body.action == "verify" else "rejected"
        updated += 1
    db.commit()
    return {"ok": True, "updated": updated}


@router.get("/parent")
def parent_preview(document_id: int, block_type: str, parent_id: str = "",
                   section_span: str = "", user: object = Depends(require_admin),
                   db: Session = Depends(get_db)):
    """Preview the prose evidence assembled for a matching section."""
    from agent.runtime import evidence_assembly as EA
    if block_type == "table":
        raise ApiError(410, "当前知识库仅检索文档正文")
    span = [int(x) for x in section_span.split(",")] if section_span else []
    return {"text": EA._read_section(db, document_id, span), "completeness": "complete"}
