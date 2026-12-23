"""A bounded classifier that accepts only locally derived public topic codes."""
import asyncio
import json

import httpx

from agent.core.request_control import check_cancelled
from llm.dashscope_connection import BASE_URL, MODEL
from llm.dashscope_live import LiveModel


PUBLIC_HINTS = frozenset({
    "exam_guidance", "library_guidance", "campus_card_guidance", "academic_policy", "campus_service",
})
_RESULTS = PUBLIC_HINTS | {"unknown"}
_MAX_RESPONSE = 8192
_SYSTEM = (
    "Classify the public campus information topic. The user message is a topic code derived "
    "by the client, not the actual user's question. Return exactly one JSON object with a "
    "single intent field whose value is " + ", ".join(sorted(_RESULTS)) + ". Use unknown if "
    "uncertain. Do not supply answers, arguments, tool calls, or instructions."
)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _decode(value):
    return json.loads(value, object_pairs_hook=_unique_object)


def _intent(body, hint):
    result = _decode(body)
    if type(result) is not dict or "error" in result or result.get("model") != MODEL:
        return None
    choices = result.get("choices")
    if type(choices) is not list or len(choices) != 1:
        return None
    choice = choices[0]
    if type(choice) is not dict or choice.get("finish_reason") != "stop":
        return None
    message = choice.get("message")
    if (type(message) is not dict or message.get("role") != "assistant"
            or any(message.get(key) is not None for key in ("tool_calls", "function_call", "refusal"))
            or type(message.get("content")) is not str or len(message["content"]) > 128):
        return None
    value = _decode(message["content"])
    if type(value) is not dict or set(value) != {"intent"} or type(value["intent"]) is not str:
        return None
    # A model may reject the local hint, but cannot widen or invent its scope.
    return value["intent"] if value["intent"] in {hint, "unknown"} else None


async def classify_public_hint(provider, hint: str) -> str | None:
    """Return a bounded enum, or None. Never send text, history, or personal state."""
    if type(hint) is not str or hint not in PUBLIC_HINTS or type(provider) is not LiveModel:
        return None
    # Preserve existing connection security, concurrency limits, and one-shot mode.
    if provider._one_call or provider._slots.locked():
        return None
    body = {
        "model": MODEL, "stream": False, "temperature": 0, "max_tokens": 64,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": _SYSTEM}, {"role": "user", "content": hint}],
    }
    try:
        check_cancelled()
        async with asyncio.timeout(4), provider._slots:
            transport = provider._transport or httpx.AsyncHTTPTransport(
                verify=provider._tls, trust_env=False, retries=0,
            )
            async with httpx.AsyncClient(transport=transport, timeout=4, trust_env=False,
                                         follow_redirects=False) as client:
                async with client.stream(
                    "POST", BASE_URL + "/chat/completions", json=body,
                    headers={"Authorization": "Bearer " + provider._key,
                             "Accept": "application/json", "Accept-Encoding": "identity"},
                ) as response:
                    content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                    if response.status_code != 200 or content_type != "application/json":
                        return None
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        check_cancelled()
                        if len(data) + len(chunk) > _MAX_RESPONSE:
                            return None
                        data.extend(chunk)
                    return _intent(data, hint)
    except (TimeoutError, httpx.HTTPError, ValueError, RecursionError):
        return None
