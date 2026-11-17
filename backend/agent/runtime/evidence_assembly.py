# -*- coding: utf-8 -*-
"""索引/答案分离 + 父子层级回读（P3）。

向量库只存「子索引」（利于命中的文本 + 关联 ID），不作为答案依据；
命中后凭 parent_id 从 SQL 回读「父集」——文本=同标题整节、表格=整表/模块组——
作为唯一答案数据源返回给模型。token 预算是唯一截断（无分数阈值）。

判别 schema：text 子块只带 section 锚点，table 子块才带 table_id/row_id，
互不混用（见 document_chunks.build_chunks 的 payload）。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class EvidenceUnit:
    """一个父集证据单元（答案数据源），携带定位 ID 与引用号。"""
    citation_id: str
    block_type: str                      # text / table
    parent_id: str
    document_id: int | None
    version_id: str
    title: str
    heading_path: list = field(default_factory=list)
    text: str = ""                       # 父集全文（SQL 回读），唯一答案依据
    table_id: str = ""
    row_ids: list = field(default_factory=list)
    completeness: str = "complete"       # complete / group_fallback / truncated
    source_span: list = field(default_factory=list)
    score: float | None = None


def _parent_key(child: dict) -> tuple:
    if child.get("block_type") == "table":
        return ("table", child.get("table_id") or child.get("parent_id"))
    return ("text", child.get("section_parent_id") or child.get("parent_id"))


def select_by_budget(children: list[dict], budget_chars: int) -> list[dict]:
    """按排名取子块，累计「父集去重后」的估算规模不超预算。纯逻辑、可单测。

    子块本身很小，预算实际约束的是回读父集后的总量；这里先按子块顺序去重父集，
    逐个累加子块文本作保守估计，assemble 阶段再按真实父集大小二次裁剪。
    """
    seen, out, used = set(), [], 0
    for child in children:
        key = _parent_key(child)
        if key in seen or key[1] is None:
            continue
        seen.add(key)
        cost = len(child.get("text") or "")
        if out and used + cost > budget_chars:
            break
        out.append(child)
        used += cost
    return out


def _render_table(db, table_id: str, group_path: list | None) -> tuple[str, list, str]:
    """从 SQL 回读整表（或模块组）渲染为文本。返回 (text, row_ids, completeness)。"""
    from database.db import LogicalTableRecord, TableRowRecord
    table = db.query(LogicalTableRecord).filter(
        LogicalTableRecord.table_id == table_id).first()
    if table is None:
        return "", [], "truncated"
    headers = table.headers or []
    header_line = " | ".join(str(h.get("text") or "") for h in headers)
    rows = (db.query(TableRowRecord)
            .filter(TableRowRecord.table_id == table_id)
            .order_by(TableRowRecord.row_order).all())
    completeness = "complete"
    if group_path:
        scoped = [r for r in rows if (r.group_path or [])[:len(group_path)] == group_path]
        if scoped:
            rows = scoped
            completeness = "group_fallback"
    lines = [header_line] if header_line else []
    row_ids = []
    for r in rows:
        lines.append(r.row_text or "")
        row_ids.append(r.row_id)
    return "\n".join(lines), row_ids, completeness


def _read_section(db, document_id, section_span: list) -> str:
    """文本父集=同标题整节：从 SQL 的 documents.content 按节边界回读。"""
    from database.db import Document
    if document_id is None or not section_span or len(section_span) != 2:
        return ""
    doc = db.query(Document).filter(Document.id == int(document_id)).first()
    if doc is None or not doc.content:
        return ""
    a, b = section_span
    if 0 <= a < b <= len(doc.content):
        return doc.content[a:b]
    return ""


def assemble_evidence(children: list[dict], budget_chars: int, db) -> list[EvidenceUnit]:
    """子命中 → 凭 ID 回读 SQL 父集，产出证据包（唯一答案源）。

    同一父集只回读一次；整表超预算时降级到子块所在模块组；文本回读整节。
    """
    units: list[EvidenceUnit] = []
    seen: dict[tuple, EvidenceUnit] = {}
    used = 0
    for child in children:
        key = _parent_key(child)
        if key[1] is None:
            continue
        if key in seen:
            continue
        block_type = "table" if key[0] == "table" else "text"
        if block_type == "table":
            # 父集默认=整表；仅当超预算才降级到子块所在模块组。
            text, row_ids, completeness = _render_table(db, key[1], None)
            if text and used + len(text) > budget_chars and units:
                text, row_ids, completeness = _render_table(
                    db, key[1], child.get("group_path") or None)
        else:
            text = _read_section(db, child.get("document_id"),
                                 child.get("section_span") or [])
            row_ids, completeness = [], "complete"
        if not text:
            continue
        if units and used + len(text) > budget_chars:
            break
        unit = EvidenceUnit(
            citation_id="S%d" % (len(units) + 1), block_type=block_type,
            parent_id=str(key[1]), document_id=child.get("document_id"),
            version_id=child.get("version_id") or child.get("source_sha256") or "",
            title=child.get("source") or child.get("title") or "",
            heading_path=child.get("heading_path") or [], text=text,
            table_id=key[1] if block_type == "table" else "",
            row_ids=row_ids, completeness=completeness,
            source_span=child.get("source_span") or [], score=child.get("score"))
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