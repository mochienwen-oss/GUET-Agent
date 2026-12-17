"""Canonical, immutable policy evidence with zero-based Unicode code-point spans.

Search projections are not evidence. A callable verifier may select IDs only;
presentation must still show the canonical parent. Building a unit does not
certify that it answers the question or that the indexed version is in effect.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from .contracts import CorpusError, SectionRecord
from .ingest import cells

_HEX = re.compile(r"[a-f0-9]{64}\Z")
_SEPARATOR = re.compile(r":?-{3,}:?\Z")
_UNSUPPORTED_TABLE = re.compile(r"^\s*<(?:table|tr|t[dh])\b", re.I | re.M)
# Audited repeated three-column print layout in the public overseas-exchange
# conversion table. Bound to full source and exact canonical parent; if the
# cleaner/source changes, do not reuse column layout assumptions.
_EXCHANGE_TABLE = {
    ("8a259e7f7f69c34a8464f9ea76789fd4bc397e4002f4788c6635914f76ffb725",
     "f4a54db5b73dcddaa49bbea1ffe359f71ca823896d9ebd8704b38c5aa78466f6")
}
_FENCE = re.compile(r"^\s*(?:\x60{3,}|~{3,})", re.M)
_EXCEPTION = re.compile(
    r"^(?:[（(]?[一二三四五六七八九十\d]+[）)．.、]?\s*)?"
    r"(?:但|除|若|如|对于|其中|注(?:[：:]|\s|$)|上述|前款|"
    r"同时|此外|另有规定|超过|不足|未达到|不适用|所称|仅限|"
    r"（?一）?例外|特别说明)"
)


@dataclass(frozen=True)
class EvidenceSpan:
    start: int
    end: int
    role: str
    text: str


@dataclass(frozen=True)
class EvidenceUnit:
    unit_id: str
    snapshot_fingerprint: str
    doc_id: str
    version_id: str
    parent_id: str
    parent_sha256: str
    kind: str
    spans: tuple[EvidenceSpan, ...]


def _digest(s: str) -> str:
    return sha256(s.encode("utf-8")).hexdigest()


def _span(body: str, start: int, end: int, role: str) -> EvidenceSpan:
    while start < end and body[start].isspace():
        start += 1
    while start < end and body[end - 1].isspace():
        end -= 1
    return EvidenceSpan(start, end, role, body[start:end])


def _rows(body: str) -> list[EvidenceSpan]:
    result = []
    at = 0
    for part in body.splitlines(keepends=True):
        row = _span(body, at, at + len(part), "line")
        result.append(row)
        at += len(part)
    return result


def _prose(body: str, lines: list[EvidenceSpan], role: str) -> list[EvidenceSpan]:
    paragraphs = []
    first = last = None
    for line in lines + [EvidenceSpan(0, 0, "", "")]:
        if not line.text:
            if first is not None:
                paragraphs.append(_span(body, first, last, role))
                first = last = None
            continue
        if first is None:
            first = line.start
        last = line.end
    return paragraphs


def _prose_units(paragraphs: list[EvidenceSpan]) -> list[tuple[str, tuple[EvidenceSpan, ...]]]:
    if not paragraphs:
        return []
    # Contiguous whole paragraphs. Attach adjoining qualification blocks so
    # a model cannot select the principal clause and drop its attached caveat.
    groups: list[list[EvidenceSpan]] = []
    for p in paragraphs:
        if groups and (_EXCEPTION.match(p.text) or
                       groups[-1][-1].text.endswith(("：", ":"))):
            groups[-1].append(p)
        else:
            groups.append([p])
    # A local exception or heading ambiguity may live in a different section.
    # Units are selectors, not logic: the downstream verifier still checks
    # complete applicability and must stop when a required dependency is absent.
    return [("prose", tuple(g)) for g in groups]


def _table(block: list[EvidenceSpan]) -> tuple[EvidenceSpan, list[EvidenceSpan]] | None:
    try:
        grid = [cells(p.text) for p in block]
    except CorpusError:
        return None
    if len(grid) < 3 or len(grid[0]) < 2 or any(len(row) != len(grid[0]) for row in grid):
        return None
    if any(not x or not _SEPARATOR.fullmatch(x) for x in grid[1]):
        return None
    if any(not x or re.search(r"<[^>]+>", x) for x in grid[0]):
        return None
    headers = [re.sub(r"\s+", "", x) for x in grid[0]]
    if len(set(headers)) != len(headers):
        return None
    # A repeated header formatted as another data row, secondary separators,
    # omitted inherited labels, and HTML merges are not interpreted here.
    header = EvidenceSpan(block[0].start, block[0].end, "header", block[0].text)
    result = []
    for data, line in zip(grid[2:], block[2:], strict=True):
        if (not all(data) or data == grid[0] or
                any(_SEPARATOR.fullmatch(x) or re.search(r"<[^>]+>", x) for x in data)):
            continue
        result.append(EvidenceSpan(line.start, line.end, "row", line.text))
    return header, result


def _exchange_table(
    body: str, block: list[EvidenceSpan], parent: SectionRecord,
) -> list[tuple[EvidenceSpan, EvidenceSpan]] | None:
    """Read independently labeled groups only; blank merged cells stay unknown."""
    if (parent.source_sha256, _digest(body)) not in _EXCHANGE_TABLE:
        return None
    for line in block:
        if "\\" in line.text:
            return None
    try:
        grid = [cells(line.text) for line in block]
    except CorpusError:
        return None
    if (len(grid) < 3 or len(grid[0]) != 15 or any(len(row) != 15 for row in grid)
            or not all(_SEPARATOR.fullmatch(x) for x in grid[1])):
        return None
    heads = [re.sub(r"\s+", "", x) for x in grid[0]]
    if heads != ["等级", "百分", "五级"] * 5:
        return None

    def cell_span(line, first, end, role):
        delimiters = [m.start() for m in re.finditer(r"\|", line.text)]
        return _span(body, line.start + delimiters[first] + 1, line.start + delimiters[end], role)

    output = []
    for vals, line in zip(grid[2:], block[2:], strict=True):
        for i in range(0, 15, 3):
            grade, points, grade_band = vals[i:i+3]
            if not re.fullmatch(r"[A-F][+-]?", grade) or not re.fullmatch(r"\d{1,3}", points):
                continue
            end = i + (3 if grade_band.strip() else 2)
            output.append((cell_span(block[0], i, end, "header"), cell_span(line, i, end, "row")))
    return output or None


def build_evidence_units(parent: SectionRecord, *, snapshot_fingerprint: str) -> tuple[EvidenceUnit, ...]:
    """Return exact prose/table evidence units, or no units for unsupported structure.

    Every table row unit includes its original heading row and all same-parent
    non-table context (labels, conditions, notes and following exceptions).
    Context is deliberately conservative. A sender can skip units over its
    budget; it must not trim off required dependencies to fit one.
    """
    if not _HEX.fullmatch(snapshot_fingerprint):
        raise CorpusError("invalid evidence snapshot fingerprint")
    if not isinstance(parent.text, str) or not parent.doc_id or not parent.version_id or not parent.section_id:
        raise CorpusError("invalid parent evidence identity")
    text = parent.text
    if _UNSUPPORTED_TABLE.search(text) or _FENCE.search(text):
        return ()
    lines = _rows(text)
    has_pipes = any(p.text.startswith("|") for p in lines)
    if not has_pipes:
        templates = _prose_units(_prose(text, lines, "clause"))
    else:
        mentions_table = re.compile(r"(?:详见|参见|按|根据)?(?:表[ \u3000]*[0-9]+|下表|如下表)")
        tables: list[tuple[EvidenceSpan, EvidenceSpan]] = []
        i = 0
        while i < len(lines):
            if not lines[i].text.startswith("|"):
                i += 1
                continue
            start = i
            while i < len(lines) and lines[i].text.startswith("|"):
                i += 1
            block = lines[start:i]
            table = _table(block)
            if table is None:
                audited = _exchange_table(text, block, parent)
                if audited is None:
                    # Avoid presenting adjacent prose as numeric table evidence.
                    return ()
                tables.extend(audited)
            else:
                header, rows = table
                tables.extend((header, row) for row in rows)
        context = _prose(text, [p if not p.text.startswith("|") else EvidenceSpan(0, 0, "", "")
                                for p in lines], "context")
        templates = [("table", tuple(sorted((header, row, *context), key=lambda p: p.start)))
                     for header, row in tables]
        # Allow independent prose paragraphs, not table captions/references or
        # loose notes when their anchor row was omitted.
        if not tables or not templates:
            return ()
        # Primary selection stays table-bound when any prose points to a table.
        # This prevents a caveat from being offered without the referenced row.
        if not any(mentions_table.search(p.text) for p in context):
            templates.extend(_prose_units([EvidenceSpan(p.start, p.end, "clause", p.text)
                                           for p in context if not _EXCEPTION.match(p.text)]))
    body_hash = _digest(text)
    common = (snapshot_fingerprint, parent.doc_id, parent.version_id, parent.section_id, body_hash)
    units = []
    for kind, spans in templates:
        identity = (common, parent.heading_path, parent.source_sha256, kind,
                    [(p.start, p.end, p.role) for p in spans])
        unit_id = "ev_" + _digest(json.dumps(identity, ensure_ascii=True, separators=(",", ":")))
        units.append(EvidenceUnit(unit_id, *common, kind, spans))
    return tuple(units)


def validate_evidence_unit(unit: EvidenceUnit, parent: SectionRecord, *, snapshot_fingerprint: str) -> bool:
    """Reject forged/stale spans, reordered dependencies and normalized text."""
    if (not isinstance(unit, EvidenceUnit) or unit.snapshot_fingerprint != snapshot_fingerprint
            or unit.doc_id != parent.doc_id or unit.version_id != parent.version_id
            or unit.parent_id != parent.section_id or unit.parent_sha256 != _digest(parent.text)):
        return False
    try:
        return unit in build_evidence_units(parent, snapshot_fingerprint=snapshot_fingerprint)
    except (CorpusError, TypeError):
        return False
