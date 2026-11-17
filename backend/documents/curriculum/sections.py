# sections.py —— 培养方案两大板块定位（仅此一类文档，不做通用章节解析）
#
# 范围口径（业务规定）：培养方案只处理两个板块的表格信息——
#   十、教学进程计划表
#   十一、培养计划学时、学分统计表
# 其余章节（专业简介/培养目标/毕业要求矩阵等）不解析、不入库、不可检索。
#
# 定位依据：PDF 文字层标题。扫描版无文字层时 located=False，由调用方回退全量。
# 身份（专业/年级）由调用方传入的标题提供，不依赖封面页。
import re

#: 标题匹配（容忍文字层里的空格与顿号变体）
_SECTION_TEN = re.compile(r"十\s*[、.．]\s*教学进程计划表")
_SECTION_ELEVEN = re.compile(r"十一\s*[、.．]\s*培养计划学时\s*[、.．]?\s*学分统计表")


def _flat(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def locate_section_pages(content: bytes) -> dict:
    """PDF → 两板块页码范围。

    返回：
      {"located": bool, "ten": [start, end] | None, "eleven": [start, end] | None,
       "pages": [10, …, 21]}
    ``start`` 为板块标题所在页（1 基）；十的 end = 十一起始页 - 1（无十一则到文末）。
    """
    import fitz

    book = fitz.open(stream=content, filetype="pdf")
    try:
        flat_pages = [_flat(page.get_text() or "") for page in book]
    finally:
        book.close()
    total = len(flat_pages)
    ten = next((i + 1 for i, text in enumerate(flat_pages)
                if _SECTION_TEN.search(text)), None)
    eleven = next((i + 1 for i, text in enumerate(flat_pages)
                   if _SECTION_ELEVEN.search(text)), None)
    if ten is None and eleven is None:
        return {"located": False, "ten": None, "eleven": None, "pages": []}
    if ten is None:                     # 只找到十一：从十一开始
        ten_range = None
        eleven_range = [eleven, total]
        pages = list(range(eleven, total + 1))
    elif eleven is None:                # 只找到十：到文末
        ten_range = [ten, total]
        eleven_range = None
        pages = list(range(ten, total + 1))
    else:
        if eleven <= ten:               # 防御：标题顺序异常按只找到十处理
            ten_range, eleven_range = [ten, total], None
            pages = list(range(ten, total + 1))
        else:
            ten_range = [ten, eleven - 1]
            eleven_range = [eleven, total]
            pages = list(range(ten, total + 1))
    return {"located": True, "ten": ten_range, "eleven": eleven_range,
            "pages": pages}


def keep_pages(markdown: str, pages) -> str:
    """只保留指定页的 markdown 段（页标记与页序不变；未列入的页整段丢弃）。"""
    wanted = {int(page) for page in pages}
    parts = re.split(r"(?=<!-- page \d+ kind=[^>]*-->)", markdown or "")
    kept = []
    for part in parts:
        match = re.match(r"<!-- page (\d+) ", part)
        if match and int(match.group(1)) in wanted:
            kept.append(part)
    return "".join(kept)
