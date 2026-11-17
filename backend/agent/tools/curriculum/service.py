# service.py —— query_curriculum 的四种操作（方案 §7.2 / §7.6 / §7.7）
#
# 查询策略（§7.6）：培养方案解析 → 精确代码/字段匹配 → 条件过滤 → 来源关联 → 返回。
# 硬规则：
#   * 全程 ORM 参数化条件，不拼接 SQL，不接受任意字段；
#   * 只返回 review_status='verified'（§7.7 示例 SQL 同款约束），
#     pending 只用来判定 unverified / 不完整，绝不进结果；
#   * 名称模糊匹配只产出"候选"，不得无证据地确定唯一课程；
#   * 所有业务状态落在 data["status"]，见模块 docstring 的映射表。
from dataclasses import asdict
from decimal import Decimal
import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from agent.core import Source, ToolResult
from database.curriculum_models import (
    CourseTerm, CurriculumModule, CurriculumPlan, CurriculumStatistic,
    PlanCourse,
)
from documents.curriculum.fragments import normalize_label

VERIFIED = "verified"

#: §7.5 业务状态 → 既有工具状态（ToolResult.status 的合法集合有限）
_TOOL_STATUS = {
    "ok": "success",
    "needs_scope": "success",
    "ambiguous": "partial_evidence",
    "not_found": "no_evidence",
    "unverified": "partial_evidence",
    "invalid_request": "success",
    "error": "tool_failed",
}

#: §7.3：filters 仅允许明确支持的字段
ALLOWED_FILTERS = {
    "semester", "is_required", "course_nature", "course_category",
    "credits_min", "credits_max", "module_name", "keyword",
}


def _fail(status: str, message: str, tool="query_curriculum", **extra):
    data = {"status": status, "message": message, **extra}
    return ToolResult(tool=tool, ok=status != "error",
                      status=_TOOL_STATUS[status], data=data, sources=[])


def _resolve_plan(session: Session, arguments: dict):
    """培养方案解析（§7.6 第 1 步）：线索 → plan；不猜。"""
    if arguments.get("plan_id") is not None:
        plan = session.get(CurriculumPlan, arguments["plan_id"])
        if plan is None:
            return None, _fail("not_found", f"plan_id={arguments['plan_id']} 不存在")
        return plan, None

    major = normalize_label(arguments.get("major")) if arguments.get("major") else None
    year = arguments.get("admission_year")
    if not major and not year:
        available = session.query(CurriculumPlan).order_by(CurriculumPlan.id).limit(10).all()
        hint = [{"plan_id": item.id, "major_name": item.major_name,
                 "admission_year": item.admission_year} for item in available]
        return None, _fail(
            "needs_scope", "缺少培养方案范围：请提供专业（major）和/或入学年级（admission_year）",
            available_plans=hint)
    query = session.query(CurriculumPlan)
    if major:
        query = query.filter(CurriculumPlan.major_name == major)
    if year:
        query = query.filter(CurriculumPlan.admission_year == year)
    matches = query.order_by(CurriculumPlan.id).all()
    if not matches:
        return None, _fail("not_found", f"没有匹配的培养方案（major={major!r}, year={year}）")
    if len(matches) > 1:
        candidates = [{"plan_id": item.id, "major_name": item.major_name,
                       "admission_year": item.admission_year} for item in matches]
        return None, _fail("ambiguous", "线索命中多份培养方案，请明确专业或年级",
                           candidates=candidates)
    return matches[0], None


def _plan_header(plan: CurriculumPlan) -> dict:
    return {"plan_id": plan.id, "major_name": plan.major_name,
            "admission_year": plan.admission_year,
            "education_level": plan.education_level,
            "document_id": plan.document_id, "version_id": plan.version_id,
            "review_status": plan.review_status}


def _module_index(session: Session, plan_id: int):
    rows = session.query(CurriculumModule).filter(
        CurriculumModule.plan_id == plan_id).all()
    by_id = {row.id: row for row in rows}
    names = {}
    for row in rows:
        names.setdefault(normalize_label(row.name), []).append(row.id)
    return by_id, names


