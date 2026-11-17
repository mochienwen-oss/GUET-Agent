"""表格行编辑写回解析正文。

行块文本是「标签：值」按行拼接的投影，不是原文切片（多行共享整表 span），
所以不能按 span 直接替换。这里用行单元自带的 table_fields 把投影拆回单元格，
只改人真正改动的那一格，再重新切块比对渲染值确认归属正确——不符就整块拒绝、
正文不动。宁可拒绝，不可猜错。
"""
from __future__ import annotations

import html
import re

from bs4 import BeautifulSoup

from documents.catalog.document_chunks import table_grid
from documents.catalog.text_normalization import normalize_cell_text

_BLANK = "〔空白，原表未填写〕"
_UNRECOGNIZED = "〔OCR 未识别，待人工核对〕"
_CLOSE_CELL = re.compile(r"</t[dh]\s*>")
_PIPE = re.compile(r"(?<!\\)\|")


def _shown(field: dict, value: str | None) -> str:
    """与 document_chunks._row 的展示口径同源（含模块名连排、空白/未识别占位）。"""
    if value is None:
        return _UNRECOGNIZED if field.get("ocr_unrecognized") else _BLANK
    if "模块" in field["header"]:
        return value.replace("\n", "")
    return value


def _segments(fields: list[dict]) -> list[str]:
    return [f'{f["header"]}：{_shown(f, f["text"] or None)}' for f in fields]


def _split_by_anchors(text: str, labels: list[str]) -> list[str] | None:
    """按有序的列标签锚点把编辑后文本切回逐格值。

    值本身可以跨行（单元格里的 <br>），所以不能按 \\n 硬切；同名标签靠顺序消歧。
    """
    values: list[str] = []
    pos = 0
    for i, label in enumerate(labels):
        prefix = f"{label}："
        if not text.startswith(prefix, pos):
            return None
        start = pos + len(prefix)
        if i + 1 < len(labels):
            nxt = text.find("\n" + f"{labels[i + 1]}：", start)
            if nxt < 0:
                return None
            values.append(text[start:nxt])
            pos = nxt + 1
        else:
            values.append(text[start:])
    return values


def _line_starts(raw: str) -> list[int]:
    starts, total = [0], 0
    for line in raw.splitlines(keepends=True)[:-1]:
        total += len(line)
        starts.append(total)
    return starts


def _splice(raw: str, edits: list[tuple[int, int, str]]) -> str:
    for start, end, new in sorted(edits, key=lambda e: e[0], reverse=True):
        raw = raw[:start] + new + raw[end:]
    return raw


def _replace_html(raw: str, fields: list[dict],
                  changed: list[tuple[int, str]]) -> tuple[str | None, str]:
    """定点替换单元格 inner text，绝不重序列化整表。

    源表可能含裸 `<`（如 `425≤A<567`），重序列化会把未编辑的格子也改成 `&lt;`。
    """
    _grid, cells, *_ = table_grid(raw)
    table = BeautifulSoup(raw, "html.parser").find("table")
    tags = table.find_all(["td", "th"]) if table else []
    if len(tags) != len(cells):
        return None, "表格结构与解析结果不一致，请刷新后重试"
    by_id = {c["cell_id"]: i for i, c in enumerate(cells)}
    starts = _line_starts(raw)
    edits = []
    for i, value in changed:
        field = fields[i]
        index = by_id.get(field["cell_id"])
        if index is None:
            return None, f'找不到「{field["header"]}」对应的单元格'
        tag = tags[index]
        if not all(isinstance(child, str) for child in tag.contents):
            return None, f'「{field["header"]}」单元格含嵌套标签，不支持编辑'
        tag_start = starts[tag.sourceline - 1] + tag.sourcepos
        open_end = raw.find(">", tag_start)
        close = _CLOSE_CELL.search(raw, open_end + 1) if open_end >= 0 else None
        if close is None:
            return None, f'无法定位「{field["header"]}」单元格边界'
        edits.append((open_end + 1, close.start(), html.escape(value, quote=False)))
    return _splice(raw, edits), ""


