# -*- coding: utf-8 -*-
"""培养方案表格行的确定性待审信号（spec §2）。

★ 只报事实不做推断：每条信号是一次确定性的 SQL 判断，`human_reason`
  是固定模板 + 行内数值插值——程序永不猜测"正确值"。
★ `source_sha256` 取 plan 的 `DocumentVersion.version_id`（内容即版本，
  与裁决 JSON 的 `source_md_sha256` 同源），供 decide 的漂移阻断。
"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from knowledge.curriculum.models import (CourseTerm, CurriculumModule,
                                        CurriculumRule, CurriculumPlan,
                                        CurriculumStatistic, PlanCourse)

SEVERITY_HIGH = "high"
SEVERITY_MID = "mid"

#: 「为什么待审」人话模板（spec §2）：固定文案 + 行数据插值，不用模型即时生成
_REASON_TEMPLATES = {
    "course_null_credit": "课程「{name}」({code}) 的学分为空（credits_state={state}）——"
                          "原表留空或解析失败，需要对照原文确认实际学分。",
    "course_zero_credit": "课程「{name}」({code}) 的提取学分为 0——正常课程极少为 0 学分，"
                          "疑似漏提或列错位，请对照原文。",
    "module_placeholder": "模块「{name}」的归属无法确认（inheritance=unresolved）——"
                          "合并单元格跨页或表头异常，请对照原文确认模块名称与层级。",
    "rule_pending": "规则原文「{title}」尚未人工核验——该文本会被检索引用，"
                    "核验后才能作为回答依据。",
    "stat_pending": "统计行「{path}」（学分 {credits}）尚未人工核验——"
                    "统计表是学分口径的权威来源，请对照原表。",
    "term_missing": "课程「{name}」({code}) 有学分 {credits} 但没有任何开课学期记录——"
                    "疑似学期列解析失败，请对照原文。",
}


def _hash_cells(cells) -> str:
    """raw_cells / raw_text 的规范化内容指纹（批量裁决的身份）。"""
    payload = json.dumps(cells, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _source_sha(db: Session, plan_id: int) -> str | None:
    plan = db.get(CurriculumPlan, plan_id)
    return plan.version_id if plan else None


def _item(kind: str, severity: str, plan_id: int, table: str, row_id, anchor: dict,
          extracted: dict, cells, reason: str, pk: int) -> dict:
    return {
        "scope": "plan", "kind": kind, "severity": severity, "plan_id": plan_id,
        "table": table, "row_id": row_id, "anchor": anchor, "pk": pk,
        "extracted": extracted, "content_hash": _hash_cells(cells),
        "human_reason": reason,
    }


def scan_plan(db: Session, plan_id: int) -> list[dict]:
    """一个 plan 的全部待审项，按严重度（高→中）稳定排序。"""
    source_sha = _source_sha(db, plan_id)
    items: list[dict] = []

    courses = db.scalars(select(PlanCourse).where(PlanCourse.plan_id == plan_id)).all()
    with_term = set(db.scalars(
        select(CourseTerm.plan_course_id).where(
            CourseTerm.plan_course_id.in_([c.id for c in courses] or [0]))).all())

    for c in courses:
        base = {"table": "plan_courses", "row_id": c.row_id or c.id, "pk": c.id,
                "anchor": {"page": c.source_page, "table_id": c.table_id,
                           "row_id": c.row_id}}
        cells = c.raw_cells or [c.course_code, c.course_name]
        if c.credits is None:
            items.append(_item(
                "course_null_credit", SEVERITY_HIGH, plan_id, base["table"], base["row_id"],
                base["anchor"], {"course_code": c.course_code, "credits": None}, cells,
                _REASON_TEMPLATES["course_null_credit"].format(
                    name=c.course_name, code=c.course_code,
                    state=getattr(c, "credits_state", "blank")), pk=c.id))
        elif c.credits == 0:
            items.append(_item(
                "course_zero_credit", SEVERITY_HIGH, plan_id, base["table"], base["row_id"],
                base["anchor"], {"course_code": c.course_code, "credits": 0}, cells,
                _REASON_TEMPLATES["course_zero_credit"].format(
                    name=c.course_name, code=c.course_code), pk=c.id))
        if c.credits is not None and c.id not in with_term:
            items.append(_item(
                "term_missing", SEVERITY_MID, plan_id, base["table"], base["row_id"],
                base["anchor"], {"course_code": c.course_code, "credits": float(c.credits)},
                cells, _REASON_TEMPLATES["term_missing"].format(
                    name=c.course_name, code=c.course_code, credits=c.credits), pk=c.id))

    for m in db.scalars(select(CurriculumModule).where(
            CurriculumModule.plan_id == plan_id,
            CurriculumModule.inheritance == "unresolved")).all():
        items.append(_item(
            "module_placeholder", SEVERITY_HIGH, plan_id, "curriculum_modules", m.id,
            {"page": m.source_page, "table_id": m.table_id},
            {"name": m.name, "path": m.path}, [m.name, m.path],
            _REASON_TEMPLATES["module_placeholder"].format(name=m.name), pk=m.id))

    for r in db.scalars(select(CurriculumRule).where(
            CurriculumRule.plan_id == plan_id,
            CurriculumRule.review_status == "pending")).all():
        items.append(_item(
            "rule_pending", SEVERITY_MID, plan_id, "curriculum_rules", r.id,
            {}, {"rule_type": r.rule_type, "title": r.title}, [r.rule_id, r.raw_text],
            _REASON_TEMPLATES["rule_pending"].format(title=r.title or r.rule_type),
            pk=r.id))

    for s in db.scalars(select(CurriculumStatistic).where(
            CurriculumStatistic.plan_id == plan_id,
            CurriculumStatistic.review_status == "pending")).all():
        path = " / ".join(s.category_path or [])
        items.append(_item(
            "stat_pending", SEVERITY_MID, plan_id, "curriculum_statistics", s.id,
            {"page": s.source_page, "table_id": s.table_id},
            {"category_path": s.category_path, "credits": s.reported_credits},
            [s.category_path, str(s.reported_credits)],
            _REASON_TEMPLATES["stat_pending"].format(
                path=path or "(未命名)", credits=s.reported_credits), pk=s.id))

    severity_rank = {SEVERITY_HIGH: 0, SEVERITY_MID: 1}
    items.sort(key=lambda it: (severity_rank[it["severity"]], it["table"], str(it["row_id"])))
    for it in items:
        it["source_sha256"] = source_sha
    return items
