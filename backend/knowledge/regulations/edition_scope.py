"""Snapshot-bound edition/applicability filter. Indexed is not in force."""
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import re
import unicodedata

from .contracts import Snapshot

_FIELDS = {"doc_id", "doc_number", "version", "issue_date", "effective_date", "as_of", "applicability"}
_DATE_FIELDS = ("issue_date", "effective_date")
_FULL_DATE = re.compile(r"\d{4}-\d{2}-\d{2}\Z", re.ASCII)
_HEX = re.compile(r"[a-f0-9]{64}\Z")
_TITLE_EDITION = re.compile(r"((?:19|20)\d{2})年?\s*(?:修订(?:稿|版)?|版|核准稿)")


@dataclass(frozen=True)
class ApplicabilityProof:
    section_id: str
    start: int
    end: int
    text_sha256: str


@dataclass(frozen=True)
class ApplicabilityEntry:
    doc_id: str
    version_id: str
    audited_by: str
    valid_from: str
    valid_until_exclusive: str
    cohorts: tuple[str, ...]
    evidence: tuple[ApplicabilityProof, ...]


@dataclass(frozen=True)
class ApplicabilityRegister:
    snapshot_fingerprint: str
    entries: tuple[ApplicabilityEntry, ...]


@dataclass(frozen=True)
class EditionFamily:
    family_id: str
    doc_ids: tuple[str, ...]
    audited_by: str


@dataclass(frozen=True)
class EditionScope:
    status: str
    section_ids: frozenset[str] = frozenset()
    version_ids: frozenset[str] = frozenset()
    applicability_verified: bool = False
    ambiguous_doc_ids: frozenset[str] = frozenset()


def _norm(value: str | None) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value or "").casefold()).translate(
        str.maketrans({"〔": "(", "〕": ")", "[": "(", "]": ")", "【": "(", "】": ")"}))


