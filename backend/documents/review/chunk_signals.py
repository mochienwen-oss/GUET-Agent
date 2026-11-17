# -*- coding: utf-8 -*-
"""规章制度文本切块的确定性待审信号（spec §2b，七类，全部纯函数）。

切块用生产同一份实现（`indexing._build_index_units` → `build_chunks`），
审核台看到的就是入库会得到的东西。★ 信号只提示"这块可能切得不对"，
入不入索引由人裁决（document_chunk_rulings.json）。
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache

SEVERITY_HIGH = "high"
SEVERITY_MID = "mid"

_IMAGE_MARK = re.compile(r"!\[[^\]]*\]\([^)]+\)")


def content_type(text: str, block_type: str = "") -> str:
    """审核台内容分类：table / image / text。

    表格与入库 payload 的 block_type 同源；图片按图像标记占比识别
    （标记占块文本 60% 以上才算图片块，带插图的正文仍归文本）。
    """
    if block_type == "table":
        return "table"
    marks = _IMAGE_MARK.findall(text)
    if marks and sum(len(m) for m in marks) > 0.6 * max(len(text), 1):
        return "image"
    return "text"

signal_names = ("fragment_block", "mid_sentence_cut", "table_orphan", "article_gap",
                "page_residue", "near_duplicate", "char_anomaly", "ocr_unverified")

#: 「为什么待审」人话模板（spec §2b）：固定文案 + 信号参数插值
_REASON_TEMPLATES = {
    "fragment_block": "块仅 {chars} 字（阈值 80）——疑似表格残片或页脚碎块，检索价值存疑。",
    "mid_sentence_cut": "块尾在「…{tail}」处无句读截断——语义没切完整，尾句会残缺。",
    "table_orphan": "块内出现无表头的孤立表格行「{row}」——表格被从中间切开。",
    "article_gap": "块内条款从「第{prev}条」直接跳到「第{next}条」——"
                   "中间疑似整条被切进相邻块。",
    "page_residue": "块内混入页码/页眉「{residue}」——非正文内容，会污染检索。",
    "near_duplicate": "相邻两块内容重叠率 {ratio}%（阈值 60%）——overlap 异常，"
                      "同一句会被检索两次。",
    "char_anomaly": "块内发现 {count} 处乱码/控制字符（U+FFFD 等）——OCR 或转码损坏。",
    "ocr_unverified": "{flag}——预处理已显式打标（spec 铁律 §0.2：不确定即人工审核），"
                      "请对照 PDF 原页核验后再放行。",
}

#: 「第X条」中文数字（覆盖常见区间，超出百位按原文展示不转整数）
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
           "八": 8, "九": 9, "十": 10}
_SENT_END = "。；：！？」）!?\""
_PAGE_RE = re.compile(r"(?m)^\s*[—–-]\s*\d{1,3}\s*[—–-]\s*$")
_TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
_ARTICLE_RE = re.compile(r"第([一二三四五六七八九十百零\d]{1,7})条")
_BAD_CHAR_RE = re.compile(r"[\ufffd\u0000-\u0008\u000b\u000c\u000e-\u001f]")

MIN_BLOCK = 80          # fragment_block 阈值（字）
DUP_RATIO = 0.60        # near_duplicate 阈值（相邻块字符级重叠）
BAD_CHAR_MAX = 0        # char_anomaly：出现即报


def _cn2int(text: str) -> int | None:
    """简明中文数字转整数（十/十九/一百零八 这类常规写法）。"""
    text = text.strip()
    if text.isdigit():
        return int(text)
    if not text or any(ch not in _CN_NUM and ch not in "十百零" for ch in text):
        return None
    # 十=X10；A十B=10A+B；百位同理简化处理（规章条数 ≤ 一百九十九 已足够）
    if "百" in text:
        left, _, rest = text.partition("百")
        base = (_CN_NUM.get(left, 1)) * 100
        return base + (_cn2int(rest) or 0) if rest else base
    if "十" in text:
        left, _, rest = text.partition("十")
        return _CN_NUM.get(left, 1) * 10 + (_CN_NUM.get(rest, 0) if rest else 0)
    return _CN_NUM.get(text)


@lru_cache(maxsize=8)
def _split_units(text: str, category: str = "") -> tuple[tuple[str, tuple[str, ...], tuple[str, ...], str, tuple[int, int]], ...]:
    """生产切块函数的五元组视图 (text, heading_path, review_flags, block_type, source_span)。

    ★ review_flags 必须随块进入审核（铁律 §0.2）：扫描页 OCR 正文/占位块
      由预处理显式打标，这里丢掉它们 = 闭环断裂。
    ★ block_type 供审核台按内容分类（表格/文本/图片），与入库 payload 同源。
    ★ source_span 是块在解析 markdown 里的字符区间，供原文对照高亮定位。
    ★ category 必须与入库侧同值：它决定培养方案/规章制度的分段方式，
      两侧各用各的 category 会切出不同的块，人 verify 的 sha 在入库侧对不上号。
    """
    from agent.tools.search_regulations.scripts.index_ops.indexing import _build_index_units
    units = _build_index_units(text, category)
    return tuple((u["text"], tuple(u.get("heading_path") or ()),
                  tuple(u.get("review_flags") or ()),
                  u.get("block_type") or "paragraph",
                  tuple(u.get("source_span") or (0, 0))) for u in units)


_PAGE_MARK = re.compile(r"<!-- page (\d+) kind=")


def page_at(text: str, offset: int) -> int:
    """span 起点之前最近的页标记 → 页码（无标记返回 1）。"""
    page = 1
    for m in _PAGE_MARK.finditer(text):
        if m.start() > offset:
            break
        page = int(m.group(1))
    return page


def _signal(kind: str, index: int, text: str, **params) -> dict:
    return {
        "scope": "corpus", "kind": kind, "severity": SEVERITY_HIGH,
        "chunk_index": index, "chunk_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "char_count": len(text), "human_reason": _REASON_TEMPLATES[kind].format(**params),
    }


def fragment_block(index, text):
    if len(text.strip()) < MIN_BLOCK:
        return _signal("fragment_block", index, text, chars=len(text.strip()))
    return None


def mid_sentence_cut(index, text):
    tail = text.rstrip()
    if not tail or tail[-1] in _SENT_END:
        return None
    last_line = tail.rsplit("\n", 1)[-1].strip()
    if _TABLE_ROW_RE.match(last_line) or last_line.startswith(("-", "*", "|")):
        return None  # 表格行/列表项不算句中截断
    return _signal("mid_sentence_cut", index, text, tail=tail[-12:])


def table_orphan(units):
    found = []
    for index, (text, *_rest) in enumerate(units):
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if _TABLE_ROW_RE.match(line) and not _TABLE_SEP_RE.match(line):
                has_header = i > 0 and _TABLE_SEP_RE.match(lines[i - 1])
                if not has_header:
                    found.append(_signal("table_orphan", index, text, row=line.strip()[:20]))
                    break
    return found


def article_gap(index, text):
    seq = [(m.start(), _cn2int(m.group(1))) for m in _ARTICLE_RE.finditer(text)]
    seq = [(pos, n) for pos, n in seq if n is not None]
    for (pos1, n1), (_, n2) in zip(seq, seq[1:]):
        if n2 - n1 >= 2:
            return _signal("article_gap", index, text, prev=n1, next=n2)
    return None


def page_residue(index, text):
    m = _PAGE_RE.search(text)
    if m:
        return _signal("page_residue", index, text, residue=m.group(0).strip())
    return None


def near_duplicate(units):
    for index, (text, *_rest) in enumerate(units[1:], start=1):
        prev = units[index - 1][0]
        shared = len(set(prev) & set(text))
        denom = max(min(len(set(prev)), len(set(text))), 1)
        ratio = shared / denom
        if ratio > DUP_RATIO and len(prev) > MIN_BLOCK and len(text) > MIN_BLOCK:
            return _signal("near_duplicate", index, text,
                           ratio=round(ratio * 100))
    return None


def char_anomaly(index, text):
    count = len(_BAD_CHAR_RE.findall(text))
    if count > BAD_CHAR_MAX:
        return _signal("char_anomaly", index, text, count=count)
    return None


def ocr_unverified(index, text, flags):
    """预处理已打标的未核验块（扫描页 OCR 正文 / 失败页占位）→ 必须人工审核。"""
    if not flags:
        return None
    flag = flags[0]
    return {
        "scope": "corpus", "kind": "ocr_unverified", "severity": SEVERITY_HIGH,
        "chunk_index": index, "chunk_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "char_count": len(text),
        "human_reason": _REASON_TEMPLATES["ocr_unverified"].format(flag=flag),
        "review_flags": list(flags),
    }


def scan_document_text(text: str, category: str = "") -> list[dict]:
    """一篇文档的全部切块待审项（每块可命中多条信号）。"""
    if not text or not text.strip():
        return []
    units = _split_units(text, category)
    items: list[dict] = []
    for index, (unit_text, _heading, flags, _btype, _span) in enumerate(units):
        for sig in (fragment_block(index, unit_text),
                    mid_sentence_cut(index, unit_text),
                    article_gap(index, unit_text),
                    page_residue(index, unit_text),
                    char_anomaly(index, unit_text),
                    ocr_unverified(index, unit_text, flags)):
            if sig:
                items.append(sig)
    items.extend(table_orphan(units))
    dup = near_duplicate(units)
    if dup:
        items.append(dup)
    items.sort(key=lambda it: (it["chunk_index"], it["kind"]))
    return items


def document_units(text: str, category: str = "") -> list[list]:
    """一篇文档的切分单元五元组视图——审核台块身份与块长统计都用它。

    category 必须与入库侧一致，否则块 sha 错位（见 _split_units）。
    """
    if not text or not text.strip():
        return []
    return [list(u) for u in _split_units(text, category)]
