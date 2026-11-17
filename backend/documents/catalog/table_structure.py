"""层级表格结构建模（任务 A，纯函数；不访问数据库或模型）。

把 ``document_chunks.table_grid()`` 已保留的网格（rowspan/colspan/空白/重复值）
提升为规格第 2 节的契约：共享表头只存一次、行分组按层级、数据行只存自身
字段、表外说明是独立节点。**不**把空白自动向下填充成「原文每行都有」，
不同单元格即使文字相同也不去重。

所有进入结构化字段与检索文本的值均经 ``text_normalization`` 横排化；
来源位置由调用方传入（``source_location``），本模块不造页码。
"""
from __future__ import annotations

import hashlib
import re

from documents.catalog.text_normalization import (
    AVAILABLE, BLANK, normalize_cell_text, parse_number,
)


def _id(*parts) -> str:
    """与 document_chunks._id 同算法（sha256 前 24 hex）；独立定义避免循环导入。"""
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:24]

#: 说明行文本标记：用于识别要整行丢弃的说明/小计/要求行。
_SUBTOTAL_MARKS = ("小计", "合计")
_REQUIREMENT_MARKS = ("要求",)

#: 说明行开头词：真说明行要么命中其一，要么整行文本不含课程码（见下方
#: full_width_note 的「课程子行错位护栏」）。
_NOTE_HEAD_WORDS = ("要求学分", "小计", "合计", "要求子模块数", "备注",
                    "主管", "打印", "温馨提示", "★")

#: 6 位连续数字=课程代码形状（前导零课程码如 000130）。课程子行错位护栏
#: 用它把课程数据行挡回数据行；环视断言防把更长编号（20251109）当码。
_COURSE_CODE_RE = re.compile(r"(?<!\d)\d{6}(?!\d)")

#: 已确认语义的列标题 → semantic_key（规格 2.2；确认不了就 None，不猜）。
SEMANTIC_KEYS = {
    "课程代码": "course_code", "课程名称": "course_name", "学分": "credits",
    "总学时": "hours_total", "理论学时": "hours_theory", "实验学时": "hours_lab",
    "实践学时": "hours_practice", "开课学期": "semester", "课程性质": "nature",
    "课程类别": "category", "是否必修": "required", "开课部门": "department",
    "类别": "category",   # 认定办法/测评表等短表的常见列名
    "毕业要求": "graduation_requirement", "分解指标": "indicator",
    "支撑课程": "supporting_courses", "备注": "note", "考核方式": "assessment",
    "课程模块": "module", "课程性质/类别": "nature_category",
}

#: 通用表格仍只检查行首两列；显式「课程模块」表头覆盖的其他列也参与分组。
GROUP_MAX_COLS = 2
#: 行分组标签是短模块名；超过此长度的合并格（如支撑矩阵的毕业要求全文）
#: 不建模为分组，避免把矩阵逐行拆成数百个伪分组。
GROUP_LABEL_MAX_CHARS = 40
#: 单行模块格（rowspan=1）只在标签像模块名时才建组：跨页续表的模块列常把
#: 一个零课程模块压成一行（例如「其他通识必修课」），漏掉它会让下一行失去
#: 父路径。纯数字/课程码/说明行标签不能过关。
_SINGLE_ROW_MODULE_ENDINGS = (
    "课程", "模块", "课", "环节", "教育", "实践", "任选", "限选", "测试", "教学",
)

#: 只有这些语义**确为数值**的列才转 number；课程代码等保持字符串（契约 2.4，
#: "030086" 不得被解析成 30886 丢掉前导零）。未知语义一律保留原值，不猜。
NUMERIC_KEYS = {"credits", "hours_total", "hours_theory", "hours_lab", "hours_practice"}

BLANK_TEXT = "〔空白，原表未填写〕"
#: OCR 未识别格：可能是漏识别、合并单元格或原表确实为空 —— **不得**断言
#: 「原表未填写」（阶段一问题 1）；人工核对后可改为真实空白或补值。
UNRECOGNIZED = "unrecognized"
UNRECOGNIZED_TEXT = "〔OCR 未识别，待人工核对〕"


