"""层级结构的持久化与按版本查询（任务 B）。

职责：把 ``table_structure.build_table_structure`` 的契约对象按
``document_id + version_id`` 落库、按表/分组/行读回；管理原始文件资产
（PDF）的服务器内部登记。**文件路径不是身份**：``storage_key`` 只属于
服务器内部存储实现，不进入任何契约、Schema 或返回来源。

与现有体系的协作：不绕过 ``document_availability`` 的维护锁与 ready 检查；
``version_id`` 取内容 sha256，与引用回看的 ``source_sha256`` 同源。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from sqlalchemy.orm import Session

from core.config import settings
from database.db import (ContentNode, Document, DocumentAsset, DocumentVersion,
                         LogicalTableRecord, TableGroupRecord,
                         TableRowRecord)


def _content_node_id(structure: dict) -> str:
    """内容节点行身份必须含文档维度：不同文档的相同内容不能共享主键（契约 2.1）。"""
    from documents.catalog.table_structure import _id
    return _id(structure["document_id"], structure["version_id"], "content",
               structure["table_id"])

def _asset_dir() -> Path:
    return Path(settings.active_documents_path).parent / "document_assets"


# ---------------------------------------------------------------- 资产（原文件）
def save_asset(filename: str, content: bytes, *, content_type: str | None = None,
               parsed_markdown: str | None = None) -> str:
    """保存原始文件并登记为**候选资产**（document_id 未定，保存/入库时绑定）。"""
    asset_id = hashlib.sha256(content).hexdigest()[:32]
    directory = _asset_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / asset_id
    if not path.exists():                      # 同内容幂等：sha 即身份
        tmp = path.with_suffix(".staging")
        tmp.write_bytes(content)
        os.replace(tmp, path)
    with SessionLocalBond() as db:
        existing = db.get(DocumentAsset, asset_id)
        if existing is None:
            db.add(DocumentAsset(
                asset_id=asset_id, filename=filename, content_type=content_type,
                size=len(content), storage_key=str(path),
                source_content_sha256=(hashlib.sha256(parsed_markdown.encode("utf-8")).hexdigest()
                                       if parsed_markdown is not None else None)))
        db.commit()
    return asset_id


# ---------------------------------------------------------------- 版本
def publish_version(db: Session, document_id: int, version_id: str, title: str, *,
                    document_type: str | None = None, scope: dict | None = None,
                    source_available: bool = False,
                    parse_issues: dict | None = None) -> DocumentVersion:
    """登记文档版本（幂等）。已存在时只补齐可确定的字段。

    ``parse_issues``（阶段一问题 2）：解析期页级问题（OCR 失败页/未识别页/
    版面降级）绑定到该版本 —— 保存后查询仍能表达，不是上传时的一次性提示。
    管理员修复页面后重新提交 → 新版本内容变化 → version_id 变化 → 状态按
    新提交如实更新；仅点保存不改变任何状态。
    """
    row = db.query(DocumentVersion).filter_by(
        document_id=document_id, version_id=version_id).first()
    if row is None:
        row = DocumentVersion(document_id=document_id, version_id=version_id,
                              title=title, status="ready")
        db.add(row)
    row.title = title
    row.document_type = document_type or row.document_type
    if scope is not None:
        row.scope = scope
    if parse_issues is not None:
        row.parse_issues = parse_issues
    row.source_available = source_available or row.source_available
    db.flush()
    return row


# ---------------------------------------------------------------- 结构化表
def save_structure(db: Session, structure: dict, *,
                   locations_confirmed: bool = True) -> None:
    """契约对象 → 逻辑表/分组/行/备注/内容节点（幂等，按 table_id 覆盖）。

    ``locations_confirmed=False``（管理员编辑过 Markdown、页码映射失效）时，
    不沿用解析期位置：行的 ``source_location`` 降级为未确认（None），
    但文档归属与结构本身照常保存。
    """
    document_id = structure["document_id"]
    version_id = structure["version_id"]
    table_id = structure["table_id"]
    db.query(TableRowRecord).filter_by(table_id=table_id).delete()
    db.query(TableGroupRecord).filter_by(table_id=table_id).delete()
    db.query(LogicalTableRecord).filter_by(table_id=table_id).delete()
    db.add(LogicalTableRecord(
        table_id=table_id, document_id=document_id, version_id=version_id,
        content_id=structure["content_id"], title=structure.get("title"),
        table_kind=structure.get("table_kind"),
        headers=structure["headers"], fragments=structure["fragments"],
        continuity_status=structure.get("continuity_status") or "complete",
        verification_status=structure.get("verification_status") or "unknown",
        review_flags=structure.get("review_flags") or [],
        section_path=structure.get("section_path") or []))
    for group in structure["groups"]:
        db.add(TableGroupRecord(
            group_id=group["group_id"], table_id=table_id,
            parent_group_id=group.get("parent_group_id"), label=group["label"],
            source_location=group.get("source_location") if locations_confirmed else None))
    for row in structure["rows"]:
        db.add(TableRowRecord(
            row_id=row["row_id"], table_id=table_id, group_id=row.get("group_id"),
            group_path=row.get("group_path") or [], row_order=row["row_order"],
            row_number=row.get("row_number"), cells=row["cells"],
            row_text=row["row_text"], inherited_cells=row.get("inherited_cells") or [],
            source_location=row.get("source_location") if locations_confirmed else None))
    # ★ ContentNode 以 content_id 为主键：重试发布（同内容重复入库）必须先删
    #   旧节点再插，否则 UNIQUE 冲突让重试直接失败（阶段一 C 幂等要求）。
    db.query(ContentNode).filter_by(
        content_id=_content_node_id(structure)).delete()
    db.add(ContentNode(
        content_id=_content_node_id(structure), document_id=document_id,
        version_id=version_id, type="table",
        section_path=structure.get("section_path") or [],
        source_location=structure["fragments"][0]["source_location"]
        if structure["fragments"] and locations_confirmed else None,
        text=None))


def load_table(db: Session, table_id: str) -> dict | None:
    """按契约形状读回一张逻辑表；不存在返回 None。"""
    table = db.get(LogicalTableRecord, table_id)
    if table is None:
        return None
    groups = db.query(TableGroupRecord).filter_by(table_id=table_id)\
        .order_by(TableGroupRecord.label).all()
    rows = db.query(TableRowRecord).filter_by(table_id=table_id)\
        .order_by(TableRowRecord.row_order).all()
    return {
        "table_id": table.table_id, "document_id": table.document_id,
        "version_id": table.version_id, "content_id": table.content_id,
        "title": table.title, "table_kind": table.table_kind,
        "headers": table.headers, "fragments": table.fragments,
        "continuity_status": table.continuity_status,
        "verification_status": getattr(table, "verification_status", None) or "unknown",
        "review_flags": getattr(table, "review_flags", None) or [],
        "section_path": table.section_path or [],
        "groups": [{"group_id": g.group_id, "table_id": g.table_id,
                    "parent_group_id": g.parent_group_id, "label": g.label,
                    "source_location": g.source_location} for g in groups],
        "rows": [{"row_id": r.row_id, "table_id": r.table_id, "group_id": r.group_id,
                  "group_path": r.group_path or [], "row_order": r.row_order,
                  "row_number": r.row_number, "cells": r.cells, "row_text": r.row_text,
                  "inherited_cells": r.inherited_cells or [],
                  "source_location": r.source_location} for r in rows],
    }


def iter_rows(db: Session, document_id: int, version_id: str, *,
              table_kind: str | None = None) -> list[TableRowRecord]:
    """按文档版本取数据行（可按表类型过滤）；不同文档/版本天然隔离。"""
    query = (db.query(TableRowRecord)
             .join(LogicalTableRecord, TableRowRecord.table_id == LogicalTableRecord.table_id)
             .filter(LogicalTableRecord.document_id == document_id,
                     LogicalTableRecord.version_id == version_id))
    if table_kind:
        query = query.filter(LogicalTableRecord.table_kind == table_kind)
    return query.order_by(TableRowRecord.table_id, TableRowRecord.row_order).all()


# ---------------------------------------------------------------- 入库挂点
def publish_in_session(db, document_id: int, content: str, title: str,
                       category: str = "", *, asset_id: str | None = None,
                       locations_confirmed: bool | None = None,
                       parse_issues: dict | None = None) -> dict:
    """在**调用方的事务/会话**里发布文档版本与层级结构（规格四.2）。

    由 ``indexing._add_document`` 在 writer_lock + mutation 窗口内调用：
    结构化数据与文档状态、版本同库同事务 —— 发布失败即整体回滚并标
    ``failed``，不存在"新索引 + 旧结构/缺失结构同时可查询"的窗口
    （向量与 SQL 不是跨存储原子：向量先行写入、SQL 回滚时版本不开放，
    引用回看按 source_sha256 校验自然降级，恢复方式为重新上传）。
    Markdown（无 PDF 资产）同样发布：来源状态如实表达为不可回看。
    """
    if not content.strip():
        return {"published": False, "reason": "empty_content"}
    version_id = hashlib.sha256(content.encode("utf-8")).hexdigest()
    asset = db.get(DocumentAsset, asset_id) if asset_id else None
    parsed_sha = asset.source_content_sha256 if asset else None
    if locations_confirmed is None:
        locations_confirmed = (parsed_sha is None) or (parsed_sha == version_id)
    from agent.core.scope import document_scope
    from documents.catalog.document_chunks import build_chunks

    publish_version(db, document_id, version_id, title,
                    document_type=None, scope=document_scope(title),
                    source_available=bool(asset) and Path(asset.storage_key).is_file(),
                    parse_issues=parse_issues)
    structures = []
    for unit in build_chunks(content, category, document_id=document_id,
                             version_id=version_id):
        table = unit.get("_table")
        if table and table["table_id"] not in {s["table_id"] for s in structures}:
            table["document_id"] = document_id
            table["version_id"] = version_id
            structures.append(table)
    for structure in structures:
        save_structure(db, structure, locations_confirmed=locations_confirmed)
    if asset is not None:
        asset.document_id, asset.version_id = document_id, version_id
    # A content hash may be published again after a newer revision.  Make the
    # selected revision explicit inside the same transaction instead of using
    # the row's original creation order as its publication order.
    db.query(DocumentVersion).filter(
        DocumentVersion.document_id == document_id,
        DocumentVersion.version_id != version_id,
        DocumentVersion.status == "ready",
    ).update({DocumentVersion.status: "superseded"}, synchronize_session="fetch")
    current = db.query(DocumentVersion).filter_by(
        document_id=document_id, version_id=version_id).one()
    current.status = "ready"
    return {"published": True, "document_id": document_id,
            "version_id": version_id, "tables": len(structures),
            "locations_confirmed": locations_confirmed}


def purge_document(db, document_id: int) -> None:
    """删除文档的结构化层级数据（文档删除时同步；版本表由 FK 级联）。"""
    from database.db import (LogicalTableRecord, TableGroupRecord,
                             TableRowRecord)
    table_ids = [t.table_id for t in db.query(LogicalTableRecord)
                 .filter_by(document_id=document_id).all()]
    if not table_ids:
        return
    db.query(TableRowRecord).filter(TableRowRecord.table_id.in_(table_ids))\
        .delete(synchronize_session=False)
    db.query(TableGroupRecord).filter(TableGroupRecord.table_id.in_(table_ids))\
        .delete(synchronize_session=False)
    db.query(LogicalTableRecord).filter(LogicalTableRecord.document_id == document_id)\
        .delete(synchronize_session=False)


def bind_parsed_document(title: str, *, asset_id: str | None = None,
                         document_id: int | None = None) -> dict:
    """独立会话版发布（脚本/补发布用）；生产入库走 ``publish_in_session``。"""
    from database.db import SessionLocal

    with SessionLocal() as db:
        if document_id is None:
            doc = db.query(Document).filter(Document.title == title).first()
            if doc is None:
                return {"published": False, "reason": "document_not_found"}
            document_id = doc.id
        doc = db.get(Document, document_id)
        if doc is None:
            return {"published": False, "reason": "document_not_found"}
        result = publish_in_session(db, document_id, doc.content or "", doc.title,
                                    doc.category or "", asset_id=asset_id)
        db.commit()
        return result


def SessionLocalBond():
    """独立短会话：资产登记不依赖调用方事务。"""
    from database.db import SessionLocal
    return SessionLocal()
