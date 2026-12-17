"""No-network tests for classroom transport, independent of contract semantics."""
from datetime import date
import json
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import patch

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from agent.orchestration.campus_slot_provider import extract_classroom_slots
from llm.dashscope_connection import BASE_URL, MODEL
from llm.llm_api_client import ApiHttpError, ModelResponseError

SCHEMA = {"type": "object", "additionalProperties": False, "properties": {
    "status": {"enum": ["ready", "needs_user"], "type": "string"}}, "required": ["status"]}
QUESTION = "Find a classroom tomorrow"


def response(model=MODEL, reason="stop", **extra):
    return httpx.Response(200, json={"model": model, "choices": [
        {"index": 0, "finish_reason": reason, "message": {
            "role": "assistant", "content": '{"status":"ready"}', **extra}}]})


class ClassroomProvider(unittest.TestCase):
    def setUp(self):
        module = ModuleType("campus.classroom_parameters")
        module.CLASSROOM_JSON_SCHEMA = {"name": "classroom_slots_v1", "strict": True, "schema": SCHEMA}
        self.enterContext(patch.dict(sys.modules, {module.__name__: module}))
        self.requests = []

    def send(self, *outcomes, schema=SCHEMA):
        def call(req):
            self.requests.append(req)
            outcome = outcomes[len(self.requests) - 1]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        return extract_classroom_slots(QUESTION, schema, transport=httpx.MockTransport(call),
                                       today=date(2026, 12, 17))

    def test_serialized_strict_schema_only_current_question(self):
        self.assertEqual(json.loads(self.send(response())), {"status": "ready"})
        req, = self.requests
        self.assertEqual(str(req.url), BASE_URL + "/chat/completions")
        self.assertNotIn("Authorization", req.headers)
        body = json.loads(req.content)
        self.assertEqual(set(body), {"model", "stream", "messages", "response_format"})
        self.assertEqual(body["model"], MODEL)
        self.assertEqual(body["messages"][1:], [{"role": "user", "content": QUESTION}])
        self.assertIn("2026-12-17", body["messages"][0]["content"])
        self.assertEqual(body["response_format"], {"type": "json_schema", "json_schema": {
            "name": "classroom_slots_v1", "schema": SCHEMA, "strict": True}})

    def test_one_explicit_fallback(self):
        unsupported = httpx.Response(400, json={"error": {"code": "unsupported_json_schema"}})
        self.assertEqual(json.loads(self.send(unsupported, response())), {"status": "ready"})
        self.assertEqual(len(self.requests), 2)
        fallback = json.loads(self.requests[-1].content)
        self.assertEqual(fallback["response_format"], {"type": "json_object"})
        self.assertIn("JSON schema:", fallback["messages"][0]["content"])
        self.requests.clear()
        with self.assertRaises(ApiHttpError):
            self.send(unsupported, unsupported)
        self.assertEqual(len(self.requests), 2)

    def test_refusal_truncation_tool_wrong_model_no_fallback(self):
        for result in [response(refusal="no"), response(reason="length"), response(model="other"),
                       response(tool_calls=[{"id": "opaque"}]), response(function_call={}),
                       response(reason=None), httpx.Response(200, content=b'{"model":"a","model":"b"}')]:
            with self.subTest(result=result), self.assertRaises(ModelResponseError):
                self.send(result)
            self.assertEqual(len(self.requests), 1)
            self.requests.clear()

    def test_generic_errors_no_fallback(self):
        for status in (307, 400, 401, 429, 503):
            with self.subTest(status=status), self.assertRaises(ApiHttpError):
                self.send(httpx.Response(status, json={"error": {"code": "invalid_parameter",
                    "message": "json_schema response format is not supported", "param": "response_format.json_schema.schema"}}))
            self.assertEqual(len(self.requests), 1)
            self.requests.clear()
        with self.assertRaises(httpx.ReadTimeout):
            self.send(httpx.ReadTimeout("fixture timeout"))
        self.assertEqual(len(self.requests), 1)

    def test_schema_and_nonmock_transport_cannot_bypass(self):
        with self.assertRaises(ValueError):
            self.send(schema={"type": "object"})
        with self.assertRaises(TypeError):
            extract_classroom_slots(QUESTION, transport=None)
        self.assertEqual(self.requests, [])


if __name__ == "__main__":
    unittest.main()
