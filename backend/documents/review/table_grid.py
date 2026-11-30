"""Grid parsing for the legacy document review editor."""
import re

from bs4 import BeautifulSoup

from documents.catalog.document_chunks import _fingerprint

HEADER_WORDS = {"课程名称", "课程代码", "学分", "学时", "总学时", "序号", "课程性质",
                "开课学期", "毕业要求", "分解指标", "支撑课程", "项目", "类别",
                "课程类别", "课程模块", "成绩", "备注", "认定学分", "姓名", "考核方式"}

def _table_fingerprint(raw: str) -> str:
    """Bind confirmation to the exact table markup, including spans and empty cells."""
    canonical = re.sub(r'\s+data-(?:unverified|verified)="[^"]*"', '', raw,
                       flags=re.IGNORECASE)
    return _fingerprint(canonical)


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
