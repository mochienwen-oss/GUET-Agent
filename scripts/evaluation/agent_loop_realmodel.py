# agent_loop_realmodel.py —— 真实模型环测试驱动（第一项验证）
#
# 目标：约 26 条代表性学生问题逐条走完整 Agent 循环（真实 LLM：dashscope
# deepseek-v4.1-flash，temperature=0），观测完整工具调用轨迹。重点覆盖：
# 混合查询、培养方案歧义、pending 规则、普通问候。
#
# 环境：DATABASE_URL 指向隔离库 guet_curriculum_test（双方案结构化数据 +
# 规则索引 2 点），主语料为空（与当前试点部署状态一致）。
#
# 输出：run/realmodel_loop/<ts>/results.jsonl（逐题轨迹 + 工具信封）
#       run/realmodel_loop/<ts>/summary.md（分类统计 + 关键行为）
import copy
import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
TEST_DB = "guet_curriculum_test"

QUESTIONS = [
    # ---- 普通问候 / 闲聊（期望：不调用工具，直接回答）----
    ("greet", "你好，在吗？"),
    ("greet", "谢谢你啦"),
    ("greet", "你能帮我做什么？"),
    ("greet", "今天天气怎么样？"),
    # ---- CET-4 规则（软工规则 verified；期望：search_regulations → 规则块）----
    ("rule-verified", "英语四级通过之后，大学英语还要怎么修？"),
    ("rule-verified", "我已经通过了CET-4，后面的英语课程怎么处理？"),
    ("rule-verified", "大学英语四级成绩认定规则是什么？"),
    # ---- CET-4 规则点名计科（计科规则 pending；观察跨方案归属与 pending 表达）----
    ("rule-pending", "计算机科学与技术专业，四级没过的话英语要怎么修？"),
    ("rule-pending", "2025级计算机科学与技术专业的培养方案对四级有什么要求？"),
    ("rule-pending", "计科的培养方案里大学英语的修读说明是什么？"),
    ("rule-pending", "四级425分算通过吗？成绩有效期多久？"),
    # ---- 混合查询（结构化事实 + 规则/文本）----
    ("mixed", "软件工程专业大学英语4是几个学分？"),
    ("mixed", "课程代码000014是什么课？多少学分？"),
    ("mixed", "软件工程专业的四史教育模块有哪些课程？"),
    ("mixed", "四史教育模块要求修多少学分？"),
    ("mixed", "软件工程专业要修满多少学分才能毕业？"),
    # ---- 培养方案歧义（needs_scope / ambiguous / not_found）----
    ("plan-ambiguity", "培养方案里毕业要修多少学分？"),
    ("plan-ambiguity", "2025级的培养方案概要是什么？"),
    ("plan-ambiguity", "会计学专业的培养方案里高等数学是多少学分？"),
    ("plan-ambiguity", "帮我看看2025级软件工程培养方案的概况。"),
    # ---- pending 课程 ----
    ("pending-course", "课程代码001029是什么课？算几学分？"),
    ("pending-course", "软件工程专业课程030095在第几学期？"),
    # ---- 普通 RAG（主语料为空；期望诚实表达"未找到"）----
    ("rag-empty", "学校转专业的规定是什么？"),
    ("rag-empty", "学业预警是怎么处理的？"),
    ("rag-empty", "图书馆借书超期了会怎么样？"),
    ("rag-empty", "培养方案什么时候可以换专业？"),
]


def _isolated_url() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().rsplit("/", 1)[0] + "/" + TEST_DB
    raise RuntimeError("DATABASE_URL 未配置")


def main() -> int:
    os.environ["DATABASE_URL"] = _isolated_url()
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)

    out_dir = ROOT / "run" / "realmodel_loop" / time.strftime("%Y%m%d_%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "results.jsonl"
    print("输出目录:", out_dir, flush=True)

    # ---- 工具信封记录：包装 registry.call（graph 每次运行时属性查找，包装生效）----
    from agent.orchestration.tools import catalog as registry_mod

    real_call = registry_mod.call
    recorded: list = []

    def recording_call(name, args=None, **kwargs):
        envelope = real_call(name, args, **kwargs)
        recorded.append({"name": name, "args": copy.deepcopy(args),
                         "envelope": copy.deepcopy(envelope)})
        return envelope

    registry_mod.call = recording_call

    from agent.orchestration.graph import _execute

    rows = []
    for index, (category, question) in enumerate(QUESTIONS, 1):
        recorded.clear()
        started = time.monotonic()
        entry = {"index": index, "category": category, "question": question}
        print(f"\n[{index}/{len(QUESTIONS)}] ({category}) {question}", flush=True)
        try:
            result = _execute({"question": question, "history": []})
            entry.update({
                "final_answer": result.get("final_answer"),
                "calls": result.get("calls"),
                "terminal": result.get("terminal", False),
                "paused": result.get("paused", False),
                "contexts": [{"title": c.get("title"),
                              "block_type": c.get("block_type"),
                              "citation_id": c.get("citation_id")}
                             for c in (result.get("contexts") or [])],
                "tool_envelopes": list(recorded),
            })
            answer = (result.get("final_answer") or "").replace("\n", " ")[:120]
            print(f"  -> {len(result.get('calls') or [])} 次工具调用, "
                  f"terminal={result.get('terminal', False)}", flush=True)
            print(f"  答: {answer}", flush=True)
        except Exception as exc:  # noqa: BLE001 —— 单题失败不中断整批
            entry.update({"error": f"{type(exc).__name__}: {exc}",
                          "traceback": traceback.format_exc()[-1500:],
                          "tool_envelopes": list(recorded)})
            print(f"  !! 失败: {type(exc).__name__}: {exc}", flush=True)
        entry["elapsed_s"] = round(time.monotonic() - started, 1)
        rows.append(entry)
        with jsonl_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")

    registry_mod.call = real_call

    # ---- 汇总 ----
    ok_rows = [row for row in rows if "error" not in row]
    summary = ["# 真实模型环测试汇总", "",
               f"- 题数：{len(rows)}（成功 {len(ok_rows)} / 失败 {len(rows) - len(ok_rows)}）",
               "- 模型：见 deploy/llm-api.json deepseek.model（temperature=0）",
               f"- 环境：隔离库 {TEST_DB}，主语料为空", "",
               "| # | 类别 | 问题 | 工具调用 | terminal | 回答摘录 |", "|---|---|---|---|---|---|"]
    for row in rows:
        calls = "、".join(f"{c['name']}({c.get('status','?')})" for c in (row.get("calls") or [])) or "—"
        answer = (row.get("final_answer") or row.get("error") or "").replace("\n", " ")[:80].replace("|", "\\|")
        summary.append(f"| {row['index']} | {row['category']} | {row['question']} | {calls} "
                       f"| {row.get('terminal', '-')} | {answer} |")
    (out_dir / "summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    print(f"\n完成：{jsonl_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
