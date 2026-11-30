"""Split documents into retrievable prose while preserving source offsets."""
from __future__ import annotations

import hashlib
import re

VERSION = "prose-evidence/1"
HEADING = re.compile(r"^(#{1,6})[ \t]+([^\r\n]+)", re.M)
HTML_TABLE = re.compile(r"<table\b[^>]*>.*?</table\s*>", re.I | re.S)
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
    matches = [match.span() for pattern in (HTML_TABLE, MD_TABLE) for match in pattern.finditer(text)]
    return sorted(matches)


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


def _sections(text, tables):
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
    tables = table_spans(text)
    for a, b, path in _sections(text, tables):
        sid = _id(source_sha, "section", a, b)
        prose = prose_spans(text, a, b, tables)
        base = {"heading_path": path, "category": category, "chunking_version": VERSION,
                "source_sha256": source_sha, "section_parent_id": sid, "section_span": [a, b],
                "document_id": document_id, "version_id": version_id or source_sha,
                "content_id": source_sha}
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
                              # raw_text = span 原文（引用回看/可重建校验用）；
                              # text = 清理后的检索表示（去页标记/伪标题、拼接行内换行）。
                              "text": body, "raw_text": body_raw, "review_flags": flags})
    for i, unit in enumerate(units):
        unit.update(chunk_idx=i, previous_id=units[i-1]["chunk_id"] if i else None,
                    next_id=units[i+1]["chunk_id"] if i+1 < len(units) else None)
    return units
