"""Synthetic provider only: real serialization, no real credential or network transport."""
import json

import httpx

from agent.orchestration.campus_slot_provider import extract_classroom_slots
from llm.dashscope_connection import BASE_URL, MODEL


def classroom_fixture(question, reference, *, today, audit=False):
    def fixture(request):
        payload = json.loads(request.content)
        if str(request.url) != BASE_URL + "/chat/completions" or request.method != "POST" or (
            "authorization" in request.headers or "tools" in payload or
            set(payload) != {"model", "stream", "messages", "response_format"} or
            payload["model"] != MODEL or payload["stream"] is not False or
            [m["role"] for m in payload["messages"]] != ["system", "user"] or
            payload["messages"][1] != {"role": "user", "content": question}
        ):
            raise RuntimeError("fixture classroom wire violated")
        format_name = payload["response_format"]["type"]
        slot = reference.query.building
        if audit:
            print(json.dumps({"kind": "classroom_parameter_request", "format": format_name}), flush=True)
        if slot == "A教学楼" and format_name == "json_schema":
            return httpx.Response(400, json={"error": {"code": "unsupported_response_format",
                                                       "param": "response_format.type"}})
        if slot == "B教学楼":
            return httpx.Response(400, json={"error": {"code": "invalid_parameter"}})
        if slot == "C教学楼":
            body = '{"decision":"ready","decision":"ready"}'
        elif slot == "D教学楼":
            body = reference.model_dump(mode="json")
            from datetime import timedelta
            body["query"]["start_date"] = (today + timedelta(days=2)).isoformat()
            body = json.dumps(body, ensure_ascii=False)
        else:
            body = reference.model_dump_json()
        return httpx.Response(200, json={"model": MODEL, "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": body}},
        ]})

    return extract_classroom_slots(question, transport=httpx.MockTransport(fixture), today=today)
