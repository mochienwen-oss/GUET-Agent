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

from database.db import Document, User, get_db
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
    # ★ 已裁决块（verify=已核放行 / reject=已剔除）不再进队列——否则人核一遍
    #   之后每次刷新都原样回来，审核永远做不完。
    decided = RS.chunk_decisions()
    items = [it for it in items if decided.get(it.get("chunk_sha256"), {}).get("action") is None]
    # 块全文 + heading 上移进队列项（铁律 §0.3：审核卡必须显示原文）
    units = CS.document_units(document.content or "")
    for it in items:
        it["document_id"] = document.id
        it["title"] = document.title
        unit = units[it["chunk_index"]] if it["chunk_index"] < len(units) else ("", ())
        it["chunk_text"] = unit[0]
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
        per[row["action"]] += 1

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
    lengths = sorted(len(unit[0]) for unit in CS.document_units(document.content or ""))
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
    old_value = getattr(row, field, None)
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
        _append(RS.RULINGS_PATH, decision, list_key="decisions",
                version="document-rulings/1", require_fields=tuple(k for k in decision))
        decision["target"] = "document_rulings"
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
                "action": body.action, "reason": body.reason or "",
                "reviewed_by": who, "decision_date": _date.today().isoformat(),
            }
            _append(RS.CHUNK_RULINGS_PATH, decision, list_key="decisions",
                    version=RS.CHUNK_VERSION, require_fields=RS.CHUNK_FIELDS)
            applied.append(decision)
            if body.action == "reject":
                background.add_task(_reindex_document_later, it.document_id)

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

    ★ 培养方案是离线管道灌库的，`curriculum_plans.document_id` 只是引用编号，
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
    pdf_path = (document.source_metadata or {}).get("pdf_path")
    if not pdf_path or not Path(pdf_path).exists():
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
from fastapi import UploadFile  # noqa: E402
from pydantic import BaseModel as _BM


class StagingScanBody(_BM):
    markdown: str
    category: str = ""


@router.post("/staging/scan")
def staging_scan(body: StagingScanBody, user: object = Depends(require_admin)):
    """预备区扫描：**不入库**。对解析出的 markdown 现场切块 + 七类信号，
    返回块清单与逐块信号——人在②页签裁决后，verify 的块才允许入库。"""
    units = CS.document_units(body.markdown)
    signals = CS.scan_document_text(body.markdown)
    by_index: dict[int, list[dict]] = {}
    for sig in signals:
        by_index.setdefault(sig["chunk_index"], []).append(sig)
    decided = RS.chunk_decisions()
    blocks = []
    for index, (text, heading, flags) in enumerate(units):
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        blocks.append({
            "chunk_index": index, "chunk_sha256": sha, "text": text,
            "heading": " / ".join(heading) if heading else "",
            "char_count": len(text),
            "review_flags": list(flags),
            "signals": by_index.get(index, []),
            # 已裁决状态（verify/reject）直接带回——重复上传同一文件不丢历史裁决
            "decided": decided.get(sha, {}).get("action"),
        })
    return {"blocks": blocks,
            "pending": sum(1 for b in blocks if not b["decided"]),
            "verified": sum(1 for b in blocks if b["decided"] == "verify"),
            "rejected": sum(1 for b in blocks if b["decided"] == "reject")}


class StagingIngestBody(_BM):
    title: str
    markdown: str
    category: str = ""
    source_type: str = "md"
    source_filename: str = ""
    asset_id: str | None = None
    parse_issues: dict | None = None


@router.post("/staging/ingest")
def staging_ingest(body: StagingIngestBody, background: BackgroundTasks,
                   user: User = Depends(require_admin)):
    """确认入库：**只收 verify 块**（铁律 §0——未核块永不进检索索引）。

    prepare_add_document 的 `units` 参数允许调用方提供自定义切分单元，
    这里传入「块级审核中 verify 通过」的单元；0 个 verify 块则拒绝入库。
    """
    units = CS.document_units(body.markdown)
    decided = RS.chunk_decisions()
    verified_units = []
    for text, heading, flags in units:
        action = decided.get(hashlib.sha256(text.encode("utf-8")).hexdigest(), {}).get("action")
        if action == "verify":
            verified_units.append({"text": text, "heading_path": list(heading)})
    if not verified_units:
        raise HTTPException(400, "没有任何已核（verify）的块——请先在「数据审核」页签完成块级审核")
    # units 直接复用生产切分结构；入库侧不会重新切分
    from agent.tools.search_regulations.scripts.index_ops import indexing as _indexing
    task = _indexing.prepare_add_document(
        body.title, body.markdown, body.source_type, body.category,
        source_filename=body.source_filename, asset_id=body.asset_id,
        parse_issues=body.parse_issues, units=verified_units)
    background.add_task(_ingest_staging, body.title, task)
    return {"status": "processing", "verified_chunks": len(verified_units),
            "skipped_chunks": len(units) - len(verified_units)}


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
