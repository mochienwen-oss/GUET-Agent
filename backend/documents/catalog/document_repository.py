"""Store original document assets and publish their current text revision."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

from sqlalchemy.orm import Session

from core.config import settings
from database.db import Document, DocumentAsset, DocumentVersion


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


def publish_in_session(db, document_id: int, content: str, title: str,
                       category: str = "", *, asset_id: str | None = None,
                       locations_confirmed: bool | None = None,
                       parse_issues: dict | None = None) -> dict:
    """Publish the document revision and bind its source asset in the caller's transaction."""
    if not content.strip():
        return {"published": False, "reason": "empty_content"}
    version_id = hashlib.sha256(content.encode("utf-8")).hexdigest()
    asset = db.get(DocumentAsset, asset_id) if asset_id else None
    parsed_sha = asset.source_content_sha256 if asset else None
    if locations_confirmed is None:
        locations_confirmed = (parsed_sha is None) or (parsed_sha == version_id)
    from agent.core.scope import document_scope

    publish_version(db, document_id, version_id, title,
                    document_type=None, scope=document_scope(title),
                    source_available=bool(asset) and Path(asset.storage_key).is_file(),
                    parse_issues=parse_issues)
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
            "version_id": version_id,
            "locations_confirmed": locations_confirmed}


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
