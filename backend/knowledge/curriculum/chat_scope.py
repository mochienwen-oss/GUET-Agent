"""Resolve one curriculum edition for student chat, from the active catalog only."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from knowledge.catalog.document_availability import require_ready
from knowledge.catalog.document_metadata import load_active_catalog
from knowledge.scope import document_scope, level_roles

_TOPIC = re.compile(r"培养方案|培养目标|专业培养|毕业要求|毕业条件|毕业.{0,10}学分|总学分|课程学分")
_EDITION = re.compile(r"(?<!\d)(20\d{2}|\d{2})(?:\s*(级|届|(?:年)?版|年)|(?=\s*的?培养方案))")
_FOLLOWUP = re.compile(r"^(?:那|换|改|刚才|同样|还有|如果)")
_EXPLICIT_MAJOR = re.compile(
    r"(?:级|年版|版|本科|研究生|硕士|博士)\s*(?:(?:本科|研究生|硕士|博士)\s*)?(?:的\s*)?"
    r"([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z·]{1,24}?)专业(?=\s*(?:的\s*)?(?:培养方案|毕业|课程|学分|[呢？?]|$))"
)

_LEVEL_NAMES = {"undergraduate": "本科", "graduate": "研究生"}
_CLARIFY = "要查哪一届入学年级或哪一版的培养方案？请注明专业和培养层次（本科或研究生）。"


def _normal(text):
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _editions(text):
    marks = list(_EDITION.finditer(text))
    years = {int(m[1]) + (2000 if len(m[1]) == 2 else 0) for m in marks if m[2] != "届"}
    return years, any(m[2] == "届" for m in marks)


def _rewrite_edition(text, year):
    return _EDITION.sub(lambda m: f"{year}{m[2] or '年版'}", text)


def _levels(text):
    people, references, _ = level_roles(text)
    return people | references


def _mentions(text, names):
    matches = {name for name in names if name in text}
    return {name for name in matches if not any(name != other and name in other for other in matches)}


@dataclass(frozen=True)
class ChatPlan:
    request_year: int
    year: int
    major: str
    level: str
    title: str
    document_id: int
    source_sha256: str
    revision: str
    query: str

    @property
    def fallback(self):
        return self.year != self.request_year

    @property
    def disclosure(self):
        return (f"以下使用 {self.year} 年版{_LEVEL_NAMES[self.level]}{self.major}专业培养方案作参考。"
                f"当前知识库暂未收录该专业同层次的 {self.request_year} 年版，"
                f"不能据此判断这些要求适用于 {self.request_year} 年版或该级学生。")

    @property
    def no_evidence(self):
        if self.fallback:
            return (f"当前知识库暂未收录{_LEVEL_NAMES[self.level]}{self.major}专业 {self.request_year} 年版培养方案，"
                    f"也未能从现有的 {self.year} 年版核实这个问题，不能据此判断 {self.request_year} 年版要求。")
        return f"目前无法从{_LEVEL_NAMES[self.level]}{self.major}专业 {self.request_year} 年版培养方案核实这个问题，未改用其他版本。"


def select_for_chat(question, *, search_query=None, history=()):
    """None means ordinary RAG; str means stop; ChatPlan means one catalog source.

    It is okay to resolve a short follow-up against the latest genuine user turn,
    but a rewritten search query can only flag the need for clarification, never
    supply the edition, major, or level. Only the unique nearest edition in the
    same known major/level can stand in, and only if that requested edition does
    not exist in the active corpus. Equidistant or duplicate editions are ambiguous.
    """
    raw_question = str(question or "").strip()
    q = _normal(raw_question)
    continuation = _FOLLOWUP.match(q) and (
        _TOPIC.search(q) or _EDITION.search(q)
        or re.fullmatch(r"(?:那|换成|改成)\s*[^，。?？]+专业(?:呢|[？?])?", q)
    )
    previous = next((_normal(r.get("content")) for r in reversed(history)
                     if r.get("role") == "user"), "") if continuation else ""
    previous = previous if _TOPIC.search(previous) else ""
    if "培养方案" not in q and re.search(r"学籍管理|学生手册|学位授予|规章|条例|管理办法", q):
        return None
    effective = _normal(search_query)
    scoped_request = ("培养方案" in q or bool(_TOPIC.search(q) and _EDITION.search(q)))
    if not scoped_request and not previous:
        return _CLARIFY if effective and effective != q and _TOPIC.search(effective) and _EDITION.search(effective) else None

    revision = require_ready()
    catalog = load_active_catalog()
    rows = catalog.get("documents")
    if not isinstance(rows, list):
        return "目前无法核实培养方案目录，不能判断哪些版本已收录。请稍后重试。"

    plans = []
    for row in rows:
        if not isinstance(row, dict) or "培养方案" not in str(row.get("title") or ""):
            continue
        scope = document_scope(row["title"], metadata=row.get("scope"))
        major, year = _normal(scope.get("major")), str(scope.get("cohort") or "")
        if major and re.fullmatch(r"20\d{2}", year):
            plans.append((row, major, int(year), scope.get("level")))

    names = {major for _, major, _, _ in plans}
    majors = _mentions(q, names)
    declared_majors = {match[1] for match in _EXPLICIT_MAJOR.finditer(q)}
    if declared_majors and (len(declared_majors) != 1 or not declared_majors <= names):
        return _CLARIFY
    if declared_majors:
        majors = declared_majors
    current_major_unknown = "专业" in q and not majors
    if not majors and not current_major_unknown and previous:
        majors = _mentions(previous, names)
    if len(majors) != 1:
        return _CLARIFY
    major = next(iter(majors))
    # Reject an explicitly negated major instead of silently searching it.
    if re.search(rf"(?:不是|不查|不要|排除)\s*{re.escape(major)}", q):
        return _CLARIFY

    years, is_graduation_year = _editions(q)
    if not years and previous and not is_graduation_year:
        years, is_graduation_year = _editions(previous)
    if len(years) != 1 or is_graduation_year:
        return _CLARIFY
    requested = next(iter(years))

    levels = _levels(q) or (_levels(previous) if previous else set())
    if len(levels) > 1:
        return _CLARIFY
    same_major = [(row, year, level) for row, name, year, level in plans if name == major]
    if levels:
        level = next(iter(levels))
    else:
        # Student chat already defaults to undergraduate. Do not infer graduate
        # from a catalog entry or pick a level when both are represented.
        if {level for _, _, level in same_major if level} - {"undergraduate"}:
            return _CLARIFY
        level = "undergraduate"

    year_rows = [(row, known) for row, year, known in same_major if year == requested]
    exact = [row for row, known in year_rows if known == level]
    if any(known not in _LEVEL_NAMES for _, known in year_rows) or len(exact) > 1:
        return f"无法唯一核实{major}专业 {requested} 年版的培养层次或来源，暂不使用其他版本。"
    if exact:
        chosen, year = exact[0], requested
    else:
        same_level = [(row, year) for row, year, known in same_major if known == level]
        if not same_level:
            return f"未找到可核实的{_LEVEL_NAMES[level]}{major}专业 {requested} 年版或同层次的其他版本。"
        distance = min(abs(year - requested) for _, year in same_level)
        nearest = [(row, year) for row, year in same_level if abs(year - requested) == distance]
        if len(nearest) != 1:
            return f"当前未收录该专业同层次的 {requested} 年版，已有的邻近版本不唯一；请指定要参考的版本。"
        chosen, year = nearest[0]

    doc_id = chosen.get("document_id")
    sha = chosen.get("indexed_source_sha256") or chosen.get("source_sha256")
    chunks = chosen.get("chunks")
    if (not isinstance(doc_id, int) or isinstance(doc_id, bool) or doc_id <= 0
            or not isinstance(chunks, int) or isinstance(chunks, bool) or chunks <= 0
            or not isinstance(sha, str) or re.fullmatch(r"[a-f0-9]{64}", sha) is None):
        return f"{major}专业 {year} 年版的来源暂不可核实，未改用其他版本。"

    # Keep any current user detail; the previous topic is included only for a
    # bounded follow-up and updated to the same selected edition.
    source_question = q if not previous else f"{previous}\n补充问题：{q}"
    updated = _rewrite_edition(source_question, year)
    retrieval_query = raw_question if year == requested and not previous else (
        f"{year}级{_LEVEL_NAMES[level]}{major}专业培养方案：{updated}")
    require_ready(revision)
    return ChatPlan(requested, year, major, level, chosen["title"], doc_id, sha, revision, retrieval_query)



def reference_answer(plan, units):
    """Use only verified, markdown-safe SQL excerpts for the alternate edition."""
    excerpts = []
    for unit in units:
        text = unit.text.strip()
        # Do not interpret source Markdown as citation controls or links.
        text = re.sub(r"([\\\[\]<>*_~\x60])", r"\\\1", text[:600])
        if len(unit.text.strip()) > 600:
            text += "…"
        quote = "\n".join(f"> {line}" for line in text.splitlines())
        excerpts.append(f"{quote}\n\n来源 [{unit.citation_id}]")
    return (f"{plan.disclosure}\n\n{plan.year} 年版的相关原文摘录：\n\n"
            + "\n\n".join(excerpts))
