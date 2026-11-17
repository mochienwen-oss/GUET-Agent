"""Public search_regulations tool and the only maintenance facade for its RAG."""
import unicodedata
import json
import re
from pathlib import Path

from agent.core import Source, ToolResult
from agent.core.evidence import chunk_id_of, text_hash

from .schemas import SearchRegulationsArgs
from agent.tools.search_regulations.scripts.index_ops import indexing
from agent.tools.search_regulations.scripts.recall import retrieval
from agent.tools.search_regulations.scripts.querying.corrective_query import build_corrective_query
from agent.tools.search_regulations.scripts.evidence_ops.evidence_gate import POLICY_V1, GateDecision, GatePolicy
from agent.tools.search_regulations.scripts.querying.query_plan import build_query_plan
from agent.tools.search_regulations.scripts.inspection.trace import RetrievalTrace
from agent.tools.search_regulations.scripts.evidence_ops.answer_coverage import coverage_signal


# ★ 冻结：逐字等于 LoRA 训练列里的 description（与 schemas.py 的 PARAMETERS 同一份来源）。
DESCRIPTION = (
    "检索桂林电子科技大学的规章制度与培养方案（学籍、学业预警、奖助、教务、"
    "课程与成绩认定等）。当问题涉及学校规定、政策、办事流程、课程学分/学期、"
    "成绩认定规则或表格清单时都用它。"
    "统一入口：工具内部会自动结合语义检索与结构化表格（课程代码精确行、"
    "分组列举、成绩认定档位、整表）——无需另寻其他工具。"
    "问题里已明确的专业/年级/文档范围请原样保留在 query 中（不要猜测补全）；"
    "结果标 partial 或带 verification/unverified 时，必须如实转述该状态。"
)


# ★★ reason → ToolStatus 的**唯一映射表**。本文件只做映射：相关性的真相来自 retrieval
#    已经产出的 reason，这里**不复制阈值、不看 rerank_score 再判一次、不读 trace 反推**。
#
#    · no_evidence       没有可用候选，或用户点名的资料未收录。
#    · irrelevant_result 检索**已经找到过候选**，但相关性门判定这些内容不能支持当前问题。
#    · success           有内容通过当前相关性门（本文件只看 blocks 是否非空）。
#
#    ⚠️ 三条口径的边界（写进设计文档，模型不得越界扩写）：
#      - ToolStatus 不是 HTTP/进程状态，它是**证据充分度**状态；
#      - irrelevant_result ≠ 工具执行失败，也 ≠ 学校没有规定；
#      - no_evidence 同样 ≠ 学校没有规定。
#    两者都只能说「这次检索没给出可用依据」，不得被扩写成全局否定结论。
_NO_EVIDENCE_REASONS = frozenset({
    "empty",            # 召回池为空：语料里没有可用候选
    "no_dense_signal",  # 候选并集为空（无一条带稠密分）→ 同上；非空时走 blocks 分支成 success
})
_IRRELEVANT_REASONS = frozenset({
    "rerank_low",  # 候选存在，被精排门拒绝
    "score_low",   # 候选存在，被稠密分门拒绝（未启用精排的等价路径）
    "grader_no",   # 候选存在，被 LLM 评估器判为不相关
})
_ABSENT_PREFIX = "absent:"  # absent:<文档>：用户点名的资料不在语料里 → 未收录

# Evidence-gate state → ToolStatus. This is the only mapping used when the
# retrieval result carries a gate decision; it is exhaustive and fails closed.
_GATE_STATE_TO_STATUS = {
    "supported": "success",
    "uncertain": "partial_evidence",
    "irrelevant": "irrelevant_result",
    "empty": "no_evidence",
}


def _unknown_gate_state_error(state) -> ValueError:
    return ValueError(
        "search_regulations: 未知的证据门状态=%r，无法映射到 ToolStatus。"
        "已知状态=%s。状态与 ToolStatus 是穷举契约；未知状态必须经 Registry "
        "转换为 tool_failed，不得静默降级。" % (state, sorted(_GATE_STATE_TO_STATUS)))


