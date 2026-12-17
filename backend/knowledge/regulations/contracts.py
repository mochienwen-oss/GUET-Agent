"""Immutable local regulation evidence."""
from dataclasses import dataclass

class CorpusError(ValueError):
    """Invalid regulation corpus or snapshot."""

@dataclass(frozen=True)
class SectionRecord:
    doc_id: str
    version_id: str
    section_id: str
    title: str
    source_file: str
    source_url: str | None
    issue_date: str | None
    effective_date: str | None
    version_status: str
    applicability: str
    heading_path: tuple[str, ...]
    text: str
    start_line: int
    end_line: int
    pdf_pages: tuple[int, ...]
    projections: tuple[str, ...] = ()
    document_number: str | None = None
    source_sha256: str = ""
    release_gate: str = ""
    heading_line: int = 0
    source_urls: tuple[str, ...] = ()

@dataclass(frozen=True)
class ChildRecord:
    child_id: str
    parent_section_id: str
    text: str
    start_char: int
    end_char: int
    kind: str
    search_text: str


@dataclass(frozen=True)
class Snapshot:
    fingerprint: str
    records: tuple[SectionRecord, ...]
    diagnostics: tuple[str, ...] = ()
    children: tuple[ChildRecord, ...] = ()
