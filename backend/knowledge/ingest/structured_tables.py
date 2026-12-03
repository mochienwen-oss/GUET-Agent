# structured_tables.py —— 多模态表格输出契约 → 既有 markdown 管线的适配层
#
# 背景：OCR 对跨页表格的版面重建不可靠。计划用多模态模型替代 OCR 的"版面理解"
# 环节：模型逐页读图，输出**结构化参数**（页序号 / 页类型 / 文本块 / 表格块），
# 本模块把它校验并渲染成与 ``scan_ocr.convert_document`` 完全相同的 markdown
# 契约（``<!-- page N kind=... -->`` + HTML 表格），此后分块（build_chunks）、
# 逻辑表发布（publish_in_session）、培养方案抽取（extract/publish_curriculum）、
# 规则索引（index_plan_rules）与检索/融合全部无需改动。
#
# 契约（multimodal-tables/1）::
#
#   document = {
#     "contract": "multimodal-tables/1",
#     "pages": [
#       {"page": 1, "kind": "text" | "scan" | "empty" | "failed",
#        "blocks": [
#          {"type": "markdown", "text": "..."},
#          {"type": "table", "unverified": false,
#           "rows": [[{"text": "课程模块", "tag": "td", "rowspan": 1,
#                      "colspan": 1, "unrecognized": false}, ...], ...]},
#        ]},
#     ],
#   }
#
# 语义约束（诚实性，与既有管线一致）：
#   * 逐页输出：跨页表格**按页切开**，不得由模型预先合并——跨页延续关系由
#     documents/curriculum/fragments.py 依证据（同章节/相邻页/表头签名/无正文
#     间隔）判定；模型若把两页合成一张表，会破坏"跨页关系未经确认"的诚实表达；
#   * 不补写原文没有的内容：续表的模块列在第二页无文字时保持空单元格，由
#     fragments 确认后继承；模型不得把第一页的模块文字"补"进第二页；
#   * 扫描页表格必须 ``kind="scan"`` 且表格 ``unverified=true``（表头单元格
#     必须是 th，用于承载 data-unverified 标记），否则管线无法把"待人工核验"
#     传递到 review_flags；
#   * ``unrecognized=true`` 表示格内识别不确定（漏识别/合并格），对应既有
#     data-unrecognized 语义——空值不得被断言为"原表为空"。
#
# 与既有代码的衔接：本模块只产出 markdown 字符串。生产接入点 =
# ``scan_ocr.convert_document`` 的返回值（markdown, stats）；多模态客户端返回
# 结构化 document → ``document_to_markdown`` → 之后全链路不变。
import re

from bs4 import BeautifulSoup

CONTRACT = "multimodal-tables/1"
PAGE_KINDS = {"text", "scan", "empty", "failed"}
BLOCK_TYPES = {"markdown", "table"}
_TABLE_RE = re.compile(r"<table>.*?</table>", re.S)
_PAGE_MARK = re.compile(r"<!-- page (\d+) kind=(text|scan)( unverified| verified(?:=[0-9a-f]{8})?)? -->")


class ContractError(ValueError):
    """模型输出不符合契约——入库前拒收（fail closed），不产生半结构数据。"""


# ---------------------------------------------------------------- 校验

def _cell_grid(rows, where):
    """展开 span 得到占位网格；每行宽度必须一致，span 不得越界/重叠。"""
    grid, width = {}, None
    for r, row in enumerate(rows):
        if not isinstance(row, list) or not row:
            raise ContractError(f"{where}: 第 {r + 1} 行不是非空单元格列表")
        c = 0
        for cell in row:
            if not isinstance(cell, dict):
                raise ContractError(f"{where}: 第 {r + 1} 行存在非对象单元格")
            while (r, c) in grid:
                c += 1
            rs = int(cell.get("rowspan") or 1)
            cs = int(cell.get("colspan") or 1)
            if rs < 1 or cs < 1:
                raise ContractError(f"{where}: 第 {r + 1} 行 span 非法（rowspan={rs}, colspan={cs}）")
            if r + rs > len(rows):
                raise ContractError(f"{where}: 第 {r + 1} 行 rowspan 越界（{rs} 行超过表尾）")
            if cs > 256:
                raise ContractError(f"{where}: 第 {r + 1} 行 colspan 超上限（{cs}）")
            for rr in range(r, r + rs):
                for cc in range(c, c + cs):
                    if (rr, cc) in grid:
                        raise ContractError(f"{where}: 合并区域重叠（第 {rr + 1} 行第 {cc + 1} 列）")
                    grid[rr, cc] = cell
            c += cs
        row_width = max((cc + 1 for (rr, cc) in grid if rr == r), default=0)
        width = row_width if width is None else max(width, row_width)
    if width is None or width == 0:
        raise ContractError(f"{where}: 表格为空")
    for r in range(len(rows)):
        covered = {cc for (rr, cc) in grid if rr == r}
        if covered != set(range(width)):
            raise ContractError(
                f"{where}: 第 {r + 1} 行宽度 {len(covered)} 与表宽 {width} 不一致"
                "（span 展开后必须每行等宽）")
    return width


