"""上下文硬上限与软预算的唯一检查入口。

分工：
- 模型 profile 提供**硬上限** `context_window_tokens`（未配置就拒绝发送，不猜百万窗口）；
- 任务提供**软预算**（普通问答 / PPT 各自的输入上限）；
- 估算使用 embedding tokenizer 乘系数，只用于预算判断，不宣称是供应商精确计数。

本模块只做检查与分节统计，不改写消息；压缩由 history_memory / PPT context_budget 负责。
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass

logger = logging.getLogger('uvicorn.error')


class ContextBudgetError(ValueError):
    """上下文超过硬上限或软预算；code 便于上层区分处理。"""

    def __init__(self, message, code='hard_limit', detail=None):
        super().__init__(message)
        self.code = code
        self.detail = detail or {}


@dataclass
class PreparedContext:
    task: str
    estimated_input: int
    output_reserve: int
    hard_limit: int
    soft_budget: int | None
    margin: int

    @property
    def total(self) -> int:
        return self.estimated_input + self.output_reserve + self.margin


def _estimate(text: str) -> int:
    from memory.history import _tokens
    return _tokens(text)


def _validate_trajectory(messages):
    """拒绝孤儿工具结果与未回填的工具调用。

    供应商协议要求每个 `tool` 消息都能对应到紧邻的 assistant tool_calls；
    压缩历史时如果只保留一半，请求会被拒绝或产生错位的工具结果。
    """
    pending = set()
    for index, message in enumerate(messages or ()):
        if not isinstance(message, dict):
            continue
        role = message.get('role')
        if role == 'assistant':
            for call in message.get('tool_calls') or ():
                if isinstance(call, dict) and call.get('id'):
                    pending.add(str(call['id']))
        elif role == 'tool':
            call_id = str(message.get('tool_call_id') or '')
            if call_id not in pending:
                raise ContextBudgetError('工具结果缺少对应的模型调用', code='orphan_tool_result',
                                         detail={'index': index})
            pending.discard(call_id)
    if pending:
        raise ContextBudgetError('模型工具调用缺少结果回填', code='unanswered_tool_call',
                                 detail={'count': len(pending)})


def window_limit(profile=None) -> int:
    """Read the single configured total-window limit (input plus output)."""
    if profile is None:
        from llm.llm_api_config import get_api_config
        profile = get_api_config().deepseek
    hard_limit = getattr(profile, 'context_window_tokens', None)
    if not hard_limit:
        raise ContextBudgetError('模型 profile 未配置 context_window_tokens，拒绝发送',
                                 code='profile_unknown')

    return hard_limit


def safety_margin(hard_limit: int) -> int:
    return max(256, int(hard_limit * 0.02))


def planning_budget(profile=None) -> int:
    """Combined working limit for history and replies, never above the hard window."""
    from core.config import settings
    limit = window_limit(profile)
    return min(int(limit * settings.memory_context_safety_fraction),
               max(0, limit - safety_margin(limit)))


def prepare(messages, tools, *, task, profile=None, soft_budget=None, reserve=None) -> PreparedContext:
    """检查一次模型请求是否可发送；不合法直接抛 ContextBudgetError。"""
    _validate_trajectory(messages)
    from llm.llm_api_config import get_api_config
    config = get_api_config()
    profile = profile or config.deepseek
    hard_limit = window_limit(profile)

    payload = json.dumps({'messages': messages, 'tools': tools or []}, ensure_ascii=False)
    estimated = _estimate(payload)
    requested = reserve if reserve is not None else config.tasks[task].max_output_tokens
    margin = safety_margin(hard_limit)
    available = hard_limit - estimated - margin
    if available <= 0:
        raise ContextBudgetError('输入已超过模型上下文硬上限', code='hard_limit',
                                 detail={'estimated_input': estimated, 'hard_limit': hard_limit,
                                         'margin': margin})
    output_reserve = min(requested, available)
    if soft_budget is not None and estimated > soft_budget:
        raise ContextBudgetError('输入超过当前任务软预算', code='soft_budget',
                                 detail={'estimated_input': estimated, 'soft_budget': soft_budget})
    if estimated + output_reserve + margin > hard_limit:
        raise ContextBudgetError('输入与输出预留超过模型上下文硬上限', code='hard_limit',
                                 detail={'estimated_input': estimated,
                                         'output_reserve': output_reserve,
                                         'hard_limit': hard_limit})
    return PreparedContext(task=task, estimated_input=estimated, output_reserve=output_reserve,
                           hard_limit=hard_limit, soft_budget=soft_budget, margin=margin)


def check(messages, tools, *, task, soft_budget=None, reserve=None) -> PreparedContext:
    """发送入口使用的薄封装；保留 prepare 便于单测注入 profile。"""
    return prepare(messages, tools, task=task, soft_budget=soft_budget, reserve=reserve)
