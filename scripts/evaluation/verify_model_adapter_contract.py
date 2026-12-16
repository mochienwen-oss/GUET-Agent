"""Offline model-layer contract checks. Run from any directory with Python + httpx."""
import asyncio
from contextlib import ExitStack
import importlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS, ModuleType
import unittest
from unittest.mock import patch

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
# The provider config owns .env reads. Replace it before importing the client;
# the fixtures below never import the application config or its database.
config_module = ModuleType("llm.llm_api_config")
config_module.get_api_config = lambda: None
config_module.PROVIDER = "deepseek"
config_module.PROTOCOL = "chat_completions"
sys.modules[config_module.__name__] = config_module
from agent.runtime import model_calls
from agent.orchestration.intent_schema import INTENT_JSON_SCHEMA, IntentResult
from llm import llm_api_client as transport

MESSAGES = [{"role": "user", "content": "hello"}]
TOOL = {"type": "function", "function": {
    "name": "example", "parameters": {"type": "object", "properties": {}}}}
REAL_CLIENT, REAL_ASYNC_CLIENT = httpx.Client, httpx.AsyncClient


def payload(*, tool=True):
    message = {"content": "hello", "reasoning_content": "opaque"}
    if tool:
        message["tool_calls"] = [{"id": "tool_1", "function": {"name": "example", "arguments": "{}"}}]
    return {"id": "model_response", "model": "fake",
            "choices": [{"message": message, "finish_reason": "tool_calls" if tool else "stop"}],
            "usage": {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}}


def stream_events(*, complete=True):
    yield {"choices": [{"delta": {"content": "hello"}}]}
    if complete:
        yield {"choices": [{"delta": {"reasoning_content": "opaque", "tool_calls": [
            {"index": 0, "id": "tool_1", "function": {"name": "example", "arguments": "{"}}]}}]}
        yield {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]},
                           "finish_reason": "tool_calls"}], "model": "fake", "id": "model_response",
               "usage": payload()["usage"]}


class Stream(httpx.SyncByteStream):
    def __init__(self, lines):
        self.lines = lines

    def __iter__(self):
        for line in self.lines:
            if isinstance(line, Exception):
                raise line
            yield ("data: " + json.dumps(line) + "\n\n").encode()