def _cell_of(grid, row0: int, col0: int):
    return grid.get((row0, col0))


def _label_of(cell) -> str:
    if cell is None:
        return ""
    return normalize_cell_text(cell.get("text"))["value"] or ""


def _single_row_module_label(label: str) -> bool:
    """单行模块格的标签是否可信为模块名（保守：宁缺勿错）。"""
    text = (label or "").replace("\n", "").strip()
    if len(text) < 3 or len(text) > GROUP_LABEL_MAX_CHARS:
        return False
    if text.startswith(_NOTE_HEAD_WORDS):
        return False
    if any(mark in text for mark in ("要求学分", "小计", "合计", "备注")):
        return False
    if _COURSE_CODE_RE.search(text):
        return False
    if not re.search(r"[\u4e00-\u9fff]", text):
        return False
    return text.endswith(_SINGLE_ROW_MODULE_ENDINGS)


#: 内容可信状态（规格阶段一 A.2，与 continuity_status 的**范围完整性**正交）：
#: - unverified：内容来自 OCR 识别且未经人工核对（data-unverified 标记）；
#: - verified：管理员明确确认过（data-verified 标记，管理端「标记已核对」写入）；
#: - unknown：无可靠依据表态（文字层解析等），不自动当作已核验。
VERIFIED, UNVERIFIED, UNKNOWN = "verified", "unverified", "unknown"
#: OCR 待核验标记（scan_ocr 写 <th data-unverified>，table_grid 转成 flag）。
_OCR_UNVERIFIED_MARK = "OCR"
#: 人工确认标记（管理端把 data-unverified 换成 data-verified 后的 flag）。
_VERIFIED_MARK = "经人工核对"


def verification_status_of(review_flags: list[str] | None) -> str:
    """从 review_flags 推导内容可信状态。两者并存时取更保守的 unverified。"""
    flags = review_flags or []
    if any(_OCR_UNVERIFIED_MARK in f and "待人工核验" in f for f in flags):
        return UNVERIFIED
    if any("需重新核验" in f for f in flags):
        # 确认后内容又被编辑：确认失效（阶段一问题 4），回退待核验。
        return UNVERIFIED
    if any(_VERIFIED_MARK in f for f in flags):
        return VERIFIED
    return UNKNOWN


