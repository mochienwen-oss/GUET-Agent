# routers/admin.py —— 文档管理 + 对话统计（仅管理员）
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile, Request
from agent.core.request_control import run_request
from sqlalchemy.orm import Session

from documents.ingest import mdify
from documents.catalog.document_chunks import VERSION as CHUNKING_VERSION, build_chunks
from agent.tools.search_regulations import tool as rag
from security.auth import require_admin
from security.uploads import read_limited, validate_office_archive
from core.config import settings
from database.db import (Conversation, Document, Message, User, get_db)
from core.errors import ApiError
from routers.schemas import CategoryRename, DocumentCreate, DocumentUpdate, RetrievalTest, SourceMetadataBody
from sqlalchemy import func

router = APIRouter()
logger = logging.getLogger("uvicorn.error")


@router.post("/documents/parse")
async def parse_document(request: Request, file: UploadFile = File(...), user: User = Depends(require_admin)):
    """上传文件解析为 Markdown（不向量化入库）。

    ★ PDF 走**按页管线**（documents.ingest.scan_ocr）：有文字层的页用现有版面
      与表格解析，真正没有文字层的扫描页才整页 OCR（RapidOCR，CPU）；混合 PDF
      按原页序合并。OCR 表格经坐标重建但属于**待人工核验**——结果随 warnings
      明确告知，不得当作已完整识别。OCR 可能耗时（CPU 每页数秒），超过请求
      超时会如实失败，不存在"看似失败但后台继续"的误导。
    """
    content = await read_limited(file, 20 * 1024 * 1024)
    if not content:
        raise ApiError(400, "文件为空")
    filename = (file.filename or "未命名").strip()
    validate_office_archive(filename, content)
    source_type = mdify.source_type_of(filename)
    try:
        if source_type == "pdf":
            from documents.ingest import plan_source, scan_ocr

            # ★ 培养方案：只解析十/十一两板块（plan_source 定位失败会自动回退全量）；
            #   其余 PDF 走通用按页管线，行为不变。
            plan_pdf = "培养方案" in filename

            def parse():
                if plan_pdf:
                    markdown, stats = plan_source.convert_plan_pdf(content, log=logger.info)
                else:
                    markdown, stats = scan_ocr.convert_document(
                        content, rebuild_tables=True, log=logger.info)
                return markdown, stats, build_chunks(markdown)
        else:
            def parse():
                markdown, stats = mdify.to_markdown_report(filename, content)
                return markdown, stats, build_chunks(markdown)
        markdown, stats, units = await run_request(parse, request, timeout_seconds=600)
    except ValueError as e:
        raise ApiError(400, str(e))
    except Exception as e:
        raise ApiError(500, f"文件解析失败：{e}")
    warnings = mdify.quality_reasons(markdown, pages=stats.get("pages"), stats=stats)
    warnings.extend(sorted({f for u in units for f in u["review_flags"]}))
    if source_type == "pdf" and stats.get("scan_pages"):
        warnings.append(
            f"扫描页 {len(stats['scan_pages'])} 页已 OCR（第 {'、'.join(map(str, stats['scan_pages']))} 页）；"
            f"识别表格 {stats.get('ocr_tables_unverified', 0)} 张**待人工核验**，"
            "空白/失败页以占位标注，请核对后再保存。")
    if source_type == "pdf" and stats.get("failed_pages"):
        warnings.append(f"OCR 失败页：{'、'.join(map(str, stats['failed_pages']))}（见正文占位）。")
    if source_type == "pdf" and stats.get("empty_pages"):
        warnings.append(
            f"未识别出内容的页：{'、'.join(map(str, stats['empty_pages']))}"
            "（无文字层且 OCR 无结果，**是否空白需人工确认**，不得当作空白页）。")
    if source_type == "pdf" and stats.get("layout_degraded"):
        warnings.append(
            "文字页版面/表格解析不可用，已退回纯文本 —— 表格结构**未解析**，"
            "不是完整识别结果。")
    if stats.get("source", "").startswith("plan") and stats.get("located"):
        section_pages = (stats.get("section_pages") or {}).get("pages") or []
        if section_pages:
            warnings.append(
                f"培养方案板块裁剪：仅保留十、十一板块所在页（第 {min(section_pages)}–"
                f"{max(section_pages)} 页，共 {len(section_pages)} 页），"
                "其余章节未入库、不可检索。")
    if stats.get("page_parse_errors"):
        broken = "、".join(str(key) for key in sorted(stats["page_parse_errors"]))
        warnings.append(f"第 {broken} 页表格解析失败，已退回纯文本层（见正文占位），请人工确认。")
    if stats.get("multimodal_fallback_pages"):
        patched = "、".join(map(str, stats["multimodal_fallback_pages"]))
        warnings.append(f"第 {patched} 页为多模态兜底结果，属待核验内容，请人工确认。")
    if stats.get("multimodal_fallback_skipped"):
        warnings.append(f"板块内存在 OCR 失败页且多模态兜底不可用：{stats['multimodal_fallback_skipped']}")
    # ★ 原始 PDF 由服务器保存为候选资产（规格 4.B）：解析返回不透明 asset_id，
    #   保存（入库）时由管理端透传并绑定到最终文档版本。路径不进任何契约。
    #   保存失败**不是静默成功**：warnings 显式告知来源不可回看。
    asset_id, asset_saved = None, False
    if mdify.source_type_of(filename) == "pdf":
        try:
            from documents.catalog import table_repository
            asset_id = table_repository.save_asset(filename, content,
                                                   parsed_markdown=markdown)
            asset_saved = True
        except Exception:
            logger.exception("原始文件保存失败（解析结果照常返回）：%s", filename)
            warnings.append("原始 PDF 未能保存，保存后无法按原文位置回看（来源不可用）。")
    return {"filename": filename, "source_type": mdify.source_type_of(filename), "markdown": markdown,
            "chunking_version": CHUNKING_VERSION, "chunk_count": len(units),
            "table_rows": sum(u["block_type"] == "table" for u in units),
            "warnings": warnings, "parse_stats": stats,
            "asset_id": asset_id, "asset_saved": asset_saved}