class Contract(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.planned, self.requests, self.calls, self.ledger = [], [], [], []
        self.allowed = True
        self.cancelled = False

        class BudgetExceeded(RuntimeError):
            pass

        def reserve(**row):
            self.ledger.append(("reserve", row))
            return NS(allowed=self.allowed)

        class RequestControl:
            @staticmethod
            def remaining_seconds(limit):
                return limit / 2

            @staticmethod
            def check_cancelled():
                if self.cancelled:
                    raise InterruptedError("cancelled")

        mocks = {
            "agent.runtime.context_builder": NS(check=lambda *_args, **_kw: NS(output_reserve=24, estimated_input=9)),
            "agent.runtime.run_store": NS(current=lambda: NS(user_id=8, run_id="r1"),
                                         record_llm_call=lambda **row: self.calls.append(row)),
            "agent.runtime.cost_budget": NS(BudgetExceeded=BudgetExceeded, reserve_call=reserve,
                                           settle_call=lambda _reservation, usage: self.ledger.append(("settle", usage))),
            "agent.core.request_control": RequestControl,
        }
        for name, value in mocks.items():
            parent, member = name.rsplit(".", 1)
            self.stack.enter_context(patch.object(importlib.import_module(parent), member, value, create=True))
            self.stack.enter_context(patch.dict(sys.modules, {name: value}))
        self.BudgetExceeded = BudgetExceeded
        self.sleeps = []
        self.stack.enter_context(patch.object(model_calls.time, "sleep", self.sleeps.append))
        self.stack.enter_context(patch.object(model_calls, "get_api_config", self.config))
        mock_http = httpx.MockTransport(self.exchange)
        self.stack.enter_context(patch.object(httpx, "Client", lambda **kw: REAL_CLIENT(transport=mock_http, **kw)))
        self.stack.enter_context(patch.object(httpx, "AsyncClient", lambda **kw: REAL_ASYNC_CLIENT(transport=mock_http, **kw)))

    def config(self):
        connection = NS(model="fake", parameters={"temperature": 0.4}, base_url="https://fixture.invalid",
                        api_key=lambda: "offline", timeout_seconds=30, connect_timeout_seconds=4)
        return NS(deepseek=connection, fingerprint="fixture-hash",
                  tasks={"chat": NS(parameters={"temperature": 0.1}, max_output_tokens=300)})

    def exchange(self, request):
        self.requests.append(request)
        self.assertEqual(request.headers["authorization"], "Bearer offline")
        self.assertEqual(request.extensions["timeout"]["read"], 15)
        next_item = self.planned.pop(0)
        if isinstance(next_item, Exception):
            raise next_item
        if isinstance(next_item, int):
            return httpx.Response(next_item, text="private fixture body")
        if isinstance(next_item, list):
            return httpx.Response(200, stream=Stream(next_item))
        if isinstance(next_item, httpx.Response):
            return next_item
        return httpx.Response(200, json=next_item)

    def assert_normalized(self, result):
        self.assertEqual(result["text"], "hello")
        self.assertEqual(result["calls"], [{"id": "tool_1", "name": "example", "arguments": {}}])
        self.assertEqual(result["usage"]["total_tokens"], 12)
        self.assertEqual(result["message"]["reasoning_content"], "opaque")

    def test_async_trace_usage_and_task_parameters(self):
        self.planned = [payload()]
        trace = {}
        result = asyncio.run(model_calls.complete(MESSAGES, task="chat", purpose="test", tools=[TOOL], trace=trace))
        self.assert_normalized(result)
        request = self.requests[0]
        self.assertEqual(request.url.path, "/chat/completions")
        body = json.loads(request.content)
        self.assertEqual(body["max_tokens"], 24)
        self.assertEqual(body["temperature"], 0.1)
        self.assertEqual(self.calls[-1]["raw_usage"]["input_tokens"], 9)
        self.assertEqual(self.ledger[-2][1]["user_id"], 8)
        self.assertEqual(self.ledger[-1][0], "settle")
        self.assertEqual(trace["api_requests"][0]["generation"]["max_tokens"], 24)
        self.assertEqual(trace["api_requests"][0]["protocol"], "chat_completions")
        self.assertNotIn("hello", json.dumps(trace))
        self.assertEqual(trace["api_responses"][0]["usage"]["output_tokens"], 3)

    def test_sync_stream_preserves_delta_tool_and_history(self):
        self.planned = [list(stream_events())]
        delta, ticks = [], []
        result = model_calls.complete_sync(MESSAGES, task="chat", tools=[TOOL],
                                           on_delta=delta.append, on_tick=ticks.append)
        self.assert_normalized(result)
        self.assertEqual(delta, ["hello"])
        self.assertTrue(ticks)
        self.assertTrue(json.loads(self.requests[-1].content)["stream"])

    def test_wire_request_for_tools_and_deepseek_reasoning_history(self):
        earlier = payload()["choices"][0]["message"]
        messages = [
            {"role": "system", "content": "one"},
            {"role": "system", "content": "two"},
            MESSAGES[0],
            {"role": "assistant", **earlier, "_response_items": [{"id": "old_provider_only"}]},
            {"role": "tool", "tool_call_id": "tool_1", "content": "{}"},
        ]
        url, body = transport.build_request(self.config().deepseek, messages,
            max_output_tokens=7, parameters={}, tools=[TOOL], json_object=True)
        self.assertEqual(url, "https://fixture.invalid/chat/completions")
        self.assertEqual(body["messages"][0]["content"], "one\n\ntwo")
        self.assertEqual(body["messages"][-2]["reasoning_content"], "opaque")
        self.assertNotIn("_response_items", body["messages"][-2])
        self.assertIn("_response_items", messages[-2])
        self.assertEqual(body["messages"][-1]["tool_call_id"], "tool_1")
        self.assertEqual(body["messages"][-2]["tool_calls"][0]["id"], "tool_1")
        self.assertEqual(body["response_format"], {"type": "json_object"})

    def test_only_pilot_request_gets_json_schema_and_intent_has_one_required_field(self):
        self.planned = [payload(tool=False), payload(tool=False)]
        model_calls.complete_sync(MESSAGES, task="chat", json_schema=INTENT_JSON_SCHEMA)
        model_calls.complete_sync(MESSAGES, task="chat")
        strict, normal = [json.loads(request.content) for request in self.requests]
        self.assertEqual(strict["response_format"]["type"], "json_schema")
        schema = strict["response_format"]["json_schema"]["schema"]
        self.assertEqual(schema["required"], ["intent"])
        self.assertIn("clarify", schema["properties"]["intent"]["enum"])
        self.assertNotIn("response_format", normal)
        self.assertEqual(IntentResult.model_validate_json('{"intent":"word"}').intent, "word")
        with self.assertRaises(ValueError):
            IntentResult.model_validate_json('{"intent":"unknown"}')

    def test_unsupported_schema_is_distinct_from_generic_or_invalid_schema_errors(self):
        self.planned = [
            httpx.Response(400, json={"error": {"code": "unsupported_response_format", "message": "private fixture detail"}}),
            httpx.Response(400, json={"error": {"code": "invalid_json_schema", "param": "response_format.json_schema.schema"}}),
        ]
        with self.assertRaises(model_calls.StructuredOutputUnsupported) as unsupported:
            model_calls.complete_sync(MESSAGES, task="chat", json_schema=INTENT_JSON_SCHEMA)
        self.assertNotIn("private fixture detail", str(unsupported.exception))
        with self.assertRaises(model_calls.ApiHttpError) as invalid:
            model_calls.complete_sync(MESSAGES, task="chat", json_schema=INTENT_JSON_SCHEMA)
        self.assertNotIsInstance(invalid.exception, model_calls.StructuredOutputUnsupported)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.sleeps, [])

    def test_budget_denied_before_http_for_both_entries(self):
        self.allowed = False
        with self.assertRaises(self.BudgetExceeded):
            asyncio.run(model_calls.complete(MESSAGES, task="chat"))
        with self.assertRaises(self.BudgetExceeded):
            model_calls.complete_sync(MESSAGES, task="chat")
        self.assertEqual(self.requests, [])
        self.assertEqual([op for op, _ in self.ledger], ["reserve", "reserve"])

    def test_async_does_not_retry_or_log_sensitive_body(self):
        self.planned = [503]
        with self.assertRaises(model_calls.ApiHttpError) as raised:
            asyncio.run(model_calls.complete(MESSAGES, task="chat"))
        self.assertEqual(raised.exception.status_code, 503)
        self.assertNotIn("private fixture body", str(raised.exception))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.calls[0]["meta"], {"profile": "deepseek", "uncertain": True})
        self.assertEqual([op for op, _ in self.ledger], ["reserve"])

    def test_sync_retries_transient_before_output_once(self):
        self.planned = [503, list(stream_events())]
        delta = []
        self.assert_normalized(model_calls.complete_sync(MESSAGES, task="chat", on_delta=delta.append))
        self.assertEqual(delta, ["hello"])
        self.assertEqual(self.sleeps, [1.2])
        self.assertEqual([(r["attempt"], r["status"]) for r in self.calls], [(1, "failed"), (2, "success")])
        self.assertEqual([op for op, _ in self.ledger], ["reserve", "reserve", "settle"])

    def test_sync_retries_at_most_twice_without_streaming(self):
        self.planned = [503, 429]
        with self.assertRaises(model_calls.ApiHttpError) as raised:
            model_calls.complete_sync(MESSAGES, task="chat")
        self.assertEqual(raised.exception.status_code, 429)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.sleeps, [1.2])

    def test_sync_no_retry_after_emitted_delta(self):
        self.planned = [list(stream_events(complete=False)) + [httpx.ReadError("offline")]]
        delta = []
        with self.assertRaises(httpx.ReadError):
            model_calls.complete_sync(MESSAGES, task="chat", on_delta=delta.append)
        self.assertEqual(delta, ["hello"])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.calls[0]["error_code"], "ReadError")
        self.assertEqual(self.sleeps, [])

    def test_broken_stream_and_cancellation_never_settle(self):
        self.planned = [list(stream_events(complete=False)), list(stream_events())]
        with self.assertRaises(model_calls.ModelResponseError) as raised:
            model_calls.complete_sync(MESSAGES, task="chat", on_delta=lambda _: None)
        self.assertEqual(raised.exception.code, "stream_interrupted")
        self.cancelled = True
        with self.assertRaises(InterruptedError):
            model_calls.complete_sync(MESSAGES, task="chat", on_delta=lambda _: self.fail("cancelled delta"))
        self.assertEqual([op for op, _ in self.ledger], ["reserve", "reserve"])
        self.assertEqual([r["status"] for r in self.calls], ["failed", "failed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