def _unknown_reason_error(reason) -> ValueError:
    """空结果 + 表外 reason：**当场抛错**，不返回 ToolResult。

    这是**穷举契约**，不是防御性兜底：空结果只允许落在上面两张表里。表外值（未知字符串 /
    `None` / 空串）意味着检索加了新的空结果出口而映射没跟上 —— 属**契约漂移**。
    此时**不得静默降级成 `no_evidence`**：那会把「有内容但不相关」说成「库里没有」，
    正是本任务要修的那类语义丢失；也不得自行构造 `tool_failed`（那是 Registry 的边界职责）。

    Registry 的既有边界（`registry.call` 的 `except Exception`）会把这个异常统一转成
    `ok=False / status=tool_failed / error.code=tool_failed`，并对模型渲染统一的故障措辞
    （「不代表学校没有相关规定」）—— 与工具执行失败走同一条路，不新增第二套失败语义。
    """
    return ValueError(
        "search_regulations: 未知的检索 reason=%r，无法映射到 ToolStatus。"
        "已知 no_evidence reasons=%s；已知 irrelevant_result reasons=%s；"
        "或以 %r 开头表示指定资料未收录。"
        "空结果 reason 与 ToolStatus 是穷举契约：检索新增空结果 reason 时必须同步扩展映射与测试。"
        "不得静默归为 no_evidence。"
        % (reason, sorted(_NO_EVIDENCE_REASONS), sorted(_IRRELEVANT_REASONS), _ABSENT_PREFIX)
    )


def _score(context: dict):
    value = context.get("rerank_score")
    return value if value is not None else context.get("score")


def _build_result_data(query, keywords, reason, raw, gate, contexts) -> dict:
    """组装模型可见 data（任务 D：证据正文只出现一次）。

    正文全文只随 ``ToolResult.sources[].text`` 注入一次（引用链
    ``tag_sources``/UI 回看依赖它）；``blocks`` 只保留定位与判档元数据
    （来源/层级/分数/锚点 id），不再复制正文 —— 此前 blocks 与 sources
    各带一份全量 chunk 文本，正文以约 2 倍体积进入上下文。
    """
    blocks = [{
        "source": context.get("source"),
        "heading_path": context.get("heading_path"),
        "score": _score(context),
        "document_id": context.get("document_id"),
        "chunk_idx": context.get("chunk_idx"),
        # 结构锚点（任务 A/B）：模型/引用可用 row_id+version_id 回查层级结构
        **({key: context[key] for key in
            ("version_id", "content_id", "table_id", "row_id", "group_id",
             "group_path", "entity_type", "note_type")
            if context.get(key) not in (None, "", [])}),
        # ★ 内容可信状态（阶段一 A）：review_flags 里可能带着「OCR 待人工核验」
        #   或「失败页占位」—— 模型必须看见，不得把待核验内容当确定事实。
        **({"review_flags": context["review_flags"]}
           if context.get("review_flags") else {}),
        **({"evidence_unit": context["evidence_unit"]} if "evidence_unit" in context else {}),
        **({"table_context": context["table_context"]} if "table_context" in context else {}),
    } for context in contexts]
    # coverage 需要正文匹配查询词：用完整视图算，再只把信号放进 data。
    full_blocks = [{**block, "text": context.get("text") or ""}
                   for block, context in zip(blocks, contexts)]
    data = {
        "query": query,
        "keywords": keywords,
        "reason": reason,
        "tier": raw.get("tier"),
        "blocks": blocks,
        "sources": [context.get("source") for context in contexts],
        "missing_files": raw.get("missing_files"),
        "gate": {key: gate.get(key) for key in
                 ("status", "reason", "policy_version", "retry_allowed",
                  "evidence_exposable")}
        if gate else None,
        "corrective": raw.get("corrective"),
        "first_gate": raw.get("first_gate"),
        "target_record": raw.get("target_record"),
        **({"evidence_units": raw["evidence_units"]} if "evidence_units" in raw else {}),
    }
    data["coverage"] = dict(coverage_signal(query, full_blocks),
                            basis="query_term_match_not_answer_sufficiency",
                            scope_filter_applied=False, scope_filtered=None)
    return data


