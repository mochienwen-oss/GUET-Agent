# fragments.py —— 长表格片段序列确认（方案 §6.1 / §6.3）
#
# 背景（Phase 0 实测）：一份培养方案的教学进程表会被 PDF 分页切成 11 个独立的
# 逻辑表，既有层只能标记「相邻页表格可能延续，跨页关系尚未确认」
# （continuity_status=unresolved），不会自动确认，也不会自动继承模块。
#
# 本模块只做一件事：给出**可复核的确认证据**，把「可能延续」变成
# confirmed / unconfirmed，供上层决定是否可以跨页继承模块归属。
#
# 确认条件（全部满足才算 confirmed）：
#   1. 同一章节（section_path 最后一级相同）；
#   2. 相邻页（下一片段的页码 = 上一片段页码 + 1）；
#   3. 表头签名一致（语义键 + 规范化列名逐列相同）——新页面表头不代表新模块，
#      但表头变了就意味着换了一张表；
#   4. 两片段之间没有正文段落（页标记不算正文）。
#
# 不满足 → unconfirmed：上层不得跨页继承模块，只能把课程标为"模块归属未确认"。
import re
import unicodedata

_COURSE_KEYS = {"course_code", "credits"}
_STAT_KEYS = {"module", "nature"}

#: 竖直排列的列名/模块名：CJK、数字、字母之间的换行是排版换行，不是词边界。
_JOIN_BREAK = re.compile(r"(?<=[\u4e00-\u9fa5\u3000-\u303f0-9A-Za-z])[ \t]*\n[ \t]*"
                         r"(?=[\u4e00-\u9fa5\u3000-\u303f0-9A-Za-z])")


def normalize_label(value) -> str:
    """列名 / 模块名规范化：NFKC + 合并竖排断行 + 去掉汉字之间的排版空格。"""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = _JOIN_BREAK.sub("", text)
    # 汉字之间的空格是排版（"学 分"），不是词边界；拉丁词之间的空格保留
    text = re.sub(r"(?<=[\u4e00-\u9fa5])[ \t]+(?=[\u4e00-\u9fa5])", "", text)
    return re.sub(r"\s+", " ", text).strip()


def page_index(markdown: str):
    """页标记 → [(offset_end, page_no)]，用于把 span 偏移映射成页码。"""
    marks = []
    for match in re.finditer(r"<!-- page (\d+) kind=[^>]*-->", markdown or ""):
        marks.append((match.end(), int(match.group(1))))
    return marks


def page_at(marks, offset: int) -> int:
    page = 1
    for end, number in marks:
        if end <= offset:
            page = number
        else:
            break
    return page


def header_signature(table: dict) -> tuple:
    """表头签名：语义键 + 规范化列名（按列顺序）。"""
    return tuple((h.get("semantic_key"), normalize_label(h.get("label")))
                 for h in table.get("headers") or [])


def table_kind(headers) -> str:
    """按语义键 + 列名判定表类型（不用表标题猜，不写死具体表格）。"""
    keys = {h.get("semantic_key") for h in headers or [] if h.get("semantic_key")}
    labels = [normalize_label(h.get("label")) for h in headers or []]
    if _COURSE_KEYS <= keys and "semester" in keys:
        return "course"
    if _STAT_KEYS <= keys and any(("学时数" in label or "学分数" in label)
                                  for label in labels):
        return "statistics"
    if "graduation_requirement" in keys or "supporting_courses" in keys:
        return "matrix"
    return "other"


def _prose_between(units, start: int, end: int) -> str:
    """两片段之间的正文（页标记/占位不算）：有正文说明不是同一张表。"""
    for unit in units:
        if unit.get("entity_type") != "text":
            continue
        span = unit.get("source_span") or [0, 0]
        if span[0] >= start and span[1] <= end:
            text = (unit.get("text") or "").strip()
            if text and not text.startswith("<!-- page"):
                return text[:40]
    return ""


def collect_fragments(units, markdown: str):
    """收集带表结构的分片并按出现顺序排序。

    返回 [{table_id, table, span, page, section, kind, header_signature}]
    """
    marks = page_index(markdown)
    fragments = []
    seen = set()
    for unit in units:
        table = unit.get("_table")
        if not table:
            continue
        table_id = table.get("table_id")
        if table_id in seen:
            continue
        seen.add(table_id)
        span = unit.get("source_span") or [0, 0]
        fragments.append({
            "table_id": table_id,
            "table": table,
            "span": [int(span[0]), int(span[1])],
            "page": page_at(marks, int(span[0])),
            "section": normalize_label((table.get("section_path") or [""])[-1]),
            "kind": table_kind(table.get("headers")),
            "header_signature": header_signature(table),
        })
    fragments.sort(key=lambda item: (item["span"][0], item["span"][1]))
    return fragments


def confirm_sequences(fragments, units):
    """为同章节的相邻片段标注延续状态。

    每个片段增加：
      continuation: start | confirmed | unconfirmed
      evidence:     {same_section, page_gap, header_match, prose_between}
      prev_table_id / next_table_id
    """
    for fragment in fragments:
        fragment.setdefault("continuation", "start")
        fragment.setdefault("evidence", {})

    by_section = {}
    for fragment in fragments:
        by_section.setdefault((fragment["kind"], fragment["section"]), []).append(fragment)

    for group in by_section.values():
        group.sort(key=lambda item: item["span"][0])
        for previous, following in zip(group, group[1:]):
            gap = following["page"] - previous["page"]
            between = _prose_between(units, previous["span"][1], following["span"][0])
            header_match = previous["header_signature"] == following["header_signature"]
            same_section = previous["section"] == following["section"]
            confirmed = header_match and gap == 1 and not between and same_section
            following["continuation"] = "confirmed" if confirmed else "unconfirmed"
            following["evidence"] = {
                "same_section": same_section,
                "page_gap": gap,
                "header_match": header_match,
                "prose_between": between,
                "prev_table_id": previous["table_id"],
                "prev_page": previous["page"],
            }
            following["prev_table_id"] = previous["table_id"]
            previous["next_table_id"] = following["table_id"]
    return fragments
