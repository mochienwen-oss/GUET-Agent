# -*- coding: utf-8 -*-
"""Read source passages and eligible table rows for grounded answers."""
from __future__ import annotations

from dataclasses import dataclass, field

from knowledge.catalog.table_chunks import TABLE_PROOF_FIELDS, table_index_proof


@dataclass
class EvidenceUnit:
    """一个父集证据单元（答案数据源），携带定位 ID 与引用号。"""
    citation_id: str
    block_type: str
    parent_id: str
    document_id: int | None
    version_id: str
    title: str
    heading_path: list = field(default_factory=list)
    text: str = ""                       # 父集全文（SQL 回读），唯一答案依据
    source_span: list = field(default_factory=list)
    score: float | None = None
    row_id: str = ""
    row_number: int | None = None


def _uses_source_span(child: dict) -> bool:
    from knowledge.catalog.document_chunks import VERSION

    return child.get("block_type") == "table" or child.get("chunking_version") in {VERSION, "structure-evidence/2"}


def _parent_key(child: dict) -> str | None:
    if child.get("block_type") == "table" and not any(child.get(field) for field in TABLE_PROOF_FIELDS):
        return None
    if _uses_source_span(child) and child.get("chunk_id"):
        return child["chunk_id"]
    return child.get("section_parent_id") or child.get("parent_id")


def _read_section(db, document_id, section_span: list, child: dict | None = None) -> str:
    """Read the matching SQL span without expanding automatically screened blocks."""
    from hashlib import sha256
    from database.db import Document
    from knowledge.catalog.document_chunks import VERSION, clean_source_prose, prose_spans
    if document_id is None or not section_span or len(section_span) != 2:
        return ""
    doc = db.query(Document).filter(Document.id == int(document_id)).first()
    if doc is None or not doc.content:
        return ""
    if child is not None and (doc.source_metadata or {}).get("auto_quality") is True and (
            child.get("chunking_version") != VERSION
            or section_span != child.get("source_span")
            or sha256(doc.content.encode("utf-8")).hexdigest() != child.get("source_sha256")):
        return ""
    a, b = section_span
    if 0 <= a < b <= len(doc.content):
        return "\n\n".join(filter(None, (
            clean_source_prose(doc.content[x:y]) for x, y in prose_spans(doc.content, a, b)
        )))
    return ""


def _reviewed_table_rows(db, document_id, expected_hash):
    """Reconstruct table rows and recheck the document's publication policy."""
    from hashlib import sha256

    from database.db import Document
    from knowledge.catalog.document_chunks import build_chunks
    from knowledge.review.rulings_store import chunk_decisions, chunk_review_sha

    doc = db.get(Document, document_id)
    if not doc or not doc.content or sha256(doc.content.encode("utf-8")).hexdigest() != expected_hash:
        return {}
    auto_quality = (doc.source_metadata or {}).get("auto_quality") is True
    decisions = chunk_decisions()
    rows = {}
    for unit in build_chunks(doc.content, doc.category or ""):
        if unit["block_type"] != "table":
            continue
        review_sha = chunk_review_sha(unit)
        action = decisions.get(review_sha, {}).get("action")
        proof = table_index_proof(unit, action, review_sha, auto_quality=auto_quality)
        if proof:
            proofs = [proof]
            # An unchanged row stays available when a human confirms its existing
            # automatic publication before the next reindex refreshes the proof.
            if action == "verify":
                automatic = table_index_proof(unit, None, review_sha, auto_quality=auto_quality)
                if automatic:
                    proofs.append(automatic)
            rows[unit["chunk_id"]] = (unit, proofs)
    return rows


def assemble_evidence(children: list[dict], budget_chars: int, db) -> list[EvidenceUnit]:
    """Read the matched passage or eligible table row reconstructed from SQL."""
    units: list[EvidenceUnit] = []
    seen = set()
    table_rows = {}
    used = 0
    for child in children:
        key = _parent_key(child)
        if key is None or key in seen:
            continue
        document_id = child.get("document_id")
        version_id = child.get("version_id") or child.get("source_sha256") or ""
        table = child.get("block_type") == "table"
        row_id = ""
        row_number = None
        if table:
            if document_id is None or not version_id:
                continue
            identity = (int(document_id), version_id)
            if identity not in table_rows:
                table_rows[identity] = _reviewed_table_rows(db, *identity)
            match = table_rows[identity].get(key)
            if match is None:
                continue
            unit, proofs = match
            if not any(child.get(field) == sha for field, sha in proofs):
                continue
            text, span = unit["text"], unit["source_span"]
            row_id, row_number = unit["row_id"], unit["row_number"]
        else:
            span = (child.get("source_span") if _uses_source_span(child) else
                    child.get("section_span") or child.get("source_span")) or []
            text = _read_section(db, document_id, span, child)
        if not text:
            continue
        if units and used + len(text) > budget_chars:
            break
        units.append(EvidenceUnit(
            citation_id="S%d" % (len(units) + 1), block_type="table" if table else "paragraph",
            parent_id=str(key), document_id=document_id, version_id=version_id,
            title=child.get("source") or child.get("title") or "",
            heading_path=child.get("heading_path") or [], text=text,
            source_span=span, score=child.get("score"), row_id=row_id, row_number=row_number))
        seen.add(key)
        used += len(text)
    return units


def evidence_message(units: list[EvidenceUnit]) -> str:
    """把证据包渲染为模型可见的依据文本（带引用号），数值只来自 SQL 父集。"""
    blocks = []
    for u in units:
        head = "[%s] 《%s》" % (u.citation_id, u.title)
        if u.heading_path:
            head += " " + " / ".join(str(p) for p in u.heading_path)
        blocks.append(head + "\n" + u.text)
    return "\n\n".join(blocks)
