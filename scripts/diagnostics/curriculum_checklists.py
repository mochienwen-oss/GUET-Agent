# curriculum_checklists.py —— 生成两份待核对清单（Phase 1 遗留问题处理）
#
# 数据来源：run/curriculum_phase1/<doc>/payload.json（与隔离库同一份投影结果）
# 输出：
#   cross_page_attribution_checklist.md / .json   跨页课程归属清单
#   requirement_scope_checklist.md / .json        要求作用范围清单
#
# 每条记录都给出：当前推断、原始证据、未确定原因——供人工逐条核对，
# 不把 pending 记录当作已完成结构化。
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "run" / "curriculum_phase1"


def _load():
    docs = []
    for payload_path in sorted(BASE.glob("*/payload.json")):
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
        docs.append(payload)
    return docs


def _fragment_index(payload):
    return {item["table_id"]: item for item in payload.get("fragments") or []}


def build_cross_page(docs):
    rows = []
    for payload in docs:
        plan = payload["plan"]
        fragments = _fragment_index(payload)
        for course in payload["courses"]:
            source = course.get("verification_source") or "none"
            if source not in {"category_match", "continued_merged_cell"} and not course.get("review_reason"):
                continue
            fragment = fragments.get(course["table_id"], {})
            rows.append({
                "document_id": plan["document_id"],
                "major": plan["major_name"],
                "page": course["source_page"],
                "table_id": course["table_id"],
                "row_id": course["row_id"],
                "course_code": course["course_code"],
                "course_name": course["course_name"],
                "inference": " / ".join(course["module_path"]) or "（当前未归属）",
                "conclusion": course["review_status"],
                "verification_source": source,
                "evidence": {
                    "module_cell": (course.get("raw_cells") or {}).get("module"),
                    "course_category": (course.get("raw_cells") or {}).get("course_category"),
                    "fragment_continuation": fragment.get("continuation"),
                    "continuation_evidence": fragment.get("evidence"),
                },
                "reason": course.get("review_reason"),
            })
    return rows


def build_requirements(docs):
    rows = []
    for payload in docs:
        plan = payload["plan"]
        fragments = _fragment_index(payload)
        for requirement in payload["requirements"]:
            rows.append({
                "document_id": plan["document_id"],
                "major": plan["major_name"],
                "page": requirement["source_page"],
                "table_id": requirement["table_id"],
                "note_id": requirement["note_id"],
                "type": requirement["requirement_type"],
                "scope": requirement["scope"],
                "value_state": requirement["value_state"],
                "amount": None if requirement["amount"] is None else str(requirement["amount"]),
                "inference": " / ".join(requirement["module_path"]) or "（未定位到模块）",
                "conclusion": requirement["review_status"],
                "raw_text": requirement["raw_text"],
                "reason": requirement.get("review_reason"),
                "fragment_continuation": fragments.get(requirement["table_id"], {}).get("continuation"),
            })
    return rows


def _md_cross(rows):
    lines = ["# 跨页/续页课程归属 · 待核对清单", "",
             f"共 {len(rows)} 条与跨页/续页归属有关的课程（含 1 条「片段延续未确认」）；"
             f"其中 verified {sum(1 for r in rows if r['conclusion'] == 'verified')} 条、"
             f"pending {sum(1 for r in rows if r['conclusion'] != 'verified')} 条。", "",
             "> verified 的含义：**原文显式证据**（课程类别与模块同名）或"
             "**结构性证据**（上一片段模块块延续到页末）。pending 表示原文不足以确定，"
             "库中该课程的 `module_id` 为空，不参与正式查询。", ""]
    for row in rows:
        lines += [
            f"### {row['major']} · 第 {row['page']} 页 · {row['course_code']} {row['course_name']}",
            "",
            f"- 当前推断：{row['inference']}",
            f"- 结论：**{row['conclusion']}**（依据：{row['verification_source']}）",
            f"- 原始证据：模块单元格=`{row['evidence']['module_cell'] or '空'}`；"
            f"课程类别=`{row['evidence']['course_category'] or '空'}`；"
            f"片段延续=`{row['evidence']['fragment_continuation']}`；"
            f"同一行锚点 `table={row['table_id'][:8]} / row={row['row_id'][:8] if row['row_id'] else '—'}`",
            (f"- 判定依据：{row['reason']}" if row["conclusion"] == "verified"
             else f"- 未确定原因：{row['reason'] or '—'}"),
            "",
        ]
    return "\n".join(lines)


def _md_requirements(rows):
    counts = Counter((row["scope"], row["conclusion"]) for row in rows)
    lines = ["# 要求作用范围 · 待核对清单", "",
             f"共 {len(rows)} 条要求记录（含同一条原文里的学分要求与子模块数量）。", "",
             "| 作用范围 | verified | pending |", "|---|---|---|"]
    for scope in ("plan", "table", "module", "unknown"):
        lines.append(f"| {scope} | {counts.get((scope, 'verified'), 0)} | "
                     f"{counts.get((scope, 'pending'), 0)} |")
    lines += ["",
              "> `unknown` 不是解析失败：这些「要求学分」在原始表格里位于模块块之外，"
              "数值也不等于所在片段的课程学分合计，原文本身没有给出适用范围。"
              "`module_id` 为空，正式查询不返回，查询结果会标记不完整。", ""]
    for row in rows:
        if row["scope"] in ("plan", "module") and row["conclusion"] == "verified":
            continue          # 已确定的只统计，清单聚焦待核对项
        lines += [
            f"### {row['major']} · 第 {row['page']} 页 · {row['type']} = "
            f"{row['amount'] if row['amount'] is not None else row['value_state']}",
            "",
            f"- 当前推断：scope=`{row['scope']}`，{row['inference']}",
            f"- 结论：**{row['conclusion']}**",
            f"- 原文：{row['raw_text'].replace(chr(10), ' / ')[:160]}",
            f"- 来源锚点：`table={row['table_id'][:8] if row['table_id'] else '—'} / "
            f"note={row['note_id'][:8] if row['note_id'] else '—'}`",
            f"- 未确定原因：{row['reason'] or '—'}",
            "",
        ]
    return "\n".join(lines)


def main():
    docs = _load()
    if not docs:
        raise SystemExit("没有 payload.json，先运行 curriculum_extract_sample.py")
    cross = build_cross_page(docs)
    requirements = build_requirements(docs)

    (BASE / "cross_page_attribution_checklist.json").write_text(
        json.dumps(cross, ensure_ascii=False, indent=2), encoding="utf-8")
    (BASE / "cross_page_attribution_checklist.md").write_text(
        _md_cross(cross), encoding="utf-8")
    (BASE / "requirement_scope_checklist.json").write_text(
        json.dumps(requirements, ensure_ascii=False, indent=2), encoding="utf-8")
    (BASE / "requirement_scope_checklist.md").write_text(
        _md_requirements(requirements), encoding="utf-8")

    print(f"跨页清单 {len(cross)} 条（verified "
          f"{sum(1 for r in cross if r['conclusion'] == 'verified')} / pending "
          f"{sum(1 for r in cross if r['conclusion'] != 'verified')}）")
    print(f"要求清单 {len(requirements)} 条，作用范围 {dict(Counter(r['scope'] for r in requirements))}")
    print(f"输出目录：{BASE}")


if __name__ == "__main__":
    main()
