# verify_multimodal_publish.py —— 多模态产物建表和存表验收
#
#   python scripts/evaluation/verify_multimodal_publish.py <markdown> [--title 标题]
#
# 在临时 SQLite 上发布逻辑表，再提取并发布课程、模块、要求、统计和规则。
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
    import knowledge.curriculum.models  # noqa: F401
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
        from knowledge.catalog.document_repository import publish_in_session
        published = publish_in_session(session, 1, markdown, title, "培养方案")
        from knowledge.curriculum.extract import extract
        from knowledge.catalog.document_chunks import build_chunks
        import hashlib

        version = hashlib.sha256(markdown.encode()).hexdigest()
        units = build_chunks(markdown, "培养方案", document_id=1, version_id=version)
        payload = extract(markdown, units, document_id=1, version_id=version,
                          title=title, category="培养方案")
        from knowledge.curriculum.publish import publish_curriculum
        published_plan = publish_curriculum(session, payload)
        session.commit()
    finally:
        session.close()

    report = {
        "published_document": published,
        "published_plan": published_plan,
        "counts": payload["counts"],
        "plan": {k: payload["plan"].get(k) for k in
                 ("major_name", "admission_year", "education_level")},
    }

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
