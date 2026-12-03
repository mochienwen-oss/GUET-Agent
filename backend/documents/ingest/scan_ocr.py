"""扫描页 OCR 与混合 PDF 按页处理（任务三 A/B，管理入口与脚本共用的单一实现）。

整理自 ``scripts/documents/ocr2md.py`` 的有效核心（PyMuPDF 渲染 + RapidOCR +
tablebuild 坐标重建），把"整页扫描 OCR"变成后端可调用的模块：

- 有文字层的页走 pdfextract 版面分析（去页眉页脚/还原表格），**只有真正没有
  文字层的页才整页 OCR**（页级判定单一来源 = ``ocr_engine.TEXT_LAYER_MIN``）；
- 混合 PDF 按原页序合并，不因个别扫描页把整份文档改成 OCR；
- 页面状态如实：text / scan / empty / failed 四态 + 每页字符数与错误，
  不静默丢页、不伪造内容；
- 表格重建（tablebuild）默认**关闭**——脚本曾对部分培养方案产生错误表格，
  开启时结果一律标记待人工核验，不当作准确表格；
- 人工补值（table_manual.json）**不属于本模块**：无法可靠确认对应关系的
  历史补值不得套用到新上传文件，CLI 路径显式传入才生效。
"""
from __future__ import annotations

from html import escape
import time

from documents.ingest import ocr_engine
from documents.ingest.ocr_engine import TEXT_LAYER_MIN

ZOOM = 8.0        # 空单元格二次 OCR 的放大倍率（与 ocr2md 同值）
DEFAULT_SCALE = 3.0   # 渲染倍率（约 216 DPI）：中文小字号 2 倍识别率明显下降


def page_text_layer(content: bytes) -> list[str]:
    """每页文字层内容（与 pdfextract 同源 pymupdf；接受字节而非路径）。"""
    import fitz

    doc = fitz.open(stream=content, filetype="pdf")
    try:
        return [(page.get_text(sort=True) or "") for page in doc]
    finally:
        doc.close()


def render_page(page, scale: float):
    import fitz
    import numpy as np

    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)


def render_clip(page, rect_pts, scale: float):
    import fitz
    import numpy as np

    clip = fitz.Rect(*rect_pts)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip,
                          colorspace=fitz.csRGB)
    return np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)


