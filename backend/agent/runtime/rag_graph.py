# -*- coding: utf-8 -*-
"""LangGraph 聊天主链（P1）：ReAct 壳 → 节点工作流。

知识路径为强制检索的节点图：retrieve→assemble→answer→verify（违例一次修复→fail-closed）；
校园/产物/表格路径复用既有工具循环（run_turn）。索引/答案分离：子命中→SQL 父集回读。
SSE 事件协议与 run_turn 返回形状保持兼容，PPT 子图不受影响。
"""
from __future__ import annotations

import logging

from langgraph.graph import END, START, StateGraph

from agent.runtime import evidence_assembly as EA
from agent.runtime import verify as VF
from agent.runtime.loop import run_turn
from core.config import settings
from llm.llm_api_client import complete_sync

logger = logging.getLogger('uvicorn.error')

_CAMPUS = ("空教室", "课表", "课程表", "教室", "借阅", "校园", "成绩", "校历")
_ARTIFACT = ("word", "markdown", "演示", "ppt", "文档", "文件", "表格制作")


def _route(question: str, context) -> str:
    """确定性路由 + 失败开放：不确定→knowledge（强制检索），不给了模型跳过权。"""
    if context is not None and getattr(context, "attachments", ()):
        return "table_qa"
    q = (question or "").lower()
    if any(k in q for k in _CAMPUS):
        return "campus"
    if any(k in q for k in _ARTIFACT):
        return "artifact"
    return "knowledge"


def _last_question(messages) -> str:
    for m in reversed(messages):
        if isinstance(m, dict) and m.get("role") == "user":
            return m.get("content") or ""
    return ""


def _retrieve_node(state):
    import hashlib
    from agent.tools.search_regulations.scripts.recall.retrieval import retrieve_ranked
    from core import redis_cache
    from documents.catalog.document_availability import require_ready, SourceUnavailable
    # 缓存键含 source_revision：入库/重建后 revision 变化自动失效，不会读到旧证据。
    try:
        rev = require_ready()
    except SourceUnavailable:
        rev = None
    key = None
    if rev is not None:
        key = "rag:retrieve:%s:%s" % (rev, hashlib.sha256(
            (state["question"] or "").encode("utf-8")).hexdigest()[:16])
        cached = redis_cache.cache_get(key)
        if cached is not None:
            state["children"] = cached.get("contexts") or []
            state["source_revision"] = cached.get("source_revision")
            return state
    result = retrieve_ranked(state["question"])
    state["children"] = result.get("contexts") or []
    state["source_revision"] = result.get("source_revision")
    if key is not None:
        redis_cache.cache_set(key, {"contexts": state["children"],
                                    "source_revision": state["source_revision"]}, 300)
    return state


def _assemble_node(state):
    from database.db import SessionLocal
    budget = settings.max_context_chars
    selected = EA.select_by_budget(state["children"], budget)
    with SessionLocal() as db:
        units = EA.assemble_evidence(selected, budget, db)
    state["units"] = units
    state["evidence"] = EA.evidence_message(units)
    return state


def _answer_node(state):
    messages = list(state["messages"])
    if state.get("evidence"):
        messages.append({"role": "user", "content":
                         "以下是本轮检索取得的适用资料（学校事实的唯一依据，数值只信资料）：\n"
                         + state["evidence"]
                         + "\n学校具体规定/数值只依据上述回答，引用处用 [S1] 等真实引用号；"
                           "资料未覆盖的学校事实明确说明未找到依据，不得编造。"
                           "与学校无关的通用知识可正常回答。"})
    on_output = state.get("on_output")
    streaming = {"on_delta": lambda t: on_output("delta", t)} if on_output else {}
    response = complete_sync(messages, task="planning", tools=None, **streaming)
    state["answer"] = response.get("text") or ""
    state["usage"].append(response.get("usage"))
    state["messages"] = messages
    return state


def _verify_node(state):
    violations = VF.verify_answer(state["answer"], state["units"])
    state["violations"] = violations
    if violations and state["repair"] < 1:
        state["repair"] += 1
        state["messages"] = list(state["messages"]) + [
            {"role": "user", "content": VF.repair_feedback(violations)}]
        state["repair_pending"] = True
    else:
        if violations:
            state["answer"] = VF.FAIL_CLOSED_REPLY
        state["repair_pending"] = False
    return state


def _after_verify(state):
    return "repair" if state.get("repair_pending") else "done"


def _knowledge_graph():
    g = StateGraph(dict)
    g.add_node("retrieve", _retrieve_node)
    g.add_node("assemble", _assemble_node)
    g.add_node("answer", _answer_node)
    g.add_node("verify", _verify_node)
    g.add_edge(START, "retrieve")
    g.add_edge("retrieve", "assemble")
    g.add_edge("assemble", "answer")
    g.add_edge("answer", "verify")
    g.add_conditional_edges("verify", _after_verify, {"repair": "answer", "done": END})
    return g.compile()


_KNOWLEDGE = _knowledge_graph()


def run_turn_graph(messages, *, task, tools, execute, max_steps, max_calls,
                   on_progress=None, requests_left=None, on_tool_result=None,
                   on_output=None, on_usage=None, prepare=None, context=None):
    """LangGraph 版 run_turn：知识路径走节点图，其余复用工具循环。"""
    question = _last_question(messages)
    route = _route(question, context)
    if route != "knowledge":
        return run_turn(messages, task=task, tools=tools, execute=execute,
                        max_steps=max_steps, max_calls=max_calls,
                        on_progress=on_progress, requests_left=requests_left,
                        on_tool_result=on_tool_result, on_output=on_output,
                        on_usage=on_usage, prepare=prepare)
    if prepare is not None:
        prepare(0, messages)
    state = {"messages": list(messages), "question": question, "children": [],
             "units": [], "evidence": "", "answer": "", "violations": [],
             "repair": 0, "repair_pending": False, "usage": [],
             "on_output": on_output, "source_revision": None}
    state = _KNOWLEDGE.invoke(state)
    if on_usage:
        for u in state["usage"]:
            on_usage(u)
    return {"text": state["answer"], "paused": False, "calls": [], "results": [],
            "usage": state["usage"], "evidence_units": state["units"],
            "source_revision": state["source_revision"]}