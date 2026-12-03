# curriculum_extract_sample.py —— Phase 1 样本抽取与校验（隔离 PostgreSQL 库）
#
# 用法：
#   python -X utf8 scripts/diagnostics/curriculum_extract_sample.py \
#       --test-database guet_curriculum_test --recreate
#
# 安全边界（方案 §13.2）：
#   * 只在**独立测试库**建表（默认 guet_curriculum_test），不碰 guet_chat_v2；
#   * 不写正式知识库、不重建向量索引、不调用 LLM；
#   * 只读两份培养方案 PDF。
import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

DEFAULT_PDFS = [
    ("2025级软件工程专业培养方案(主修).pdf", 1),
    ("2025级计算机科学与技术专业培养方案(主修).pdf", 2),
]


def _project_database_url() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("缺少 DATABASE_URL")


def _parts(url: str):
    match = re.match(r"postgresql(?:\+psycopg)?://([^:]+):([^@]+)@([^:]+):(\d+)/(.+)", url)
    if not match:
        raise SystemExit(f"无法解析数据库连接串：{url}")
    user, password, host, port, database = match.groups()
    return user, unquote(password), host, port, database.split("?")[0]


def _ensure_test_database(name: str, recreate: bool) -> str:
    import psycopg
    user, password, host, port, _ = _parts(_project_database_url())
    conn = psycopg.connect(host=host, port=port, user=user, password=password,
                           dbname="postgres", autocommit=True, connect_timeout=10)
    try:
        with conn.cursor() as cur:
            cur.execute("select 1 from pg_database where datname=%s", (name,))
            exists = cur.fetchone() is not None
            if exists and recreate:
                cur.execute("select pg_terminate_backend(pid) from pg_stat_activity "
                            "where datname=%s and pid <> pg_backend_pid()", (name,))
                cur.execute(f'DROP DATABASE "{name}"')
                exists = False
            if not exists:
                cur.execute(f'CREATE DATABASE "{name}"')
                print(f"[db] created {name}")
            else:
                print(f"[db] reuse {name}（加 --recreate 可重建）")
    finally:
        conn.close()
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"