def page_to_lines(engine, img, to_bgr: bool, page, scale: float, tables: bool,
                  zoom: float = ZOOM, log=print,
                  patches: dict | None = None) -> tuple[list[str], dict]:
    """一页扫描图 → 逐行文本；表格区域（判据充分时）换成 markdown 管道表。

    ``patches`` 是人工补值表（仅 ocr2md CLI 显式传入）：只填空格、绝不覆盖。
    管理入口**不得**传入 —— 无法可靠确认对应关系的历史补值不套用到新文件。
    - 保序：tablebuild.split_regions 之外的部分按 RapidOCR 原始顺序输出；
    - 空格只报不补：放大重 OCR 只认「重新识别出来的字」，识别不出留空并计数；
    - 生不出 markdown 的表退回逐行文本，不丢内容。
    """
    raw = ocr_engine.ocr_image_with_boxes(img, to_bgr, engine=engine)
    if not raw:
        return [], {"tables": 0, "empty": 0, "zoom_fixed": 0}
    if not tables:
        return [b[4] for b in raw], {"tables": 0, "empty": 0, "zoom_fixed": 0}

    from documents.ingest import tablebuild

    boxes = [(b[0] / scale, b[1] / scale, b[2] / scale, b[3] / scale, b[4]) for b in raw]
    lines: list[str] = []
    n_tab = n_empty = n_fixed = 0
    for blk in tablebuild.split_regions(boxes):
        if blk["kind"] == "text":
            lines.extend(b[4] for b in blk["boxes"])
            continue
        tb = blk["tb"]
        n_tab += 1
        if tb["empty"] and zoom > 1:
            for ri, ci in list(tb["empty"]):
                if ri >= len(tb["row_ranges"]):
                    continue
                ry0, ry1 = tb["row_ranges"][ri]
                bx0, bx1 = tb["band_ranges"][ci]
                pad = 3
                got = ocr_engine.ocr_image_with_boxes(
                    render_clip(page, (bx0 - pad, ry0 - pad, bx1 + pad, ry1 + pad), zoom),
                    to_bgr, engine=engine)
                text = " ".join(t for *_, t in sorted(got, key=lambda b: b[0])).strip()
                if text and "|" not in text:
                    tb["rows"][ri][ci] = text
                    n_fixed += 1
            tb["empty"] = [(r, c) for r, c in tb["empty"]
                           if not tb["rows"][r][c].strip()]
        sp = tablebuild.spread_merged(tb)
        if sp["fills"]:
            log(f"     表{n_tab} 合并单元格铺开 {len(sp['fills'])} 格"
                f"（删孤儿行 {sp['dropped']}）→ 例 {sp['fills'][:3]}")
        if patches:
            use, _miss = tablebuild.apply_manual(tb, patches)
            for _r, _c, _v, _why in use:
                log(f"     表{n_tab} 人工补值 → 行{_r} 列{_c} = {_v!r}")
        left = sum(1 for r in tb["rows"] for c in r if not c.strip())
        n_empty += left
        # ★ OCR 重建表输出 HTML：<th data-unverified> 把「表头是 OCR 识别、
        #   待人工核验」的不确定状态写进表格本身 —— table_grid 读该属性进
        #   review_flags，随结构化 payload 传到查询与证据，不在结构化后消失。
        #   未识别出文字的数据格标 data-unrecognized：可能是漏识别/合并格/
        #   原表确实为空 —— **不得**表述为「原表未填写」（阶段一问题 1）。
        html = ("<table>" + "".join(
            "<tr>" + "".join(
                (f'<th data-unverified="1">{escape(v)}</th>' if ri == 0 else
                 (f'<td data-unrecognized="1">{escape(v)}</td>' if not v.strip() else f"<td>{escape(v)}</td>"))
                for v in row) + "</tr>" for ri, row in enumerate(tb["rows"]))
            + "</table>")
        lines.append(html)
        if left:
            log(f"     ⚠️ 表{n_tab} 剩 {left} 个空格"
                f"（可能是合并单元格，也可能是检测器漏检）→ 位置 {tb['empty'][:6]}")
    return lines, {"tables": n_tab, "empty": n_empty, "zoom_fixed": n_fixed}


def _has_large_raster_image(page) -> bool:
    """Distinguish a short digital notice from a possible scanned page with a text overlay."""
    import fitz

    threshold = page.rect.get_area() * 0.45
    return any((fitz.Rect(image["bbox"]) & page.rect).get_area() >= threshold
               for image in page.get_image_info())