def _replace_pipe(raw: str, fields: list[dict],
                  changed: list[tuple[int, str]]) -> tuple[str | None, str]:
    """管道表：源码是 `| a | b |`，按网格行列定位第几个字段，保留原有空格。"""
    lines = raw.splitlines(keepends=True)
    starts = _line_starts(raw)
    edits = []
    for i, value in changed:
        field = fields[i]
        if "\n" in value:
            return None, "管道表格的单元格不支持多行值"
        tr = field["row"] - 1
        line_index = 0 if tr == 0 else tr + 1   # 分隔行不占网格行
        if line_index >= len(lines):
            return None, "找不到对应的表格行"
        body = lines[line_index].rstrip("\r\n")
        pipes = [m.start() for m in _PIPE.finditer(body)]
        column = field["columns"][0]
        if len(pipes) < column + 1:
            return None, "表格列数与解析结果不一致，请刷新后重试"
        start, end = pipes[column - 1] + 1, pipes[column]
        segment = body[start:end]
        lead = segment[:len(segment) - len(segment.lstrip())]
        trail = segment[len(segment.rstrip()):]
        base = starts[line_index]
        edits.append((base + start, base + end,
                      lead + value.replace("|", "\\|") + trail))
    return _splice(raw, edits), ""


def apply_row_edit(markdown: str, category: str, units: list[dict], index: int,
                   new_text: str) -> tuple[str | None, str]:
    """把一处行编辑写回正文，返回 (新正文, "") 或 (None, 拒绝原因)。"""
    from agent.tools.search_regulations.scripts.index_ops.indexing import _build_index_units

    unit = units[index]
    fields = unit.get("table_fields") or []
    if not fields:
        return None, "该行没有可编辑的单元格"
    segments = _segments(fields)
    if "\n".join(segments) != unit["text"]:
        return None, "该行文本不是逐格投影（空行压缩或跨页模块路径），暂不支持编辑"
    values = _split_by_anchors(new_text, [f["header"] for f in fields])
    if values is None:
        return None, "编辑改变了列标签或行数，无法定位到单元格（请只改单元格的值）"
    # 值里若含任何列标签锚点，切分点就有歧义（同名标签时可能把值归到邻格）。
    # 往返校验用的期望值与写入同源，抓不到这种归属错误，只能在这里拒绝。
    anchors = [f'\n{f["header"]}：' for f in fields]
    if any(a in v for v in values for a in anchors):
        return None, "编辑内容里含列标签样式的新行，无法确定归属（请只改单元格的值）"
    changed = [(i, v) for i, v in enumerate(values)
               if v != _shown(fields[i], fields[i]["text"] or None)]
    if not changed:
        return markdown, ""
    for i, _value in changed:
        if fields[i].get("inherited_from_rowspan"):
            return None, (f'「{fields[i]["header"]}」是上方行合并下来的单元格，'
                          "被多行共享，不能在本行编辑")
    expected = list(segments)
    for i, value in changed:
        normalized = normalize_cell_text(value, context=fields[i]["header"])["value"]
        expected[i] = f'{fields[i]["header"]}：{_shown(fields[i], normalized)}'

    start, end = unit["source_span"]
    raw = markdown[start:end]
    replacer = _replace_html if raw.lstrip().startswith("<") else _replace_pipe
    new_raw, reason = replacer(raw, fields, changed)
    if new_raw is None:
        return None, reason
    candidate = markdown[:start] + new_raw + markdown[end:]
    # 往返校验：按渲染值比对，抓「归属到错误单元格」，放过纯归一化差异。
    after = _build_index_units(candidate, category)
    if len(after) != len(units) or after[index].get("block_type") != "table":
        return None, "编辑改变了切块结构，未写入正文"
    if after[index]["text"] != "\n".join(expected):
        return None, "编辑无法精确落到单元格，未写入正文（请只改单个单元格的值）"
    return candidate, ""