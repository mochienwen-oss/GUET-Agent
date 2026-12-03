# ingest_plan_tables.py —— 培养方案两板块解析 CLI（只出 markdown + stats，不写库）
#
#   python scripts/documents/ingest_plan_tables.py <pdf> [--out run/plan_sections]
#
# 只解析"十、教学进程计划表""十一、培养计划学时、学分统计表"所在页；
# 多模态就绪时只调用这些页，否则 OCR 全量后按页过滤。
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    from knowledge.ingest.plan_source import convert_plan_pdf

    args = sys.argv[1:]
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    pdf_path = Path(args[0])
    out_dir = Path(args[args.index("--out") + 1]) if "--out" in args else ROOT / "run" / "plan_sections"
    if not pdf_path.is_file():
        print(f"文件不存在：{pdf_path}", file=sys.stderr)
        return 2

    markdown, stats = convert_plan_pdf(pdf_path.read_bytes(), log=print)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (pdf_path.stem + ".md")
    target.write_text(markdown, encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=2, default=str))
    print("markdown:", target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
