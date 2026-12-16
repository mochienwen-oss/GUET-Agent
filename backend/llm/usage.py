"""统一模型用量口径：未知不等于零，缓存与推理不重复计数。

供应商返回的 usage 字段不一致：Responses 用 ``input_tokens``，OpenAI 兼容
chat 用 ``prompt_tokens``，有的平台把缓存命中放在 ``prompt_cache_hit_tokens``，
有的放在 ``*_tokens_details.cached_tokens``。这里只做归一化，不做计价。

口径约定：
- ``input_tokens`` / ``output_tokens`` 按供应商上报原样保留；
- ``cached_tokens`` 视为输入的一部分（供应商通常已包含在 input 里），
  **不相加**，只单独记录；
- ``reasoning_tokens`` 通常是 output 的子集，同样不相加；
- 字段缺失一律记 ``None``，状态记 ``unknown``，绝不填 0。

本模块只做归一化；预算闸在 agent/runtime/cost_budget.py（只做 token 预算，不做金额计价）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

UsageStatus = Literal['complete', 'partial', 'unknown']


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    cached_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None
    status: UsageStatus = 'unknown'
    provider_keys: tuple[str, ...] = ()


def _number(container, name):
    if isinstance(container, dict):
        value = container.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return int(value)
    return None


def _pick(usage, *names):
    for name in names:
        value = usage.get(name)
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return int(value)
    return None


def normalize(raw) -> Usage:
    """把任意供应商 usage 字典归一化为 Usage；空值保持 None。"""
    if not isinstance(raw, dict) or not raw:
        return Usage()

    prompt_details = raw.get('input_tokens_details') or raw.get('prompt_tokens_details')
    output_details = raw.get('output_tokens_details') or raw.get('completion_tokens_details')
    input_tokens = _pick(raw, 'input_tokens', 'prompt_tokens')
    output_tokens = _pick(raw, 'output_tokens', 'completion_tokens')
    cached = _pick(raw, 'cached_tokens', 'prompt_cache_hit_tokens')
    if cached is None:
        cached = _number(prompt_details, 'cached_tokens')
    reasoning = _pick(raw, 'reasoning_tokens')
    if reasoning is None:
        reasoning = _number(output_details, 'reasoning_tokens')
    total = _pick(raw, 'total_tokens')
    if total is None and input_tokens is not None and output_tokens is not None:
        total = input_tokens + output_tokens

    known = [value for value in (input_tokens, output_tokens, cached, reasoning, total)
             if value is not None]
    if input_tokens is not None and output_tokens is not None:
        status: UsageStatus = 'complete'
    elif known:
        status = 'partial'
    else:
        status = 'unknown'
    return Usage(input_tokens=input_tokens, cached_tokens=cached, output_tokens=output_tokens,
                 reasoning_tokens=reasoning, total_tokens=total, status=status,
                 provider_keys=tuple(sorted(str(key) for key in raw)[:12]) if not known else ())