def build_table_structure(grid, cells, nrows: int, width: int, headers: int, *,
                          document_id, version_id: str, content_id: str,
                          section_path: list[str], source_location: dict | None = None,
                          table_kind: str | None = None, title: str | None = None,
                          continuity_status: str = "complete",
                          review_flags: list[str] | None = None) -> dict:
    """网格 → 规格第 2 节契约（LogicalTable + Header/TableGroup/TableRow）。

    ``headers`` 沿用 ``table_grid`` 口径：0 表示表头未确认（首行是数据行，
    此时生成合成列头，不猜测语义字段）。说明行整行丢弃，只留行号
    （``note_rows``）供分组向下扩展判定停止线。
    """
    table_id = _id(document_id, content_id, "table", source_location or "")

    # ---- 表头（共享定义，仅一份）------------------------------------
    header_nodes: list[dict] = []
    header_by_cell: dict[str, dict] = {}
    if headers > 0:
        for r in range(headers):
            seen: set[str] = set()
            for c in range(width):
                cell = _cell_of(grid, r, c)
                if cell is None or cell["cell_id"] in seen:
                    continue
                seen.add(cell["cell_id"])
                label = _label_of(cell)
                parent_cell = _cell_of(grid, r - 1, c) if r > 0 else None
                node = {
                    "header_id": _id(document_id, table_id, "header", cell["cell_id"]),
                    "label": label or None,          # 无法确认的表头不猜语义
                    "parent_header_id": (header_by_cell.get(parent_cell["cell_id"], {})
                                         .get("header_id")) if parent_cell else None,
                    "column_order": c + 1,
                    "columns": [cc + 1 for cc in range(width)
                                if _cell_of(grid, r, cc) is cell],
                    "semantic_key": SEMANTIC_KEYS.get(label),
                    "explicit": bool(cell.get("explicit_th")),
                    "row": r + 1,
                }
                header_by_cell[cell["cell_id"]] = node
                header_nodes.append(node)
    else:
        # 表头未确认：合成列头占位（label=None），行文本退回「列N」口径。
        for c in range(width):
            header_nodes.append({
                "header_id": _id(document_id, table_id, "header", "synthetic", c),
                "label": None, "parent_header_id": None,
                "column_order": c + 1, "columns": [c + 1],
                "semantic_key": None, "explicit": False, "row": 0,
                "synthetic": True,
            })
    header_nodes.sort(key=lambda h: (h.get("row", 0), h["column_order"]))
    header_for_col: dict[int, dict] = {}
    for node in header_nodes:
        for col in node["columns"]:
            # 最深的表头行覆盖该列（多级表头取叶子）。
            if col not in header_for_col or node.get("row", 0) >= header_for_col[col].get("row", 0):
                header_for_col[col] = node
    if headers > 1:
        # 竖排多行表头带：叶子格只是标签片段（理/论/学/时），单格标签映射
        # 不到语义键。按列拼接带内全部格文本得到整列标签，用拼接结果解析
        # 语义键；叶子格的物理 label 保持原样（不虚构结构）。
        for col, node in header_for_col.items():
            if node.get("synthetic") or node.get("semantic_key"):
                continue
            parts, seen = [], set()
            for r in range(headers):
                covering = _cell_of(grid, r, col - 1)
                if covering is None or covering["cell_id"] in seen:
                    continue
                seen.add(covering["cell_id"])
                parts.append(_label_of(covering))
            joined = "".join(parts).replace("\n", "")
            if joined in SEMANTIC_KEYS:
                node["semantic_key"] = SEMANTIC_KEYS[joined]
    # 合并大格的表头可能不覆盖全部列：未覆盖列补**合成列头**（label=None
    # 不猜语义），行数据不丢 —— 检索块仍可回查这些列。
    for c in range(width):
        if (c + 1) not in header_for_col:
            implicit = {"header_id": _id(document_id, table_id, "header", "implicit", c),
                        "label": None, "parent_header_id": None,
                        "column_order": c + 1, "columns": [c + 1],
                        "semantic_key": None, "explicit": False, "row": 0,
                        "synthetic": True}
            header_nodes.append(implicit)
            header_for_col[c + 1] = implicit

    # ---- 行分组（来自真实的合并单元格，rowspan 物化到行）------------
    #: 显式「课程模块」表头覆盖的列（1 基）：「要求学分」整行说明的判定要用到。
    module_columns = {col for col, header in header_for_col.items()
                      if header.get("semantic_key") == "module"}
    groups: list[dict] = []
    group_by_cell: dict[str, dict] = {}
    group_columns = sorted(set(range(min(GROUP_MAX_COLS, width))) | {
        col - 1 for header in header_nodes if header.get("semantic_key") == "module"
        for col in header["columns"]})
    for c in group_columns:
        for r in range(headers, nrows):
            cell = _cell_of(grid, r, c)
            if (cell is None or cell["cell_id"] in group_by_cell
                    or cell.get("row") != r + 1):
                continue
            # 竖排模块名在单元格里是换行分隔的单字；分组标签是语义名，不是版面。
            label = _label_of(cell).replace("\n", "")
            if not label or len(label) > GROUP_LABEL_MAX_CHARS:
                # 支撑矩阵的「毕业要求/分解指标」格是长文本合并格：行仍继承它的
                # 文本（_row 口径），但不建模为行分组 —— 分组是短模块名。
                continue
            if cell.get("rowspan", 1) < 2:
                # ★ 跨页续表的零课程模块常是单行格（「其他通识必修课」）：
                #   只在显式「课程模块」表头覆盖的列、且标签确实像模块名时建组。
                header = header_for_col.get(c + 1)
                if (header is None or header.get("semantic_key") != "module"
                        or not _single_row_module_label(label)):
                    continue
            parent = next((group_by_cell[other["cell_id"]]
                           for left in reversed(group_columns) if left < c
                           if (other := _cell_of(grid, r, left))
                           and other["cell_id"] in group_by_cell), None)
            group = {
                "group_id": _id(document_id, table_id, "group", cell["cell_id"]),
                "table_id": table_id,
                "parent_group_id": parent["group_id"] if parent else None,
                "label": label, "column": c + 1,
                "row_start": r + 1, "row_end": r + cell["rowspan"],
                "source_location": source_location,
            }
            groups.append(group)
            group_by_cell[cell["cell_id"]] = group
    groups.sort(key=lambda g: (g["column"], g["row_start"]))
    # ★ 竖排标签碎片重组：微行距格线的 PDF（行高 ~9pt）把竖排模块名拆成
    #   逐字/逐段 rowspan=2 格——「通/识/必/修/课/程」六个格各自成组，
    #   模块名成了单字符。同列相邻（row_end+1==row_start）的组是同一
    #   标签的连续堆叠（不同模块的标签带之间隔着课程行/备注行，不会
    #   零距离相邻），按列序拼接。护栏有三：进来的片段长度 ≤4（完整
    #   模块名更长，相邻的独立模块格绝不能互并）；片段边界不落在数字
    #   上（支撑矩阵的「1.1/1.2」编号格是相邻堆叠的独立指标）；拼接
    #   结果 ≤ GROUP_LABEL_MAX_CHARS。
    merged_groups: list[dict] = []
    old_to_new: dict[str, str] = {}
    # 竖排字符链拼出的最长真实模块名（「大学英语3、大学英语4、高阶替换课程」=18 字）。
    # 上限防的是相邻的三个类别标签连排（「艺术史论类艺术鉴赏和评论类…」=21 字被并成一条）。
    _fragment_chain_max = 18
    for g in groups:
        prev = merged_groups[-1] if merged_groups else None
        # ★ PDF 转换器有时把同一模块名逐行重复输出，而不是一个 rowspan 格：
        #   同列相邻、标签完全相同 → 视为同一组，只延长 row_end（不重复拼名）。
        same_label = (prev is not None and prev["column"] == g["column"]
                      and prev["row_end"] + 1 == g["row_start"]
                      and prev["label"] == g["label"]
                      and _single_row_module_label(g["label"]))
        fragment = (prev is not None and prev["column"] == g["column"]
                    and prev["row_end"] + 1 == g["row_start"]
                    and len(g["label"]) <= 4
                    and not prev["label"][-1:].isdigit()
                    # 下段以数字开头 = 列表型标签被竖切开半（「…大学英语」+「3、」），
                    # 恰是要拼的情形；独立编号格（「1.1」「培养目标1」）由上一段
                    # 尾字符是数字这条护栏挡住。
                    and len(prev["label"]) + len(g["label"]) <= _fragment_chain_max)
        if same_label or fragment:
            old_to_new[g["group_id"]] = prev["group_id"]
            if not same_label:
                prev["label"] += g["label"]
            prev["row_end"] = g["row_end"]
            for cid, grp in list(group_by_cell.items()):
                if grp["group_id"] == g["group_id"]:
                    group_by_cell[cid] = prev
        else:
            merged_groups.append(g)
    groups = merged_groups
    for g in groups:
        if g.get("parent_group_id") in old_to_new:
            g["parent_group_id"] = old_to_new[g["parent_group_id"]]

    def _row_groups(r0: int) -> list[dict]:
        found = []
        for c in group_columns:
            cell = _cell_of(grid, r0, c)
            group = group_by_cell.get(cell["cell_id"]) if cell else None
            if group:
                found.append(group)
        return found

    # ---- 数据行（只存自身字段）；说明行整行丢弃，只记行号 -----------
    rows: list[dict] = []
    note_rows: set[int] = set()
    row_order = 0
    for r in range(headers, nrows):
        row_groups = _row_groups(r)
        cells_in_row, seen = [], set()
        for c in range(width):
            cell = _cell_of(grid, r, c)
            if cell is None or cell["cell_id"] in seen:
                continue
            seen.add(cell["cell_id"])
            cells_in_row.append(cell)
        own_cells = [c for c in cells_in_row if c["row"] == r + 1]
        nonempty_own = [c for c in own_cells if _label_of(c) or c.get("ocr_unrecognized")]
        inherited_span = sum(c.get("colspan", 1) for c in cells_in_row
                             if c["row"] != r + 1)
        # 全宽说明行（规格 2.3）：本行**自己的物理格只有一个**、其跨列加上
        # 被上方合并格占用的列覆盖整行。rowspan 模块格与 colspan 说明行共存时，
        # 说明格会从 c≥1 开始 —— 只看 colspan>=width 会漏判成数据行。
        text = " / ".join(filter(None, (_label_of(c) for c in cells_in_row)))
        # ★ 课程子行错位护栏（微行距版面）：课程数据格 rs2 与标签碎片格错开
        #   一行时，子行的 own_cells 可能只剩 1 个碎片格、其余列全被上方
        #   rowspan 覆盖 —— 形状与全宽说明行完全同形。真说明行的整行文本
        #   不含 6 位课程码（或以「要求学分/备注/★…」开头）；错位课程子行
        #   会拼出「大 / 000130 / 英语演讲 / …」。误判成说明行会整行丢掉
        #   一行课程数据，还会挡住分组的向下扩展。
        full_width_note = (len(own_cells) == 1 and width > 1
                           and own_cells[0].get("colspan", 1) + inherited_span >= width
                           and (not _COURSE_CODE_RE.search(text)
                                or text.lstrip().startswith(_NOTE_HEAD_WORDS)))
        # PDF 跨页表有时把分组前的空列单独输出为 td；不把这类小计当课程行。
        padded_note = (len(nonempty_own) == 1 and len(own_cells) > 1
                       and nonempty_own[0].get("colspan", 1) > 1
                       and any(mark in _label_of(nonempty_own[0])
                               for mark in (*_SUBTOTAL_MARKS, *_REQUIREMENT_MARKS))
                       and sum(c.get("colspan", 1) for c in own_cells) + inherited_span >= width)
        # ★「要求学分」整行说明（p13/p14/p19/p20 实测形态）：模块列各自是本行的
        #   own 格，其余列合成**一个**跨列宽格，文本是「要求学分:1 / 要求学分:无」。
        #   它既不是全宽单格（own 格不止一个），也不是 padded_note（非空格不止 1 个），
        #   漏判就会把它当课程行，污染 RAG 行文本。
        _own_module = [c for c in own_cells if c["column"] in module_columns]
        _own_other = [c for c in own_cells if c["column"] not in module_columns]
        requirement_row = bool(_own_module) and len(_own_other) == 1 and (
            _own_other[0].get("colspan", 1) > 1
            and not _COURSE_CODE_RE.search(_label_of(_own_other[0]))
            and any(mark in _label_of(_own_other[0])
                    for mark in (*_SUBTOTAL_MARKS, *_REQUIREMENT_MARKS))
            and sum(c.get("colspan", 1) for c in own_cells) + inherited_span >= width)
        if full_width_note or padded_note or requirement_row:
            # 说明行整行丢弃：不产出任何节点，文本不进语料。行号仍要留下——
            # 模块块以这类行收尾，是分组向下扩展的天然停止线。
            note_rows.add(r + 1)
            continue
        row_order += 1
        structured: dict[str, dict] = {}
        projections: list[str] = []
        inherited: list[str] = []
        for c in range(width):
            cell = _cell_of(grid, r, c)
            if cell is None:
                continue
            header = header_for_col[c + 1]   # header_for_col 以 1-based 列号为键
            normalized = normalize_cell_text(cell.get("text"),
                                             context=header.get("semantic_key") or header.get("label"))
            value, state = normalized["value"], normalized["state"]
            if state is BLANK and cell.get("ocr_unrecognized"):
                # OCR 没识别出字 ≠ 原表为空：显式区分（对照：文字层真实空白仍是 blank）。
                state = UNRECOGNIZED
            if (state is not BLANK and value is not None
                    and header.get("semantic_key") in NUMERIC_KEYS):
                parsed = parse_number(value)
                if parsed["state"] == AVAILABLE and isinstance(parsed["value"], (int, float)):
                    value, state = parsed["value"], AVAILABLE
            structured[header["header_id"]] = {"value": value, "state": state,
                                               "cell_id": cell["cell_id"]}
            if cell.get("row") != r + 1:
                inherited.append(header["header_id"])
            label = header.get("label") or f"列{c + 1}"
            shown = (BLANK_TEXT if state == BLANK
                     else UNRECOGNIZED_TEXT if state == UNRECOGNIZED else str(value))
            projections.append(f"{label}：{shown}")
        rows.append({
            "row_id": _id(document_id, table_id, "row", r + 1,
                          tuple(sorted(cell["cell_id"] for cell in cells_in_row))),
            "table_id": table_id,
            "group_id": row_groups[-1]["group_id"] if row_groups else None,
            "group_path": [g["group_id"] for g in row_groups],
            "row_order": row_order, "row_number": r + 1,
            "cells": structured,
            "row_text": "\n".join(projections),
            "inherited_cells": inherited,
            "source_location": source_location,
        })

    # ★ 带向下扩展：微行距 PDF 的竖排标签只盖住模块带中央的字符区，
    #   带内其余行是同列空格（「通识必修课程」六字 rs2 格 vs 上方 rs33
    #   空格）。课程行的归属靠覆盖格查组，空格不在组里，标签区之外的
    #   行就断了分组路径。把组 span 沿同列空格向下扩展：遇非空格（下一
    #   模块的标签）、备注行（模块块以「要求学分/小计」等收尾，是天然
    #   分隔线）或表界即停。只向下不向上：带顶的空格可能属于上一页延
    #   续来的别的模块，向上扩展会把别模块的行错认进来——宁缺勿错。
    note_stop_rows = note_rows
    for g in groups:
        col = g["column"] - 1
        r0 = g["row_end"]                    # 组下一行（row_end 为 1 基末行）
        while r0 < nrows:
            cell = _cell_of(grid, r0, col)
            if cell is not None and _label_of(cell):
                break
            if cell is not None:
                bottom = cell["row"] + cell["rowspan"] - 1
                first = cell["row"]
            else:
                # 该行这一列没有格（微行距 PDF 的标签列常在块尾缺格）：
                # 不是新标签，块可以继续往下走。
                bottom, first = r0 + 1, r0 + 1
            if any(rn in note_stop_rows
                   for rn in range(first, bottom + 1)):
                break
            g["row_end"] = bottom
            r0 = bottom

    # 重绑：扩展后的组 span 覆盖了标签下方的空格区；行/备注的组绑定按
    # 「覆盖格→组，查不到再按列+span 匹配」重取。
    def _groups_at(r0: int) -> list[dict]:
        found: list[dict] = []
        for c in group_columns:
            cell = _cell_of(grid, r0, c)
            group = group_by_cell.get(cell["cell_id"]) if cell else None
            if group is None:
                row1 = r0 + 1
                for g2 in groups:
                    if (g2["column"] == c + 1
                            and g2["row_start"] <= row1 <= g2["row_end"]):
                        group = g2
                        break
            if group is not None and all(g3 is not group for g3 in found):
                found.append(group)
        return found

    for row in rows:
        gs = _groups_at(row["row_number"] - 1)
        row["group_id"] = gs[-1]["group_id"] if gs else None
        row["group_path"] = [g["group_id"] for g in gs]

    fragments = [{"fragment_id": _id(table_id, "fragment", 0),
                  "source_location": source_location, "order": 0,
                  "continuation": "confirmed"}]

    return {
        "table_id": table_id,
        "document_id": document_id,
        "version_id": version_id,
        "content_id": content_id,
        "title": title,
        "table_kind": table_kind,
        "section_path": list(section_path or []),
        "headers": header_nodes,
        "groups": groups,
        "rows": rows,
        "note_rows": sorted(note_rows),
        "fragments": fragments,
        "continuity_status": continuity_status,
        # ★ 内容可信状态与范围完整性分开表达：一张表可以「行全部返回」（范围
        #   complete）但「内容未经人工核对」（unverified）—— complete 不隐含正确。
        "review_flags": [str(f) for f in (review_flags or [])],
        "verification_status": verification_status_of(review_flags),
        "n_rows": nrows, "n_cols": width, "header_rows": headers,
    }