def _resolve_module_names(module_names: dict, raw: str):
    """模块名 → (ids, 候选)。

    一问一答里用户不会念全称（「大学英语」而不是「大学英语课程」），精确相等会
    直接查空。这里按 精确 → 包含/前缀 → 最短唯一 三级回退；仍不唯一就把候选
    回给模型，让它自己选，而不是干巴巴报「没有这个模块」。
    """
    wanted = normalize_label(raw)
    ids = module_names.get(wanted) or []
    if ids:
        return ids, []
    cands = [name for name in module_names
             if name and len(name) >= 2 and (
                 name.startswith(wanted) or wanted in name or name in wanted)]
    if len(cands) > 1 and len(wanted) >= 3:
        shortest = sorted(cands, key=len)
        if len(shortest[0]) < len(shortest[1]):
            return module_names[shortest[0]], []
    if len(cands) == 1:
        return module_names[cands[0]], []
    return [], sorted(cands)[:8]


def _course_item(row: PlanCourse, by_module) -> dict:
    module = by_module.get(row.module_id)
    return {
        "course_code": row.course_code,
        "course_name": row.course_name,
        "credits": None if row.credits is None else str(row.credits),
        "credits_state": row.credits_state,
        "semester_raw": row.semester_raw,
        "course_nature": row.course_nature,
        "is_required": row.is_required,
        "module_id": row.module_id,
        "module_name": module.name if module else None,
        "module_path": list(module.path) if module else [],
        "table_id": row.table_id,
        "row_id": row.row_id,
        "page": row.source_page,
        "verification_source": row.verification_source,
    }



def _sources(plan: CurriculumPlan, records, kind: str) -> list:
    seen, sources = set(), []
    for record in records:
        key = (plan.document_id, plan.version_id, record.get("table_id"),
               record.get("page"))
        if key in seen:
            continue
        seen.add(key)
        sources.append(Source(
            doc_id=str(plan.document_id),
            title=f"{plan.major_name}{plan.admission_year}级培养方案",
            source_sha256=plan.version_id,
            block_type=f"curriculum_{kind}",
        ))
    return sources


def _validate_filters(filters) -> dict:
    if not filters:
        return {}
    if not isinstance(filters, dict):
        raise ValueError("filters 必须是对象")
    unknown = set(filters) - ALLOWED_FILTERS
    if unknown:
        raise ValueError(f"不支持的字段：{sorted(unknown)}；允许：{sorted(ALLOWED_FILTERS)}")
    semester = filters.get("semester")
    if semester is not None and (not isinstance(semester, int)
                                 or not 1 <= semester <= 12):
        raise ValueError("semester 必须是 1-12 的整数")
    for key in ("credits_min", "credits_max"):
        if filters.get(key) is not None:
            try:
                filters[key] = Decimal(str(filters[key]))
            except Exception as exc:  # noqa: BLE001
                raise ValueError(f"{key} 必须是数值") from exc
    for key in ("is_required",):
        if filters.get(key) is not None and not isinstance(filters[key], bool):
            raise ValueError(f"{key} 必须是布尔值")
    return filters


def _apply_course_filters(query, filters: dict, module_ids=None):
    if filters.get("semester") is not None:
        semester = filters["semester"]
        query = query.filter(select(CourseTerm.id).where(
            CourseTerm.plan_course_id == PlanCourse.id,
            CourseTerm.term_number == semester).exists())
    if filters.get("is_required") is not None:
        query = query.filter(PlanCourse.is_required == filters["is_required"])
    if filters.get("course_nature"):
        query = query.filter(PlanCourse.course_nature == filters["course_nature"])
    if filters.get("course_category"):
        query = query.filter(PlanCourse.course_category == filters["course_category"])
    if filters.get("credits_min") is not None:
        query = query.filter(PlanCourse.credits >= filters["credits_min"])
    if filters.get("credits_max") is not None:
        query = query.filter(PlanCourse.credits <= filters["credits_max"])
    if module_ids:
        query = query.filter(PlanCourse.module_id.in_(module_ids))
    if filters.get("keyword"):
        escaped = filters["keyword"].replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        query = query.filter(PlanCourse.course_name.like(f"%{escaped}%", escape="\\"))
    return query


def _completeness(pending: int, what: str) -> dict:
    if not pending:
        return {"status": "complete", "pending_count": 0, "reason": None}
    return {"status": "incomplete", "pending_count": pending,
            "reason": f"{what}有 {pending} 条记录待核对，结果可能不完整；"
                      f"未返回的记录不等于不存在"}


