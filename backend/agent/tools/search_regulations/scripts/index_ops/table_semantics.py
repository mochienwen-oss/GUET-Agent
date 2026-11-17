"""表格业务语义助手（任务 C）：课程表判定、行投影、要求类备注。

放在 index_ops 旁而不是查询工具里：入库切块（document_chunks）与
``course_query``（结构化查询）共用同一套语义键口径，避免两处漂移。
"""
from __future__ import annotations

#: 节路径命中即视为课程进程表（业务判定，通用切分层不做此推断）。
COURSE_TABLE_SECTION_MARKS = ("教学进程计划表",)

#: 数值语义键（与 documents.catalog.table_structure.NUMERIC_KEYS 一致）。
_NUMERIC_KEYS = {"credits", "hours_total", "hours_theory", "hours_lab", "hours_practice"}


def project_row(headers: list[dict], cells: dict) -> dict:
    """行 cells（按 header_id）→ 按语义键/标签的投影 ``{key: cell}``。

    headers 形如 ``table_structure`` 的 ``headers`` 节点（含 header_id /
    semantic_key / label）。语义键缺失时退回列标签；同键多列时保留列表。
    空白单元格原样保留（state=blank, value=None），不补 0。
    """
    out: dict = {}
    for header in headers or []:
        cell = cells.get(header.get("header_id"))
        if cell is None:
            continue
        key = header.get("semantic_key") or header.get("label")
        if not key:
            continue
        projected = {"value": cell.get("value"), "state": cell.get("state")}
        if key in out and out[key] != projected:
            existing = out[key]
            out[key] = existing if isinstance(existing, list) else [existing]
            out[key].append(projected)
        else:
            out[key] = projected
    return out