def validate_document(document, *, require_sequence=True):
    """契约校验：任何不合规都抛 ContractError（不渲染、不入库）。

    ``require_sequence=False`` 供"按页段诊断"使用（只校验每页自身结构，
    不要求页码从 1 连续）；生产入库一律默认 True。
    """
    if not isinstance(document, dict):
        raise ContractError("document 必须是对象")
    if document.get("contract") not in (None, CONTRACT):
        raise ContractError(f"未知契约版本：{document.get('contract')!r}（期望 {CONTRACT}）")
    pages = document.get("pages")
    if not isinstance(pages, list) or not pages:
        raise ContractError("pages 必须是非空列表")
    expected = 1
    for index, page in enumerate(pages):
        where = f"第 {index + 1} 个 page 对象"
        if not isinstance(page, dict):
            raise ContractError(f"{where} 不是对象")
        number = page.get("page")
        if require_sequence:
            if number != expected:
                raise ContractError(f"{where} 页码 {number!r} 应为 {expected}（不得跳页/乱序）")
            expected += 1
        elif not isinstance(number, int) or number < 1:
            raise ContractError(f"{where} 页码 {number!r} 必须是正整数")
        kind = page.get("kind")
        if kind not in PAGE_KINDS:
            raise ContractError(f"{where} kind={kind!r} 不在 {sorted(PAGE_KINDS)} 中")
        blocks = page.get("blocks")
        if not isinstance(blocks, list):
            raise ContractError(f"{where} blocks 必须是列表")
        if kind in {"empty", "failed"} and blocks:
            raise ContractError(f"{where} kind={kind} 不允许携带内容块（占位由管线生成）")
        for b_index, block in enumerate(blocks):
            bwhere = f"{where} 第 {b_index + 1} 个块"
            if not isinstance(block, dict):
                raise ContractError(f"{bwhere} 不是对象")
            if block.get("type") not in BLOCK_TYPES:
                raise ContractError(f"{bwhere} type 必须为 markdown/table")
            if block["type"] == "markdown":
                text = block.get("text")
                if not isinstance(text, str) or not text.strip():
                    raise ContractError(f"{bwhere} markdown 块 text 不能为空")
                continue
            if page["kind"] != "scan" and block.get("unverified"):
                raise ContractError(f"{bwhere} 文字页表格不得标记 unverified（只允许扫描页）")
            rows = block.get("rows")
            if not isinstance(rows, list) or not rows:
                raise ContractError(f"{bwhere} table 块 rows 不能为空")
            _cell_grid(rows, bwhere)
            tags = {str(cell.get("tag") or "td") for row in rows for cell in row}
            if not tags <= {"td", "th"}:
                raise ContractError(f"{bwhere} 单元格 tag 只能为 td/th")
            if block.get("unverified") and "th" not in tags:
                raise ContractError(
                    f"{bwhere} unverified 表格必须含 th 表头单元格"
                    "（data-unverified 标记挂在 th 上，否则核验状态会丢失）")


# ---------------------------------------------------------------- 渲染

