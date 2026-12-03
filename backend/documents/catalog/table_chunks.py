"""Project unambiguous table rows with their original column labels."""
import html
import re

_PIPE = re.compile(r"\\.|\|")
_ALIGNMENT = re.compile(r"^:?-+:?$")
_OCR_REVIEW = re.compile(r"<(?:table|t[hd])\b[^>]*\sdata-(unverified|verified)(?=[\s=>])", re.I)
_LAYOUT_REVIEW = re.compile(r"^<table\b[^>]*\sdata-layout-unverified(?=[\s=>])", re.I)
_CAPTION = re.compile(r"^(?:#{1,6}[ \t]+)?((?:附表|表)[ \t]*[〇零一二三四五六七八九十百\d]+(?:[-－.．]\d+)*[ \t　：:、.-]*\S.*)$")
_CONTINUATION = re.compile(r'^<table\b[^>]*\sdata-continues="1"(?=[\s>])', re.I)
_COMMON_HEADERS = {"专业", "学院", "名额", "人数", "项目名称", "费用", "金额", "标准", "收费标准", "收费项目",
                   "时间", "地点", "单位", "条件", "申请条件", "材料", "分值", "比例", "类别", "适用范围",
                   "文章等级", "专利类型", "项目类型", "竞赛类别", "获奖等级", "负责人",
                   "等级", "优秀", "良好", "中等", "及格", "不及格", "档次", "论文类", "专利/软著类",
                   "考察内容", "评价项目", "评价模块", "内容", "单项分值", "权重", "作者类别项目类别",
                   "国家级项目", "省部级项目", "国家级", "省部级", "省级", "市厅级", "市校级", "校级", "院级",
                   "全国竞赛", "省级竞赛", "市级竞赛", "校级竞赛", "院级竞赛",
                   "档次计分次序", "A类创新成果", "B类创新成果", "C类创新成果", "论文收录类别",
                   "论文发表和收录状态", "论文证明材料", "论文类型", "参考内容", "加分项", "加分分值"}
_RANK_HEADER = re.compile(
    r"(?:第[一二三四五六七八九十\d]+(?:作者(?:或通信作者)?(?:加分|计分|得分|分值)?|名)(?:[-–—至]第?\d+名?)?"
    r"|第\d+(?:及以后|及之后)|前\d+名|排名\d+(?:[-–—至]\d+)?|\d+名(?:及以后|及之后)|第\d+[-–—至]\d+名)"
)
TABLE_PROOF_FIELDS = ("table_review_sha256", "table_validation_sha256")


def _pipe_cells(line):
    line = line.strip()
    indices = [match.start() for match in _PIPE.finditer(line) if match[0] == '|']
    bounds = [-1, *indices, len(line)]
    first = 1 if line.startswith('|') else 0
    last = len(bounds) - 2 if indices and indices[-1] == len(line) - 1 else len(bounds) - 1
    return [line[bounds[i]+1:bounds[i+1]].strip().replace(r"\|", "|") for i in range(first, last)]


def _pipe_html(raw):
    header, separator, *rows = [_pipe_cells(line) for line in raw.splitlines()]
    if not header or len(separator) != len(header) or not all(map(_ALIGNMENT.fullmatch, separator)):
        raise ValueError("Markdown 表格的表头与分隔行不对应")
    if any(len(row) != len(header) for row in rows):
        raise ValueError("Markdown 表格各行列数不一致")
    parts = ['<table>']
    for number, row in enumerate([header, *rows]):
        tag = 'td' if number else 'th'
        parts.append('<tr>' + ''.join(f'<{tag}>{html.escape(value)}</{tag}>' for value in row) + '</tr>')
    return ''.join(parts) + '</table>'


def _label_parts(grid, depth, column):
    parts = []
    seen = set()
    for row in range(depth):
        cell = grid.get((row, column))
        if cell and cell['cell_id'] not in seen:
            value = re.sub(r"\s+", " ", cell['text']).strip()
            if value:
                parts.append(value)
            seen.add(cell['cell_id'])
    return parts


