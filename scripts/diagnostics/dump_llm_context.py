"""抓取「实际送给模型的完整上下文」并落盘，用于人工核对。

做法：在**本进程**内替换 ``agent.runtime.loop.complete_sync``，把每次请求的
messages 深拷贝一份写到 ``run/llm_context/<时间戳>/``，然后照常调用真实实现。
不改生产代码，只在本脚本生命周期内生效。

用法：
    python -X utf8 scripts/diagnostics/dump_llm_context.py "问题一" "问题二" ...
    python -X utf8 scripts/diagnostics/dump_llm_context.py --out run/xxx "问题"
"""
import argparse
import asyncio
import copy
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from agent.runtime import loop as agent_loop  # noqa: E402

_STEPS = []
_REAL = agent_loop.complete_sync


def _patched(messages, *, task, **kwargs):
    # messages 在本轮内还会被 append（模型回复、工具结果），必须立即深拷贝。
    _STEPS.append({"step": len(_STEPS) + 1, "task": task,
                   "n_messages": len(messages),
                   "messages": copy.deepcopy(messages)})
    return _REAL(messages, task=task, **kwargs)


agent_loop.complete_sync = _patched


def _preview(content, limit=160):
    if isinstance(content, str):
        text = content
    else:
        text = json.dumps(content, ensure_ascii=False)
    text = text.replace("\n", " ⏎ ")
    return text if len(text) <= limit else text[:limit] + "..."


def _write_txt(path: Path, question: str, steps, answer: str):
    lines = [f"# 送给模型的上下文（{question}）", ""]
    for step in steps:
        lines.append("=" * 88)
        lines.append(f"## step {step['step']}  task={step['task']}  messages={step['n_messages']}")
        lines.append("=" * 88)
        for index, message in enumerate(step["messages"], 1):
            role = message.get("role")
            tool_calls = message.get("tool_calls") or []
            head = f"[{index}] {role}"
            if tool_calls:
                head += "  calls=" + ",".join(
                    (call.get("function") or {}).get("name", "?") for call in tool_calls)
            lines.append("")
            lines.append(head)
            lines.append("-" * 88)
            content = message.get("content")
            if isinstance(content, str):
                lines.append(content)
            elif content is None:
                lines.append("(空)")
            else:
                lines.append(json.dumps(content, ensure_ascii=False, indent=2))
            for call in tool_calls:
                lines.append("  → call: " + json.dumps(call.get("function"), ensure_ascii=False))
        lines.append("")
    lines.append("=" * 88)
    lines.append("## 最终回答")
    lines.append(answer)
    path.write_text("\n".join(lines), encoding="utf-8")


async def _ask(question, conversation_id, owner_id):
    from agent.runtime import graph as agent_graph

    _STEPS.clear()
    text, calls, error = "", [], None
    try:
        async for kind, payload in agent_graph.run_stream(
                [], question, conversation_id=conversation_id, owner_id=owner_id):
            if kind == "error":
                error = payload
            elif kind == "replace":
                text = payload
            elif kind == "delta":
                text += payload
            elif kind == "done":
                calls = payload.get("calls") or []
    except Exception as err:  # 额度耗尽/工具异常也要把已抓到的上下文落盘
        error = error or err
    return text, calls, error


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("questions", nargs="+")
    parser.add_argument("--out", default=None)
    parser.add_argument("--conversation", type=int, default=0)
    args = parser.parse_args()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out) if args.out else ROOT / "run" / "llm_context" / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    summary = []
    for index, question in enumerate(args.questions, 1):
        print(f"\n=== [{index}/{len(args.questions)}] {question}", flush=True)
        answer, calls, error = asyncio.run(
            _ask(question, args.conversation or None, 2))
        steps = copy.deepcopy(_STEPS)
        if error is not None:
            print("  !! 出错:", repr(error)[:300])

        stem = f"q{index:02d}"
        (out_dir / f"{stem}.json").write_text(
            json.dumps({"question": question, "steps": steps,
                        "calls": [{"name": c.get("name"), "status": c.get("status")}
                                  for c in calls],
                        "answer": answer, "error": repr(error) if error else None},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        _write_txt(out_dir / f"{stem}.txt", question, steps, answer)

        tool_msgs = [m for s in steps for m in s["messages"] if m.get("role") == "tool"]
        table_msgs = [m for m in tool_msgs
                      if isinstance(m.get("content"), str)
                      and ("|" in m["content"] or "table_id" in m["content"]
                           or "whole_table" in m["content"])]
        summary.append({
            "q": question, "steps": len(steps),
            "messages_last": steps[-1]["n_messages"] if steps else 0,
            "tool_messages": len(tool_msgs), "table_like": len(table_msgs),
            "chars_last": sum(len(str(m.get("content") or ""))
                              for m in steps[-1]["messages"]) if steps else 0,
            "calls": [(c.get("name"), c.get("status")) for c in calls],
            "answer_head": answer[:120].replace("\n", " "),
            "error": repr(error)[:200] if error else None,
        })
        print(f"  steps={len(steps)} tool_msgs={len(tool_msgs)} "
              f"table_like={len(table_msgs)} answer={answer[:60]!r}", flush=True)

    (out_dir / "index.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n输出目录:", out_dir)


if __name__ == "__main__":
    main()