def _plan_documents(query, *, force=False):
    """Return explicit plan targets, or None for ordinary unscoped searches."""
    from agent.core.scope import cohort_roles, document_scope

    plan_question = ('培养方案' in query or
                     bool(re.search(r'毕业学分|总学分|专业必修|培养目标|毕业要求|修业年限|课程学分', query)
                          and re.search(r'20\d{2}\s*级', query)))
    if not plan_question and not force:
        return None
    years, references, _ = cohort_roles(query)
    personal_applicability = (bool(re.search(r'我|本人', query)) and
                              bool(re.search(r'适用|能否|能不能|可以|是否|能.{0,8}毕业', query)))
    if re.search(r'对比|比较|区别|不同|分别', query) or personal_applicability:
        years |= references
        years.update(re.findall(r'20\d{2}', query))
    elif references:
        years = references
    from documents.catalog.document_metadata import load_active_catalog
    catalog = load_active_catalog()
    plans = []
    for row in catalog.get('documents', []):
        title = row.get('title') or ''
        if '培养方案' not in title:
            continue
        scope = document_scope(title, metadata=row.get('scope'))
        if scope.get('major') and scope.get('cohort'):
            plans.append((row, scope))
    majors = {scope['major'] for _, scope in plans if scope['major'] in query}
    # Longer exact names win when one major is a substring of another.
    majors = {name for name in majors if not any(name != other and name in other for other in majors)}
    explicit_major = re.search(r'([^，。？?；;、和与]{1,25})专业(?:的)?培养方案', query)
    if explicit_major is None:
        explicit_major = re.search(r'20\d{2}\s*级(?:的)?([^，。？?；;、和与]{2,25})专业', query)
    mention = (re.sub(r'^.*?20\d{2}\s*级(?:的)?', '', explicit_major.group(1)).strip()
               if explicit_major else '')
    if explicit_major and not majors:
        candidates = {scope['major'] for _, scope in plans if scope['major'].startswith(mention)}
        if len(candidates) == 1:
            majors = candidates
    if not force and not years and not majors and not explicit_major and not re.search(r'我的|我.{0,12}专业', query):
        return None
    if explicit_major and not any(name in mention or name.startswith(mention) for name in majors):
        inside_known_name = any(found.start() <= explicit_major.start() < found.end()
                                for name in majors for found in re.finditer(re.escape(name), query))
        if not inside_known_name:
            return [], ['未识别指定专业']
    for match in re.finditer(r'(?:和|与|、)\s*(?:20\d{2}\s*级(?:的)?)?([^，。？?；;、和与]{2,20}?)(?:专业)?培养方案', query):
        if any(found.start() <= match.start() < found.end()
               for name in majors for found in re.finditer(re.escape(name), query)):
            continue
        fragment = match.group(1).strip()
        if not any(name in fragment or name.startswith(fragment) for name in majors):
            return [], ['未识别指定专业']
    if not years or not majors:
        return [], ['请明确培养方案的年级和专业']
    selected, missing = [], []
    for year in sorted(years):
        for major in sorted(majors):
            matches = [row for row, scope in plans
                       if str(scope['cohort']) == year and scope['major'] == major]
            if len(matches) == 1 and matches[0].get('document_id') is not None:
                selected.append(matches[0])
            else:
                missing.append(f'{year}级{major}培养方案')
    return selected, missing


def _source(context: dict) -> Source:
    text = (context.get("text") or "").strip()
    return Source(
        doc_id=str(context["document_id"]) if context.get("document_id") is not None else None,
        chunk_id=chunk_id_of(context.get("document_id"), context.get("chunk_idx")),
        title=context.get("source") or "",
        heading_path=list(context.get("heading_path") or []),
        text=text,
        text_hash=text_hash(text),
        score=_score(context),
        source_span=list(context.get("source_span") or []),
        source_sha256=context.get("source_sha256") or "",
        block_type=context.get("block_type") or "",
        row_number=context.get("row_number"),
    )


def scoped_document_id(trace_data: dict, title_correction: str | None):
    """Unique real document_id whose first-round source equals the title.

    The title is only used to locate a row that the real first-round retrieval
    already returned; document_id always comes from that row's payload.
    """
    if not title_correction:
        return None
    wanted = unicodedata.normalize("NFKC", title_correction).strip()
    if not wanted:
        return None
    rows = ((trace_data or {}).get("stages") or {}).get("reranked") or []
    doc_ids = set()
    for row in rows:
        title = unicodedata.normalize("NFKC", row.get("title") or "").strip()
        if title != wanted:
            continue
        doc_id = row.get("doc_id")
        if doc_id is None:
            continue
        try:
            doc_ids.add(int(doc_id))
        except (TypeError, ValueError):
            continue
    return doc_ids.pop() if len(doc_ids) == 1 else None