@router.post("/documents/preview")
def preview_document(body: DocumentCreate, user: User = Depends(require_admin)):
    """Preview edited Markdown through exactly the same splitter as indexing."""
    try:
        units = build_chunks(body.content, body.category or "")
    except ValueError as exc:
        raise ApiError(400, str(exc))
    return {"chunking_version": CHUNKING_VERSION, "chunks": units}


def _ingest_document(title: str, task) -> None:
    """后台向量化：`BackgroundTasks` 在响应发出**之后**才跑，不占这次请求的时长。

    ★ 2026-10-12：入库原先在请求里**同步**跑。一份培养方案几十块要在 **CPU** 上编码
    （线上 `EMBED_DEVICE=cpu`，见 config.py），超过前端 axios 的 30s 超时 ——
    现象是前端弹「请求失败，请稍后重试」、api.log 里**连一条访问日志都没有**，
    但服务端线程照常写完（`2025级人工智能专业培养方案(主修)` 39 块就是这么进库的）。
    搬到后台后请求立刻返回，这类**假失败**从根上消失。

    prepare_add_document 获取维护锁后才写 processing，成功改 ready、失败改 failed。
    重启时将中断任务标为 failed，不自动恢复可查询状态。

    ★ 任务四.2：结构化发布已移入 `_add_document` 的 **writer_lock + mutation
    窗口内（同事务）**——这里不再事后补发布；Markdown（无资产）与带资产 PDF
    都在同一事务里得到结构化版本。发布失败 → 文档标 failed，不开放混合状态。
    """
    try:
        task()
    except Exception:
        # The writer lease/status belongs to _add_document, not the queued task.
        # 后台任务没有请求上下文可以把错误抛回去（_add_document 已把该行标成 failed），
        # 只留日志，免得异常在响应之后冒出来把线程池日志冲掉
        logger.exception("后台入库失败：%s", title)


@router.post("/documents")
def create_document(body: DocumentCreate, background: BackgroundTasks,
                    user: User = Depends(require_admin)):
    """入库：先过质量门，再把（可经前端编辑后的）Markdown 交给后台向量化写入知识库。

    质量门仍**同步**判（秒级，用于拦「解析出一小段就提交」）；向量化那段慢活走后台。
    """
    title = (body.title or "").strip()
    content = body.content or ""
    if not title:
        raise ApiError(400, "标题不能为空")
    if not content.strip():
        raise ApiError(400, "内容不能为空")
    # ★ 入库质量门：**拒绝不合格文档入库**。
    #   前端「上传 → 编辑 → 入库」这条路的 md 是人手确认过的，但仍要挡住
    #   「解析出一小段就提交」的情况——空文档进库比不进库更糟：它让检索看起来正常、
    #   实际答不出来，还会骗过「期望文档是否在库」这类检查。
    reasons = mdify.quality_reasons(content)
    if reasons:
        raise ApiError(400, "文档质量不合格，未入库：" + "；".join(reasons))
    try:
        if not build_chunks(content, body.category or ""):
            raise ValueError("没有可入库的完整结构块")
    except ValueError as exc:
        raise ApiError(400, str(exc))
    from documents.catalog.document_availability import SourceUnavailable
    try:
        task = rag.prepare_add_document(title, content, body.source_type or "txt", body.category or "",
                                           source_filename=body.source_filename,
                                           asset_id=body.asset_id,
                                           parse_issues=body.parse_issues)
    except SourceUnavailable as exc:
        raise ApiError(409, str(exc)) from exc
    background.add_task(_ingest_document, title, task)
    return {"status": "processing", "title": title}


