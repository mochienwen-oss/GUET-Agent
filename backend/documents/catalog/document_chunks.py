"""Structure-only indexing: articles/paragraph groups and explicit table rows.

No character window, overlap, or model-based rewriting. Source offsets refer to
the stored document; table evidence is a reversible cell projection, not HTML.

任务 A（层级结构化，2026-11-07）：
- 表格分支改走 ``table_structure.build_table_structure``：共享表头/分组/行/
  备注按契约建模，行块 text 不再无条件附加同节正文（表外说明是独立节点，
  由同节段落块承载，需要时可按 section 关联回取）；
- ``_row()`` 表头标签经 ``text_normalization`` 横排（学\\n分 → 学分）；
- 超长「标题」行视为正文粘连：不再当标题切节，其文本作为正文完整保留
  （修复「九、学分修读要求 毕业总学分不低于170学分」粘连丢正文的问题）。
"""
from __future__ import annotations

import hashlib
import html
import re
from bs4 import BeautifulSoup

from documents.catalog.table_structure import build_table_structure
from documents.catalog.text_normalization import normalize_cell_text

VERSION = "structure-evidence/1"
HEADING = re.compile(r"^(#{1,6})[ \t]+([^\r\n]+)", re.M)
HTML_TABLE = re.compile(r"<table\b[^>]*>.*?</table\s*>", re.I | re.S)
MD_TABLE = re.compile(r"^\|[^\r\n]*\|[ \t]*\r?\n\|[ :|\-]+\|[ \t]*(?:\r?\n\|[^\r\n]*\|[ \t]*)+", re.M)
HEADER_WORDS = {"课程名称", "课程代码", "学分", "学时", "总学时", "序号", "课程性质",
                "开课学期", "毕业要求", "分解指标", "支撑课程", "项目", "类别",
                "课程类别", "课程模块", "成绩", "备注", "认定学分", "姓名", "考核方式"}
#: scan_ocr 对 OCR 失败 / 未识别 / 疑似空白页写入的占位段（保留页序、不静默丢页，
#: 但不得当正文事实）。re.M：占位行可能与正文同段（规章制度类整节成块）。
_PAGE_PLACEHOLDER = re.compile(r"^【第 \d+ 页[^】]*】", re.M)
#: scan_ocr 每页写入的来源标记（阶段一问题 3）：绑定段落与页的处理方式。
#: kind=text → 文字层；kind=scan unverified → 扫描页 OCR 正文待核验；
#: 管理员确认后 unverified → verified（显式动作）。
_PAGE_MARK = re.compile(
    r"<!-- page (\d+) kind=(text|scan)( unverified| verified(?:=[0-9a-f]{8})?)? -->")
#: 段落内部的页标记（含行尾换行）：合并跨页段时删除，避免机读注释进入正文
_PAGE_MARK_INNER = re.compile(r"[ \t]*<!-- page \d+ kind=[^>]*-->\n?")


def _fingerprint(payload: str) -> str:
    h = 0x811C9DC5
    for byte in payload.encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return format(h, "08x")


def _table_fingerprint(raw: str) -> str:
    """Bind confirmation to the exact table markup, including spans and empty cells."""
    canonical = re.sub(r'\s+data-(?:unverified|verified)="[^"]*"', '', raw,
                       flags=re.IGNORECASE)
    return _fingerprint(canonical)


def _page_fingerprint(raw: str) -> str:
    """Confirm page prose independently of tables, which have their own review."""
    return _fingerprint(HTML_TABLE.sub('', raw).strip())

#: 单行「标题」超过该长度视为正文粘连（真实标题 p95 才 22 字），不再切节。
_MAX_HEADING_CHARS = 30
#: 以句末标点结尾的行不是标题（"## 元化教育课程8 学分。"是被误标的正文——
#  标题不会被句号结束；若当标题剥掉，这段内容会从所有块中消失）。
_SENTENCE_END = "。；！？;!?"


def _looks_like_sentence(label: str) -> bool:
    text = (label or "").strip()
    return bool(text) and text[-1] in _SENTENCE_END


def _is_stuck_heading(label: str) -> bool:
    """「## 九、学分修读要求 毕业总学分不低于170学分」这类标题+正文粘连行。

    特征：标题文本内含空格，且空格后的剩余部分足够长（真标题几乎不含空格；
    「### 第一条 借用手续」后段只有 4 字，仍是标题）。只按长度判会误伤
    p95≈22 字的真标题，所以同时要求粘连后段 ≥6 字。
    """
    if " " not in label:
        return False
    rest = label.split(" ", 1)[1].strip()
    return len(rest) >= 6


def _id(*parts):
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:24]


