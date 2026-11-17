"""统一检索入口的结构化融合层（任务书三段/四段）。

模型只看到 ``search_regulations``；本层在检索内部按**问题的可靠线索**调用
结构化查询能力（``query_course_facts`` 的内部函数），把命中的表格行/分组/
备注与普通检索证据按来源身份合并成一个统一结果。

线索（通用规则，不为任何具体表/专业/题目写分支）：
  1. 6 位课程代码（0xxxxx）→ course_code 精确行；
  2. 列举意图 + 与**库内真实**分组/表标签匹配的短语 → 分组枚举；
  3. 规则意图 + 与库内 category 列**真实取值**匹配的短语 → 类别行（雅思/CET4…）；
  4. 整表意图（整表/全部档/一览表）→ whole_table；
线索不足 → 不查结构化，原样返回普通检索结果（正文/程序类问题不强行走表格）。

边界（任务书明确要求）：
- 不无差别扫描全部结构化表：只有线索命中才查询；
- 不猜测专业/年级/文档：范围来自 source_question 解析出的 plan_rows 或显式
  document_id；解析不到就不限定（结构化自身会返回候选或 no_evidence）；
- 合并按来源身份（document_id + version_id + row_id）去重，不按文本相似；
- 正文只在 sources 出现一次；blocks 只带定位/锚点/字段/核验状态；
- 结构化异常不伪装成「文件里不存在」：单独记入 structured_errors；
- 结构化证据不得覆盖普通检索的降级（partial/irrelevant 语义合并取保守）。
"""
import json
import re
import unicodedata

_COURSE_CODE = re.compile(r"(?<!\d)(0\d{5})(?!\d)")
# 引号内的名称是可靠线索（「」「」/“”/"…"）——课程名查询必须有行锚点，
# 只靠检索只能给文本块（100 题里名称类行锚点 1/20 就是该缺口）。
_QUOTED = re.compile(r"[“\"「『]([^”\"」』]{3,40})[”\"」』]")
_ENUM = re.compile(r"哪些|哪几|列出|全部|所有|清单|包括|一览")
_RULE = re.compile(r"折算|认定|换算|档|分数|成绩|怎么算|多少分|规则")
_WHOLE = re.compile(r"整张|整表|全部档|所有档|整份表|一览表")
_MAX_ROWS = 40                      # 结构化行并入上限（防预算失控；超出如实标 partial）


def _norm(value):
    return unicodedata.normalize("NFKC", value or "")


_VOCAB_CACHE: dict = {}


def _db_vocab():
    """库内真实的分组标签与类别取值——线索匹配词表，不是业务枚举。

    ★ cells 的键是 header_id（save_structure 的既有格式），类别值必须经
      logical_tables.headers 的语义键映射后抽取——直接找 "category" 键
      永远是空集（融合首版 bug）。
    """
    from database.db import LogicalTableRecord, SessionLocal, TableGroupRecord
    from documents.catalog.table_repository import load_table
    with SessionLocal() as db:
        version_rows = db.query(LogicalTableRecord.document_id,
                                LogicalTableRecord.table_id).all()
        cache_key = (len(version_rows), )
        cached = _VOCAB_CACHE.get("vocab")
        if cached is not None and cached[0] == cache_key:
            return cached[1]
        labels, categories = set(), set()
        for group in db.query(TableGroupRecord).all():
            if group.label:
                labels.add(group.label)
        for _doc_id, table_id in version_rows:
            table = load_table(db, table_id)
            if not table:
                continue
            cat_header = next((h["header_id"] for h in table.get("headers") or []
                               if h.get("semantic_key") == "category"), None)
            if not cat_header:
                continue
            for row in table.get("rows") or []:
                cell = (row.get("cells") or {}).get(cat_header)
                value = cell.get("value") if isinstance(cell, dict) else None
                if isinstance(value, str) and 2 <= len(value) <= 12:
                    categories.add(value)
    result = ({label for label in labels if 3 <= len(label) <= 30}, categories)
    _VOCAB_CACHE["vocab"] = (cache_key, result)
    return result