def _date(value: str) -> date | None:
    try:
        if isinstance(value, str) and _FULL_DATE.fullmatch(value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    return None


def _prefix(value: str) -> str:
    s = _norm(value)
    m = re.fullmatch(r"(\d{4})(?:[年./-](\d{1,2})(?:[月./-](\d{1,2})日?)?月?|年)?", s, re.ASCII)
    if not m:
        return ""
    y, mo, day = m.groups()
    try:
        date(int(y), int(mo or 1), int(day or 1))
    except ValueError:
        return ""
    return y + (f"-{int(mo):02d}" if mo else "") + (f"-{int(day):02d}" if day else "")


def _stamp(record):
    return (record.title, record.version_id, record.document_number, record.issue_date,
            record.effective_date, record.source_sha256)


def _matches(record, constraints: Mapping[str, str]) -> bool:
    if "doc_number" in constraints and _norm(record.document_number) != _norm(constraints["doc_number"]):
        return False
    if "version" in constraints:
        wanted = _norm(constraints["version"])
        if wanted != _norm(record.version_id):
            requested = re.fullmatch(r"((?:19|20)\d{2})(?:年?(?:修订(?:稿|版)?|版|核准稿))?", wanted)
            exact_title_markers = set(_TITLE_EDITION.findall(_norm(record.title)))
            if not requested or exact_title_markers != {requested[1]}:
                return False
    for key in _DATE_FIELDS:
        if key in constraints:
            want = _prefix(constraints[key])
            got = getattr(record, key)
            if not got or not (got == want or got.startswith(want + "-")):
                return False
    return True


def _verified_entries(snapshot, register, by_section) -> tuple[ApplicabilityEntry, ...] | None:
    if (not isinstance(register, ApplicabilityRegister)
            or register.snapshot_fingerprint != snapshot.fingerprint
            or not _HEX.fullmatch(snapshot.fingerprint)
            or not isinstance(register.entries, tuple)):
        return None
    entries = []
    for entry in register.entries:
        if not isinstance(entry, ApplicabilityEntry):
            return None
        since, until = _date(entry.valid_from), _date(entry.valid_until_exclusive)
        if (not isinstance(entry.audited_by, str) or not entry.audited_by.strip()
                or not since or not until or not since < until or not entry.evidence
                or not isinstance(entry.cohorts, tuple)
                or any(not isinstance(x, str) or not _norm(x) for x in entry.cohorts)
                or not isinstance(entry.evidence, tuple)):
            return None
        for ev in entry.evidence:
            if not isinstance(ev, ApplicabilityProof):
                return None
            parent = by_section.get(ev.section_id)
            if (not parent or parent.doc_id != entry.doc_id or parent.version_id != entry.version_id
                    or not _HEX.fullmatch(parent.source_sha256)
                    or type(ev.start) is not int or type(ev.end) is not int
                    or not 0 <= ev.start < ev.end <= len(parent.text)):
                return None
            text = parent.text[ev.start:ev.end]
            if not text.strip() or sha256(text.encode()).hexdigest() != ev.text_sha256:
                return None
        entries.append(entry)
    return tuple(entries)


def resolve_edition_scope(
    snapshot: Snapshot, *,
    constraints: Mapping[str, str] | None = None,
    doc_ids: Iterable[str] | None = None,
    register: ApplicabilityRegister | None = None,
    families: tuple[EditionFamily, ...] = (),
) -> EditionScope:
    """Generic or requested edition returns indexed evidence, not validity.

    Caller extracts user-stated hard constraints independently of the model.
    Missing versions are not substituted; families with competing revisions
    are excluded on generic selection and surfaced as ambiguous when targeted.
    """
    fields = {} if constraints is None else constraints
    if (not isinstance(fields, Mapping) or set(fields) - _FIELDS
            or any(not isinstance(v, str) or not _norm(v) for v in fields.values())
            or not _HEX.fullmatch(snapshot.fingerprint)):
        return EditionScope("invalid")
    if any(key in fields and not _prefix(fields[key]) for key in _DATE_FIELDS):
        return EditionScope("invalid")
    wanted_date = _prefix(fields["as_of"]) if "as_of" in fields else ""
    if "as_of" in fields and len(wanted_date) != 10:
        return EditionScope("invalid")
    normative = bool({"as_of", "applicability"} & fields.keys())
    index = defaultdict(lambda: defaultdict(list))
    by_section = {}
    for r in snapshot.records:
        if r.section_id in by_section:
            return EditionScope("invalid")
        by_section[r.section_id] = r
        group = index[r.doc_id][r.version_id]
        if group and _stamp(group[0]) != _stamp(r):
            return EditionScope("invalid")
        group.append(r)
    if not index:
        return EditionScope("missing")
    if isinstance(doc_ids, str):
        return EditionScope("invalid")
    try:
        scope = set(index) if doc_ids is None else set(doc_ids)
    except TypeError:
        return EditionScope("invalid")
    if scope - index.keys():
        return EditionScope("invalid")
    family_for = {d: ("doc", d) for d in index}
    declared_docs = set()
    declared_families = set()
    if not isinstance(families, tuple):
        return EditionScope("invalid")
    for family in families:
        if (not isinstance(family, EditionFamily) or not isinstance(family.family_id, str)
                or not family.family_id.strip() or family.family_id in declared_families
                or not isinstance(family.audited_by, str) or not family.audited_by.strip()
                or not isinstance(family.doc_ids, tuple) or len(family.doc_ids) < 2
                or any(not isinstance(d, str) or d not in index for d in family.doc_ids)
                or len(set(family.doc_ids)) != len(family.doc_ids)
                or declared_docs.intersection(family.doc_ids)):
            return EditionScope("invalid")
        declared_families.add(family.family_id)
        declared_docs.update(family.doc_ids)
        for d in family.doc_ids:
            family_for[d] = ("audited_family", family.family_id)
    if "doc_id" in fields:
        scope &= {fields["doc_id"]}
    else:
        requested_families = {family_for[x] for x in scope}
        scope |= {d for d, family in family_for.items() if family in requested_families}
    if not scope:
        return EditionScope("missing")
    relevant = defaultdict(list)
    for d in scope:
        relevant[family_for[d]].extend(rows for rows in index[d].values() if _matches(rows[0], fields))
    if not any(relevant.values()):
        return EditionScope("missing")
    entries = None if register is None else _verified_entries(snapshot, register, by_section)
    if register is not None and entries is None:
        return EditionScope("invalid")
    proof_keys = set()
    if normative:
        if not wanted_date:
            return EditionScope("unverified_applicability")
        for row in entries or ():
            if not row.valid_from <= wanted_date < row.valid_until_exclusive:
                continue
            if "applicability" in fields and _norm(fields["applicability"]) not in {_norm(cohort) for cohort in row.cohorts}:
                continue
            proof_keys.add((row.doc_id, row.version_id))
    versions, sections, ambiguous = set(), set(), set()
    for groups in relevant.values():
        selected = defaultdict(list)
        for rows in groups:
            r = rows[0]
            if not normative or (r.doc_id, r.version_id) in proof_keys:
                selected[r.version_id].extend(rows)
        if len(selected) > 1:
            ambiguous.update(rows[0].doc_id for rows in selected.values())
            continue
        for version, rows in selected.items():
            versions.add(version)
            sections.update(row.section_id for row in rows)
    if ambiguous and (len(relevant) == 1 or not sections):
        return EditionScope("ambiguous", ambiguous_doc_ids=frozenset(ambiguous))
    if not sections:
        return EditionScope("unverified_applicability" if normative else "missing")
    return EditionScope("ok", frozenset(sections), frozenset(versions), normative, frozenset(ambiguous))
