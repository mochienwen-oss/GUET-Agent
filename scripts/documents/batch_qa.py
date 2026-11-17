# -*- coding: utf-8 -*-
"""batch_qa.py —— 批量入库 QA：库内计数 + 黄金基准对照 + 查询冒烟 + 人工复核清单。

用法:
  python scripts/documents/batch_qa.py [--out run/batch_ingest]
只读不写（唯一写入 = 复核清单 markdown）。
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "run" / "batch_ingest"))
    args = ap.parse_args()
    out = Path(args.out)

    from sqlalchemy import func
    import database.curriculum_models as cm
    from database.db import Document, SessionLocal, engine
    from sqlalchemy import inspect

    report = {}

    with SessionLocal() as db:
        docs = db.query(Document).order_by(Document.id).all()
        report["documents"] = {
            "total": len(docs),
            "ready": sum(1 for d in docs if d.status == "ready"),
            "not_ready": [{"id": d.id, "title": d.title, "status": d.status}
                          for d in docs if d.status != "ready"],
            "categories": sorted({d.category for d in docs}),
            "chunk_sum": sum(d.chunk_count or 0 for d in docs),
        }
        plans = db.query(cm.CurriculumPlan).order_by(cm.CurriculumPlan.id).all()
        plan_rows = []
        for p in plans:
            courses = db.query(cm.PlanCourse).filter(cm.PlanCourse.plan_id == p.id)
            n_courses = courses.count()
            n_verified = courses.filter(cm.PlanCourse.review_status == "verified").count()
            n_pending = courses.filter(cm.PlanCourse.review_status != "verified").count()
            n_modules = db.query(cm.CurriculumModule).filter(
                cm.CurriculumModule.plan_id == p.id).count()
            reqs = db.query(cm.ModuleRequirement).filter(
                cm.ModuleRequirement.plan_id == p.id)
            n_reqs = reqs.count()
            n_req_v = reqs.filter(cm.ModuleRequirement.review_status == "verified").count()
            n_stats = db.query(cm.CurriculumStatistic).filter(
                cm.CurriculumStatistic.plan_id == p.id).count()
            rules = db.query(cm.CurriculumRule).filter(cm.CurriculumRule.plan_id == p.id)
            n_rules = rules.count()
            n_rule_v = rules.filter(cm.CurriculumRule.review_status == "verified").count()
            plan_rows.append({
                "plan_id": p.id, "document_id": p.document_id,
                "major": p.major_name, "year": p.admission_year,
                "level": p.education_level,
                "courses": n_courses, "courses_verified": n_verified,
                "courses_pending": n_pending, "modules": n_modules,
                "requirements": n_reqs, "requirements_verified": n_req_v,
                "statistics": n_stats, "rules": n_rules,
                "rules_verified": n_rule_v,
            })
        report["plans"] = plan_rows
        report["plan_totals"] = {
            "plans": len(plan_rows),
            "courses": sum(r["courses"] for r in plan_rows),
            "courses_verified": sum(r["courses_verified"] for r in plan_rows),
            "courses_pending": sum(r["courses_pending"] for r in plan_rows),
            "modules": sum(r["modules"] for r in plan_rows),
            "requirements": sum(r["requirements"] for r in plan_rows),
            "statistics": sum(r["statistics"] for r in plan_rows),
            "rules": sum(r["rules"] for r in plan_rows),
        }

        # 学分合计交叉核验（v2）：
        # ① 模块「要求学分」 vs 模块子树内已验证课程学分之和（父模块课程挂在
        #    子模块名下，必须按 path 前缀汇总子树）；
        # ② 菜单选修模块（要求学分 < 菜单合计，如四史教育要求 1 学分、4 门各
        #    1 学分供选）超出属正常——判据用是否必修（is_required=False），
        #    不用课程性质（nature 存"必修"但是否必修列存"选修"的菜单课很常见）；
        # ③ 同方案同名模块 >1 = 碎片标签伪模块信号（微行距版面竖排标签断链）。
        credit_audit = []
        for p in plans:
            mods = db.query(cm.CurriculumModule).filter(
                cm.CurriculumModule.plan_id == p.id).all()
            by_id = {m.id: m for m in mods}
            name_groups = {}
            for m in mods:
                name_groups.setdefault(m.name, []).append(m.id)
            for name, ids in name_groups.items():
                if len(ids) > 1:
                    credit_audit.append({
                        "plan_id": p.id, "major": p.major_name, "module": name,
                        "kind": "duplicate_module",
                        "detail": f"同方案内同名模块 {len(ids)} 个"
                                  f"（id={','.join(map(str, ids))}），"
                                  "疑为碎片标签伪模块",
                    })
            reqs_c = (db.query(cm.ModuleRequirement)
                      .filter(cm.ModuleRequirement.plan_id == p.id,
                              cm.ModuleRequirement.requirement_type == "required_credits",
                              cm.ModuleRequirement.module_id.isnot(None),
                              cm.ModuleRequirement.amount.isnot(None)).all())
            for req in reqs_c:
                mod = by_id.get(req.module_id)
                if mod is None:
                    continue
                prefix = list(mod.path or [])
                subtree = {m.id for m in mods
                           if list(m.path or [])[:len(prefix)] == prefix}
                subtree.add(mod.id)
                courses_m = (db.query(cm.PlanCourse)
                             .filter(cm.PlanCourse.plan_id == p.id,
                                     cm.PlanCourse.module_id.in_(subtree)).all())
                verified = [c for c in courses_m if c.review_status == "verified"]
                n_pending = len(courses_m) - len(verified)
                actual = sum(float(c.credits or 0) for c in verified)
                required = float(req.amount)
                if abs(actual - required) < 0.01:
                    continue
                n_elective = sum(1 for c in verified if c.is_required is False)
                if actual < required:
                    kind = "suspect_gap"
                elif n_elective:
                    kind = "info_over"
                else:
                    kind = "suspect_over"
                credit_audit.append({
                    "plan_id": p.id, "major": p.major_name, "module": mod.name,
                    "required": required, "verified_sum": round(actual, 2),
                    "n_verified": len(verified), "n_pending": n_pending,
                    "kind": kind,
                })
        report["credit_audit"] = credit_audit

        # 向量块数核对
        with engine.connect() as conn:
            n_chunks = conn.execute(
                __import__("sqlalchemy").text("SELECT count(*) FROM knowledge_chunks")
            ).scalar()
            n_rules_pts = 0
            collections = conn.execute(__import__("sqlalchemy").text(
                "SELECT collection, count(*) FROM knowledge_chunks "
                "GROUP BY collection")).fetchall()
            report["vector_chunks"] = {
                "total": n_chunks,
                "by_collection": {row[0]: row[1] for row in collections},
            }

    # 软工黄金基准对照
    soft = [r for r in plan_rows if r["major"] == "软件工程"]
    report["golden_software"] = {
        "found": bool(soft),
        "row": soft[0] if soft else None,
        "expect": {"courses": 108, "modules": 23, "requirements": 38,
                   "statistics": 33, "rules": 1},
        "match": bool(soft) and (
            soft[0]["courses"] == 108 and soft[0]["modules"] == 23
            and soft[0]["requirements"] == 38 and soft[0]["statistics"] == 33
            and soft[0]["rules"] == 1),
    }

    # 查询冒烟（query_curriculum 四操作 + search_rules）
    from agent.tools.curriculum import run_query_curriculum

    def q(arguments):
        return run_query_curriculum(arguments, session_factory=SessionLocal).data

    smoke = {}
    lookup = q({"operation": "course_lookup", "major": "软件工程",
                "course_code": "000014"})
    smoke["course_lookup_000014"] = (
        {"status": lookup.get("status"),
         "item": ({k: lookup["items"][0].get(k) for k in
                   ("course_code", "course_name", "credits", "semester_raw")}
                  if lookup.get("items") else None)})
    filt = q({"operation": "course_filter", "major": "软件工程",
              "filters": {"module_name": "四史教育"}})
    smoke["course_filter_sishi"] = sorted(
        r["course_code"] for r in filt.get("items") or [])
    reqs = q({"operation": "module_requirements", "major": "软件工程",
              "scope": "plan"})
    smoke["plan_requirement_170"] = any(
        r.get("amount") == "170.00" for r in reqs.get("items") or [])
    summ = q({"operation": "plan_summary", "major": "软件工程"})
    # plan_summary 无 required_credits 顶层键：从 requirements 条目里取
    # scope=plan 的 required_credits 金额（有则证明总学分要求可查）
    plan_req_amounts = [r.get("amount") for r in summ.get("requirements") or []
                        if r.get("requirement_type") == "required_credits"
                        and r.get("scope") == "plan"]
    smoke["plan_summary"] = {k: summ.get(k) for k in ("status", "courses",
                                                      "modules")}
    smoke["plan_summary"]["plan_required_credits"] = plan_req_amounts or None
    # 非软工冒烟
    if len(plan_rows) > 1:
        other = next((r for r in plan_rows if r["major"] != "软件工程"), None)
        if other:
            s2 = q({"operation": "plan_summary", "major": other["major"]})
            smoke["other_major_summary"] = {"major": other["major"],
                                            "status": s2.get("status"),
                                            "courses": s2.get("courses")}
    # 规则检索冒烟（verified 闸门）
    from documents.curriculum.rule_index import search_rules
    with SessionLocal() as db:
        outcome = search_rules(db, "学生在未通过大学英语四级考试CET-4之前应该怎么办",
                               top_k=3)
        smoke["search_rules_cet4"] = {
            "status": outcome.get("status"),
            "items": [{"rule_id": i["rule_id"], "title": i["title"],
                       "verified": i["verified"],
                       "major_hint": i.get("module_path"),
                       "len_text": len(i["raw_text"])} for i in outcome.get("items") or []],
            "pending_hits": outcome.get("pending_hits"),
        }
    report["smoke"] = smoke

    # 人工复核清单（全库 pending，按方案分组）
    lines = ["# 批量入库人工复核清单", "",
             "生成口径：plan_courses / module_requirements / curriculum_rules 中 review_status != verified 的行。",
             "已由人工裁定（软件工程 7 条）应用后的残余待复核项，逐条给出库内理由，便于逐条核验。", ""]
    with SessionLocal() as db:
        for p in plans:
            pend_courses = (db.query(cm.PlanCourse)
                            .filter(cm.PlanCourse.plan_id == p.id,
                                    cm.PlanCourse.review_status != "verified")
                            .order_by(cm.PlanCourse.course_code).all())
            pend_reqs = (db.query(cm.ModuleRequirement)
                         .filter(cm.ModuleRequirement.plan_id == p.id,
                                 cm.ModuleRequirement.review_status != "verified")
                         .order_by(cm.ModuleRequirement.id).all())
            pend_rules = (db.query(cm.CurriculumRule)
                          .filter(cm.CurriculumRule.plan_id == p.id,
                                  cm.CurriculumRule.review_status != "verified")
                          .order_by(cm.CurriculumRule.id).all())
            if not (pend_courses or pend_reqs or pend_rules):
                continue
            lines.append(f"## {p.major_name}（{p.admission_year}级，plan_id={p.id}）")
            lines.append("")
            for c in pend_courses:
                lines.append(f"- 课程 `{c.course_code}` {c.course_name}：{c.review_reason or 'pending'}")
            for r in pend_reqs:
                lines.append(f"- 要求行「{(r.raw_text or '')[:60]}」：{r.review_reason or 'pending'}")
            for r in pend_rules:
                lines.append(f"- 规则 {r.rule_type}「{r.title}」：pending（原文 {len(r.raw_text or '')} 字）")
            lines.append("")
    suspects = [a for a in report.get("credit_audit", [])
                 if a["kind"] != "info_over"]
    if suspects:
        lines += ["", "## 学分合计交叉核验疑点", "",
                  "suspect_gap=模块子树合计不足要求（课程 pending 或漏归）；",
                  "suspect_over=纯必修模块超出要求（疑交错区错归）；",
                  "duplicate_module=同方案同名模块重复（碎片标签伪模块）。", ""]
        for a in suspects:
            if a["kind"] == "duplicate_module":
                lines.append(f"- {a['major']}（plan_id={a['plan_id']}）：{a['detail']}")
            else:
                lines.append(
                    f"- {a['major']}（plan_id={a['plan_id']}）模块「{a['module']}」："
                    f"要求 {a['required']:g}，子树已验证课程合计 {a['verified_sum']:g}"
                    f"（{a['n_verified']} 门已验证 / {a['n_pending']} 门 pending）—— {a['kind']}")
        lines.append("")
    checklist = out / "review_checklist.md"
    checklist.write_text("\n".join(lines), encoding="utf-8")
    report["checklist"] = str(checklist)

    out.mkdir(parents=True, exist_ok=True)
    (out / "qa_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8")
    print(json.dumps({
        "documents": report["documents"]["total"],
        "ready": report["documents"]["ready"],
        "plan_totals": report["plan_totals"],
        "vector_chunks": report["vector_chunks"],
        "golden_software": report["golden_software"],
        "credit_audit": {
            "total_mismatches": len(report.get("credit_audit", [])),
            "suspects": len([a for a in report.get("credit_audit", [])
                             if a["kind"] != "info_over"]),
        },
        "smoke": smoke,
        "checklist": str(checklist),
    }, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