def g2_1_eligible(policy: GatePolicy, signals: dict,
                  title_correction: str | None, document_id,
                  document_scoped_recovery: bool) -> bool:
    """All G2.1 entry guards; fail closed on every missing condition."""
    if not document_scoped_recovery:
        return False
    if policy is None or not policy.require_semantic_recovery:
        return False
    if policy.version == POLICY_V1.version:
        return False
    if not title_correction or document_id is None:
        return False
    signals = signals or {}
    if signals.get("absent_reference"):
        return False
    if signals.get("scope_conflict_kind"):
        return False
    return True


def _close_unexposable(raw: dict, trace: RetrievalTrace, first_gate: dict) -> dict:
    """Turn unresolved internal uncertainty into a public fail-closed result."""
    closed = dict(raw)
    closed["contexts"] = []
    closed["tier"] = "low"
    closed["reason"] = "uncertain_unresolved"
    closed["first_gate"] = first_gate
    gate = dict(raw.get("gate") or {})
    gate.update({
        "status": "irrelevant",
        "reason": "uncertain_unresolved",
        "retry_allowed": False,
        "evidence_exposable": False,
    })
    closed["gate"] = gate
    previous = dict(trace.gate)
    trace.record_gate(
        "irrelevant", "uncertain_unresolved", previous.get("best_score"),
        policy_version=gate.get("policy_version"),
        signals=previous.get("signals"),
        contributing_signals=list(gate.get("contributing_signals") or ()),
        retry_allowed=False, evidence_exposable=False)
    return closed


