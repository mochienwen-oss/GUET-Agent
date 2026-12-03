"""Split prose and usable table rows while preserving source offsets."""
from __future__ import annotations

import hashlib
import re

VERSION = "structure-evidence/3"
DEFAULT_PARAGRAPH_CHARS = 720
HEADING = re.compile(r"^(#{1,6})[ \t]+([^\r\n]+)", re.M)
_ORDINAL = r"[〇零一二三四五六七八九十百千两0-9]+"
ARTICLE = re.compile(
    r"^[ \t]*(?:(#{1,6})[ \t]+)?"
    rf"(第{_ORDINAL}条(?:之{_ORDINAL})?)", re.M)
_CHAPTER = re.compile(rf"^第{_ORDINAL}([章篇编卷节])")
_PLAIN_SECTION = re.compile(rf"^[ \t　]*(第{_ORDINAL}节(?:[ \t　]+[^\r\n]*)?)\r?$", re.M)
_CHAPTER_RANK = {"编": 1, "卷": 2, "篇": 3, "章": 4, "节": 5}
HTML_TABLE = re.compile(r"<table\b[^>]*>.*?</table\s*>", re.I | re.S)
_TABLE_TAG = re.compile(r"(?P<close></)table\s*>|<table\b[^>]*>", re.I)
MD_TABLE = re.compile(
    r"^[^\r\n]*\|[^\r\n]*\r?\n"
    r"[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|[ \t]*(?=\r?$)"
    r"(?:\r?\n[^\r\n]*\|[^\r\n]*)*"
    r"|^[^\r\n]*\|[^\r\n]*\r?\n"
    r"[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)+(?=\r?$)"
    r"(?:\r?\n[^\r\n]*\|[^\r\n]*)*",
    re.M,
)


def table_spans(text):
    """Find table markup ranges to exclude from prose and its parent evidence."""
    html_spans = []
    depth = 0
    for tag in _TABLE_TAG.finditer(text):
        if not tag['close']:
            if not depth:
                start = tag.start()
            depth += 1
        elif depth:
            depth -= 1
            if not depth:
                html_spans.append((start, tag.end()))
    if depth:
        html_spans.append((start, len(text)))
    md_spans = [m.span() for m in MD_TABLE.finditer(text) if not any(
        m.start() < end and start < m.end() for start, end in html_spans)]
    return sorted([*html_spans, *md_spans])


def prose_spans(text, start=0, end=None, tables=None):
    end = len(text) if end is None else end
    cursor = start
    for first, last in table_spans(text) if tables is None else tables:
        if last <= cursor:
            continue
        if first >= end:
            break
        if cursor < first:
            yield cursor, first
        cursor = min(end, last)
    if cursor < end:
        yield cursor, end


#: scan_ocr 对 OCR 失败 / 未识别 / 疑似空白页写入的占位段（保留页序、不静默丢页，
#: 但不得当正文事实）。re.M：占位行可能与正文同段（规章制度类整节成块）。
_PAGE_PLACEHOLDER = re.compile(r"^[ \t]*【第 \d+ 页[^】\r\n]*】[ \t]*\r?$", re.M)
#: scan_ocr 每页写入的来源标记（阶段一问题 3）：绑定段落与页的处理方式。
#: kind=text → 文字层；kind=scan unverified → 扫描页 OCR 正文待核验；
#: 管理员确认后 unverified → verified（显式动作）。
_PAGE_MARK = re.compile(
    r"<!-- page (\d+) kind=(text|scan)( unverified| verified(?:=[0-9a-f]{8})?| layout_unverified)? -->")
_PAGE_BREAK = re.compile(r"\s*(?:" + _PAGE_MARK.pattern + r"\s*)+")
_PDF_PARSE_NOTE = re.compile(r"^[ \t]*<!-- PDF 表格解析失败[^>\r\n]*-->[ \t]*\r?$", re.M)
_LIST_HEAD = re.compile(
    r"^(?:[一二三四五六七八九十百]+[ \t]*[、.．]|"
    r"[（(][一二三四五六七八九十百\d]+[)）]|"
    r"\d+(?:\.\d+)*[ \t]*(?:[、．]|\.(?!\d)))")
