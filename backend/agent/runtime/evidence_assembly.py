# -*- coding: utf-8 -*-
"""Load source paragraphs from the stored document for grounded answers."""
from __future__ import annotations

from dataclasses import dataclass, field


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


def _parent_key(child: dict) -> tuple:
    return child.get("section_parent_id") or child.get("parent_id")


def select_by_budget(children: list[dict], budget_chars: int) -> list[dict]:
    """按排名取子块，累计「父集去重后」的估算规模不超预算。纯逻辑、可单测。

    子块本身很小，预算实际约束的是回读父集后的总量；这里先按子块顺序去重父集，
    逐个累加子块文本作保守估计，assemble 阶段再按真实父集大小二次裁剪。
    """
    seen, out, used = set(), [], 0
    for child in children:
        if child.get("block_type") == "table":
            continue
        key = _parent_key(child)
        if key in seen or key is None:
            continue
        seen.add(key)
        cost = len(child.get("text") or "")
        if out and used + cost > budget_chars:
            break
        out.append(child)
        used += cost
    return out


def _read_section(db, document_id, section_span: list) -> str:
    """文本父集=同标题整节：从 SQL 的 documents.content 按节边界回读。"""
    from database.db import Document
    from documents.catalog.document_chunks import prose_spans
    if document_id is None or not section_span or len(section_span) != 2:
        return ""
    doc = db.query(Document).filter(Document.id == int(document_id)).first()
    if doc is None or not doc.content:
        return ""
    a, b = section_span
    if 0 <= a < b <= len(doc.content):
        return "\n\n".join(doc.content[x:y].strip() for x, y in prose_spans(doc.content, a, b))
    return ""


def assemble_evidence(children: list[dict], budget_chars: int, db) -> list[EvidenceUnit]:
    """Resolve and budget the matched prose sections."""
    units: list[EvidenceUnit] = []
    seen: dict[tuple, EvidenceUnit] = {}
    used = 0
    for child in children:
        if child.get("block_type") == "table":
            continue
        key = _parent_key(child)
        if key is None:
            continue
        if key in seen:
            continue
        span = child.get("section_span") or child.get("source_span") or []
        text = _read_section(db, child.get("document_id"), span)
        if not text:
            continue
        if units and used + len(text) > budget_chars:
            break
        unit = EvidenceUnit(
            citation_id="S%d" % (len(units) + 1), block_type="paragraph",
            parent_id=str(key), document_id=child.get("document_id"),
            version_id=child.get("version_id") or child.get("source_sha256") or "",
            title=child.get("source") or child.get("title") or "",
            heading_path=child.get("heading_path") or [], text=text,
            source_span=span, score=child.get("score"))
        seen[key] = unit
        units.append(unit)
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