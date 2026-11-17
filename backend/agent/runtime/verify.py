# -*- coding: utf-8 -*-
"""确定性防幻觉校验（P4 verify 节点）。

只信 SQL 父集证据：回答里的引用号必须存在于本轮证据包；带「学分/学时」单位的
数值必须能在证据原文中找到（Decimal 归一）。违例→一次修复轮→仍败 fail-closed。
不做分数阈值裁判，不做语义猜测。
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from conversations.source_references import cited_ids

#: 带单位的数值主张（学分/学时），是幻觉最高发、也最易确定性对账的形态。
_UNIT_NUM = re.compile(r"(\d+(?:\.\d+)?)\s*(学分|学时)")

FAIL_CLOSED_REPLY = ("本轮回答未通过依据校验，已撤回；请换一种问法或提供相关文件，"
                     "我不能在缺乏可靠依据时给出具体数值或结论。")


def _norm(value: str) -> str | None:
    try:
        return str(Decimal(value).normalize())
    except (InvalidOperation, ValueError):
        return None


def _evidence_numbers(units) -> set:
    out = set()
    for u in units:
        for m in _UNIT_NUM.finditer(u.text or ""):
            n = _norm(m.group(1))
            if n is not None:
                out.add(n)
        # 裸数值也收录，供无单位但出现在表中的数字对账
        for m in re.finditer(r"\d+(?:\.\d+)?", u.text or ""):
            n = _norm(m.group(0))
            if n is not None:
                out.add(n)
    return out


def verify_answer(answer: str, units) -> list[dict]:
    """返回违例列表；空列表=通过。纯逻辑、可单测。"""
    violations = []
    valid = {u.citation_id for u in units}
    for c in sorted(cited_ids(answer) - valid):
        violations.append({"kind": "citation_out_of_range", "id": c})
    nums = _evidence_numbers(units)
    for m in _UNIT_NUM.finditer(answer or ""):
        n = _norm(m.group(1))
        if n is not None and n not in nums:
            violations.append({"kind": "number_not_in_evidence",
                               "value": m.group(1), "unit": m.group(2)})
    return violations


def repair_feedback(violations: list[dict]) -> str:
    parts = []
    for v in violations:
        if v["kind"] == "citation_out_of_range":
            parts.append("引用 [%s] 不在本轮资料中，删除或改用真实引用号。" % v["id"])
        else:
            parts.append("数值 %s%s 未在资料中出现，不得编造；只回答资料支持的数值。"
                         % (v["value"], v["unit"]))
    return ("上一轮回答未通过依据校验：" + " ".join(parts)
            + " 请仅依据所给资料重写回答，保留真实引用号。")