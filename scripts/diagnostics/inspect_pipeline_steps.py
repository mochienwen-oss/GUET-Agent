# inspect_pipeline_steps.py —— 单篇 PDF 分步检查：解析 → 分块 → 正文版本发布 → 原文定位
#
# 每一步产物落盘到 run/pipeline_inspect/<slug>/，可用 --step 单步跑：
#   --step parse    PDF → Markdown（含页级标记与表格），产物 markdown.md / parse_stats.json
#   --step chunk    Markdown → 块（build_chunks），产物 chunks.jsonl / chunk_summary.json
#   --step publish  登记正文版本（隔离 SQLite；不触碰正式库），产物 documents.sqlite / publish_report.json
#   --step verify   核对正文块的原文偏移，产物 verify_report.json
#
# 数据库隔离：SQLite 文件位于产物目录，SessionLocal / availability / catalog 全部指向该目录；
# 正式 PostgreSQL / 正式向量库 / 正式词表不参与。
import argparse
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def parse_args():
    p = argparse.ArgumentParser(description="单篇 PDF 分步检查")
    p.add_argument("--pdf", default=str(ROOT / "guet数据文件" / "培养方案" /
                                        "2025级软件工程专业培养方案(主修).pdf"))
    p.add_argument("--step", default="all",
                   choices=["parse", "chunk", "publish", "verify", "all"])
    p.add_argument("--category", default="培养方案")
    p.add_argument("--document-id", type=int, default=1)
    return p.parse_args()


def out_dir(pdf: Path) -> Path:
    slug = re.sub(r"[^\w\u4e00-\u9fa5]+", "_", pdf.stem)[:40]
    d = ROOT / "run" / "pipeline_inspect" / slug
    d.mkdir(parents=True, exist_ok=True)
    return d


def step_parse(pdf: Path, d: Path):
    from documents.ingest import mdify, scan_ocr
    if pdf.suffix.lower() == ".pdf":
        # 纯扫描件走同一入口（保留 OCR 状态）；文字层 PDF 自动逐页判定
        markdown, stats = scan_ocr.convert_document(
            pdf.read_bytes(), rebuild_tables=True,
            engine=None, log=lambda *a: None)
    else:
        markdown, stats = mdify.to_markdown_report(pdf.name, pdf.read_bytes())
    (d / "markdown.md").write_text(markdown, encoding="utf-8")
    tp, sp = stats.get("text_pages"), stats.get("scan_pages")
    report = {
        "pdf": str(pdf), "pages": stats.get("pages"),
        "text_pages": tp if isinstance(tp, int) else len(tp or []),
        "scan_pages": sp if isinstance(sp, int) else len(sp or []),
        "failed_pages": stats.get("failed_pages") or [],
        "empty_pages": stats.get("empty_pages") or [],
        "layout_degraded": stats.get("layout_degraded"),
        "ocr_elapsed_ms": stats.get("ocr_elapsed_ms"),
        "markdown_chars": len(markdown),
        "table_count": markdown.count("<table>"),
        "page_markers": len(re.findall(r"<!-- page \d+", markdown)),
        "unverified_cells": markdown.count('data-unverified="1"'),
        "unrecognized_cells": markdown.count('data-unrecognized="1"'),
        "verified_cells": markdown.count('data-verified='),
        "headings": re.findall(r"^#{1,3} .+$", markdown, re.M)[:12],
    }
    (d / "parse_stats.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    print(f"[parse] 页={report['pages']} 文字页={report['text_pages']} 扫描页={report['scan_pages']} "
          f"失败页={report['failed_pages'] or '无'} 表格={report['table_count']} "
          f"字符={report['markdown_chars']}")
    print(f"[parse] 标记：页标记 {report['page_markers']} / 待核验格 {report['unverified_cells']} "
          f"/ 未识别格 {report['unrecognized_cells']} / 已核对 {report['verified_cells']}")
    print(f"[parse] 产物：{(d / 'markdown.md').relative_to(ROOT)}  {(d / 'parse_stats.json').relative_to(ROOT)}")
    return markdown


