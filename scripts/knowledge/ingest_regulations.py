"""Clean a local regulations corpus and publish it through the normal RAG pipeline."""

from __future__ import annotations

import argparse
from collections import Counter
import json
import logging
from pathlib import Path
import sys
import unicodedata


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from core import platform_boot  # noqa: E402, F401

SUPPORTED = {".pdf", ".docx", ".md", ".txt"}
CATEGORY = "规章制度"
logger = logging.getLogger(__name__)


def source_title(path: Path) -> str:
    return unicodedata.normalize("NFKC", path.stem).strip()


def clean_file(path: Path, relative: Path, output: Path, *, publish: bool) -> dict:
    from agent.tools.search_regulations.scripts.index_ops import indexing
    from documents.catalog.document_chunks import build_chunks
    from documents.ingest import mdify, scan_ocr
    from documents.review.rulings_store import chunk_decisions, chunk_review_sha

    title = source_title(path)
    source_type = mdify.source_type_of(path.name)
    content = path.read_bytes()
    if source_type == "pdf":
        markdown, stats = scan_ocr.convert_document(
            content, rebuild_tables=True, log=logger.info)
    else:
        markdown, stats = mdify.to_markdown_report(path.name, content)
    markdown = markdown.replace("\r\n", "\n").replace("\r", "\n")
    draft = output / relative.with_suffix(f"{relative.suffix}.md")
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.write_text(markdown, encoding="utf-8", newline="\n")

    table_issues: list[dict] = []
    units = build_chunks(markdown, CATEGORY, table_issues=table_issues)
    approved = indexing._approved_index_units(markdown, units, None, auto_quality=True)
    accepted_ids = {unit["chunk_id"] for unit in approved}
    decisions = chunk_decisions()
    excluded = [unit for unit in units if unit["chunk_id"] not in accepted_ids]
    pending = [
        {"chunk_idx": unit["chunk_idx"], "source_span": unit["source_span"],
         "type": unit["block_type"],
         "reason": "；".join(unit["review_flags"]) or "结构需核对"}
        for unit in excluded
        if decisions.get(chunk_review_sha(unit), {}).get("action") != "reject"
    ]
    issues = {key: stats[key] for key in (
        "scan_pages", "failed_pages", "empty_pages", "ocr_fallback_pages",
        "layout_degraded", "page_parse_errors", "pdf_table_issues",
    ) if stats.get(key)}
    if table_issues:
        issues["table_issues"] = table_issues
    reasons = mdify.quality_reasons(markdown, pages=stats.get("pages"), stats=stats)
    if (source_type in {"md", "txt", "docx"} and "<!-- 图片 -->" not in markdown
            and any(unit["block_type"] == "table" or unit["text"].rstrip().endswith(tuple("。！？.!?"))
                    for unit in approved)):
        # A complete short rule or labeled table can be the entire editable source.
        reasons = []
    if not approved:
        reasons.append("没有通过自动校验的检索块")
    entry = {
        "source": relative.as_posix(), "title": title, "markdown": str(draft),
        "pages": stats.get("pages"), "candidate_chunks": len(units),
        "accepted_paragraphs": sum(unit["block_type"] == "paragraph" for unit in approved),
        "accepted_table_rows": sum(unit["block_type"] == "table" for unit in approved),
        "human_rejected": len(excluded) - len(pending),
        "pending_chunks": pending, "parse_issues": issues, "reasons": reasons,
    }
    if reasons:
        return {**entry, "status": "review"}
    if not publish:
        return {**entry, "status": "cleaned"}

    from database.db import Document, SessionLocal
    from documents.catalog.document_repository import save_asset

    asset_id = save_asset(path.name, content, parsed_markdown=markdown)
    task = indexing.prepare_add_document(
        title, markdown, source_type, CATEGORY, source_filename=path.name,
        asset_id=asset_id, parse_issues=issues, units=units, auto_quality=True)
    task()
    with SessionLocal() as db:
        document = db.query(Document).filter_by(title=title, status="ready").one()
        entry.update(document_id=document.id, indexed_chunks=document.chunk_count)
    return {**entry, "status": "published_with_review" if pending or issues else "published"}


def main() -> int:
    parser = argparse.ArgumentParser(description="自动清洗、切分并批量入库本地规章文件")
    parser.add_argument("source", type=Path, help="PDF / DOCX / Markdown / TXT 文件或目录")
    parser.add_argument("--output", type=Path, default=ROOT / "run" / "regulations-ingest",
                        help="清洗稿和待审清单的存放目录")
    parser.add_argument("--publish", action="store_true", help="发布到当前配置的知识库")
    args = parser.parse_args()

    root, output = args.source.resolve(), args.output.resolve()
    if not root.exists() or root == output:
        parser.error("请指定存在的原件路径，并把输出设为另一个目录")
    if root.is_dir() and output in root.parents:
        parser.error("请把输出设到原件的上级目录以外")
    if root.is_dir():
        files = sorted(path for path in root.rglob("*")
                       if path.is_file() and path.suffix.lower() in SUPPORTED
                       and output not in path.resolve().parents)
        base = root
    else:
        files = [root] if root.suffix.lower() in SUPPORTED else []
        base = root.parent
    if not files:
        parser.error("没有找到支持的文件")

    logging.basicConfig(format="%(levelname)s %(message)s", level=logging.INFO)
    output.mkdir(parents=True, exist_ok=True)
    report_path = output / "ingest-report.json"
    entries: list[dict] = []
    titles = Counter(source_title(path) for path in files)
    for path in files:
        relative = path.relative_to(base)
        try:
            if titles[source_title(path)] > 1:
                result = {"source": relative.as_posix(), "status": "review",
                          "reasons": ["多个文件标题相同，请区分文件名后再入库"]}
            else:
                result = clean_file(path, relative, output, publish=args.publish)
        except Exception as exc:
            logger.exception("处理失败 %s", relative)
            result = {"source": relative.as_posix(), "status": "failed", "error": str(exc)}
        entries.append(result)
        report_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        print(f"{result['status']}  {relative}", flush=True)
    print(f"结果清单 {report_path}")
    return 1 if any(entry["status"] == "failed" for entry in entries) else 0


if __name__ == "__main__":
    sys.exit(main())
