# publish.py —— 培养方案业务层写入（幂等）
#
# 幂等口径：同一 (document_id, version_id) 视为同一 plan 版本；重复投影先删后插，
# 不会产生重复课程行，也不会改动其他文档/其他版本的 plan。
#
# 事务边界：本模块只 flush，不 commit —— 由调用方决定（与既有
# document_repository.publish_in_session 的"同一事务"约定一致）。
from knowledge.curriculum.models import (
    CourseTerm, CurriculumModule, CurriculumPlan, CurriculumRule,
    CurriculumStatistic, PlanCourse,
)
from database.db import FactCell


def _find_plan(db, document_id, version_id):
    return (db.query(CurriculumPlan)
            .filter(CurriculumPlan.document_id == document_id,
                    CurriculumPlan.version_id == version_id)
            .first())


def _clear(db, plan_id):
    """删旧投影（只删本 plan 的行；课程学期随课程级联删除）。"""
    db.query(CourseTerm).filter(CourseTerm.plan_course_id.in_(
        db.query(PlanCourse.id).filter(PlanCourse.plan_id == plan_id))).delete(
        synchronize_session=False)
    db.query(PlanCourse).filter(PlanCourse.plan_id == plan_id).delete(
        synchronize_session=False)
    db.query(CurriculumStatistic).filter(
        CurriculumStatistic.plan_id == plan_id).delete(synchronize_session=False)
    db.query(CurriculumRule).filter(CurriculumRule.plan_id == plan_id).delete(
        synchronize_session=False)
    db.query(CurriculumModule).filter(CurriculumModule.plan_id == plan_id).delete(
        synchronize_session=False)
    db.query(FactCell).filter(FactCell.plan_id == plan_id).delete(
        synchronize_session=False)
    db.flush()


def publish_curriculum(db, payload):
    """把 extract() 的 payload 写入业务层，返回统计信息。"""
    plan_data = payload["plan"]
    plan = _find_plan(db, plan_data["document_id"], plan_data["version_id"])
    if plan is None:
        plan = CurriculumPlan(
            document_id=plan_data["document_id"],
            version_id=plan_data["version_id"],
            major_name=plan_data["major_name"],
            admission_year=plan_data["admission_year"],
            education_level=plan_data["education_level"],
            plan_version=plan_data["plan_version"],
            identity_evidence=plan_data.get("identity_evidence") or {},
            source_page=plan_data.get("source_page"),
            review_status=plan_data.get("review_status") or "pending",
            created_at=plan_data.get("generated_at") or payload.get("generated_at"),
        )
        db.add(plan)
        db.flush()
    else:
        plan.major_name = plan_data["major_name"]
        plan.admission_year = plan_data["admission_year"]
        plan.education_level = plan_data["education_level"]
        plan.identity_evidence = plan_data.get("identity_evidence") or {}
        plan.review_status = plan_data.get("review_status") or "pending"
        _clear(db, plan.id)

    module_ids = {}
    for module in sorted(payload.get("modules") or [],
                         key=lambda item: len(item["path"])):
        parent_id = module_ids.get(tuple(module.get("parent_path") or []))
        row = CurriculumModule(
            plan_id=plan.id,
            parent_id=parent_id,
            name=module["name"],
            path=list(module["path"]),
            sort_order=None,
            table_id=module.get("table_id"),
            row_start=module.get("row_start"),
            row_end=module.get("row_end"),
            source_page=module.get("source_page"),
            inheritance=module.get("inheritance") or "cell",
            evidence=module.get("evidence") or {},
            review_status=module.get("review_status") or "pending",
        )
        db.add(row)
        db.flush()
        module_ids[tuple(module["path"])] = row.id

    course_ids = []
    for course in payload.get("courses") or []:
        row = PlanCourse(
            plan_id=plan.id,
            module_id=module_ids.get(tuple(course.get("module_path") or [])),
            course_code=course["course_code"],
            course_name=course.get("course_name") or "",
            course_category=course.get("course_category"),
            course_nature=course.get("course_nature"),
            required_raw=course.get("required_raw"),
            is_required=course.get("is_required"),
            credits=course.get("credits"),
            credits_state=course.get("credits_state") or "blank",
            total_hours=course.get("total_hours"),
            theory_hours=course.get("theory_hours"),
            experiment_hours=course.get("experiment_hours"),
            practice_hours=course.get("practice_hours"),
            semester_raw=course.get("semester_raw"),
            offering_department=course.get("offering_department"),
            table_id=course.get("table_id"),
            row_id=course.get("row_id"),
            source_page=course.get("source_page"),
            raw_cells=course.get("raw_cells") or {},
            review_status=course.get("review_status") or "pending",
            verification_source=course.get("verification_source") or "none",
            review_reason=course.get("review_reason"),
            issues=course.get("issues") or [],
        )
        db.add(row)
        db.flush()
        course_ids.append(row.id)
        for term in course.get("terms") or []:
            db.add(CourseTerm(
                plan_course_id=row.id,
                term_number=term.get("term_number"),
                term_type=term.get("term_type") or "unknown",
                duration_weeks=_term_decimal(term.get("duration_weeks")),
                raw_text=course.get("semester_raw") or "",
            ))

    for statistic in payload.get("statistics") or []:
        db.add(CurriculumStatistic(
            plan_id=plan.id,
            category_path=list(statistic.get("category_path") or []),
            course_nature=statistic.get("course_nature"),
            reported_hours=statistic.get("reported_hours"),
            hours_percentage=statistic.get("hours_percentage"),
            reported_credits=statistic.get("reported_credits"),
            credits_percentage=statistic.get("credits_percentage"),
            table_id=statistic.get("table_id"),
            row_id=statistic.get("row_id"),
            source_page=statistic.get("source_page"),
            review_status=statistic.get("review_status") or "pending",
        ))

    for rule in payload.get("rules") or []:
        db.add(CurriculumRule(
            rule_id=rule.get("note_id") or rule.get("rule_id"),
            plan_id=plan.id,
            module_id=module_ids.get(tuple(rule.get("module_path") or [])),
            rule_type=rule["rule_type"],
            title=rule.get("title") or "",
            raw_text=rule.get("raw_text") or "",
            structured_rule=rule.get("structured_rule"),
            referenced_policy=rule.get("referenced_policy"),
            document_id=rule["document_id"],
            version_id=rule["version_id"],
            table_id=rule.get("table_id"),
            note_id=rule.get("note_id"),
            source_page=rule.get("source_page"),
            review_status=rule.get("review_status") or "pending",
        ))

    db.flush()
    _project_facts(db, plan, payload)
    return {
        "plan_id": plan.id,
        "modules": len(module_ids),
        "courses": len(course_ids),
        "statistics": len(payload.get("statistics") or []),
        "rules": len(payload.get("rules") or []),
    }


def _project_facts(db, plan, payload):
    """把已投影的课程/要求数值再投影为类型化 fact cell（P4，数值只信 SQL）。"""
    for course in payload.get("courses") or []:
        for fact_type, value, unit in (
                ("course_credit", course.get("credits"), "学分"),
                ("course_hours", course.get("total_hours"), "学时")):
            if value is None:
                continue
            db.add(FactCell(
                plan_id=plan.id, fact_type=fact_type,
                subject=course.get("course_name") or course.get("course_code") or "",
                value=value, unit=unit,
                conditions={"module_path": course.get("module_path") or [],
                            "required": course.get("is_required")},
                table_id=course.get("table_id"), row_id=course.get("row_id"),
                verification_status=course.get("review_status") or "pending"))
    db.flush()


def _term_decimal(value):
    from decimal import Decimal, InvalidOperation
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