def step_chunk(markdown: str, d: Path, category: str, document_id: int):
    from documents.catalog.document_chunks import build_chunks
    units = build_chunks(markdown, category, document_id=document_id)
    with (d / "chunks.jsonl").open("w", encoding="utf-8") as handle:
        for unit in units:
            handle.write(json.dumps(unit, ensure_ascii=False) + "\n")
    summary = {"chunks": len(units), "characters": sum(len(unit["text"]) for unit in units)}
    (d / "chunk_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    print(f"[chunk] 正文块={summary['chunks']}")
    return units, summary


def _isolate(d: Path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from database.db import Base
    import database.db as database_db
    from documents.catalog import document_repository as repo
    from documents.catalog import document_availability as availability
    from core.config import settings

    engine = create_engine(f"sqlite:///{d / 'documents.sqlite'}", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    repo.SessionLocalBond = factory
    database_db.SessionLocal = factory
    availability.require_ready = lambda revision=None: "rev-inspect"
    catalog = d / "documents.active.json"
    if not catalog.exists():
        catalog.write_text(json.dumps({"documents": []}, ensure_ascii=False), encoding="utf-8")
    settings.active_documents_path = str(catalog)
    return engine, factory


def step_publish(markdown: str, d: Path, pdf: Path, category: str, document_id: int):
    from database.db import Document
    from documents.catalog import document_repository as repo
    engine, factory = _isolate(d)
    try:
        with factory() as db:
            if not db.get(Document, document_id):
                db.add(Document(id=document_id, title=pdf.stem.replace("_", " "),
                                content=markdown, category=category))
                db.commit()
        with factory() as db:
            result = repo.publish_in_session(db, document_id, markdown,
                                             pdf.stem.replace("_", " "), category)
            db.commit()
        with factory() as db:
            from database.db import DocumentVersion
            counts = {"document_versions": db.query(DocumentVersion).count()}
            version = db.query(DocumentVersion).first()
            version_info = {"version_id": version.version_id,
                            "source_available": version.source_available,
                            "status": version.status}
        report = {"published": result, "db_counts": counts, "version": version_info,
                  "db_file": str((d / "documents.sqlite").relative_to(ROOT))}
        (d / "publish_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                               encoding="utf-8")
        print(f"[publish] published={result.get('published')} version={version_info['version_id'][:12]}… "
              f"versions={counts['document_versions']}")
        print(f"[publish] 产物：{report['db_file']}  {(d / 'publish_report.json').relative_to(ROOT)}")
    finally:
        engine.dispose()


def step_verify(markdown, d: Path, units):
    for unit in units:
        start, end = unit["source_span"]
        if unit["block_type"] != "paragraph" or markdown[start:end] != unit["raw_text"]:
            raise ValueError("正文块未能定位到原文")
    report = {"checked_paragraphs": len(units)}
    (d / "verify_report.json").write_text(json.dumps(report), encoding="utf-8")
    print(f"[verify] 已核对 {len(units)} 个正文块")


def main():
    args = parse_args()
    pdf = Path(args.pdf)
    if not pdf.is_file():
        raise SystemExit(f"PDF 不存在：{pdf}")
    d = out_dir(pdf)
    print(f"== 文件：{pdf.name} ==\n== 产物目录：{d.relative_to(ROOT)} ==\n")
    need_parse = args.step in ("parse", "chunk", "publish", "all")
    markdown = step_parse(pdf, d) if need_parse else (d / "markdown.md").read_text(encoding="utf-8")
    units = None
    if args.step in ("chunk", "publish", "verify", "all"):
        units, _summary = step_chunk(markdown, d, args.category, args.document_id)
    if args.step in ("publish", "verify", "all"):
        step_publish(markdown, d, pdf, args.category, args.document_id)
    if args.step in ("verify", "all"):
        step_verify(markdown, d, units)


if __name__ == "__main__":
    main()