def convert_document(content: bytes, *, scale: float = DEFAULT_SCALE,
                     rebuild_tables: bool = False, engine=None,
                     log=print, to_bgr: bool = True) -> tuple[str, dict]:
    """混合 PDF → 按页处理并合并为一份 Markdown（规格三.A）。

    返回 ``(markdown, stats)``；``stats`` 含逐页状态（text/scan/empty/failed、
    字符数、错误），失败页在 markdown 中以**可见占位**保留页序 —— 不静默丢页。
    ``rebuild_tables=True`` 时扫描页表格经 tablebuild 重建，但结果属于
    **待人工核验**（stats.ocr_tables_unverified），不得当作准确表格。
    """
    import fitz

    engine_holder = {"engine": engine}      # ★ 懒加载：纯文字 PDF 永不触碰 OCR 引擎
    engine_error = None
    stats: dict = {"pages": 0, "text_pages": 0, "scan_pages": [], "empty_pages": [],
                   "failed_pages": [], "page_parse_errors": {}, "ocr_fallback_pages": [],
                   "tables": 0, "pdf_table_issues": [], "ocr_tables_unverified": 0, "ocr_elapsed_ms": 0,
                   "per_page": [], "rebuild_tables": bool(rebuild_tables)}
    layers = page_text_layer(content)
    stats["pages"] = len(layers)
    page_errors: dict = {}
    try:                                            # 文字页版面分析（逐页）
        from documents.ingest import pdfextract
        page_mds, layout_stats = pdfextract.to_markdown_pages(content, page_errors=page_errors)
        stats["tables"] = layout_stats["tables"]
        stats["pdf_table_issues"] = layout_stats.get("table_issues", [])
    except Exception as error:                      # 版面分析不可用 → 逐页纯文本
        log(f"     ⚠️ 版面分析不可用（{type(error).__name__}: {error}），文字页退回纯文本")
        page_mds = []
        stats["layout_degraded"] = True             # ★ 降级必须可观察，不假装表格完整
    if page_mds and len(page_mds) != len(layers):
        log("     ⚠️ 页数不一致（版面分析 vs 文字层），文字页退回纯文本")
        page_mds = []
        stats["layout_degraded"] = True
    if page_errors and not stats.get("layout_degraded"):
        # ★ 页级隔离：单页表格/版面解析失败只影响该页（退回纯文本层 + 可见占位），
        #   不再连坐整文档降级。layout_degraded 仅留给「版面分析整体不可用」。
        stats["page_parse_errors"].update(page_errors)
        for page_no in sorted(page_errors):
            log(f"     ⚠️ 第 {page_no} 页表格/版面解析失败（{page_errors[page_no]}），该页退回纯文本层")

    from documents.ingest import mdify
    parts: list[str] = []
    started = time.time()
    # ★ 协作取消（阶段一 C）：run_request 断连/超时后事件置位，页间检查点
    #   让 OCR 真正停下来，而不是"前端已失败、后台悄悄跑完"。CLI 直调时
    #   无请求上下文 → check_cancelled 为 no-op，脚本行为不变。
    from agent.core.request_control import check_cancelled
    doc = fitz.open(stream=content, filetype="pdf")
    try:
        for index, page in enumerate(doc):
            check_cancelled()
            layer = layers[index].strip()
            page_no = index + 1
            ocr_error = None
            layout_unverified = not page_mds or page_no in page_errors
            layout_body = layer if layout_unverified else page_mds[index]
            # Short digital pages are legitimate evidence. OCR still handles pages
            # with no text and short overlays over a substantial raster image.
            native = len(layer) >= TEXT_LAYER_MIN or (bool(layer) and not _has_large_raster_image(page))
            if native:
                kind = "text"
                body = mdify._plain_to_md(layout_body, remove_noise=False)
                if page_no in page_errors:
                    body += f"\n\n【第 {page_no} 页版面解析失败，已退回纯文本层，请人工确认】"
            else:
                kind, body = "scan", ""
                if engine_holder["engine"] is None and engine_error is None:
                    try:
                        engine_holder["engine"] = ocr_engine.load_engine()
                    except Exception as error:
                        engine_error = f"{type(error).__name__}: {error}"
                try:
                    if engine_error is None:
                        lines, table_stats = page_to_lines(
                            engine_holder["engine"], render_page(page, scale), to_bgr, page, scale,
                            tables=rebuild_tables, log=log)
                        stats["ocr_tables_unverified"] += table_stats["tables"]
                        body = mdify._plain_to_md("\n".join(lines))
                    else:
                        ocr_error = engine_error
                except Exception as error:
                    ocr_error = f"{type(error).__name__}: {error}"
                if not body and layer:
                    kind = "text"
                    body = mdify._plain_to_md(layout_body, remove_noise=False)
                    ocr_error = ocr_error or "OCR 无结果，已保留原生文字层"
                    stats["ocr_fallback_pages"].append(page_no)
                elif ocr_error:
                    kind = "failed"
                    body = f"【第 {page_no} 页 OCR 失败：{ocr_error}】"
                    stats["failed_pages"].append(page_no)
                else:
                    stats["scan_pages"].append(page_no)
                    if not body:
                        body = f"【第 {page_no} 页未识别出内容（无文字层且 OCR 无结果），请人工确认是否空白页】"
                        stats["empty_pages"].append(page_no)

            # Apply the source marker after deciding which source supplied the
            # actual Markdown. Failed/empty scan pages remain visibly flagged.
            if kind == "text":
                stats["text_pages"] += 1
                state = " layout_unverified" if layout_unverified else ""
                parts.append(f"<!-- page {page_no} kind=text{state} -->")
            else:
                parts.append(f"<!-- page {page_no} kind=scan unverified -->")
            parts.append(body)
            stats["per_page"].append({"page": page_no, "kind": kind, "chars": len(body.strip()),
                                      "error": ocr_error or page_errors.get(page_no)})

    finally:
        doc.close()
    stats["ocr_elapsed_ms"] = int((time.time() - started) * 1000)
    md = "\n\n".join(part for part in parts if part is not None)
    return mdify._strip_repeated_page_lines(md), stats