def _sections(text):
    # HTML tables may contain line-initial # characters: never treat these as headings.
    tables = [m.span() for m in HTML_TABLE.finditer(text)]
    matches = [m for m in HEADING.finditer(text)
               if not any(a <= m.start() < b for a, b in tables)]
    # ★ 标题与正文粘连（「## 九、学分修读要求 毕业总学分不低于170学分」）：
    #   粘连行或超长行不当标题、不切节，其文本留在正文里由 _strip_headings 完整保留。
    matches = [m for m in matches
               if len(m[2].strip()) <= _MAX_HEADING_CHARS and not _is_stuck_heading(m[2])
               and not _looks_like_sentence(m[2])]
    starts = sorted({0, *(m.start() for m in matches)})
    lookup, stack = {m.start(): m for m in matches}, []
    for i, a in enumerate(starts):
        if a in lookup:
            m = lookup[a]
            level = len(m[1])
            stack = [(n, t) for n, t in stack if n < level] + [(level, m[2].strip())]
        yield a, starts[i+1] if i+1 < len(starts) else len(text), [t for _, t in stack]


def _strip_headings(fragment: str) -> str:
    """段落文本剥掉合法标题行；粘连/超长标题行整行保留为正文（文本不丢）。"""
    kept = []
    for line in fragment.splitlines():
        m = HEADING.match(line)
        if m is None:
            kept.append(line)
        elif (len(m.group(2).strip()) <= _MAX_HEADING_CHARS
              and not _is_stuck_heading(m[2]) and not _looks_like_sentence(m.group(2))):
            continue
        else:
            # 超长/粘连/句末标点的"## 行"是正文：保留文本，去掉标题前缀
            kept.append(m.group(2).strip())
    return "\n".join(kept)


def table_grid(raw):
    """Expand explicit spans only. Blank cells remain blank, holes remain holes."""
    if raw.startswith("|"):
        rows = [re.split(r"(?<!\\)\|", s.strip()[1:-1]) for s in raw.splitlines()]
        raw = "<table>" + "".join("<tr>" + "".join(
            f"<{tag}>" + value.strip().replace(r"\|", "|") + f"</{tag}>"
            for value in row) + "</tr>" for i, row in enumerate(rows) if i != 1
            for tag in ["th" if i == 0 else "td"]) + "</table>"
    table = BeautifulSoup(raw, "html.parser").find("table")
    if table is None or table.find("table"):
        raise ValueError("缺少表格或包含嵌套表格，需要人工处理")
    # ★ OCR 重建表的不确定标记（scan_ocr 写入 <th data-unverified>）：
    #   表头是识别结果、待人工核验 —— 该状态进 review_flags 随结构化传递，
    #   不在结构化后消失。管理端「标记已核对」把 data-unverified 换成
    #   data-verified="<表格内容指纹>"：确认与**实际确认过的内容**绑定，
    #   内容再变 → 指纹不符 → 需重新核验（阶段一问题 4）。
    ocr_unverified = table.find("th", attrs={"data-unverified": True}) is not None
    verified_tag = table.find("th", attrs={"data-verified": True})
    ocr_verified = verified_tag is not None
    trs = table.find_all("tr")
    grid, cells = {}, []
    for r, tr in enumerate(trs):
        c = 0
        for tag in tr.find_all(["td", "th"], recursive=False):
            while (r, c) in grid:
                c += 1
            rs, cs = int(tag.get("rowspan", 1) or 1), int(tag.get("colspan", 1) or 1)
            if not (1 <= rs <= len(trs)-r and 1 <= cs <= 256):
                raise ValueError("非法表格合并范围")
            cell = {"cell_id": f"r{r+1}c{c+1}", "row": r+1, "column": c+1,
                    "rowspan": rs, "colspan": cs, "text": tag.get_text("\n", strip=True),
                    "explicit_th": tag.name == "th",
                    # OCR 未识别格（阶段一问题 1）：scan_ocr 显式写 data-unrecognized；
                    # 整表为 OCR 重建（data-unverified）时，空数据格同样视为未识别
                    # —— 可能是漏识别/合并格/原表确实为空，**不得**断言原表未填写。
                    "ocr_unrecognized": (
                        tag.has_attr("data-unrecognized")
                        or (ocr_unverified and tag.name == "td"
                            and not tag.get_text("\n", strip=True)))}
            cells.append(cell)
            for rr in range(r, r+rs):
                for cc in range(c, c+cs):
                    if (rr, cc) in grid:
                        raise ValueError("表格合并区域重叠")
                    grid[rr, cc] = cell
            c += cs
    width = max((c+1 for _, c in grid), default=0)
    first = [x for x in cells if x["row"] == 1]
    explicit = bool(first) and all(x["explicit_th"] for x in first)
    inferred = sum(x["text"].replace("\n", "") in HEADER_WORDS for x in first) >= 2
    headers = max((x["rowspan"] for x in first), default=0) if explicit or inferred else 0
    if not explicit and not inferred:
        # 竖排多行表头带（如测控/自动化培养方案）：首行是大合并格，列标签
        # 逐字竖排在带内多行（理/论/学/时）。表头深度取「闭合点」——无任何
        # 单元格越过该深度；列标签=带内该列全部格文本按行拼接。拼出的整列
        # 标签命中 >=2 个 HEADER_WORDS 才认多行表头，否则仍不猜字段。
        for depth in range(1, min(12, len(trs) - 1) + 1):
            if any(cell["row"] <= depth and cell["row"] + cell["rowspan"] - 1 > depth
                   for cell in cells):
                continue  # 表头带未闭合：仍有单元格越过候选深度
            hits = 0
            for c in range(width):
                parts, seen = [], set()
                for r in range(depth):
                    covering = grid.get((r, c))
                    if covering is None or covering["cell_id"] in seen:
                        continue
                    seen.add(covering["cell_id"])
                    parts.append(covering["text"])
                if "".join(parts).replace("\n", "") in HEADER_WORDS:
                    hits += 1
            if hits >= 2:
                headers = depth
                inferred = True
                break
    flags = ([] if explicit else
             ["表头为规则候选，需确认" if inferred else "表头未确认，不猜测字段"])
    if ocr_unverified:
        # 两种标记并存时按更保守的 unverified 表达（table_structure 同口径）。
        flags.append("表头为 OCR 识别结果，待人工核验")
    elif ocr_verified:
        expected = (verified_tag.get("data-verified") or "").strip()
        actual = _table_fingerprint(raw)
        if expected and expected == actual:
            flags.append("OCR 表头经人工核对确认")
        else:
            # 确认后内容被再次编辑（或指纹缺失/手写属性）：确认失效，需重新核验。
            flags.append("已核验表格内容已变更，需重新核验")
    # 多级/合并表头的表格：首行是大格时覆盖列数可能小于实际列宽 —— 这些列
    # 的表头在 build_table_structure 里以合成列头占位（label=None 不猜语义），
    # 行数据不丢；这里只把事实记入 flags。
    header_covered = set()
    for hr in range(headers):
        for cc in range(width):
            if grid.get((hr, cc)) is not None:
                header_covered.add(cc)
    if headers and any(cc not in header_covered for cc in range(width)):
        flags.append("表头行未覆盖全部列（合并大格），未覆盖列的列头不猜测")
    if any((r, c) not in grid for r in range(len(trs)) for c in range(width)):
        flags.append("源表网格存在空缺，未推断或补值")
    return grid, cells, len(trs), width, headers, flags