def _op_course_lookup(session, plan, arguments, by_module):
    code = normalize_label(arguments.get("course_code")) if arguments.get("course_code") else None
    name = normalize_label(arguments.get("course_name")) if arguments.get("course_name") else None
    if not code and not name:
        return _fail("invalid_request", "course_lookup 需要 course_code 或 course_name")

    base = session.query(PlanCourse).filter(PlanCourse.plan_id == plan.id)
    if code:
        base = base.filter(PlanCourse.course_code == code)
        specific = {"course_code": code}
    else:
        base = base.filter(PlanCourse.course_name == name)
        specific = {"course_name": name}

    verified = base.filter(PlanCourse.review_status == VERIFIED).all()
    if not verified and name:
        # §7.6：规范化/别名匹配只产出候选，不得确定唯一课程
        escaped = name.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        verified = (session.query(PlanCourse)
                    .filter(PlanCourse.plan_id == plan.id,
                            PlanCourse.review_status == VERIFIED,
                            PlanCourse.course_name.like(f"%{escaped}%", escape="\\"))
                    .order_by(PlanCourse.id).all())
        if verified:
            items = [_course_item(row, by_module) for row in
                     verified[:arguments.get("limit", 30)]]
            pending_same = base.filter(PlanCourse.review_status != VERIFIED).count()
            data = {"status": "ambiguous", "operation": "course_lookup",
                    "plan": _plan_header(plan), "items": items,
                    "message": f"没有精确同名课程，返回 {len(items)} 条候选（名称包含匹配）",
                    "completeness": _completeness(pending_same, "该查询")}
            return ToolResult(tool="query_curriculum", ok=True,
                              status=_TOOL_STATUS["ambiguous"], data=data,
                              sources=_sources(plan, items, "course"))

    pending_same = base.filter(PlanCourse.review_status != VERIFIED).count()
    if verified:
        status = "ok" if len(verified) == 1 else "ambiguous"
        items = [_course_item(row, by_module) for row in
                 sorted(verified, key=lambda item: item.id)[:arguments.get("limit", 30)]]
        message = None if status == "ok" else (
            f"命中 {len(verified)} 条{('同名' if name else '同代码')}课程，请结合模块确认")
    else:
        if pending_same:
            return _fail("unverified",
                         f"{'代码' if code else '名称'}命中 {pending_same} 条记录，"
                         f"但均未通过核验（pending），不作为确定事实返回",
                         plan=_plan_header(plan), completeness=_completeness(pending_same, "该查询"))
        return _fail("not_found", f"培养方案中没有 {specific} 对应的课程",
                     plan=_plan_header(plan))

    data = {"status": status, "operation": "course_lookup",
            "plan": _plan_header(plan), "items": items,
            "completeness": _completeness(pending_same, "该查询")}
    if message:
        data["message"] = message
    return ToolResult(tool="query_curriculum", ok=True,
                      status=_TOOL_STATUS[status], data=data,
                      sources=_sources(plan, items, "course"))


def _op_course_filter(session, plan, arguments, by_module, module_names):
    try:
        filters = _validate_filters(dict(arguments.get("filters") or {}))
    except ValueError as exc:
        return _fail("invalid_request", str(exc))
    if not filters:
        return _fail("invalid_request",
                     "course_filter 需要至少一个过滤条件（支持：" + ", ".join(sorted(ALLOWED_FILTERS)) + "）")

    module_ids = None
    if filters.get("module_name"):
        module_ids, cands = _resolve_module_names(module_names, filters["module_name"])
        if not module_ids:
            hint = ("；候选模块：" + "、".join(cands)) if cands else ""
            return _fail("not_found",
                         f"培养方案中没有模块「{filters['module_name']}」{hint}",
                         plan=_plan_header(plan))

    base = session.query(PlanCourse).filter(PlanCourse.plan_id == plan.id)
    verified = _apply_course_filters(
        base.filter(PlanCourse.review_status == VERIFIED), filters, module_ids).all()
    pending_same = _apply_course_filters(
        base.filter(PlanCourse.review_status != VERIFIED), filters,
        module_ids + [None] if module_ids else None).count()

    if not verified:
        if pending_same:
            return _fail("unverified", "过滤条件命中的记录均未通过核验（pending）",
                         plan=_plan_header(plan),
                         completeness=_completeness(pending_same, "该过滤"))
        return _fail("not_found", "没有满足条件的已核验课程", plan=_plan_header(plan))

    items = [_course_item(row, by_module) for row in
             sorted(verified, key=lambda item: item.id)[:arguments.get("limit", 30)]]
    data = {"status": "ok", "operation": "course_filter",
            "plan": _plan_header(plan), "filters": {
                key: (str(value) if isinstance(value, Decimal) else value)
                for key, value in filters.items() if key != "module_name"},
            "items": items,
            "completeness": _completeness(pending_same, "该过滤")}
    return ToolResult(tool="query_curriculum", ok=True, status="success", data=data,
                      sources=_sources(plan, items, "course"))




