"""有界单元格文本规范化（任务 A，纯函数）。

目标：结构化字段、检索文本与模型可见值使用正常横排；**只**折叠可判定为排版
造成的竖排/断行，保留真正有语义的换行、英文空格与分隔符。原表空白、零值和
未识别必须区分（契约 2.3 CellValue.state）。

边界（规格 3.2）：
- 不做无条件 ``replace('\\n', '')``；
- 「学\\n分」「必\\n修」「专业类\\n基础课\\n程」是排版竖排 → 折叠；
- 「计算机网络\\n操作系统」（两门课名）「Data\\nStructure」（英文条目）不是
  排版竖排 → 原样保留，不得合并；
- 无法判定时不猜：保留原样并允许回看来源。
"""
from __future__ import annotations

import re
import unicodedata

#: 竖排折叠判据：每一行都极短且不含分隔/字母数字时才允许折叠。
#: 「计算机网络」(5 字) 一行就超过该阈值，因此两门课名不会被误并。
MAX_VERTICAL_LINE = 3
MAX_VERTICAL_TOTAL = 12

#: 出现即放弃折叠的字符：标点、分隔符、空白类与 ASCII 字母数字。
#: 这些几乎总是语义边界（条目、单位、英文、日期）而非排版断行。
_NO_FOLD = set("、，。；：？！（）《》〈〉“”‘’·…-—_/|\\ \t"
               "0123456789"
               "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")

BLANK = "blank"
AVAILABLE = "available"
UNRESOLVED = "unresolved"

#: 括号对：断行落在未闭合括号内部时几乎必然是排版断行（如
#: 「数据结构与算法(外文教\n材)」），拼接不损失语义；括号外的换行
#: （「计算机网络\n操作系统」两门课）不受影响。
_OPEN = "（《【“‘<(["
_CLOSE = "））》】”‘>)]"

_NUMERIC_CONTEXTS = {"credits", "hours_total", "hours_theory", "hours_lab", "hours_practice",
                     "学分", "总学时", "理论学时", "实验学时", "实践学时"}


def _join_broken_lines(value: str) -> str:
    out, depth = [], 0
    for ch in value:
        if ch == "\n" and depth > 0:
            continue
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth = max(0, depth - 1)
        out.append(ch)
    return "".join(out)


def _is_vertical_layout(lines: list[str]) -> bool:
    """全部行都短、纯 CJK、无标点/字母数字 → 判定为排版竖排。"""
    if len(lines) < 2:
        return False
    total = 0
    for line in lines:
        stripped = line.strip()
        total += len(stripped)
        if not stripped or len(stripped) > MAX_VERTICAL_LINE:
            return False
        if any(ch in _NO_FOLD for ch in stripped):
            return False
        if not all(ord(ch) >= 0x2E80 for ch in stripped):
            return False
    return total <= MAX_VERTICAL_TOTAL


def normalize_cell_text(text: str | None, *, context: str | None = None) -> dict:
    """单元格文本 → 规范化值与状态。

    返回 ``{"value": str|None, "state": BLANK|AVAILABLE|UNRESOLVED,
    "folded": bool, "raw": str}``。不覆盖原文：``raw`` 始终是输入的原始
    字符串。仅在已确认的数值列中合并小数内部的排版换行。
    """
    raw = text if text is not None else ""
    if not raw.strip():
        return {"value": None, "state": BLANK, "folded": False, "raw": raw}
    # NFKC：修「康熙部首」类污染（⼀→一），不改变可见字符语义。
    value = unicodedata.normalize("NFKC", raw)
    if (context in _NUMERIC_CONTEXTS
            and re.fullmatch(r"\s*[+-]?\d+\.\d*[ \t]*\n[ \t]*\d+\s*", value)):
        return {"value": re.sub(r"\s+", "", value), "state": AVAILABLE,
                "folded": True, "raw": raw}
    lines = value.split("\n")
    if _is_vertical_layout(lines):
        return {"value": "".join(line.strip() for line in lines),
                "state": AVAILABLE, "folded": True, "raw": raw}
    joined = _join_broken_lines(value)
    return {"value": joined, "state": AVAILABLE,
            "folded": joined != value, "raw": raw}


def parse_number(value: str | None) -> dict:
    """把**确为数字**的横排值转成 number；其余原样。

    契约 2.3：数字 0 只有原文确为 0 时才是 0（``"0" -> 0``）；
    空白与未知不进入本函数（由 normalize_cell_text 判定）。
    """
    if value is None:
        return {"value": None, "state": BLANK}
    text = value.strip()
    if not text:
        return {"value": None, "state": BLANK}
    try:
        number = float(text)
    except ValueError:
        return {"value": text, "state": AVAILABLE}
    if number.is_integer():
        number = int(number)
    return {"value": number, "state": AVAILABLE}