def extract_cues(question: str) -> dict:
    """问题 → 结构化线索。

    返回 {"strong": {...}|None, "hints": [{...}...]}：
    - 强线索（课程代码/引号内课程名）**独占**——精确标识不容回退；
    - 弱线索（分组名/类别值/整表意图）按序回退：分组名可能误配（表标题曾被
      当分组名，「大学英语课程」误配导致 Q083/084 空结果——已修），
      首个有结果的弱线索生效；
    - 引号内若是**文档名**（与某文档标题匹配）不算课程名线索。
    """
    q = _norm(question)
    match = _COURSE_CODE.search(q)
    if match:
        return {"strong": {"course_code": match.group(1)}, "hints": []}
    try:
        labels, categories = _db_vocab()
    except Exception:
        labels, categories = set(), set()
    quoted = _QUOTED.search(q)
    if quoted:
        name = quoted.group(1).strip()
        # 引号短语优先按**组名**识别（「四史教育」是分组名而非课程名）；
        # 组名是结构身份，命中即强线索。
        if name in labels:
            return {"strong": {"group_label": name}, "hints": []}
        if not _names_a_document(name):
            return {"strong": {"course_name": name}, "hints": []}
    enum = bool(_ENUM.search(q))
    rule = bool(_RULE.search(q))
    whole = bool(_WHOLE.search(q))
    hints = []
    if enum:
        hits = [label for label in labels if label in q and len(label) >= 3]
        if hits:
            hints.append({"group_label": max(hits, key=len)})
    if rule:
        hits = [value for value in categories if value in q]
        if hits:
            hints.append({"field_filters": {"category": max(hits, key=len)}})
    if whole or enum:
        hints.append({"whole_table": True})
    return {"strong": None, "hints": hints}


def _names_a_document(phrase: str) -> bool:
    """引号短语是否是某份文档的名称（是则不作课程名线索）。"""
    return bool(QUOTED_DOCUMENT_MATCH(phrase))


def QUOTED_DOCUMENT_MATCH(phrase: str) -> bool:  # noqa: N802 —— 供 placeholders 复用
    from documents.catalog.document_metadata import load_active_catalog
    catalog = load_active_catalog()
    return any(title_names_document(row.get("title") or "", f"「{phrase}」")
               for row in catalog.get("documents") or [])


def _routes(spec: dict, document_ids: list[int] | None):
    """单条线索 → 结构化查询参数（每个目标文档一次；无线索返回空）。"""
    base = {key: spec[key] for key in
            ("course_code", "course_name", "group_label", "field_filters")
            if key in spec}
    if not base and spec.get("whole_table"):
        base["whole_table"] = True
    if not base:
        return []
    docs = document_ids or [None]
    return [{**base, **({"document_id": d} if d else {})} for d in docs]


def _title_core(title: str) -> str:
    """标题核心词：去括号/年份/通用后缀/引号书名号（保留实质词）。"""
    title = _norm(title)
    core = re.sub(r"[（(][^）)]*[）)]|\d{4}级?", "", title)
    core = re.sub(r"培养方案|主修|试行|办法", "", core)
    return re.sub(r"[“”\"《》「」『』\s]", "", core)


def title_names_document(title: str, question: str) -> bool:
    """判据：标题核心词出现在问题里；或问题引号内点名的短语出现在标题里。

    两种方向覆盖真实说法：「根据《大学英语课程替换及成绩认定办法（试行）》」
    的引号短语不含校名，而标题含校名——只做单向子串永远匹配不上（100 题
    混入 22 的根因）。
    """
    q = _norm(question)
    core = _title_core(title)
    if len(core) >= 3 and core in q:
        return True
    for quoted in re.findall(r"[“\"《「『]([^”\"》」』]{4,60})[”\"》」』]", q):
        phrase = _title_core(quoted)
        if len(phrase) >= 4 and phrase in _title_core(title):
            return True
    return False


def _pick_document(candidates: list[dict], question: str):
    """问题里点名了某份文档时，用候选标题做匹配（不猜、单一命中才用）。"""
    hits = [candidate.get("document_id") for candidate in candidates
            if title_names_document(candidate.get("title") or "", question)]
    return hits[0] if len(hits) == 1 else None


def structured_lookup(question: str, document_ids: list[int] | None = None) -> dict | None:
    """线索足时执行结构化定位；不足返回 None（走普通检索）。

    强线索独占（精确标识不容回退）；弱线索按序尝试，首个有结果者生效。
    """
    plan = extract_cues(question)
    strong, hints = plan.get("strong"), plan.get("hints") or []
    specs = ([strong] if strong else []) + hints
    if not specs:
        return None
    from agent.tools.search_regulations.course_query import query_course_facts_result
    for spec in specs:
        outcome = _run_spec(spec, document_ids, question, query_course_facts_result)
        if outcome["rows"] or outcome["tables"] or outcome["errors"]:
            return outcome
        if spec is strong:      # 强线索空结果 = 事实上的无证据，不回退
            return outcome
    return {"cues": (strong or hints[0]), "rows": [], "tables": [], "errors": [],
            "statuses": []}