def _op_plan_summary(session, plan, arguments, by_module):
    courses_total = session.query(PlanCourse).filter(
        PlanCourse.plan_id == plan.id).count()
    courses_verified = session.query(PlanCourse).filter(
        PlanCourse.plan_id == plan.id,
        PlanCourse.review_status == VERIFIED).count()
    modules_total = session.query(CurriculumModule).filter(
        CurriculumModule.plan_id == plan.id).count()
    stats_total = session.query(CurriculumStatistic).filter(
        CurriculumStatistic.plan_id == plan.id).count()
    stats_verified = session.query(CurriculumStatistic).filter(
        CurriculumStatistic.plan_id == plan.id,
        CurriculumStatistic.review_status == VERIFIED).count()

    data = {
        "status": "ok", "operation": "plan_summary",
        "plan": _plan_header(plan),
        "courses": {"verified": courses_verified,
                    "pending": courses_total - courses_verified},
        "modules": modules_total,
        "statistics": {"verified_rows": stats_verified, "total_rows": stats_total,
                       "status": "verified" if stats_verified == stats_total and stats_total
                       else "unverified",
                       "note": "官方统计表尚未人工核验时不作为确定数字返回"},
        "completeness": _completeness(courses_total - courses_verified, "本方案"),
    }
    return ToolResult(tool="query_curriculum", ok=True, status="success", data=data,
                      sources=_sources(plan, [], "course"))


def run_query_curriculum(arguments: dict, session_factory=None) -> ToolResult:
    """入口：供 registry 与测试调用；session_factory 可注入（隔离测试）。"""
    operation = arguments.get("operation")
    if operation not in {"course_lookup", "course_filter", "plan_summary"}:
        return _fail("invalid_request",
                     f"未知 operation：{operation!r}；允许：course_lookup / course_filter / "
                     f"plan_summary")
    limit = arguments.get("limit", 30)
    if not isinstance(limit, int) or not 1 <= limit <= 200:
        return _fail("invalid_request", "limit 必须是 1-200 的整数")

    from database.db import SessionLocal
    factory = session_factory or SessionLocal
    # 任务四：数据未就绪（表未建/无方案）时给明确 error，而不是伪装成"没有数据"
    from documents.curriculum.readiness import curriculum_ready
    if not curriculum_ready(factory):
        return _fail("error", "curriculum 数据未就绪：curriculum_plans 表不存在"
                              "或没有任何培养方案；请先完成数据迁移与导入")
    session = factory()
    try:
        plan, failure = _resolve_plan(session, arguments)
        if failure is not None:
            return failure
        by_module, module_names = _module_index(session, plan.id)
        if operation == "course_lookup":
            return _op_course_lookup(session, plan, arguments, by_module)
        if operation == "course_filter":
            return _op_course_filter(session, plan, arguments, by_module, module_names)
        return _op_plan_summary(session, plan, arguments, by_module)
    except Exception as exc:  # noqa: BLE001 —— §7.5：基础设施异常必须是 error
        return _fail("error", f"{type(exc).__name__}: {exc}")
    finally:
        session.close()


def query_curriculum(**arguments):
    """Registry 入口：ToolResult → registry 消息信封（与 course_query 同款）。"""
    result = run_query_curriculum(arguments)
    envelope = {"status": result.status, "data": result.data,
                "sources": [asdict(source) for source in result.sources]}
    if result.error:
        envelope["error"] = asdict(result.error)
    return envelope