def _row(grid, r, width, headers):
    fields, lines, seen = [], [], set()
    for c in range(width):
        cell = grid.get((r, c))
        if cell is None or cell["cell_id"] in seen:
            continue
        seen.add(cell["cell_id"])
        columns = [cc+1 for cc in range(width) if grid.get((r, cc)) is cell]
        labels, header_ids = [], []
        for hr in range(headers):
            for cc in columns:
                h = grid.get((hr, cc-1))
                if h and h["cell_id"] not in header_ids:
                    header_ids.append(h["cell_id"])
                    if h["text"]:
                        # ★ 表头横排：「学\n分」→「学分」，不再拼成「学 / 分」。
                        labels.append(normalize_cell_text(h["text"])["value"]
                                      .replace("\n", " / "))
        label = " / ".join(dict.fromkeys(labels)) or "列" + "、".join(map(str, columns))
        # Never deduplicate by value: two distinct cells may legitimately be equal.
        # ★ 值也横排：「必\n修」→「必修」；「计算机网络\n操作系统」等语义换行原样保留。
        #   OCR 未识别格 ≠ 原表未填写：分别表述（阶段一问题 1）。
        value = normalize_cell_text(cell['text'], context=label)["value"]
        if value is not None and "模块" in label:
            # 模块名是语义名，竖排/版面折行不是词边界：「专业限选\n课程」、
            # 「数学与自\n然科学基\n础课程」→ 连排。课程名不做此处理（语义换行）。
            value = value.replace("\n", "")
        field = {**cell, "text": value if value is not None else "",
                 "columns": columns, "header_cell_ids": header_ids,
                 "header": label, "inherited_from_rowspan": cell["row"] != r+1}
        fields.append(field)
        if value is None:
            shown = ('〔OCR 未识别，待人工核对〕' if cell.get("ocr_unrecognized")
                     else '〔空白，原表未填写〕')
        else:
            shown = value
        lines.append(f"{label}：{shown}")
    return "\n".join(lines), fields


def _table_group_index(structure: dict) -> dict:
    return {g["group_id"]: g for g in structure.get("groups") or []}


def _table_module_columns(structure: dict) -> list[int]:
    """显式「课程模块」表头覆盖的列号（1 基）。

    续页的模块列数会变（表头 colspan 3 → 2），所以跨页对齐不能看物理列号，
    要看「第几个模块列」。没有显式模块表头的表不做继承推断。
    """
    cols: list[int] = []
    for h in structure.get("headers") or []:
        if h.get("semantic_key") != "module":
            continue
        for c in h.get("columns") or []:
            if c not in cols:
                cols.append(c)
    return sorted(cols)


def _group_ordinal(group: dict, module_columns: list[int]) -> int:
    try:
        return module_columns.index(group["column"]) + 1
    except (ValueError, KeyError):
        return 0