def _run_spec(spec: dict, document_ids, question, query_course_facts_result) -> dict:
    routes = _routes(spec, document_ids)
    rows, tables, errors, statuses = [], [], [], []
    seen = set()
    for route in routes:
        try:
            result = query_course_facts_result(**route)
        except Exception as exc:            # 结构化异常单独记录，不伪装成"不存在"
            errors.append(f"{type(exc).__name__}: {str(exc)[:160]}")
            continue
        statuses.append(result.status)
        # 未限定文档时 whole_table/多表会返回候选——按问题里的文档名定位后重查一次
        candidates = result.data.get("candidates") or []
        if len(candidates) > 1 and not route.get("document_id"):
            picked = _pick_document(candidates, question)
            if picked is not None:
                retry = query_course_facts_result(**{**route,
                                                     "document_id": picked})
                statuses.append(retry.status)
                result = retry
                sources = list(retry.sources)
            else:
                sources = list(result.sources)
        else:
            sources = list(result.sources)
        for index, match in enumerate(result.data.get("matches") or []):
            key = (match.get("document_id"), match.get("row_id"))
            if key in seen:
                continue
            seen.add(key)
            source = sources[index] if index < len(sources) else None
            rows.append({**match,
                         "_row_text": (source.text if source else ""),
                         "_span": list(source.source_span) if source else [],
                         "_sha": (source.source_sha256 if source else "")})
        for table in result.data.get("tables") or []:
            tables.append(table)
    return {"cues": spec, "rows": rows, "tables": tables, "errors": errors,
            "statuses": statuses}


def _structured_blocks(rows: list[dict]) -> list[dict]:
    """结构化行 → 模型可见 blocks（定位/锚点/字段/核验状态；正文不进 blocks）。"""
    blocks = []
    for row in rows[:_MAX_ROWS]:
        blocks.append({
            "kind": "structured_row",
            "source": row.get("title"),
            "heading_path": row.get("group_path") or [],
            "document_id": row.get("document_id"),
            "version_id": row.get("version_id"),
            "table_id": row.get("table_id"),
            "row_id": row.get("row_id"),
            "row_number": row.get("row_number"),
            "group_path": row.get("group_path") or [],
            "fields": {k: v.get("value") for k, v in (row.get("fields") or {}).items()},
            "verification_status": row.get("verification_status") or "unknown",
            **({"review_flags": row["review_flags"]} if row.get("review_flags") else {}),
        })
    return blocks


def _structured_sources(rows: list[dict]):
    """结构化行 → Source（正文唯一来源；chunk_id=row_id，sha=版本号）。"""
    from agent.core.contracts import Source
    import hashlib
    sources = []
    for row in rows[:_MAX_ROWS]:
        text = (row.get("_row_text") or "").strip()
        if not text:
            continue
        sources.append(Source(
            doc_id=str(row["document_id"]) if row.get("document_id") is not None else None,
            chunk_id=row.get("row_id") or "",
            title=row.get("title") or "",
            heading_path=list(row.get("group_path") or []),
            text=text,
            text_hash=hashlib.sha256(text.encode("utf-8")).hexdigest()[:12],
            source_span=list(row.get("_span") or []),
            source_sha256=row.get("_sha") or row.get("version_id") or "",
            block_type="table",
            row_number=row.get("row_number"),
        ))
    return sources


def _merged_status(core_status: str, structured: dict | None) -> str:
    """状态协调（任务书五段）：先完成内部协调，再给最终状态。"""
    if not structured:
        return core_status
    has_rows = bool(structured.get("rows"))
    has_tables = bool(structured.get("tables"))
    if not has_rows and not has_tables:
        return core_status
    statuses = structured.get("statuses") or []
    structured_partial = any(s != "success" for s in statuses)
    if core_status in ("success", "partial_evidence"):
        return "partial_evidence" if (core_status == "partial_evidence"
                                      or structured_partial) else "success"
    # 普通检索没结果/无关，但结构化拿到了证据 → 结构化主导，不提前终止
    return "partial_evidence" if structured_partial else "success"