_NEW_PARAGRAPH = re.compile(r"^(?:#{1,6}[ \t]|第[一二三四五六七八九十百〇零0-9]+[章节条]|"
                            r"备注|注[:：]|说明|温馨提示|表[ \t]*\d|图[ \t]*\d|详见|其中|如下|附件)")
_CONTINUES_CLAUSE = re.compile(r"^(?:或|亦可|也可|同时|但是|但(?=[不应可对如有须]))")


def _fingerprint(payload: str) -> str:
    h = 0x811C9DC5
    for byte in payload.encode("utf-8"):
        h ^= byte
        h = (h * 0x01000193) & 0xFFFFFFFF
    return format(h, "08x")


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


def _is_heading(label: str) -> bool:
    label = label.strip()
    return (len(label) <= _MAX_HEADING_CHARS and not _looks_like_sentence(label)
            and (bool(_CHAPTER.match(label)) or not _is_stuck_heading(label)))


def clean_source_prose(fragment: str) -> str:
    """Remove pipeline metadata and join body text that continues on the next PDF page."""
    fragment = _PDF_PARSE_NOTE.sub("", _PAGE_PLACEHOLDER.sub("", fragment))

    def replace_page_break(match: re.Match) -> str:
        if match.start() == 0 or match.end() == len(fragment):
            return ""
        left, right = fragment[match.start() - 1], fragment[match.end():]
        if (match[0].count("<!-- page ") > 1 or left in "。！？!?；;：:" or _LIST_HEAD.match(right)
                or _NEW_PARAGRAPH.match(right)):
            return "\n\n"
        if left.isascii() and left.isalnum() and right[0].isascii() and right[0].isalnum():
            return " "
        return ""

    return _PAGE_BREAK.sub(replace_page_break, fragment).strip()


def _id(*parts):
    return hashlib.sha256("\0".join(map(str, parts)).encode()).hexdigest()[:24]


def _sections(text, tables):
    def outside_tables(match):
        return not any(a <= match.start() < b for a, b in tables)

    articles = {m.start(): m for m in ARTICLE.finditer(text) if outside_tables(m)}
    # ★ 标题与正文粘连（「## 九、学分修读要求 毕业总学分不低于170学分」）：
    #   粘连行或超长行不当标题、不切节，其文本留在正文里由 _strip_headings 完整保留。
    headings = {m.start(): (len(m[1]), m[2].strip()) for m in HEADING.finditer(text)
                if outside_tables(m) and _is_heading(m[2])}
    # PDF 提取后的节标题可能没有 Markdown 前缀，仍是独立的来源边界。
    headings.update({m.start(): (3, m[1].strip()) for m in _PLAIN_SECTION.finditer(text)
                     if outside_tables(m) and _is_heading(m[1])})
    starts = sorted({0, *headings, *articles})
    stack = []
    spans = []
    section_ends = {}
    for i, a in enumerate(starts):
        if a in articles:
            m = articles[a]
            prior = next((n for n, label, _ in stack if ARTICLE.match(label)), None)
            chapter = next((n for n, label, _ in reversed(stack) if _CHAPTER.match(label)), 0)
            level = chapter + 1 if chapter else (len(m[1]) if m[1] else prior or (stack[-1][0] + 1 if stack else 1))
            stack = [item for item in stack if item[0] < level] + [(level, m[2], a)]
        elif a in headings:
            level, label = headings[a]
            markdown_level = level
            chapter = _CHAPTER.match(label)
            if chapter:
                rank = _CHAPTER_RANK[chapter[1]]
                for n, title, _ in stack:
                    current = _CHAPTER.match(title)
                    if current and _CHAPTER_RANK[current[1]] >= rank:
                        level = n
                        break
                    if current:
                        level = max(level, n + 1)
                    elif chapter[1] == "节" and ARTICLE.match(title):
                        level = min(level, n)
                        break
            else:
                # PDF styling can assign the same Markdown depth to chapters and their
                # subheads. Keep the explicit parent for the next numbered article.
                parent_level = next((n for n, title, _ in reversed(stack) if _CHAPTER.match(title)), 0)
                level = max(level, parent_level + 1)
                if label.startswith("附件"):
                    level = markdown_level
            stack = [item for item in stack if item[0] < level] + [(level, label, a)]
        b = starts[i + 1] if i + 1 < len(starts) else len(text)
        section_start = next((start for _, title, start in reversed(stack)
                              if (match := _CHAPTER.match(title)) and match[1] == "节"), None)
        if section_start is not None:
            section_ends[section_start] = b
        spans.append((a, b, [title for _, title, _ in stack], section_start))

    for a, b, path, section_start in spans:
        # 条款沿用独立的检索块，节的父级范围覆盖标题和其下全部内容。
        section_span = [a, b] if section_start is None else [section_start, section_ends[section_start]]
        yield a, b, path, section_span


