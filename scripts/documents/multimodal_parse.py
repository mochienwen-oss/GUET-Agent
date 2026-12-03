# multimodal_parse.py —— 多模态页面解析 CLI（填完模型名后自测用）
#
#   python scripts/documents/multimodal_parse.py --status
#   python scripts/documents/multimodal_parse.py <pdf> [--pages 10-12] [--out run/multimodal]
#
# 输出 markdown 与 stats（stats 与 convert_document 同形，另含 model/耗时/逐页错误）。
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    from knowledge.ingest import multimodal_client
    from knowledge.ingest.structured_tables import document_to_markdown

    args = sys.argv[1:]
    if not args or args[0] in {"--status", "-s"}:
        print(json.dumps(multimodal_client.status(), ensure_ascii=False, indent=2))
        return 0

    pdf_path = Path(args[0])
    out_dir = Path(args[args.index("--out") + 1]) if "--out" in args else ROOT / "run" / "multimodal"
    if not pdf_path.is_file():
        print(f"文件不存在：{pdf_path}", file=sys.stderr)
        return 2

    info = multimodal_client.status()
    if not info.get("ready"):
        print(json.dumps(info, ensure_ascii=False, indent=2), file=sys.stderr)
        print("配置未就绪：先填写 deploy/multimodal.json 的 model 并置 enabled=true", file=sys.stderr)
        return 3

    if "--pages" in args:
        raw = args[args.index("--pages") + 1]
        first, last = (int(x) for x in raw.split("-", 1))
        document = multimodal_client.document_for_pdf(pdf_path.read_bytes(),
                                                      page_range=(first, last),
                                                      log=print)
        errors = document.pop("_errors", {})
        markdown = document_to_markdown(document, require_sequence=False)
        stats = {
            "mode": "diagnostic",
            "pages": [page["page"] for page in document["pages"]],
            "kinds": {page["page"]: page["kind"] for page in document["pages"]},
            "tables": {page["page"]: sum(1 for b in page["blocks"] if b["type"] == "table")
                       for page in document["pages"]},
            "blocks": {page["page"]: len(page["blocks"]) for page in document["pages"]},
            "page_errors": errors,
            "markdown_chars": len(markdown),
        }
    else:
        markdown, stats = multimodal_client.convert_pdf(pdf_path.read_bytes())

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (pdf_path.stem + (".partial" if "--pages" in args else "") + ".md")
    target.write_text(markdown, encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print("markdown:", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