def fuse(question: str, result, *, source_question: str | None = None,
         plan_rows: list[dict] | None = None):
    """把结构化证据合入检索结果（唯一模型可见的检索结果）。

    ``question`` 是模型改写后的参数；``source_question`` 是用户原始问题
    （范围判定权威）；``plan_rows`` 来自 _plan_documents 的解析结果。
    """
    from agent.core import ToolResult
    probe = source_question or question
    document_ids = ([row["document_id"] for row in plan_rows
                     if row.get("document_id")] if plan_rows else None)
    try:
        structured = structured_lookup(probe, document_ids)
    except Exception as exc:                 # 线索抽取本身异常也不破坏普通检索
        structured = {"cues": {}, "rows": [], "tables": [], "statuses": [],
                      "errors": [f"{type(exc).__name__}: {str(exc)[:160]}"]}
    if structured is None:
        return attach_curriculum_rules(question, result)
    core_status = result.status
    data = dict(result.data)
    if structured.get("errors"):
        data["structured_errors"] = structured["errors"]
    rows = structured.get("rows") or []
    tables = structured.get("tables") or []
    if not rows and not tables:
        if structured.get("errors"):
            return attach_curriculum_rules(question, ToolResult(
                tool="search_regulations", ok=True, status=core_status,
                data=data, sources=result.sources, meta=result.meta))
        return attach_curriculum_rules(question, result)
    # ---- 合并：按来源身份去重（document_id + row_id / table_id），不按文本相似 ----
    retrieved_row_ids = {(b.get("document_id"), b.get("row_id"))
                         for b in data.get("blocks") or [] if b.get("row_id")}
    new_rows = [row for row in rows
                if (row.get("document_id"), row.get("row_id")) not in retrieved_row_ids]
    blocks = list(data.get("blocks") or []) + _structured_blocks(new_rows)
    sources = list(result.sources) + _structured_sources(new_rows)
    data["blocks"] = blocks
    data["sources"] = [source.title for source in sources]
    data["structured"] = {
        "cues_used": structured.get("cues") or {},
        "rows": [{"document_id": row.get("document_id"),
                  "version_id": row.get("version_id"),
                  "table_id": row.get("table_id"), "row_id": row.get("row_id"),
                  "row_number": row.get("row_number"),
                  "group_path": row.get("group_path") or [],
                  "fields": {k: v.get("value")
                             for k, v in (row.get("fields") or {}).items()},
                  "verification_status": row.get("verification_status") or "unknown"}
                 for row in rows[:_MAX_ROWS]],
        "tables": [{key: table.get(key) for key in
                    ("table_id", "title", "headers_once", "notes",
                     "verification_status", "document_parse_issues", "completeness")
                    if key in table} for table in tables],
        "rows_truncated": len(rows) > _MAX_ROWS,
    }
    if len(rows) > _MAX_ROWS:
        data.setdefault("structured", {})["rows_notice"] = (
            "结构化行超过预算，仅并入 %d 行/%d 行——不完整，勿当作全集" % (
                _MAX_ROWS, len(rows)))
    status = _merged_status(core_status, structured)
    result = ToolResult(tool="search_regulations", ok=True, status=status,
                        data=data, sources=sources, meta=result.meta)
    return attach_curriculum_rules(question, result)


#: 任务四.2：现有 RAG 工具接入课程规则检索服务——只对"规则解释型问题"附加，
#: 生产库无 curriculum_rules collection 时静默跳过（零行为变化）。
_RULE_QUERY = re.compile(r"四级|CET-4|认定|替换|修读要求|学分要求|怎么修|能不修|可以不修|有效期")


def attach_curriculum_rules(question: str, result):
    """把已核验的培养方案规则原文附加进检索结果（失败永不破坏原结果）。

    诚实约束：只附加 verified 规则；pending 命中只写 meta.curriculum_rule_pending，
    不进 blocks/sources——未核验文本不得以确定性事实进入模型上下文。
    ★ ToolResult 是 frozen dataclass：一律用 dataclasses.replace 生成新实例，
      禁止就地赋值（此前就地赋值抛 FrozenInstanceError 被吞，导致"块在、来源丢"）。
    """
    import dataclasses

    try:
        if not _RULE_QUERY.search(question or ""):
            return result
        from database.db import SessionLocal
        from documents.curriculum.rule_index import search_rules

        session = SessionLocal()
        try:
            outcome = search_rules(session, question, top_k=3)
        finally:
            session.close()
        if outcome.get("status") != "ok" or not outcome.get("items"):
            if outcome.get("pending_hits"):
                return dataclasses.replace(result, meta={
                    **(result.meta or {}),
                    "curriculum_rule_pending": outcome["pending_hits"]})
            return result

        from agent.core import Source

        blocks = list(result.data.get("blocks") or [])
        new_sources = list(result.sources)
        rule_refs = []
        for item in outcome["items"]:
            rule_refs.append(item["rule_id"])
            blocks.append({"kind": "curriculum_rule", "rule_id": item["rule_id"],
                           "title": item["title"], "page": item["source"]["page"],
                           "verification": item["review_status"]})
            new_sources.append(Source(
                doc_id=str(item["source"]["document_id"]),
                title=f"培养方案规则：{item['title']}",
                source_sha256=item["source"]["version_id"],
                block_type="curriculum_rule",
                text=item["raw_text"],
            ))
        data = dict(result.data)
        data["blocks"] = blocks
        meta = {**(result.meta or {}), "curriculum_rule_ids": rule_refs}
        return dataclasses.replace(result, data=data, sources=new_sources, meta=meta)
    except Exception:  # noqa: BLE001 —— 规则附加是增强，不是检索主链的前提
        return result