def _header_depth(grid, cells, row_count, width, depth, known_headers):
    explicit_rows = 0
    for row in range(row_count):
        if not all(grid[row, col]['explicit_th'] for col in range(width)):
            break
        explicit_rows += 1
    if explicit_rows:
        return explicit_rows
    # PDF and DOCX exports use td even for headings. A closed top band with
    # multiple recognized labels can identify an otherwise unlabeled layout grid.
    for candidate in range(1, min(12, row_count - 1) + 1):
        if any(cell['row'] <= candidate < cell['row'] + cell['rowspan'] - 1 for cell in cells):
            continue
        paths = [_label_parts(grid, candidate, col) for col in range(width)]
        if not all(paths) or len({tuple(parts) for parts in paths}) != width:
            continue
        labels = {re.sub(r"\s|[（(].*?[）)]", '', label)
                  for parts in paths for label in [*parts, ''.join(parts)]}
        recognized = labels & known_headers
        ranked_header = candidate == 1 and recognized and any(_RANK_HEADER.fullmatch(label) for label in labels)
        if candidate == depth or len(recognized) >= 2 or ranked_header:
            return candidate
    raise ValueError("表头无法确认列名，需要人工核对")


def _column_rows(raw, *, scanned=False):
    """Return labels, rows with original values, and skipped-row reasons."""
    # table_grid uses the same source fingerprint as the main chunk splitter.
    from documents.review.table_grid import HEADER_WORDS, table_grid

    source = raw if raw.lstrip().startswith('<') else _pipe_html(raw)
    if _LAYOUT_REVIEW.match(source):
        raise ValueError("PDF 表格版面待核对")
    grid, cells, row_count, width, depth, flags = table_grid(source)
    marks = {match[1].lower() for match in _OCR_REVIEW.finditer(source)}
    if ('unverified' in marks
            or (scanned or marks) and 'OCR 表头经人工核对确认' not in flags):
        raise ValueError("OCR 表格尚未核验")
    if row_count < 2 or not width:
        raise ValueError("缺少表头或数据行")
    if len(grid) != row_count * width:
        raise ValueError("表格网格有缺口，无法可靠对应字段")

    depth = _header_depth(grid, cells, row_count, width, depth, HEADER_WORDS | _COMMON_HEADERS)
    paths = [_label_parts(grid, depth, col) for col in range(width)]
    labels = [' / '.join(parts) for parts in paths]
    if depth == row_count or not all(labels) or len(set(labels)) != width:
        raise ValueError("缺少数据行，或表头列名缺失或重复")
    if any(grid[depth, col]['row'] <= depth for col in range(width)):
        raise ValueError("表头与数据行共用合并单元格")

    rows, skipped = [], []
    for row in range(depth, row_count):
        row_number = row + 1
        fields = [grid[row, col] for col in range(width)]
        if any(cell['ocr_unrecognized'] for cell in fields):
            skipped.append((row_number, "含 OCR 未识别单元格"))
        elif any(cell['colspan'] > 1 for cell in fields):
            skipped.append((row_number, "数据合并格跨越不同表头"))
        elif any(cell['row'] == row_number and cell['text'].strip() for cell in fields):
            values = [cell['text'] for cell in fields]
            # A repeated header in a multipage table is structure, not a value row.
            if [re.sub(r"\s+", " ", value).strip() for value in values] != labels:
                rows.append((row_number, values))
    return labels, rows, skipped


def _row_text(labels, values):
    return '\n'.join(f'{label}：{value or "〔空白〕"}' for label, value in zip(labels, values))


def table_rows(raw, *, scanned=False):
    """Project distinctly labeled rows, raising for an unsafe whole table."""
    labels, rows, skipped = _column_rows(raw, scanned=scanned)
    return [(number, _row_text(labels, values)) for number, values in rows], skipped


def table_caption(text, section_start, table_start):
    previous_line = text[section_start:table_start].rstrip().rpartition('\n')[2].strip()
    match = _CAPTION.fullmatch(previous_line)
    return match[1] if match else ''


