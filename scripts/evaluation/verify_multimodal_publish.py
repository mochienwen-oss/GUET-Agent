# verify_multimodal_publish.py —— 多模态产物建表/存表/查询验收
#
#   python scripts/evaluation/verify_multimodal_publish.py <markdown> [--title 标题]
#
# 在临时 SQLite 上完整走一遍：publish_in_session（逻辑表）→ extract +
# publish_curriculum（课程/模块/要求/统计/规则）→ 两个查询工具断言。
# 不触碰正式库；输出结构化摘要便于对照 OCR 基线。
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from core.config import settings
    import database.curriculum_models  # noqa: F401
    from database.db import Base, Document

    args = sys.argv[1:]
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    markdown = Path(args[0]).read_text(encoding="utf-8")
    title = args[args.index("--title") + 1] if "--title" in args else "2025级软件工程专业培养方案(主修)"

    tmp = ROOT / "run" / "multimodal" / "_verify"
    tmp.mkdir(parents=True, exist_ok=True)
    for stale in ("verify.db", "documents.active.json", "documents.availability.json"):
        (tmp / stale).unlink(missing_ok=True)
    engine = create_engine(f"sqlite:///{tmp / 'verify.db'}")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine)

    settings.active_documents_path = str(tmp / "documents.active.json")
    import database.db as database_db
    database_db.SessionLocal = factory

    session = factory()
    try:
        session.add(Document(id=1, title=title, source_type="pdf",
                             category="培养方案", status="ready"))
        session.commit()
        from documents.catalog.table_repository import publish_in_session
        published = publish_in_session(session, 1, markdown, title, "培养方案")
        from documents.curriculum.extract import extract
        from documents.catalog.document_chunks import build_chunks
        import hashlib

        version = hashlib.sha256(markdown.encode()).hexdigest()
        units = build_chunks(markdown, "培养方案", document_id=1, version_id=version)
        payload = extract(markdown, units, document_id=1, version_id=version,
                          title=title, category="培养方案")
        from documents.curriculum.publish import publish_curriculum
        publish_curriculum(session, payload)
        session.commit()
    finally:
        session.close()

    from agent.tools.curriculum import run_query_curriculum

    def query(arguments):
        return run_query_curriculum(arguments, session_factory=factory).data

    report = {
        "published_tables": published["tables"],
        "counts": payload["counts"],
        "plan": {k: payload["plan"].get(k) for k in
                 ("major_name", "admission_year", "education_level")},
        "course_lookup_000014": None,
        "course_filter_sishi": None,
        "plan_requirement_170": None,
        "summary_courses": None,
    }
    lookup = query({"operation": "course_lookup", "major": "软件工程",
                    "course_code": "000014"})
    if lookup.get("status") == "ok":
        item = lookup["items"][0]
        report["course_lookup_000014"] = {k: item.get(k) for k in
                                          ("course_code", "course_name", "credits",
                                           "semester_raw")}
    filtered = query({"operation": "course_filter", "major": "软件工程",
                      "filters": {"module_name": "四史教育"}})
    report["course_filter_sishi"] = sorted(row["course_code"] for row in filtered.get("items") or [])
    requirements = query({"operation": "module_requirements", "major": "软件工程",
                          "scope": "plan"})
    report["plan_requirement_170"] = any(row.get("amount") == "170.00"
                                         for row in requirements.get("items") or [])
    summary = query({"operation": "plan_summary", "major": "软件工程"})
    report["summary_courses"] = summary.get("courses")

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