@router.get("/documents")
def list_documents(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    from documents.catalog.document_availability import snapshot
    availability = snapshot()
    docs = db.query(Document).order_by(Document.id.desc()).all()
    return [
        {"id": d.id, "title": d.title, "source_type": d.source_type,
         "chunk_count": d.chunk_count,
         "status": (availability["documents"].get(str(d.id))
                    if availability["documents"].get(str(d.id)) in {"processing", "failed"} else d.status),
         "query_available": availability["status"] == "ready" and d.status == "ready"
                            and availability["documents"].get(str(d.id), "ready") == "ready",
         "category": d.category or "",
         "source_metadata": d.source_metadata or {},
         "uploaded_at": d.uploaded_at.isoformat() if d.uploaded_at else None}
        for d in docs
    ]


@router.patch("/documents/{document_id}/source-metadata")
def update_source_metadata(document_id: int, body: SourceMetadataBody,
                           user: User = Depends(require_admin), db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).with_for_update().first()
    if not doc:
        raise ApiError(404, "文档不存在")
    doc.source_metadata = dict(doc.source_metadata or {}, **{
        key: value.strip() if isinstance(value, str) else value
        for key, value in body.model_dump().items()
    })
    db.commit()
    return {"ok": True, "source_metadata": doc.source_metadata}


@router.patch("/documents/{document_id}")
def update_document(document_id: int, body: DocumentUpdate, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """移动文档到分类（分类为自由字符串，文档只存归属，不建独立分类表）。"""
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise ApiError(404, "文档不存在")
    doc.category = (body.category or "").strip()
    db.commit()
    return {"ok": True}


@router.patch("/categories")
def rename_category(body: CategoryRename, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """分类文件夹重命名：把 old_name 分类下的所有文档改到 new_name。

    文档只存归属字符串（没有独立分类表），所以重命名 = 批量改归属。
    重命名**不动向量**（分类只是展示归属），无需重建索引。
    """
    old = (body.old_name or "").strip()
    new = (body.new_name or "").strip()
    if not old:
        raise ApiError(400, "原分类名不能为空")
    if not new:
        raise ApiError(400, "新分类名不能为空")
    docs = db.query(Document).filter(Document.category == old).all()
    if not docs:
        raise ApiError(404, "该分类下没有文档")
    for d in docs:
        d.category = new
    db.commit()
    return {"ok": True, "moved": len(docs)}


@router.delete("/documents/{document_id}")
def delete_document(document_id: int, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise ApiError(404, "文档不存在")
    try:
        rag.delete_document(document_id)
    except Exception as e:
        raise ApiError(500, f"删除失败：{e}")
    return {"ok": True}


@router.post("/documents/{document_id}/reindex")
def reindex_document(document_id: int, user: User = Depends(require_admin)):
    try:
        rag.reindex_document(document_id)
    except Exception as e:
        raise ApiError(500, f"重建失败：{e}")
    return {"ok": True}


@router.post("/reindex")
def reindex_all(user: User = Depends(require_admin)):
    try:
        rag.reindex_all()
    except Exception as e:
        raise ApiError(500, f"全量重建失败：{e}")
    return {"ok": True}


@router.get("/stats")
def stats(user: User = Depends(require_admin), db: Session = Depends(get_db)):
    total_messages = db.query(Message).count()
    total_conversations = db.query(Conversation).count()
    total_chunks = db.query(func.sum(Document.chunk_count)).scalar() or 0
    rag_stats = rag.get_stats()
    return {
        "total_messages": total_messages,
        "total_conversations": total_conversations,
        "vector_count": rag_stats["vector_count"],
        "document_count": rag_stats["document_count"],
        "total_chunks": total_chunks,
    }


@router.post("/test-retrieval")
async def test_retrieval(body: RetrievalTest, request: Request, user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """检索调试：**只做效果查看**。参数冻结为标定常量，走 retrieve_frozen 单一入口；
    门控判空时 contexts 为空，但 result 仍带 gate/signals 遥测供排查。"""
    query = (body.query or "").strip()
    if not query:
        raise ApiError(400, "请输入测试问题")
    try:
        result = await run_request(rag.retrieve_frozen, request, query)
    except Exception as e:
        raise ApiError(500, f"检索失败：{e}")
    return {"query": query, "use_reranker": rag.FROZEN_USE_RERANKER, **result}


@router.get("/documents/{document_id}/chunks")
def document_chunks(document_id: int, user: User = Depends(require_admin)):
    try:
        return {"chunks": rag.get_document_chunks(document_id)}
    except Exception as e:
        raise ApiError(500, f"读取分块失败：{e}")