def _strip_headings(fragment: str) -> str:
    """段落文本剥掉合法标题行；粘连/超长标题行整行保留为正文（文本不丢）。"""
    kept = []
    for line in fragment.splitlines():
        m = HEADING.match(line)
        if m is None:
            kept.append(line)
        elif ARTICLE.match(line):
            kept.append(m[2])
        elif _is_heading(m[2]):
            continue
        else:
            # 超长/粘连/句末标点的"## 行"是正文：保留文本，去掉标题前缀
            kept.append(m.group(2).strip())
    return "\n".join(kept)


def _split_long_spans(text: str, spans: list[tuple[int, int]],
                      limit: int) -> list[tuple[int, int]]:
    """Prefer complete list items, then sentences; allow an unsplittable unit to exceed the target."""
    if limit <= 0:
        return spans
    out: list[tuple[int, int]] = []
    for start, end in spans:
        if end - start <= limit:
            out.append((start, end))
            continue
        raw = text[start:end]
        # Keep offsets identical, but a page marker can never supply a cut point.
        view = _PAGE_MARK.sub(lambda mark: " " * len(mark[0]), raw)
        paragraphs = []
        for gap in re.finditer(r"\r?\n[ \t]*\r?\n[ \r\t\n]*(?=\S)", view):
            before = view[:gap.start()].rstrip()
            after = view[gap.end():]
            if not before or before[-1] in ":：" or _CONTINUES_CLAUSE.match(after):
                continue
            last_line = before.rsplit("\n", 1)[-1]
            heading_only = _LIST_HEAD.match(last_line) and not re.search(r"[。！？!?；;，,]", last_line)
            if not heading_only and (before[-1] in "。！？!?；;" or _LIST_HEAD.match(after)):
                paragraphs.append(len(before))
        sentences = [
            item.end() for item in re.finditer(r"[。！？!?]+[”’」』）)]*", view)
            if view[item.end():].strip() and not _CONTINUES_CLAUSE.match(view[item.end():].lstrip())
        ]
        boundaries = sorted({*paragraphs, *sentences, len(view)})
        cursor = 0
        while len(view) - cursor > limit:
            target = cursor + limit
            floor = cursor + max(1, limit // 3)
            points = [p for p in paragraphs if floor <= p <= target]
            if not points:
                points = [p for p in sentences if floor <= p <= target]
            cut = points[-1] if points else next(p for p in boundaries if p > target)
            out.append((start + cursor, start + cut))
            cursor = cut
        if cursor < len(view):
            out.append((start + cursor, end))
    return out


def build_chunks(text: str, category: str = "", *,
                 document_id: int | None = None,
                 version_id: str | None = None,
                 max_paragraph_chars: int = DEFAULT_PARAGRAPH_CHARS,
                 table_issues: list[dict] | None = None) -> list[dict]:
    from documents.catalog.table_chunks import catalog_table_rows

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
        quality = ""
        if unverified:
            quality = "扫描页 OCR 正文，未经人工核验"
        elif state == "layout_unverified":
            quality = "文字层版面结构未能可靠还原，需核对原页"
        page_marks.append((mark.end(), quality))

    def _page_quality(start: int) -> str:
        state = ""
        for mark_end, quality in page_marks:
            if mark_end <= start:
                state = quality
            else:
                break
        return state

    # A regulation mentioning 毕业要求 is not a curriculum plan. Explicit source
    # category wins; infer only from actual plan headings when uncategorized.
    if "规章制度" in category:
        is_plan = False
    elif "培养方案" in category:
        is_plan = True
    else:
        is_plan = bool(re.search(r"^#{1,6}\s*(?:[一二三四五六七八九十]+、)?(?:专业简介|教学进程计划表)", text, re.M))
    tables = table_spans(text)
    indexed_tables = list(catalog_table_rows(text, enumerate(tables, 1), page_matches, table_issues=table_issues))
    for a, b, path, section_span in _sections(text, tables):
        sid = _id(source_sha, "section", a, b)
        plain_heading = _PLAIN_SECTION.match(text, a, b) if path else None
        prose_start = plain_heading.end() if plain_heading and plain_heading[1].strip() == path[-1] else a
        prose = prose_spans(text, prose_start, b, tables)
        base = {"heading_path": path, "category": category, "chunking_version": VERSION,
                "source_sha256": source_sha, "section_parent_id": _id(source_sha, "section", *section_span),
                "section_span": section_span,
                "document_id": document_id, "version_id": version_id or source_sha,
                "content_id": source_sha}
        for _, (start, end), rows, caption in indexed_tables:
            if not a <= start < b:
                continue
            table_id = _id(source_sha, 'table', start, end)
            for row_number, body, auto_eligible, span_override in rows:
                row_start, row_end = span_override or (start, end)
                row_id = _id(table_id, row_number)
                units.append({**base, 'chunk_id': row_id, 'parent_id': table_id,
                              'source_span': [row_start, row_end], 'block_type': 'table',
                              'table_id': table_id, 'row_id': row_id, 'row_number': row_number,
                              'table_auto_eligible': auto_eligible,
                              'text': f'{caption}\n{body}' if caption else body,
                              'raw_text': text[row_start:row_end], 'review_flags': []})
        for x, y in prose:
            spans = [(x, y)]
            # Regulations keep the complete article, including conditions and consequences.
            paragraph_mode = not (path and ARTICLE.match(path[-1]))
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
                    if is_plan and sub and grouped and re.match(re.escape(sub[1])+r"\.", text[grouped[-1][0]:]):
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
                    return (is_plan and len(last_line) <= 12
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
                    current = _page_quality(start)
                    for mark_end, quality in page_marks:
                        if not (start < mark_end < end):
                            continue
                        if quality != current:
                            bounds.append(mark_end)
                            current = quality
                    bounds.append(end)
                    refined.extend((bounds[i], bounds[i+1])
                                   for i in range(len(bounds)-1)
                                   if bounds[i] < bounds[i+1])
                spans = refined
            # 过长正文块按原文句界切分，表格行保持完整。
            if max_paragraph_chars:
                spans = _split_long_spans(text, spans, int(max_paragraph_chars))
            for start, end in spans:
                body_raw = text[start:end]
                body = _strip_headings(clean_source_prose(body_raw)).strip()
                if not body:
                    continue
                if is_plan and paragraph_mode:
                    body = re.sub(r"(?<=[\u4e00-\u9fa5，、0-9])\n+(?=[\u4e00-\u9fa5，、0-9])", "", body)
                quality = _page_quality(start)
                units.append({**base, "chunk_id": _id(sid, start, end), "parent_id": sid,
                              "source_span": [start, end], "block_type": "paragraph",
                              # raw_text = span 原文（引用回看/可重建校验用）；
                              # text = 清理后的检索表示（去页标记/伪标题、拼接行内换行）。
                              "text": body, "raw_text": body_raw,
                              "review_flags": [quality] if quality else []})
    units.sort(key=lambda unit: unit['source_span'][0])

    def links(left, right):
        return (left['block_type'] == right['block_type'] == 'paragraph'
                and left['parent_id'] == right['parent_id']
                and not any(left['source_span'][1] <= start < right['source_span'][0] for start, _ in tables))

    for i, unit in enumerate(units):
        unit.update(chunk_idx=i, previous_id=units[i-1]["chunk_id"] if i and links(units[i-1], unit) else None,
                    next_id=units[i+1]["chunk_id"] if i+1 < len(units) and links(unit, units[i+1]) else None)
    return units