def _escape(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _render_table(block, page_kind):
    unverified = bool(block.get("unverified"))
    verified = (block.get("verified") or "").strip()
    lines = ["<table>"]
    for row in block["rows"]:
        cells = []
        for cell in row:
            tag = str(cell.get("tag") or "td")
            text = _escape(cell.get("text") or "")
            attrs = [f'rowspan="{int(cell.get("rowspan") or 1)}"',
                     f'colspan="{int(cell.get("colspan") or 1)}"']
            if cell.get("unrecognized"):
                attrs.append('data-unrecognized="true"')
            if unverified and tag == "th" and "data-unverified" not in " ".join(attrs):
                attrs.append('data-unverified="true"')   # 表头承载整表待核验状态
            # 人工核对指纹（data-verified="<指纹>"）：必须在往返中保留，
            # 否则"已核对"会静默退回"待核验"（table_grid 按内容指纹校验）。
            if verified and tag == "th" and "data-verified" not in " ".join(attrs):
                attrs.append(f'data-verified="{_escape(verified)}"')
            cells.append(f"<{tag} " + " ".join(attrs) + f">{text}</{tag}>")
        lines.append("<tr>" + "".join(cells) + "</tr>")
    lines.append("</table>")
    return "\n".join(lines)


def document_to_markdown(document, *, require_sequence=True):
    """结构化 document → 既有 markdown 契约（校验失败抛 ContractError）。"""
    validate_document(document, require_sequence=require_sequence)
    parts = []
    for page in document["pages"]:
        # ★ 分块器的页标记只认 kind=(text|scan)：empty/failed 页必须落在 text 标记下，
        #   靠占位文本表达"未识别"，否则页边界会被前一段吞掉（真实集成 bug）。
        marker_kind = "scan" if page["kind"] == "scan" else "text"
        marker = f"<!-- page {page['page']} kind={marker_kind}"
        if marker_kind == "scan":
            marker += " unverified"
        marker += " -->"
        parts.append(marker)
        if page["kind"] == "empty":
            # 与 scan_ocr 同口径：空页必须可见占位，不静默丢页（_PAGE_PLACEHOLDER 可识别）
            parts.append(f"【第 {page['page']} 页未识别出内容，请人工确认是否空白页】")
            continue
        if page["kind"] == "failed":
            parts.append(f"【第 {page['page']} 页解析失败，需人工核对原图】")
            continue
        for block in page.get("blocks") or []:
            if block["type"] == "markdown":
                parts.append(block["text"].strip("\n"))
            else:
                parts.append(_render_table(block, page["kind"]))
    return "\n\n".join(parts) + "\n"


def pipeline_output(document, *, require_sequence=True):
    """多模态客户端入口：document → (markdown, stats)，与 convert_document 同形。

    未来接入点：``scan_ocr.convert_document`` 的等价替换 ——
    模型逐页读图产出 document → ``pipeline_output`` → 现有入库链路原样执行。
    ``stats`` 覆盖 admin 解析接口读取的字段（页状态/扫描页/待核验表格数），
    告警口径与 OCR 管线一致。
    ``require_sequence=False`` 供"只解析目标页段"的整份文档使用（页码不从 1 起）。
    """
    validate_document(document, require_sequence=require_sequence)
    markdown = document_to_markdown(document, require_sequence=require_sequence)
    pages = document["pages"]
    stats = {
        "pages": len(pages),
        "text_pages": sum(1 for page in pages if page["kind"] == "text"),
        "scan_pages": [page["page"] for page in pages if page["kind"] == "scan"],
        "empty_pages": [page["page"] for page in pages if page["kind"] == "empty"],
        "failed_pages": [page["page"] for page in pages if page["kind"] == "failed"],
        "ocr_tables_unverified": sum(
            1 for page in pages for block in page.get("blocks") or []
            if block["type"] == "table" and block.get("unverified")),
        "ocr_elapsed_ms": 0,
        "rebuild_tables": True,
        "per_page": [{"page": page["page"], "kind": page["kind"],
                     "blocks": len(page.get("blocks") or [])} for page in pages],
        "source": "multimodal",
    }
    return markdown, stats


def _parse_table(raw, page_kind):
    soup = BeautifulSoup(raw, "html.parser")
    table = soup.find("table")
    unverified = table.find("th", attrs={"data-unverified": True}) is not None
    verified_tag = table.find("th", attrs={"data-verified": True})
    rows = []
    for tr in table.find_all("tr"):
        cells = []
        for tag in tr.find_all(["td", "th"], recursive=False):
            cells.append({
                "text": tag.get_text("\n", strip=True),
                "tag": tag.name,
                "rowspan": int(tag.get("rowspan", 1) or 1),
                "colspan": int(tag.get("colspan", 1) or 1),
                **({"unrecognized": True} if tag.has_attr("data-unrecognized") else {}),
            })
        if cells:
            rows.append(cells)
    block = {"type": "table", "rows": rows}
    if unverified and page_kind == "scan":
        block["unverified"] = True
    if verified_tag is not None:
        block["verified"] = (verified_tag.get("data-verified") or "").strip()
    return block