def _search_core(query: str, keywords: list[str] | None = None,
                 prev_query: str | None = None,
                 *, policy: GatePolicy = POLICY_V1,
                 document_scoped_recovery: bool = False, request_task=None,
                 source_question=None, _document_id=None,
                 _skip_plan_scope=False) -> ToolResult:
    """普通文本/语义检索主体（融合前的行为，原样保留）。"""
    if not _skip_plan_scope:
        scope_query = source_question or getattr(request_task, 'goal', None) or query
        query_scope = _plan_documents(query)
        plan_scope = (_plan_documents(scope_query, force=query_scope is not None)
                      if scope_query != query else query_scope)
        if plan_scope is not None:
            selected, missing = plan_scope
            # A model rewrite may alter the year or major. Once the user's
            # original scope is authoritative, rank and gate against it too.
            scoped_query = scope_query if source_question is not None else query
            results = [_search_core(
                scoped_query, keywords if scoped_query == query else None,
                prev_query if scoped_query == query else None,
                policy=policy, request_task=request_task,
                _document_id=row['document_id'], _skip_plan_scope=True) for row in selected]
            sources = [source for result in results for source in result.sources]
            blocks = [block for result in results for block in result.data.get('blocks', [])]
            incomplete = bool(missing) or any(result.status != 'success' for result in results)
            status = ('partial_evidence' if incomplete else 'success') if sources else (
                'irrelevant_result' if results and not missing and
                all(result.status == 'irrelevant_result' for result in results) else 'no_evidence')
            insufficient = [row.get('title') for row, result in zip(selected, results)
                            if result.status != 'success' and row.get('title')]
            notice = ('指定范围缺失或证据不足：%s。不能用其他年级或专业的培养方案补位。'
                      % '、'.join(missing + insufficient)) if missing or insufficient else None
            return ToolResult(tool='search_regulations', ok=True, status=status,
                data={'query': query, 'blocks': blocks,
                      'sources': [source.title for source in sources],
                      'missing_documents': missing,
                      'scope_notice': notice,
                      'scope_filter_applied': True,
                      'scoped_results': [{'document_id': row['document_id'],
                                          'title': row.get('title'), 'status': result.status}
                                         for row, result in zip(selected, results)]},
                sources=sources,
                meta={'scoped_retrievals': [result.meta for result in results]})
    keywords = list(keywords or [])
    trace = RetrievalTrace.start(query)
    final_trace = trace
    first_trace_data = None
    scoped_used = False
    task_args = {"request_task": request_task} if request_task is not None else {}
    if _document_id is not None:
        task_args.update(document_id=_document_id, explicit_document_scope=True)
    # 空关键词走旧调用形状，保证旧调用方/测试替身与旧检索行为逐字兼容。
    raw = (retrieval.retrieve_frozen(query, prev_query=prev_query, trace=trace,
                                     keywords=keywords, policy=policy, **task_args)
           if keywords else retrieval.retrieve_frozen(query, prev_query=prev_query,
                                                       trace=trace, policy=policy, **task_args))
    gate = raw.get("gate") or {}
    if (_document_id is None and gate.get("retry_allowed")
            and not (raw.get("target_record") or {}).get("recovery_used")):
        first_decision = GateDecision(
            status=gate.get("status"), reason=gate.get("reason"),
            policy_version=gate.get("policy_version") or "",
            contributing_signals=tuple(gate.get("contributing_signals") or ()),
            retry_allowed=True,
            evidence_exposable=gate.get("evidence_exposable", True))
        plan = build_query_plan(query, keywords, prev_query)
        signal_payload = raw.get("signals")
        if signal_payload is not None:
            signal_payload = dict(signal_payload)
            signal_payload["evidence_exposable"] = first_decision.evidence_exposable
        corrective = build_corrective_query(
            query, plan, first_decision, signals=signal_payload)
        if corrective is not None:
            if trace is not None:
                trace.record_candidates("first_final", raw.get("contexts") or [])
            scoped_id = scoped_document_id(trace.to_dict(),
                                           corrective.title_correction)
            use_scoped = g2_1_eligible(
                policy, raw.get("signals") or {}, corrective.title_correction,
                scoped_id, document_scoped_recovery)
            if use_scoped:
                first_trace_data = trace.to_dict()
                scoped_trace = RetrievalTrace.start(query)
                second = (retrieval.retrieve_frozen(
                    query, prev_query=prev_query, trace=scoped_trace,
                    keywords=keywords, policy=policy, document_id=scoped_id,
                    recovery_round=1, **task_args) if keywords else
                    retrieval.retrieve_frozen(
                        query, prev_query=prev_query, trace=scoped_trace,
                        policy=policy, document_id=scoped_id, recovery_round=1, **task_args))
                scoped_trace.record_correction(first_decision, corrective)
                second["corrective"] = corrective.to_dict()
                second["first_gate"] = gate
                raw = second
                gate = raw.get("gate") or {}
                final_trace = scoped_trace
                scoped_used = True
            else:
                second = (retrieval.retrieve_frozen(
                    query, prev_query=prev_query, trace=trace, keywords=keywords,
                    extra_query=corrective.normalized_query, policy=policy, recovery_round=1, **task_args)
                    if keywords else retrieval.retrieve_frozen(
                        query, prev_query=prev_query, trace=trace,
                        extra_query=corrective.normalized_query, policy=policy, recovery_round=1, **task_args))
                if trace is not None:
                    trace.record_correction(first_decision, corrective)
                second["corrective"] = corrective.to_dict()
                second["first_gate"] = gate
                raw = second
                gate = raw.get("gate") or {}
        elif not first_decision.evidence_exposable:
            trace.record_candidates("first_final", raw.get("contexts") or [])
            raw = _close_unexposable(raw, trace, gate)
            gate = raw.get("gate") or {}
    if (gate.get("status") == "uncertain"
            and gate.get("evidence_exposable") is False):
        raw = _close_unexposable(raw, final_trace, raw.get("first_gate") or gate)
        gate = raw.get("gate") or {}
    contexts = raw.get("contexts") or []
    reason = raw.get("reason")
    data = _build_result_data(query, keywords, reason, raw, gate, contexts)
    blocks = data["blocks"]
    state = gate.get("status")
    if state is not None:
        status = _GATE_STATE_TO_STATUS.get(state)
        if status is None:
            raise _unknown_gate_state_error(state)
        # The gate state is authoritative: a non-empty decision must carry
        # blocks, and an empty decision must not.
        if state in ("supported", "uncertain") and not blocks:
            raise ValueError(
                "search_regulations: 证据门状态=%r 但 blocks 为空，拒绝映射为成功类状态。"
                % state)
        if state in ("irrelevant", "empty") and blocks:
            raise ValueError(
                "search_regulations: 证据门状态=%r 但 blocks 非空，拒绝丢弃证据。"
                % state)
    elif blocks:
        status = "success"
    elif reason in _IRRELEVANT_REASONS:
        status = "irrelevant_result"
    elif reason in _NO_EVIDENCE_REASONS or (reason or "").startswith(_ABSENT_PREFIX):
        status = "no_evidence"
    else:
        raise _unknown_reason_error(reason)
    trace_data = final_trace.to_dict()
    trace_data.update({
        "tier": raw.get("tier"), "reason": reason,
        "missing_files": raw.get("missing_files"),
        "target_record": raw.get("target_record"),
    })
    if scoped_used:
        trace_data["first_round"] = first_trace_data
        trace_data["corrective"] = corrective.to_dict()
        recovery = dict(trace_data.get("recovery") or {})
        recovery.update({
            "original_query": trace.original_query,
            "corrective_query": corrective.normalized_query,
            "normalized_query": corrective.normalized_query,
            "title_correction": corrective.title_correction,
        })
        trace_data["recovery"] = recovery
    return ToolResult(
        tool="search_regulations", ok=True, status=status, data=data,
        sources=[_source(context) for context in contexts if (context.get("text") or "").strip()],
        meta={"retrieval_trace": trace_data},
    )


