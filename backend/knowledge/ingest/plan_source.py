# plan_source.py —— 培养方案专用：只解析并保留两大板块
#
# 业务口径（不是通用章节解析组件）：
#   培养方案只处理"十、教学进程计划表"与"十一、培养计划学时、学分统计表"的表格信息；
#   其余章节不解析、不入库、不可检索。身份（专业/年级）只取自调用方标题。
#
# 路径优先级（2026-11-09 拍板：确定性主路，多模态仅兜底）：
#   1) 确定性版面/表格解析（pdfextract lattice → scan_ocr 按页管线）全量解析后，
#      只保留两板块页段 —— 文字层页秒级、结构零识别错误（实测 108 门课程、
#      000114 前导零、CET-4 规则全对；多模态基线丢前导零、规则丢失）。
#   2) 多模态兜底（deploy/multimodal.json enabled 开关）：仅当板块内存在
#      「无文字层且 OCR 失败/无结果」的页时，对这些页调用模型替换占位；
#      文字层完好的页永远用确定性结果，不被模型输出覆盖。
#   定位失败（无文字层/标题缺失）时如实返回 located=False 并保留全文，不静默裁切。
import re
import time


def convert_plan_pdf(content: bytes, log=None) -> tuple[str, dict]:
    """PDF → (仅两板块的 markdown, stats)。stats 含 section_pages 供审计。"""
    from knowledge.curriculum.sections import keep_pages, locate_section_pages

    started = time.monotonic()
    info = locate_section_pages(content)
    stats = {"source": "plan", "section_pages": info, "located": bool(info["located"])}
    if log:
        log(f"[plan] 板块定位：ten={info.get('ten')} eleven={info.get('eleven')} "
            f"pages={info.get('pages')}")

    if not info["located"]:
        # 无法定位：回退全量解析并保留全文（不猜、不裁切），由上层提示人工确认
        markdown, inner = _full_parse(content)
        inner.pop("source", None)
        stats.update(inner)
        stats["source"] = "plan-fallback-full"
        stats["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        return markdown, stats

    # 1) 确定性主路：全量解析（文字层 PDF 秒级）→ 只保留两板块页段
    markdown, inner = _full_parse(content)
    inner.pop("source", None)
    stats.update(inner)
    stats["pages_total"] = stats.get("pages")
    markdown = keep_pages(markdown, info["pages"])
    stats["source"] = "plan-ocr-filtered"
    stats["pages_kept"] = len(info["pages"])

    # 2) 多模态兜底：只补 OCR 失败/无结果的板块页（配置开关控制）
    needy = sorted(set(info["pages"])
                   & (set(inner.get("failed_pages") or [])
                      | set(inner.get("empty_pages") or [])))
    if needy:
        patched = _multimodal_fallback(content, needy, markdown, stats, log)
        if patched is not None:
            markdown = patched
    stats["elapsed_ms"] = int((time.monotonic() - started) * 1000)
    return markdown, stats


def _multimodal_fallback(content: bytes, pages, markdown: str,
                         stats: dict, log=None) -> str | None:
    """对 OCR 失败/无结果的板块页逐页调用多模态，替换对应页段。

    未启用/未就绪/调用失败：如实记录进 stats（multimodal_fallback_*），返回 None，
    保留确定性输出（失败页占位仍在），不假装兜底成功。
    """
    try:
        from knowledge.ingest import multimodal_client
        if not multimodal_client.status().get("ready"):
            stats["multimodal_fallback_skipped"] = "多模态未启用/未就绪：保留 OCR 失败占位，待人工确认"
            return None
    except (OSError, ValueError) as error:
        stats["multimodal_fallback_skipped"] = f"多模态配置无法加载：{error}"
        return None
    if log:
        log(f"[plan] 多模态兜底页：{pages}")
    try:
        replacement, _ = multimodal_client.convert_pdf(
            content, page_ranges=[(page, page) for page in pages])
    except Exception as error:
        stats["multimodal_fallback_error"] = f"{type(error).__name__}: {error}"
        return None
    stats["multimodal_fallback_pages"] = list(pages)
    return _replace_pages(markdown, replacement, pages)


_PAGE_SPLIT = re.compile(r"(?=<!-- page \d+ kind=[^>]*-->)")
_PAGE_HEAD = re.compile(r"<!-- page (\d+) ")


def _replace_pages(markdown: str, replacement: str, pages) -> str:
    """把 markdown 中指定页的页段替换为 replacement 中同页码的页段。"""
    wanted = {int(page) for page in pages}

    def _segments(md: str) -> dict:
        table = {}
        for part in _PAGE_SPLIT.split(md or ""):
            head = _PAGE_HEAD.match(part)
            if head:
                table[int(head.group(1))] = part
        return table

    replacements = _segments(replacement)
    out = []
    for part in _PAGE_SPLIT.split(markdown or ""):
        head = _PAGE_HEAD.match(part)
        number = int(head.group(1)) if head else None
        out.append(replacements[number] if number in wanted and number in replacements
                   else part)
    return "".join(out)


def _full_parse(content: bytes):
    from knowledge.ingest import scan_ocr

    return scan_ocr.convert_document(content, rebuild_tables=True, log=lambda *a: None)