def _slug(filename: str) -> str:
    return re.sub(r"[（）()\s]+", "_", Path(filename).stem)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test-database", default="guet_curriculum_test")
    parser.add_argument("--recreate", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "run" / "curriculum_phase1"))
    parser.add_argument("--pdf", action="append", default=None,
                        help="可重复；默认两份培养方案")
    args = parser.parse_args()

    test_url = _ensure_test_database(args.test_database, args.recreate)
    # ★ 必须在导入 core.config / database.db 之前设置：引擎在导入期创建
    os.environ["DATABASE_URL"] = test_url

    import knowledge.curriculum.models  # noqa: F401  (注册模型)
    from database.db import Base, SessionLocal, engine
    Base.metadata.create_all(bind=engine)

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    _dump_ddl(out_root / "curriculum_schema.sql")

    from knowledge.ingest import scan_ocr
    from knowledge.catalog.document_chunks import build_chunks
    from knowledge.curriculum.extract import extract
    from knowledge.curriculum.publish import publish_curriculum
    from knowledge.curriculum.validate import validate

    targets = []
    if args.pdf:
        for item in args.pdf:
            path = Path(item)
            targets.append((path, len(targets) + 1))
    else:
        for name, document_id in DEFAULT_PDFS:
            targets.append((ROOT / "guet数据文件" / "培养方案" / name, document_id))

    summary = {"database": args.test_database, "documents": []}

    for pdf, document_id in targets:
        slug = _slug(pdf.name)
        print(f"\n=== {pdf.name} (document_id={document_id}) ===")
        markdown, stats = scan_ocr.convert_document(
            pdf.read_bytes(), rebuild_tables=True, log=lambda *a: None)
        version_id = hashlib.sha256(markdown.encode()).hexdigest()
        units = build_chunks(markdown, "培养方案", document_id=document_id,
                             version_id=version_id)
        payload = extract(markdown, units, document_id=document_id,
                          version_id=version_id, title=pdf.stem, category="培养方案")
        if payload is None:
            print("  跳过：标题不是「YYYY级X专业培养方案」")
            continue

        report = validate(payload, pdf)

        session = SessionLocal()
        try:
            written = publish_curriculum(session, payload)
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

        # 回查：验证写进库的事实（不是验证内存里的 payload）
        from knowledge.curriculum.models import (
            CurriculumPlan, CurriculumStatistic, ModuleRequirement, PlanCourse,
        )
        db_check = {}
        session = SessionLocal()
        try:
            plan = (session.query(CurriculumPlan)
                    .filter_by(document_id=document_id, version_id=version_id).one())
            db_check["plan_id"] = plan.id
            db_check["identity"] = {
                "major_name": plan.major_name,
                "admission_year": plan.admission_year,
                "education_level": plan.education_level,
            }
            db_check["courses"] = session.query(PlanCourse).filter_by(plan_id=plan.id).count()
            samples = {}
            for code in ("000014", "000052", "000040", "000095", "030095"):
                rows = (session.query(PlanCourse)
                        .filter_by(plan_id=plan.id, course_code=code).all())
                if rows:
                    samples[code] = [{
                        "name": r.course_name, "credits": str(r.credits),
                        "credits_state": r.credits_state,
                        "semester_raw": r.semester_raw,
                        "nature": r.course_nature, "required": r.is_required,
                        "module_id": r.module_id, "page": r.source_page,
                    } for r in rows]
            db_check["samples"] = samples
            db_check["requirement_none"] = (session.query(ModuleRequirement)
                                            .filter_by(plan_id=plan.id,
                                                       value_state="none").count())
            totals = [str(row.reported_credits) for row in
                      session.query(CurriculumStatistic).filter_by(plan_id=plan.id)
                      if row.reported_credits is not None]
            db_check["statistics_credit_values"] = sorted(set(totals))
        finally:
            session.close()

        doc_dir = out_root / slug
        doc_dir.mkdir(parents=True, exist_ok=True)
        (doc_dir / "payload.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8")
        (doc_dir / "validation.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8")
        (doc_dir / "sample_structured.json").write_text(
            json.dumps(_sample(payload), ensure_ascii=False, indent=2, default=str),
            encoding="utf-8")

        entry = {
            "pdf": pdf.name,
            "document_id": document_id,
            "version_id": version_id,
            "pages": stats.get("pages"),
            "chunks": len(units),
            "written": written,
            "db_check": db_check,
            "validation": report,
        }
        summary["documents"].append(entry)
        print(f"  fragments={len(payload['fragments'])} courses={len(payload['courses'])} "
              f"modules={len(payload['modules'])} requirements={len(payload['requirements'])} "
              f"stats={len(payload['statistics'])} rules={len(payload['rules'])}")
        print(f"  passed={report['passed']} "
              f"code_missing={len(report['source_consistency']['code_missing'])} "
              f"credits_missing={len(report['source_consistency']['credits_missing'])} "
              f"page_mismatch={len(report['source_consistency']['page_mismatch'])}")

    (out_root / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    _write_markdown(summary, out_root / "summary.md")
    print(f"\n[done] {out_root / 'summary.md'}")


def _dump_ddl(path: Path):
    """导出 7 张业务表在 PostgreSQL 方言下的 DDL（隔离库建表同源）。"""
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateIndex, CreateTable
    from knowledge.curriculum.models import (
        CourseTerm, CurriculumModule, CurriculumPlan, CurriculumRule,
        CurriculumStatistic, ModuleRequirement, PlanCourse,
    )
    dialect = postgresql.dialect()
    tables = [CurriculumPlan.__table__, CurriculumModule.__table__,
              PlanCourse.__table__, CourseTerm.__table__,
              ModuleRequirement.__table__, CurriculumStatistic.__table__,
              CurriculumRule.__table__]
    blocks = ["-- 培养方案业务层 DDL（Phase 1，PostgreSQL）\n"
              "-- 生成方式：SQLAlchemy CreateTable(postgresql.dialect())\n"]
    for table in tables:
        blocks.append(str(CreateTable(table).compile(dialect=dialect)).strip() + ";")
        for index in sorted(table.indexes, key=lambda item: item.name):
            blocks.append(str(CreateIndex(index).compile(dialect=dialect)).strip() + ";")
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


def _sample(payload):
    """人工核对样本：关键课程 + 全部模块 + 全部要求 + 统计摘要 + 规则原文。"""
    key_codes = {"000014", "000052", "000040", "000061", "000062", "000063",
                 "030095", "030087", "030098", "0300264X0"}
    courses = [c for c in payload["courses"] if c["course_code"] in key_codes]
    statistics = sorted(payload["statistics"],
                        key=lambda s: -(s.get("reported_credits") or 0))[:6]
    return {
        "plan": payload["plan"],
        "modules": payload["modules"],
        "key_courses": courses,
        "requirements": payload["requirements"],
        "statistics_top": statistics,
        "rules": payload["rules"],
        "fragment_evidence": payload["fragments"],
        "counts": payload["counts"],
    }


def _write_markdown(summary, path: Path):
    lines = ["# Phase 1 样本抽取校验报告", "",
             f"- 隔离数据库：`{summary['database']}`", ""]
    for doc in summary["documents"]:
        report = doc["validation"]
        cons = report["source_consistency"]
        written = doc["written"]
        lines += [
            f"## {doc['pdf']}",
            "",
            f"- 文档 ID `{doc['document_id']}` · 版本 `{doc['version_id'][:12]}…` · "
            f"{doc['pages']} 页 · {doc['chunks']} 块",
            f"- 写入：logical plan `{written['plan_id']}`，课程 {written['courses']}，"
            f"模块 {written['modules']}，要求 {written['requirements']}，"
            f"统计 {written['statistics']}，规则 {written['rules']}",
            f"- 片段延续：{sum(1 for f in report['business']['fragments'] if f['continuation'] == 'confirmed')} 确认 / "
            f"{sum(1 for f in report['business']['fragments'] if f['continuation'] == 'unconfirmed')} 未确认 / "
            f"{sum(1 for f in report['business']['fragments'] if f['continuation'] == 'start')} 起始",
            f"- 跨页归属：有依据 {report['business']['counts']['inherited_verified']} 门 / "
            f"证据不足留空 {report['business']['counts']['inherited_pending']} 门；"
            f"仍未归属 {report['business']['counts']['unresolved_module_courses']} 门",
            f"- 课程可信度：verified {report['business']['counts']['verified_courses']} / "
            f"pending {report['business']['counts']['pending_courses']}",
            f"- 要求作用范围：{report['business']['requirement_scopes']}",
            f"- 模块层级深度分布：{report['business']['module_depth']}；"
            f"表级要求（无模块归属）：{report['business']['requirement_without_module']} 条",
            f"- 校验：**{'通过' if report['passed'] else '未通过'}**；"
            f"代码缺失 {len(cons['code_missing'])} / 学分缺失 {len(cons['credits_missing'])} / "
            f"页码不一致 {len(cons['page_mismatch'])} / 名称仅前缀匹配 {cons['name_prefix_only']}",
            f"- 结构错误：{report['structural']['errors'] or '无'}；"
            f"警告 {report['structural']['warning_count']} 条"
            f"（{report['structural']['warnings'][:3]}）",
            "",
            "| 片段 | 页 | 行数 | 延续 |",
            "|---|---|---|---|",
        ]
        for fragment in report["business"]["fragments"]:
            lines.append(f"| `{fragment['table_id'][:8]}` | {fragment['page']} | "
                         f"{fragment['rows']} | {fragment['continuation']} |")
        lines += ["", "| 抽样课程 | 名称 | 学分 | 学期 | 性质/必修 | 模块 | 页 |",
                  "|---|---|---|---|---|---|---|"]
        for code, rows in (doc["db_check"].get("samples") or {}).items():
            for row in rows:
                lines.append(f"| {code} | {row['name'][:18]} | {row['credits']} "
                             f"({row['credits_state']}) | {row['semester_raw']} | "
                             f"{row['nature']}/{row['required']} | "
                             f"{'已归属' if row['module_id'] else '未确认'} | {row['page']} |")
        lines += ["",
                  f"要求学分状态分布：{report['business']['requirement_value_states']}；"
                  f"其中 `要求学分:无` {doc['db_check']['requirement_none']} 条",
                  f"官方统计学分值：{doc['db_check']['statistics_credit_values']}；"
                  f"0 学分课程 {len(report['business']['zero_credit_courses'])} 门，"
                  f"空学分 {len(report['business']['null_credit_courses'])} 门",
                  ""]
    path.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