def _continued_values(previous, current):
    """Append a PDF continuation only to the fields with open enumerations."""
    if not previous[0] or current[0] or not any(current[1:]):
        return None
    if any(new and not old.rstrip().endswith(('；', ';', '、', '，', ','))
           for old, new in zip(previous[1:], current[1:])):
        return None
    return [f"{old}\n{new}" if new else old for old, new in zip(previous, current)]


def catalog_table_rows(text, numbered_tables, page_matches, *, table_issues=None):
    """Project tables in source order and join only verified adjacent-page layouts."""
    catalog = []

    def report(issue, reason, row_number=None):
        if table_issues is not None:
            table_issues.append(dict(issue, reason=reason, **(
                {'row_number': row_number} if row_number is not None else {})))

    for number, (start, end) in numbered_tables:
        raw = text[start:end]
        issue = {'index': number, 'source_span': [start, end]}
        page = next((mark for mark in reversed(page_matches) if mark.end() <= start), None)
        scanned = bool(page and page[2] == 'scan')
        if page:
            issue['page'] = int(page[1])
        try:
            if raw.startswith('<') and not re.search(r"</table\s*>\s*$", raw, re.I):
                raise ValueError("HTML 表格未闭合")
            if any(start < mark.start() < end for mark in page_matches):
                raise ValueError("表格跨越页面边界，需要核实续表关系")
            labels, rows, skipped = _column_rows(raw, scanned=scanned)
        except ValueError as error:
            report(issue, str(error))
            continue

        caption = table_caption(text, page.end() if page else 0, start)
        layout_unverified = bool(page and (page[3] or '').strip() == 'layout_unverified')
        if layout_unverified:
            report(issue, "页面版面未核验")
        auto_eligible = not scanned and not layout_unverified and not _OCR_REVIEW.search(raw)
        projected = [(row, values, auto_eligible, None) for row, values in rows]
        if _CONTINUATION.match(raw):
            previous = catalog[-1] if catalog else None
            if (not previous or previous['number'] + 1 != number or page is None
                    or previous['page'] != int(page[1]) - 1
                    or text[previous['span'][1]:page.start()].strip()
                    or text[page.end():start].strip()
                    or caption or not previous['caption'] or previous['labels'] != labels
                    or not previous['auto'] or not auto_eligible):
                report(issue, "无法确认续表与上一页的列或位置关系")
                continue
            caption = previous['caption']
            if projected and not projected[0][1][0]:
                row, values, _, _ = projected.pop(0)
                prior = previous['rows']
                joined = _continued_values(prior[-1][1], values) if prior else None
                if joined is not None:
                    prior_row, _, prior_auto, prior_span = prior[-1]
                    first = (prior_span or previous['span'])[0]
                    # Source preview highlights the originating row in the first
                    # table of the span, while the span preserves both pages.
                    prior[-1] = (prior_row, joined, prior_auto, (first, end))
                else:
                    report(issue, "续表首行没有明确的所属条目", row)

        for row, reason in skipped:
            report(issue, reason, row)
        if not rows and not skipped:
            report(issue, "表中没有可检索的数据行")
        for row, values, auto, _ in projected:
            if auto and not values[0]:
                report(issue, "首列为空，待核对行归属", row)
        catalog.append({'number': number, 'span': (start, end), 'page': int(page[1]) if page else None,
                        'caption': caption, 'labels': labels, 'rows': projected, 'auto': auto_eligible})

    for table in catalog:
        rows = [(row, _row_text(table['labels'], values), bool(auto and values[0]), span)
                for row, values, auto, span in table['rows']]
        yield table['number'], table['span'], rows, table['caption']


def table_index_proof(unit, action, review_sha, *, auto_quality=False):
    """Keep human decisions and automatic structural validation distinguishable."""
    if unit.get("review_flags") or action == "reject":
        return None
    if action == "verify":
        return "table_review_sha256", review_sha
    if auto_quality and unit.get("table_auto_eligible"):
        return "table_validation_sha256", review_sha
    return None