def _named_document_id(scope_query: str):
    """问题点名了某一份文档（标题核心词唯一命中）→ 返回 document_id。

    任务书三.3：用户明确指定的文档范围不能被模型改写后的 query 覆盖——
    检索与结构化都必须落到该文档。只在整个问题只命中一份文档时才限定，
    多命中/无命中一律不猜。
    """
    from documents.catalog.document_metadata import load_active_catalog
    catalog = load_active_catalog()
    from agent.tools.search_regulations.fusion import title_names_document
    hits = [row.get('document_id') for row in catalog.get('documents') or []
            if title_names_document(row.get('title') or '', scope_query or '')]
    return hits[0] if len(hits) == 1 else None


def search_regulations_result(query: str, keywords: list[str] | None = None,
                              prev_query: str | None = None,
                              *, policy: GatePolicy = POLICY_V1,
                              document_scoped_recovery: bool = False, request_task=None,
                              source_question=None, _document_id=None,
                              _skip_plan_scope=False) -> ToolResult:
    """统一检索入口（任务书三段）：普通检索 + 内部结构化融合。

    模型只看到这一个工具；结构化表格能力（精确代码/分组/类别/整表）由
    ``fusion.fuse`` 在内部按问题线索调用，不再要求模型另选工具或填写
    结构化参数（query/keywords 调用方式保持不变）。
    """
    scope_query = source_question or getattr(request_task, 'goal', None) or query
    plan_scope = None if _skip_plan_scope else _plan_documents(scope_query)
    # 培养方案范围优先（_search_core 内部已处理）；否则尝试"点名文档"限定
    named = None
    if (not _skip_plan_scope and _document_id is None and plan_scope is None):
        named = _named_document_id(scope_query)
    result = _search_core(query, keywords, prev_query, policy=policy,
                          document_scoped_recovery=document_scoped_recovery,
                          request_task=request_task, source_question=source_question,
                          _document_id=_document_id if _document_id is not None else named,
                          _skip_plan_scope=_skip_plan_scope)
    if _skip_plan_scope:            # 递归层：核心结果已由顶层统一融合
        return result
    from agent.tools.search_regulations import fusion
    plan_rows = plan_scope[0] if plan_scope else None
    if plan_rows is None and (_document_id is not None or named is not None):
        plan_rows = [{"document_id": _document_id or named}]
    return fusion.fuse(query, result, source_question=source_question,
                       plan_rows=plan_rows)


# Public maintenance/diagnostic facade. External callers must not import scripts/.
retrieve = retrieval.retrieve
retrieve_frozen = retrieval.retrieve_frozen
ensure_collection = indexing.ensure_collection
prepare_add_document = indexing.prepare_add_document
delete_document = indexing.delete_document
reindex_document = indexing.reindex_document
reindex_all = indexing.reindex_all
get_stats = indexing.get_stats
get_document_chunks = indexing.get_document_chunks
build_bm25_vocab = indexing.build_bm25_vocab
index_document = indexing._index_document
build_index_units = indexing._build_index_units
is_table_sep = indexing._is_table_sep
is_meaningless = indexing._is_meaningless
is_complete_article = indexing._is_complete_article
client = indexing._get_client
shingles = retrieval._shingles


def set_client(value) -> None:
    """Inject an in-memory/local Qdrant client for offline maintenance and tests."""
    indexing._client = value

FROZEN_USE_RERANKER = retrieval.FROZEN_USE_RERANKER
FROZEN_USE_LLM_GRADER = retrieval.FROZEN_USE_LLM_GRADER