def _table_last_group_path(structure: dict, groups: dict) -> list[dict]:
    for row in reversed(structure.get("rows") or []):
        path = row.get("group_path") or []
        if path and all(gid in groups for gid in path):
            return [groups[gid] for gid in path]
    return []


def _table_header_shape(structure: dict) -> tuple:
    """续表表头指纹：按非模块列的语义键序列比较，允许模块列 colspan 不同。"""
    module_cols = set(_table_module_columns(structure))
    keys: list[tuple] = []
    module_labels: list[str] = []
    for h in structure.get("headers") or []:
        cols = set(h.get("columns") or ())
        if h.get("semantic_key") == "module" or (cols and cols <= module_cols):
            if h.get("semantic_key") == "module":
                module_labels.append(h.get("label") or "")
            continue
        key = h.get("semantic_key") or (h.get("label") or "").strip()
        keys.append((key, len(h.get("columns") or ())))
    return (tuple(keys), structure.get("n_cols", 0) - len(module_cols),
            tuple(module_labels), structure.get("header_rows"))


def _table_header_compatible(prev_structure: dict, structure: dict) -> bool:
    if not _table_module_columns(prev_structure) or not _table_module_columns(structure):
        return False
    return _table_header_shape(prev_structure) == _table_header_shape(structure)


#: 课程代码形状（6 位连续数字）；只用于识别「表首无分组的课程行」。
_COURSE_CODE_ANY = re.compile(r"(?<!\d)\d{6}(?!\d)")


def _table_leading_course_rows(structure: dict) -> list[dict]:
    """当前表第一条有分组路径之前、带课程代码的数据行。

    这些行是上一页模块块的直接续行（PDF 跨页后左侧合并格整块空白），
    需要继承上一张表**完整**的末行路径。
    """
    leading: list[dict] = []
    for row in structure.get("rows") or []:
        if row.get("group_path"):
            break
        if _COURSE_CODE_ANY.search(row.get("row_text") or ""):
            leading.append(row)
    return leading


def _inherit_cross_table_groups(prev_structure: dict | None, structure: dict,
                                gap: str) -> set[str]:
    """把上一张表末行的模块祖先补给当前续表的浅路径/表首续行。

    与旧版的三点差别（都是实测出来的）：
    1. 按「第几个模块列」对齐，不要求 n_cols 相等 —— 续页表头会把空的
       模块列合并掉（15 列 → 14 列），物理列号会整体左移；
    2. 表头只比较非模块列的语义键序列 + 非模块列数 + 模块标题；
    3. 表首第一条有分组的行之前、带课程代码的无路径行，继承上一表
       **完整**末行路径；新组只补序号更小的祖先，不把同序号模块当父。
    """
    if not prev_structure or not structure:
        return set()
    prev_mods = _table_module_columns(prev_structure)
    curr_mods = _table_module_columns(structure)
    if not prev_mods or not curr_mods:
        return set()
    if not _table_header_compatible(prev_structure, structure):
        return set()
    gap_clean = _PAGE_MARK.sub("", gap or "").strip()
    if gap_clean:
        # 页间常夹一句表下说明（「通识选修课程分为…」），仍属同一张续表；
        # 但新章节标题/新表标题必须挡住，不能把两张独立表拼在一起。
        if len(gap_clean) > 300 or re.search(r"^#{1,6}\s", gap_clean, re.M):
            return set()
        if re.search(r"[一二三四五六七八九十]+\s*、\s*(?:教学进程计划表|培养计划学时)", gap_clean):
            return set()

    prev_groups = _table_group_index(prev_structure)
    curr_groups = _table_group_index(structure)
    prev_path = _table_last_group_path(prev_structure, prev_groups)
    prev_ord = [(_group_ordinal(g, prev_mods), g) for g in prev_path]
    prev_ord = [(o, g) for o, g in prev_ord if o]
    if not prev_ord:
        return set()

    rows = structure.get("rows") or []
    leading = _table_leading_course_rows(structure)
    first_ords: list[int] = []
    for row in rows:
        path = row.get("group_path") or []
        if not path:
            continue
        first = curr_groups.get(path[0])
        if first is None:
            continue
        ordinal = _group_ordinal(first, curr_mods)
        if ordinal:
            first_ords.append(ordinal)
    if not leading and not first_ords:
        return set()
    # 整张表所有分组都从一级根开始：这是新表，不是续表。
    # 不能因为表里混有新的根模块（如 p14 的「学科基础课程」）就放弃整张表：
    # 同表里仍可能有缺父的二级模块（「通识选修课程限选模块」）。
    if not leading and max(first_ords) <= 1:
        return set()

    need_ords = {o for o, _g in prev_ord}
    if leading:
        # 表首续行要完整路径。
        need_ords = set(need_ords)
    else:
        # 只补当前首个模块列之前的祖先；同序号模块不能当父。
        max_need = max(first_ords) - 1
        need_ords = {o for o in need_ords if o <= max_need}
    if not need_ords:
        return set()

    row_nos = [r["row_number"] for r in rows if r.get("row_number")]
    if not row_nos:
        return set()
    first_row_no, last_row_no = min(row_nos), max(row_nos)
    inherited_ids: set[str] = set()
    clones: dict[int, dict] = {}
    parent_id = None
    for ordinal, g in prev_ord:
        if ordinal not in need_ords:
            continue
        col = curr_mods[ordinal - 1] if ordinal - 1 < len(curr_mods) else curr_mods[-1]
        new_id = _id(structure["table_id"], "inherited_group", g["group_id"])
        clone = {
            **g,
            "group_id": new_id,
            "table_id": structure["table_id"],
            "parent_group_id": parent_id,
            "column": col,
            "row_start": first_row_no,
            "row_end": last_row_no,
            "inherited": True,
            "inherited_from_table_id": prev_structure["table_id"],
        }
        structure.setdefault("groups", []).append(clone)
        curr_groups[new_id] = clone
        inherited_ids.add(new_id)
        clones[ordinal] = clone
        parent_id = new_id
    if not clones:
        return set()

    # 当前表里因左侧祖先跨页而变成根的分组：挂到序号更小的最深克隆祖先。
    for g in list(structure.get("groups") or []):
        if g.get("group_id") in inherited_ids or g.get("parent_group_id"):
            continue
        ordinal = _group_ordinal(g, curr_mods)
        ancestors = [clones[o] for o in sorted(clones) if o < ordinal]
        if ancestors:
            g["parent_group_id"] = ancestors[-1]["group_id"]

    clone_ids = [clones[o]["group_id"] for o in sorted(clones)]
    leading_ids = set(id(r) for r in leading)
    for row in rows:
        path = row.get("group_path") or []
        if not path:
            if id(row) in leading_ids:
                row["group_path"] = list(clone_ids)
                row["group_id"] = clone_ids[-1]
            continue
        first = curr_groups.get(path[0])
        if first is None:
            continue
        ordinal = _group_ordinal(first, curr_mods)
        prefix = [clones[o]["group_id"] for o in sorted(clones) if o < ordinal]
        if prefix:
            row["group_path"] = prefix + list(path)
            row["group_id"] = row["group_path"][-1]

    structure.setdefault("groups", []).sort(
        key=lambda g: (g["column"], g["row_start"]))
    note = "跨页续表：模块祖先由上一张表继承，需核对"
    if note not in structure.setdefault("review_flags", []):
        structure["review_flags"].append(note)
    return inherited_ids


