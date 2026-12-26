"""One canonical native DashScope request packet and context limits."""
from llm.dashscope_connection import MODEL

NATIVE_CONTEXT_LIMIT = 258_000
NATIVE_OUTPUT_RESERVE = 4096


def native_body(messages, tools=None, tool_choice="auto", *, streaming=False):
    body = {"model": MODEL, "messages": messages, "temperature": 0,
            "enable_thinking": False, "stream": bool(streaming),
            "max_tokens": NATIVE_OUTPUT_RESERVE}
    if streaming:
        body["stream_options"] = {"include_usage": True}
    if tools:
        body.update(tools=tools, tool_choice=tool_choice)
    return body
