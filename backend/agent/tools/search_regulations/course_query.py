"""结构化表格事实查询（任务 C + 四.7）。

与 ``search_regulations`` 的向量检索互补：课程代码、学分、学期、模块清单、
考试认定规则、模块/毕业要求这类**精确事实**优先走结构化表（document_versions +
logical_tables），不把向量 top-k 当完整清单。状态复用现有 ``ToolStatus``
集合（success / partial_evidence / no_evidence / irrelevant_result），
不私造状态；范围完整性用 3.1 的 complete/partial/unknown 表达。

范围纪律（规格 4.C）：不得从缺省问题猜年级或专业，也不得用其他专业/年级
补位 —— ``major/cohort`` 只有显式传入才参与过滤；多文档命中时返回可澄清
候选（partial_evidence），由模型追问用户。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from pydantic import BaseModel, Field

from agent.core import ToolResult, Source
from agent.tools.search_regulations.scripts.index_ops.table_semantics import (
    project_row,
)

DESCRIPTION = (
    "查询结构化表格事实：培养方案的课程代码/学分/学期/模块清单，成绩认定等"
    "规则短表的类别、区间与结果，以及整表、分组列举和模块要求。"
    "已知课程代码时优先用它；涉及专业/年级时必须明确给出，不要猜测。"
    "整表用 whole_table（可配 field_filters 按列值过滤，如 类别=雅思）；"
    "结果标 partial 时表示范围不完整，不得当作完整清单。"
    "表格行字段不含正文条件——毕业总学分要求、成绩有效期、适用范围等写在"
    "正文里的事实请改用 search_regulations 检索原文，不要用行字段硬答。"
)


class QueryCourseFactsArgs(BaseModel):
    course_code: str | None = Field(default=None, max_length=32,
                                    description="课程代码，精确匹配（如 030086）；优先于名称")
    course_name: str | None = Field(default=None, max_length=120,
                                    description="课程名称；多文档同名时返回候选待澄清")
    group_label: str | None = Field(default=None, max_length=120,
                                    description="课程模块/分组名（如 专业类基础课程）；用于列举整组")
    major: str | None = Field(default=None, max_length=60,
                              description="专业名（仅显式给出才参与过滤，绝不猜测）")
    cohort: str | None = Field(default=None, max_length=16,
                               description="年级（如 2025 级；仅显式给出才参与过滤）")
    # ---- 任务书四.6：能明确选择目标文档；范围不明确时返回候选供澄清 ----
    document_id: int | None = Field(
        default=None, ge=1,
        description="明确限定目标文档 ID（来自此前结果或文档清单）；不给则按范围匹配，"
                    "未限定且命中多表时返回候选供澄清。")
    table_id: str | None = Field(
        default=None, max_length=64,
        description="限定此前候选结果中的表格 ID；与 document_id 同时提供时必须属于该文档。")
    # ---- 规格 3.1：短表/长表统一结构，按问题选择范围 ----
    field_filters: dict[str, str] | None = Field(
        default=None, max_length=8,
        description="按列值精确过滤行（可复用操作），键为列语义键或列名（如 类别=雅思）；"
                    "值为字符串精确匹配。只缩小返回行，不改变表范围声明。")
    whole_table: bool = Field(
        default=False,
        description="整表返回：共享表头只出现一次，附全部行与备注；超出 max_chars 时"
                    "明确返回范围与未覆盖行数（completeness=partial），不宣称全部返回。")
    max_chars: int = Field(default=12000, ge=2000, le=60000,
                           description="整表返回的字符预算")


def _iter_course_tables(db):
    """每文档**当前有效版本**的结构化表（规格四.3）。

    当前版本规则：发布时将该文档其他 ready 版本设为 superseded；
    结构化表按 document_id + version_id 关联 —— 不依赖数据库顺序或字典覆盖，
    旧版本与失败候选不会混入查询结果。历史回看必须显式指定版本（走引用规则）。
    """
    from database.db import Document, DocumentVersion, LogicalTableRecord
    ready = db.query(DocumentVersion).filter_by(status="ready").all()
    revisions: dict[int, list[DocumentVersion]] = {}
    for version in ready:
        revisions.setdefault(version.document_id, []).append(version)
    current: dict[int, DocumentVersion] = {}
    for document_id, versions in revisions.items():
        if len(versions) == 1:
            current[document_id] = versions[0]
            continue
        # Compatibility for data published before explicit supersession: never
        # guess by insertion order when multiple revisions are marked ready.
        document = db.get(Document, document_id)
        digest = hashlib.sha256((document.content or '').encode('utf-8')).hexdigest() if document else None
        matching = [version for version in versions if version.version_id == digest]
        if len(matching) == 1:
            current[document_id] = matching[0]
    if not current:
        return
    tables = (db.query(LogicalTableRecord)
              .filter(LogicalTableRecord.document_id.in_(list(current))).all())
    for table in tables:
        version = current[table.document_id]
        if table.version_id != version.version_id:
            # 旧版本 / 失败候选的结构化表：查询不读，历史回看走显式版本
            continue
        yield version, table


def _scope_matches(scope: dict | None, major: str | None, cohort: str | None) -> bool:
    """显式给出的范围才参与匹配；都没给 = 不过滤。"""
    scope = scope or {}
    if major and (scope.get("major") or "") != major:
        return False
    if cohort and (scope.get("cohort") or "").replace("级", "") != cohort.replace("级", ""):
        return False
    return True


def _has_page_issues(version) -> bool:
    """该文档版本存在解析期页级问题（OCR 失败/未识别页、版面降级）。

    存在时**不得宣称范围 complete**：缺失页可能包含目标表的后续内容/延续片段
    （阶段一问题 2）；按可确认的范围表达，不把「某处有缺失」扩大成「全部可疑」。
    """
    issues = getattr(version, "parse_issues", None) or {}
    return bool(issues.get("failed_pages") or issues.get("empty_pages")
                or issues.get("layout_degraded"))


def _row_view(version, table, row, groups) -> dict:
    projected = project_row(table.headers, row.cells)
    group_labels = [groups[gid] for gid in row.group_path or [] if gid in groups]
    # fields 携带列名：过滤键既可用语义键（category）也可用原列名（类别）
    label_of_key = {h.get("semantic_key") or h.get("label"): h.get("label")
                    for h in table.headers if h.get("label")}
    # _row_text 是内部承载：正文全文只经 sources 注入一次（与 search_regulations 同规）。
    return {
        "document_id": table.document_id,
        "version_id": table.version_id,
        "title": version.title,
        "scope": version.scope or {},
        "table_id": table.table_id,
        "row_id": row.row_id,
        "row_number": row.row_number,
        "group_label": group_labels[-1] if group_labels else None,
        "group_path": group_labels,
        "fields": {key: {"value": cell["value"], "state": cell["state"],
                         "label": label_of_key.get(key)}
                   for key, cell in projected.items()},
        "_row_text": row.row_text,
        "source_location": row.source_location,
        "continuity_status": table.continuity_status,
        # ★ 内容可信状态（阶段一 A）：随行带出所在表的可信状态；模型对
        #   verification_status=unverified 的内容不得当成已核验的确定事实。
        "verification_status": getattr(table, "verification_status", None) or "unknown",
        # 内部承载（_result 投影时剔除）：文档版本是否存在解析期页级问题
        "_page_issues": _has_page_issues(version),
    }


def _source_of(view: dict) -> Source:
    return Source(
        doc_id=str(view["document_id"]), chunk_id=view["row_id"],
        title=view["title"], heading_path=[], text=view["_row_text"],
        text_hash=hashlib.sha256(view["_row_text"].encode("utf-8")).hexdigest()[:12],
        source_span=list((view.get("source_location") or {}).get("span") or []),
        source_sha256=view["version_id"], block_type="table",
        row_number=view.get("row_number"),
    )


def _result(status: str, data: dict, views: list[dict]) -> ToolResult:
    data = dict(data)
    # 模型可见 data 不携带行正文（正文只在 sources 出现一次）；保留结构化 fields。
    data["matches"] = [{k: v for k, v in view.items() if k not in ("_row_text", "_page_issues")}
                       for view in data.get("matches") or []]
    if any(v.get("_page_issues") for v in views):
        data["document_issues_note"] = (
            "该文档版本存在解析期页级问题（OCR 失败页/未识别页或版面降级，"
            "见 document_parse_issues）：缺失内容可能影响本表相关范围，"
            "完整性按 partial 表达；不得把当前结果当成该范围的全集。")
    return ToolResult(tool="query_course_facts", ok=True, status=status, data=data,
                      sources=[_source_of(view) for view in views])


def _model_envelope_size(result: ToolResult) -> int:
    # graph.tag_sources adds a citation_id to every source before the model sees
    # the result. Reserve space for those IDs as well as the complete source text.
    sources = [{**asdict(source), "citation_id": "S9999999999"}
               for source in result.sources]
    return len(json.dumps({"status": result.status, "data": result.data,
                           "sources": sources},
                          ensure_ascii=False, default=str))


def query_course_facts_result(course_code: str | None = None,
                              course_name: str | None = None,
                              group_label: str | None = None,
                              major: str | None = None,
                              cohort: str | None = None,
                              field_filters: dict[str, str] | None = None,
                              whole_table: bool = False,
                              document_id: int | None = None,
                              table_id: str | None = None,
                              max_chars: int = 12000) -> ToolResult:
    from database.db import (LogicalTableRecord, TableGroupRecord,
                             TableRowRecord, SessionLocal)
    from documents.catalog.document_availability import require_ready

    if not any((course_code, course_name, group_label, field_filters, whole_table)):
        raise ValueError("course_code / course_name / group_label / field_filters / "
                         "whole_table 至少给一个")

    revision = require_ready()
    try:
        with SessionLocal() as db:
            entries: list[dict] = []
            groups_by_table: dict[str, dict[str, str]] = {}
            tables_meta: dict[str, tuple] = {}
            # ★ 收集阶段**不按 scope 过滤**：范围冲突（course_out_of_scope）需要看到
            #   范围外的行才能显式报告；过滤只发生在匹配阶段。
            #   document_id 显式锁定目标文档（任务书四.6）——未给时按范围匹配，
            #   未限定且命中多表 → whole_table 返回候选供澄清。
            for version, table in _iter_course_tables(db):
                if document_id is not None and version.document_id != document_id:
                    continue
                if table_id is not None and table.table_id != table_id:
                    continue
                groups = groups_by_table.get(table.table_id)
                if groups is None:
                    groups = {g.group_id: g.label for g in db.query(
                        TableGroupRecord).filter_by(table_id=table.table_id).all()}
                    groups_by_table[table.table_id] = groups
                tables_meta[table.table_id] = (version, table)
                for row in db.query(TableRowRecord).filter_by(
                        table_id=table.table_id).order_by(
                        TableRowRecord.row_order).all():
                    entries.append(_row_view(version, table, row, groups))
            # Explicit group scope is more specific than whole_table; models
            # commonly set both when requesting every row in a group.
            if group_label and not (course_code or course_name):
                return _query_group(db, entries, group_label, major, cohort,
                                    field_filters)
            if whole_table:
                return _query_whole_table(db, entries, tables_meta, major, cohort,
                                          field_filters, max_chars)
            if field_filters and not (course_code or course_name or group_label):
                return _query_rows(entries, field_filters, major, cohort)
            return _query_course(entries, course_code, course_name, major, cohort)
    finally:
        require_ready(revision)



def _filter_matches(view: dict, field_filters: dict[str, str] | None) -> bool:
    """可复用的列值精确匹配（规格 3.1）；键 = 语义键或列标签，值 = 字符串精确。

    两层精确匹配：语义键（category）→ 原列名（类别）。★ 无子串模糊层——
    验收 A-1：`key in k` 兜底会让「类别」命中 nature_category 等含相同子词
    的列，宁可 no_evidence 也不过滤到错误列。
    ★ 键与值均做 NFKC 归一（阶段三逻辑完善）：格值经 normalize_cell_text 已
    把全角字符转半角（「（外文教材）」「Ａ=６.５」→半角），过滤输入若保留
    全角会同病漏配——与 course_name 的 NFKC 同口径，不改变存储值。
    """
    if not field_filters:
        return True
    import unicodedata
    for raw_key, raw_value in field_filters.items():
        key = unicodedata.normalize("NFKC", str(raw_key).strip())
        expected = unicodedata.normalize("NFKC", str(raw_value).strip())
        cell = view["fields"].get(key)
        if cell is None:
            cell = next((c for c in view["fields"].values()
                         if c.get("label") == key), None)
        value = (cell or {}).get("value")
        if value is None or str(value).strip() != expected:
            return False
    return True


def _query_rows(entries, field_filters, major, cohort) -> ToolResult:
    """按任意列值过滤行（如 类别=雅思）：可复用精确字段匹配操作。"""
    scoped = [v for v in entries if _scope_matches(v["scope"], major, cohort)]
    hits = [v for v in scoped if _filter_matches(v, field_filters)]
    if not hits:
        return _result("no_evidence", {
            "query": {"field_filters": field_filters, "major": major, "cohort": cohort},
            "reason": "no_rows_match_filters", "matches": [],
            "completeness": "unknown"}, [])
    status = "success" if len(hits) == 1 and _completeness(hits) == "complete" else "partial_evidence"
    return _result(status, {
        "query": {"field_filters": field_filters, "major": major, "cohort": cohort},
        "matches": hits, "count": len(hits),
        "completeness": _completeness(hits)}, hits)


def _query_whole_table(db, entries, tables_meta, major, cohort,
                       field_filters, max_chars) -> ToolResult:
    """整表返回（规格 3.1 + 四.6）：按**表**分组返回，不把多张表拼成一张"完整表"。

    - 范围（major/cohort）未限定且命中多张表 → 返回候选清单供澄清，不整库倾倒；
    - 每张表独立 completeness（描述**该表声明范围**）；整体状态与各表一致：
      全 complete → success，任何 partial/预算截断 → partial_evidence；
    - 预算按**实际序列化后**的模型可见大小计算（行 + 备注 + 来源信封都算在内）；
    - 表头只在每表出现一次；备注限定本表（四.5）。
    """
    scoped_tables = sorted(
        ((version, table) for version, table in tables_meta.values()
         if _scope_matches(version.scope, major, cohort)),
        key=lambda pair: (pair[0].document_id, pair[1].table_id))
    if not scoped_tables:
        return _result("no_evidence", {
            "query": {"whole_table": True, "major": major, "cohort": cohort},
            "reason": "no_structured_table_in_scope",
            "matches": [], "completeness": "unknown"}, [])

    if len(scoped_tables) > 1:
        candidates = [{"document_id": t.document_id, "title": v.title,
                       "table_id": t.table_id, "table_title": t.title,
                       "section_path": t.section_path or [], "scope": v.scope or {},
                       "possible_continuations": [neighbor for fragment in (t.fragments or [])
                                                  for neighbor in fragment.get("possible_continuations", [])],
                       "verification_status": getattr(t, "verification_status", None) or "unknown",
                       "review_flags": getattr(t, "review_flags", None) or [],
                       "document_parse_issues": getattr(v, "parse_issues", None) or None}
                      for v, t in scoped_tables]
        def candidate_result(count):
            return _result("partial_evidence", {
                "query": {"whole_table": True, "field_filters": field_filters,
                          "major": major, "cohort": cohort},
                "reason": "multiple_tables_need_clarification",
                "candidates": candidates[:count],
                "omitted_candidates": len(candidates) - count,
                "completeness": "unknown"}, [])

        low, high, best = 0, len(candidates), candidate_result(0)
        while low <= high:
            middle = (low + high) // 2
            candidate = candidate_result(middle)
            if _model_envelope_size(candidate) <= max_chars:
                best, low = candidate, middle + 1
            else:
                high = middle - 1
        return best

    version, table = scoped_tables[0]
    rows = sorted((v for v in entries if v["table_id"] == table.table_id
                   and _filter_matches(v, field_filters)),
                  key=lambda v: v["row_number"] or 0)
    if not rows:
        return _result("no_evidence", {"reason": "no_rows_in_scope_tables",
                                        "completeness": "unknown"}, [])
    headers = [{"label": h["label"], "semantic_key": h.get("semantic_key")}
               for h in table.headers if not h.get("synthetic") and h.get("label")]
    table_verification = getattr(table, "verification_status", None) or "unknown"
    verification = table_verification

    def build(count):
        selected = rows[:count]
        complete = (count == len(rows) and table.continuity_status == "complete"
                    and not _has_page_issues(version))
        completeness = "complete" if complete else "partial"
        public_rows = [{k: v for k, v in row.items()
                        if k not in ("_row_text", "_page_issues")} for row in selected]
        info = {"table_id": table.table_id, "title": table.title,
                "document_id": version.document_id, "version_id": version.version_id,
                "possible_continuations": [neighbor for fragment in (table.fragments or [])
                                           for neighbor in fragment.get("possible_continuations", [])],
                "headers_once": headers,
                "verification_status": table_verification,
                "review_flags": getattr(table, "review_flags", None) or [],
                "document_parse_issues": getattr(version, "parse_issues", None) or None,
                "returned_rows": count, "omitted_rows": len(rows) - count,
                "completeness": completeness, "continuity_status": table.continuity_status}
        summary = {k: v for k, v in info.items() if k not in ("headers_once", "review_flags")}
        data = {"query": {"whole_table": True, "field_filters": field_filters,
                          "major": major, "cohort": cohort},
                "tables": [summary], **info, "verification_status": verification,
                "matches": public_rows}
        if verification == "unverified":
            data["verification_note"] = "以下内容来自 OCR 且未经人工核对，请保留来源并核验。"
        return _result("success" if complete else "partial_evidence", data, selected)

    # Measure the actual registry envelope, including source text and compatibility
    # fields.  If even one row and its required context do not fit, return no row
    # rather than exceed the budget or silently omit conditions.
    low, high, best = 1, len(rows), None
    while low <= high:
        middle = (low + high) // 2
        candidate = build(middle)
        if _model_envelope_size(candidate) <= max_chars:
            best = candidate
            low = middle + 1
        else:
            high = middle - 1
    if best is not None:
        return best
    return _result("partial_evidence", {
        "reason": "budget_too_small_for_table_context",
        "document_id": version.document_id, "table_id": table.table_id,
        "completeness": "partial", "returned_rows": 0, "omitted_rows": len(rows),
    }, [])


def _query_course(entries, course_code, course_name, major, cohort) -> ToolResult:
    """课程代码/名称查询：精确优先，多候选可澄清，范围冲突显式化。"""
    scope_text = {"major": major, "cohort": cohort}

    def _field(view, key):
        cell = (view["fields"].get(key) or {})
        value = cell.get("value")
        return "" if value is None else str(value)

    if course_code:
        hits = [v for v in entries if _field(v, "course_code") == course_code.strip()]
        if hits:
            mismatched = [v for v in hits if not _scope_matches(v["scope"], major, cohort)]
            matched = [v for v in hits if v not in mismatched]
            if matched:
                status = "success" if len(matched) == 1 and _completeness(matched) == "complete" else "partial_evidence"
                return _result(status, {
                    "query": {"course_code": course_code, **scope_text},
                    "matches": matched, "completeness": _completeness(matched),
                    **({"scope_conflicts": mismatched} if mismatched else {})}, matched)
            # 课程存在但属于其他专业/年级：显式冲突，不得补位
            return _result("irrelevant_result", {
                "query": {"course_code": course_code, **scope_text},
                "reason": "course_out_of_scope",
                "actual_scope": [v["scope"] for v in hits],
                "matches": [], "completeness": "unknown"}, [])
        # 代码未命中：同名候选兜底澄清（可能模型抄错代码）
        if course_name:
            return _query_course(entries, None, course_name, major, cohort)
        return _result("no_evidence", {
            "query": {"course_code": course_code, **scope_text},
            "reason": "course_code_not_in_structured_tables",
            "matches": [], "completeness": "unknown"}, [])

    if course_name:
        # ★ 查询输入与格值同口径归一（NFKC）：格值经 normalize_cell_text 已把
        #   全角括号转半角（「（外文教材）」→「(外文教材)」），查询原样全角会
        #   漏配 —— 匹配前对查询做同一 NFKC，不改变存储值（阶段三评估暴露）。
        import unicodedata
        name = unicodedata.normalize("NFKC", course_name.strip())
        exact = [v for v in entries if _field(v, "course_name") == name]
        pool = exact or [v for v in entries if name in _field(v, "course_name")]
        if not pool:
            # PDF 中课程名末尾可能单独换行，如「职业生涯规划与就业创业\n指导2」。
            # 只在完整名称恰好匹配且末行很短时回退；不合并多项列表或做子串扩展。
            def wrapped_match(view):
                import re
                parts = _field(view, "course_name").splitlines()
                return (len(parts) == 2 and len(parts[0]) >= 4 and 0 < len(parts[1]) <= 3
                        and all(re.fullmatch(r"[\u3400-\u9fffA-Za-z0-9]+", part) for part in parts)
                        and "".join(parts) == name)
            pool = [v for v in entries if wrapped_match(v)]
        if not pool:
            return _result("no_evidence", {
                "query": {"course_name": course_name, **scope_text},
                "reason": "course_name_not_in_structured_tables",
                "matches": [], "completeness": "unknown"}, [])
        scoped = [v for v in pool if _scope_matches(v["scope"], major, cohort)]
        if not scoped:
            return _result("irrelevant_result", {
                "query": {"course_name": course_name, **scope_text},
                "reason": "course_out_of_scope",
                "actual_scope": [v["scope"] for v in pool],
                "matches": [], "completeness": "unknown"}, [])
        if len(scoped) == 1:
            status = "success" if _completeness(scoped) == "complete" else "partial_evidence"
            return _result(status, {
                "query": {"course_name": course_name, **scope_text},
                "matches": scoped, "completeness": _completeness(scoped)}, scoped)
        # 多候选（跨专业同名 / 同文档同名）：可澄清部分结果，绝不取第一条
        return _result("partial_evidence", {
            "query": {"course_name": course_name, **scope_text},
            "reason": "multiple_candidates_need_clarification",
            "matches": scoped, "completeness": _completeness(scoped)}, scoped)

    return _result("no_evidence", {"query": scope_text, "matches": [],
                                   "completeness": "unknown"}, [])


def _completeness(views: list[dict]) -> str:
    """规格 3.1 枚举：complete / partial / unknown（针对**所声明范围**）。

    ★ 文档存在解析期页级问题（OCR 失败/未识别页、版面降级）→ 至多 partial：
    缺失页可能包含目标表的延续内容，范围完整性无法确认（阶段一问题 2）。
    """
    if not views:
        return "unknown"
    if any(v["continuity_status"] != "complete" for v in views):
        return "partial"
    if any(v.get("_page_issues") for v in views):
        return "partial"
    return "complete"


def _query_group(db, entries, group_label, major, cohort,
                 field_filters=None) -> ToolResult:
    """分组列举：结构化表查询该分组下**全部已确认行**，不做向量 top-k。"""
    label = group_label.strip()
    grouped = [v for v in entries if label in (v["group_path"] or [])
               and _filter_matches(v, field_filters)]
    if not grouped:
        return _result("no_evidence", {
            "query": {"group_label": group_label, "major": major, "cohort": cohort},
            "reason": "group_not_in_structured_tables",
            "matches": [], "completeness": "unknown"}, [])
    scoped = [v for v in grouped if _scope_matches(v["scope"], major, cohort)]
    if not scoped:
        return _result("irrelevant_result", {
            "query": {"group_label": group_label, "major": major, "cohort": cohort},
            "reason": "group_out_of_scope",
            "actual_scope": sorted({repr(v["scope"]) for v in grouped}),
            "matches": [], "completeness": "unknown"}, [])
    scoped.sort(key=lambda v: (v["title"], v["row_number"] or 0))
    data = {
        "query": {"group_label": label, "major": major, "cohort": cohort},
        "matches": scoped, "completeness": _completeness(scoped),
        "count": len(scoped),
        "continuity_status": sorted({v["continuity_status"] for v in scoped}),
    }
    status = "success" if len(scoped) >= 1 and data["completeness"] == "complete" \
        else "partial_evidence"
    return _result(status, data, scoped)


def query_course_facts(**arguments):
    """Registry 入口：ToolResult → registry 消息信封。"""
    from documents.catalog.document_availability import SourceUnavailable
    try:
        result = query_course_facts_result(**arguments)
    except SourceUnavailable:
        raise
    return {"status": result.status, "data": result.data,
            "sources": [asdict(source) for source in result.sources],
            **({"error": asdict(result.error)} if result.error else {})}