def _split_long_spans(text: str, spans: list[tuple[int, int]],
                      limit: int) -> list[tuple[int, int]]:
    """把超过 limit 字符的段落在句末标点处再切一刀（人工审核可调的块上限）。

    只处理纯文本段（调用方已限定 paragraph_mode，表格段不经过这里）。
    切点优先取「不超过 limit 的最后一个句末标点」，找不到再退回按 limit 硬切，
    避免出现只有一个字的碎片段。
    """
    if limit <= 0:
        return spans
    marks = "。！？；!?;\n"
    out: list[tuple[int, int]] = []
    for start, end in spans:
        if end - start <= limit:
            out.append((start, end))
            continue
        cursor = start
        while end - cursor > limit:
            window = text[cursor:cursor + limit]
            cut = max((window.rfind(m) for m in marks), default=-1)
            step = cut + 1 if cut >= limit // 3 else limit
            out.append((cursor, cursor + step))
            cursor += step
        if cursor < end:
            out.append((cursor, end))
    return out


def build_chunks(text: str, category: str = "", *,
                 document_id: int | None = None,
                 version_id: str | None = None,
                 max_paragraph_chars: int = 0) -> list[dict]:
    source_sha = hashlib.sha256(text.encode()).hexdigest()
    units = []
    # ★ 页级来源标记（阶段一问题 3）：段落依 source_span 关联前置最近标记，
    #   扫描页 OCR 正文带「未经人工核验」贯穿检索/证据；文字层段落不受影响。
    page_matches = list(_PAGE_MARK.finditer(text))
    page_marks = []
    for i, mark in enumerate(page_matches):
        next_start = page_matches[i + 1].start() if i + 1 < len(page_matches) else len(text)
        state = (mark.group(3) or "").strip()
        unverified = mark.group(2) == "scan" and (
            not state.startswith("verified=")
            or state.removeprefix("verified=") != _page_fingerprint(text[mark.end():next_start]))
        page_marks.append((mark.end(), unverified))

    def _ocr_unverified(start: int) -> bool:
        state = False
        for mark_end, unverified in page_marks:
            if mark_end <= start:
                state = unverified
            else:
                break
        return state

    def _segment_unverified(start: int, end: int) -> bool:
        """段落级核验状态：段首状态 + **段内任一无核验页**（合并跨页段时取并集）。"""
        if _ocr_unverified(start):
            return True
        return any(unverified for mark_end, unverified in page_marks
                   if start < mark_end < end)

    # A regulation mentioning 毕业要求 is not a curriculum plan. Explicit source
    # category wins; infer only from actual plan headings when uncategorized.
    if "规章制度" in category:
        is_plan = False
    elif "培养方案" in category:
        is_plan = True
    else:
        is_plan = bool(re.search(r"^#{1,6}\s*(?:[一二三四五六七八九十]+、)?(?:专业简介|教学进程计划表)", text, re.M))
    for a, b, path in _sections(text):
        sid = _id(source_sha, "section", a, b)
        tables = sorted([*HTML_TABLE.finditer(text, a, b), *MD_TABLE.finditer(text, a, b)],
                        key=lambda m: m.start())
        cursor, prose = a, []
        for m in tables:
            if m.start() < cursor:
                continue
            prose.append((cursor, m.start()))
            cursor = m.end()
        prose.append((cursor, b))
        base = {"heading_path": path, "category": category, "chunking_version": VERSION,
                "source_sha256": source_sha, "section_parent_id": sid, "section_span": [a, b],
                "document_id": document_id, "version_id": version_id or source_sha,
                "content_id": source_sha}
        prev_table = None
        for m in tables:
            grid, cells, nrows, width, nh, flags = table_grid(m[0])
            location = {"span": [m.start(), m.end()], "basis": "markdown"}
            structure = build_table_structure(
                grid, cells, nrows, width, nh,
                document_id=document_id, version_id=version_id or source_sha,
                content_id=source_sha, section_path=path, source_location=location,
                title=path[-1] if path else None,
                review_flags=flags)
            # ★ 跨页续表：合并单元格的左侧祖先在续页不可见，当前表只按本页
            #   真实 rowspan 建组会得到浅路径（「四史教育」变成根）。这里在
            #   保守条件下克隆上一表末行的祖先组并前置到当前行路径；没有页码
            #   也能工作，且只影响「首行分组列号>1」的续表。
            inherited_ids: set[str] = set()
            if prev_table is not None:
                inherited_ids = _inherit_cross_table_groups(
                    prev_table["structure"], structure,
                    text[prev_table["end"]:m.start()])
            flags = structure["review_flags"]
            group_index = _table_group_index(structure)
            # ★ 锚点唯一来源：chunk 的 table_id/parent_id 与持久化层级结构用
            #   **同一个** table_id（此前两处生成参数不同，同一张表拿到两个 ID，
            #   向量命中后无法用块锚点回查同一张表）。
            tid = structure["table_id"]
            struct_rows = {row["row_number"] - 1: row for row in structure["rows"]}
            dropped_rows = {rn - 1 for rn in structure["note_rows"]}
            represented = set()
            first_unit_of_table = True
            for r in (range(nh, nrows) if nh < nrows else range(nrows)):
                if r in dropped_rows:
                    continue        # 说明行整行丢弃：不产出任何块
                body, fields = _row(grid, r, width, nh)
                if not fields:
                    continue
                # 全空白行压缩：不逐列重复表头+占位符（OCR 未识别行保留逐列信息供核对）
                if all(f["text"] == "" and not f.get("ocr_unrecognized") for f in fields):
                    body = f"〔空行：{len(fields)} 列原表未填写〕"
                represented.update(x["cell_id"] for x in fields)
                represented.update(cid for x in fields for cid in x["header_cell_ids"])
                row = struct_rows.get(r)
                if (row is not None and inherited_ids
                        and any(gid in inherited_ids
                                for gid in (row.get("group_path") or []))):
                    path_labels = [group_index[gid].get("label")
                                   for gid in (row.get("group_path") or [])
                                   if gid in group_index and group_index[gid].get("label")]
                    if path_labels:
                        body = "模块路径：" + " > ".join(path_labels) + "\n" + body
                row_html = "<table><tr>" + "".join(
                    "<td>" + html.escape(f["text"]).replace("\n", "<br>") + "</td>"
                    for f in fields) + "</tr></table>"
                unit = {**base, "chunk_id": _id(tid, r), "parent_id": tid, "table_id": tid,
                        "source_span": [m.start(), m.end()], "row_number": r+1,
                        "block_type": "table", "text": body, "display_html": row_html,
                        "table_fields": fields, "review_flags": flags}
                unit.update({"entity_type": "table_row",
                             "row_id": row["row_id"] if row else None,
                             "group_id": row["group_id"] if row else None,
                             "group_path": row["group_path"] if row else [],
                             "inherited_cells": row["inherited_cells"] if row else []})
                if first_unit_of_table:
                    # 完整层级结构（表头/分组/行）只随表内第一个单元携带一次，
                    # 供入库侧持久化（bind_parsed_document）；不复制到每一行。
                    unit["_table"] = structure
                    first_unit_of_table = False
                units.append(unit)
            # 丢弃的说明行不参与表示，但它们的格子仍属于这张表：计入完整性对账，
            # 否则「单元格未被完整表示」会把正常的丢弃判成解析错误。
            for r in dropped_rows:
                for c in range(width):
                    cell = grid.get((r, c))
                    if cell is not None:
                        represented.add(cell["cell_id"])
            if represented != {x["cell_id"] for x in cells}:
                raise ValueError("表格单元格未被完整表示")
            prev_table = {"structure": structure, "end": m.end()}
        for x, y in prose:
            spans = [(x, y)]
            # Regulations keep the complete article, including conditions and consequences.
            paragraph_mode = bool(is_plan and not (path and re.match(r"第.+条", path[-1])))
            if paragraph_mode:
                spans = [(x+m.start(), x+m.end()) for m in re.finditer(
                    r"\S[\s\S]*?(?=\r?\n[ \t]*\r?\n|\Z)", text[x:y])]
                grouped = []
                for start, end in spans:
                    # 页标记行本身以 "<" 开头，会被当成独立段落并隔断前后正文；
                    # 丢弃纯标记段，标记留在前后段的 between 里供状态/续接判定使用。
                    if _PAGE_MARK.fullmatch(text[start:end].strip()):
                        continue
                    sub = re.match(r"(\d+)\.\d+", text[start:end])
                    if sub and grouped and re.match(re.escape(sub[1])+r"\.", text[grouped[-1][0]:]):
                        grouped[-1] = (grouped[-1][0], end)
                    else:
                        grouped.append((start, end))
                spans = grouped
            # ★ 跨页续段合并（硬切割修复，第一层）：页标记前后常被空行包裹，
            #   空行会让"…等专"与"业能力强…"先被切成两段。这里把**仅隔页标记**
            #   的相邻段合并（前段末尾非句末、后段不是新条目/标题），
            #   source_span 连续保留，正文里的页标记注释在落块时清除。
            if len(spans) > 1:
                merged_spans: list[tuple[int, int]] = []
                item_head = re.compile(
                    r"^(?:目标\s*\d|[一二三四五六七八九十]+\s*[、.．]|"
                    r"[\(（][一二三四五六七八九十\d]+[\)）]|\d+(?:\.\d+)*\s*[、.．]|"
                    r"#{1,6}\s|第[一二三四五六七八九十百]+[章节条])")
                # 段落起始词：独立新段不会以它们接续被断开的句子
                para_head = re.compile(r"^(?:备注|注[:：]|说明|温馨提示|表\s*\d|图\s*\d|"
                                       r"详见|其中|如下|打印日期|附件)")
                punct = "。，,；;：:！!？?、"

                def _mergeable(prev_start, prev_end, start, end) -> bool:
                    between = text[prev_end:start]
                    tail = text[prev_start:prev_end].rstrip()
                    raw_head = text[start:end].lstrip()
                    if not tail or not raw_head:
                        return False
                    # 页标记/空白不得夹带其它正文
                    if _PAGE_MARK.sub("", between).strip() != "":
                        return False
                    head = re.sub(r"^#{1,6}\s+", "", raw_head)
                    if not head or para_head.match(head):
                        return False
                    # b) 伪标题续接：「## 元化教育课程8 学分。」——标题不可能带
                    #    句末标点；必须排在 item_head 的 '#' 判定之前，否则被当条目拒绝
                    if raw_head.startswith("#") and re.search(r"[。；！？]\s*$", head):
                        return True
                    if item_head.match(raw_head):
                        return False
                    has_mark = bool(_PAGE_MARK.search(between))
                    # a) 跨页续段：前段非句末、后段非条目
                    if has_mark and tail[-1] not in "。；;！!？?：:":
                        return True
                    # c) 短行续接：「通识选修课程5 学」←→「分，学科基础课程…」
                    #    前段最后一行短且无标点 → 该行被空行切断；后段以正文字符开头
                    last_line = tail.split("\n")[-1]
                    return (len(last_line) <= 12
                            and not any(ch in punct for ch in last_line)
                            and head[0] not in punct)

                for span in spans:
                    if merged_spans:
                        prev_start, prev_end = merged_spans[-1]
                        if _mergeable(prev_start, prev_end, span[0], span[1]):
                            merged_spans[-1] = (prev_start, span[1])
                            continue
                    merged_spans.append(span)
                spans = merged_spans
            # ★ 页标记是**状态边界**而非内容边界（硬切割修复）：仅当核验状态
            #   发生变化时才在页界切段；同状态跨页（如两页都是文字层）的同一段
            #   保持完整——此前无条件按每页切分，会把句子切成「…等专」「业能力强」。
            #   状态变化（文字层 ↔ 扫描页未核验/已核验）仍切分，保证核验状态不串页。
            if page_marks:
                refined: list[tuple[int, int]] = []
                for start, end in spans:
                    bounds = [start]
                    current = _ocr_unverified(start)
                    for mark_end, unverified in page_marks:
                        if not (start < mark_end < end):
                            continue
                        if unverified != current:
                            bounds.append(mark_end)
                            current = unverified
                    bounds.append(end)
                    refined.extend((bounds[i], bounds[i+1])
                                   for i in range(len(bounds)-1)
                                   if bounds[i] < bounds[i+1])
                spans = refined
            # ★ 人工审核可调的块上限：对**超长块**按句末标点再切，不动机读锚点。
            #   默认 0 = 完全不改变原有切分；表格块在 prose 循环之外，不经过这里。
            if max_paragraph_chars:
                spans = _split_long_spans(text, spans, int(max_paragraph_chars))
            for start, end in spans:
                body_raw = text[start:end]
                body = body_raw
                if paragraph_mode:
                    # 被误标成标题的正文行去掉 "#" 前缀（真标题留给 _strip_headings 剥除）：
                #   · 行尾带句末标点 → 标题不会以句号结束（"## 元化教育课程8 学分。"）
                #   · 行超长（> _MAX_HEADING_CHARS）→ 粘连/断句行（"## 11.2…有批判性"）
                    body = re.sub(
                        r"(?m)^#{1,6}\s+(?=(?:[^\n]*[。；！？]\s*$)"
                        r"|(?:[^\n]{" + str(_MAX_HEADING_CHARS + 1) + r",}))", "", body)
                    # 真标题与图注同段时（"## 八、课程先修后修关系图" + 图片占位），
                    # 标题文本已在 heading_path 中——正文块里去掉这一行，避免标题进正文。
                    if path:
                        body = re.sub(
                            r"(?m)^#{1,6}\s+" + re.escape((path[-1] or "").strip())
                            + r"\s*$\n?", "", body)
                # 合并后的跨页段落：移除段内页标记注释（机读边界，不是正文）。
                if paragraph_mode and (_PAGE_MARK.search(body) or "\n\n" in body):
                    body = _PAGE_MARK_INNER.sub("", body)
                    # 跨页/跨段残留空行压缩为单换行
                    body = re.sub(r"\n{2,}", "\n", body)
                    # 中文行内换行拼接：PDF 视觉换行不是语义换行（"5 学\n分"→"5 学分"）
                    body = re.sub(r"(?<=[\u4e00-\u9fa5，、；：？！0-9])\n"
                                  r"(?=[\u4e00-\u9fa5，、；：？！0-9])", "", body)
                # 粘连的「超长标题行」整行是正文：不得因剥标题而清空丢弃。
                if not _strip_headings(body).strip():
                    continue
                # 页标记注释是机读边界，不是正文块：跳过纯标记段。
                if _PAGE_MARK.fullmatch(body.strip()):
                    continue
                # ★ 失败/未识别页的占位文本（scan_ocr 写入）不是文档正文：
                #   保留可见（不静默丢页），但显式打标，模型不得当确定事实引用。
                #   用 search：占位行可能与正文同段（规章制度类整节成块）。
                placeholder = bool(_PAGE_PLACEHOLDER.search(body))
                flags = []
                if placeholder:
                    flags.append("页面未成功识别的占位文本，非文档正文，需人工核对后替换或删除")
                elif _segment_unverified(start, end):
                    # 扫描页 OCR 正文：未经人工核验（阶段一问题 3）——正文条件、
                    # 期限、规则与表格行组合回答时，双方各自的核验状态都不丢失。
                    flags.append("扫描页 OCR 正文，未经人工核验")
                units.append({**base, "chunk_id": _id(sid, start, end), "parent_id": sid,
                              "source_span": [start, end], "block_type": "paragraph",
                              "entity_type": "text",
                              # raw_text = span 原文（引用回看/可重建校验用）；
                              # text = 清理后的检索表示（去页标记/伪标题、拼接行内换行）。
                              "text": body, "raw_text": body_raw, "review_flags": flags})
    # Adjacent physical tables on successive pages of the same section may be
    # fragments of one long table.  A repeated header alone cannot prove it:
    # preserve both tables and their possible relationship, but do not claim
    # either range is complete until that relationship is confirmed.
    table_units = sorted((u for u in units if u.get("_table")),
                         key=lambda u: u["source_span"][0])

    def page_at(offset):
        return next((int(m.group(1)) for m in reversed(page_matches)
                     if m.end() <= offset), None)

    for previous, following in zip(table_units, table_units[1:]):
        first_page = page_at(previous["source_span"][0])
        second_page = page_at(following["source_span"][0])
        if (first_page is None or second_page != first_page + 1
                or previous["section_parent_id"] != following["section_parent_id"]):
            continue
        first, second = previous["_table"], following["_table"]
        for table, neighbor in ((first, second), (second, first)):
            table["continuity_status"] = "unresolved"
            fragment = table["fragments"][0]
            fragment["continuation"] = "unresolved"
            fragment.setdefault("possible_continuations", []).append(neighbor["table_id"])
            warning = "相邻页表格可能延续，跨页关系尚未确认"
            if warning not in table["review_flags"]:
                table["review_flags"].append(warning)
            for unit in units:
                if unit.get("table_id") == table["table_id"] and warning not in unit["review_flags"]:
                    unit["review_flags"].append(warning)

    units.sort(key=lambda u: (u["source_span"][0], u.get("row_number", 0)))
    for i, unit in enumerate(units):
        unit.update(chunk_idx=i, previous_id=units[i-1]["chunk_id"] if i else None,
                    next_id=units[i+1]["chunk_id"] if i+1 < len(units) else None)
    return units
