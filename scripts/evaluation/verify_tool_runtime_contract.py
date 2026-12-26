"""Offline checks for the generic tool boundary and the existing Agent loop."""
import importlib
import json
from pathlib import Path
import sys
from threading import Event
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from pydantic import BaseModel, ConfigDict

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from agent.core.request_control import request_scope
from agent.runtime.tools.definition import ToolSpec
from agent.runtime.tools.execution import ToolExecutionError, execute


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: int


def thrown(error):
    def fail(**_):
        raise error
    return fail


def proposal(*ids):
    calls = [{"id": key, "name": key, "arguments": {}} for key in ids]
    assistant_calls = [{"id": key, "type": "function", "function": {
        "name": key, "arguments": "{}"}} for key in ids]
    return {"text": "", "calls": calls, "message": {
        "role": "assistant", "content": "", "tool_calls": assistant_calls}}


class ToolContract(unittest.TestCase):
    def test_generic_tool_modules_do_not_load_campus_features(self):
        roots = {"campus", "artifacts", "knowledge", "memory", "notifications", "presentations"}
        self.assertFalse(roots & sys.modules.keys())

    def test_deny_private_and_injected_identity_before_handler(self):
        spec = ToolSpec("example", "fixture", Input, lambda **_: self.fail("handler executed"),
                        effect="read_private", needs_context=True)
        self.assertEqual(execute(spec, {"number": 1})["error"]["code"], "missing_context")
        owner = SimpleNamespace(user_id=1)
        self.assertEqual(execute(spec, {"number": 1, "user_id": 2},
                                 runtime_context=owner)["error"]["code"], "identity_in_args")
        self.assertEqual(execute(spec, {"number": "bad"},
                                 runtime_context=owner)["error"]["code"], "invalid_args")

    def test_generic_executor_passes_validated_values_and_trusted_context(self):
        owner = SimpleNamespace(user_id=1)
        spec = ToolSpec("example", "fixture", Input,
                        lambda runtime_context, number: (runtime_context, number),
                        effect="read_private", needs_context=True)
        self.assertEqual(execute(spec, {"number": "7"}, runtime_context=owner), (owner, 7))

    def test_known_capability_error_returns_safe_public_result(self):
        spec = ToolSpec("example", "fixture", Input,
                        thrown(ToolExecutionError("source_unavailable", "Not ready")))
        self.assertEqual(execute(spec, {"number": 1}), {
            "status": "error", "error": {"code": "source_unavailable", "detail": "Not ready"}})

    def test_unknown_tool_exception_does_not_echo_details(self):
        spec = ToolSpec("example", "fixture", Input, thrown(RuntimeError("must stay private")))
        result = execute(spec, {"number": 1})
        self.assertEqual(result["error"]["code"], "tool_failed")
        self.assertNotIn("must stay private", str(result))

    def test_cancellation_and_deadline_are_never_swallowed(self):
        flag = Event()
        flag.set()
        spec = ToolSpec("example", "fixture", Input, lambda **_: self.fail("handler executed"))
        with request_scope(10, cancel_event=flag):
            with self.assertRaises(InterruptedError):
                execute(spec, {"number": 1})
        expired = ToolSpec("example", "fixture", Input, thrown(TimeoutError()), timeout_seconds=1)
        # A local timeout is a model-visible tool observation. An expired
        # whole request is still a stop, not an observation or an empty result.
        with request_scope(10):
            self.assertEqual(execute(expired, {"number": 1})["error"]["code"], "tool_timeout")
        with request_scope(0):
            with self.assertRaises(TimeoutError):
                execute(expired, {"number": 1})
        import time
        slow=ToolSpec("example","fixture",Input,lambda **_:time.sleep(.02),timeout_seconds=.005)
        with request_scope(1):
            self.assertEqual(execute(slow,{"number":1})["error"]["code"],"tool_timeout")
        with request_scope(.005):
            with self.assertRaises(TimeoutError):execute(slow,{"number":1})


class LoopContract(unittest.TestCase):
    def setUp(self):
        runtime = importlib.import_module("agent.runtime")
        calls = ModuleType("agent.runtime.model_calls")
        calls.ApiHttpError = type("ApiHttpError", (Exception,), {})
        calls.ModelResponseError = type("ModelResponseError", (Exception,), {})
        calls.complete_sync = None
        store = ModuleType("agent.runtime.run_store")
        store.record_tool_call = lambda **_: None
        # Import the real loop but do not load application settings, a provider, or a database.
        self.addCleanup(sys.modules.pop, "agent.runtime.loop", None)
        with (patch.dict(sys.modules, {calls.__name__: calls, store.__name__: store}),
              patch.object(runtime, "run_store", store, create=True)):
            self.loop = importlib.import_module("agent.runtime.loop")

    def test_interrupted_tool_keeps_ids_for_all_unfinished_calls(self):
        messages = []
        executed = []

        def interrupted(name, _args):
            executed.append(name)
            if name == "second":
                raise InterruptedError("fixture")
            return {"status": "success"}

        with patch.object(self.loop, "complete_sync", return_value=proposal("first", "second", "third")):
            with self.assertRaises(InterruptedError):
                self.loop.run_turn(messages, task="fixture", tools=[], execute=interrupted,
                                   max_steps=2, max_calls=3)
        self.assertEqual(executed, ["first", "second"])
        results = messages[1:]
        self.assertEqual([item["tool_call_id"] for item in results], ["first", "second", "third"])
        self.assertEqual([json.loads(item["content"])["error"]["code"] for item in results[1:]],
                         ["interrupted", "interrupted"])

    def test_terminal_tool_never_runs_next_tool_or_requests_model_again(self):
        messages = []
        executed = []

        def success(name, _args):
            executed.append(name)
            return {"status": "success"}

        with patch.object(self.loop, "complete_sync", return_value=proposal("first", "second")) as model:
            result = self.loop.run_turn(messages, task="fixture", tools=[], execute=success,
                                        max_steps=2, max_calls=3,
                                        on_tool_result=lambda _name, _result: "stop here")
        model.assert_called_once()
        self.assertTrue(result["terminal"])
        self.assertEqual(executed, ["first"])
        self.assertEqual(messages[-1]["tool_call_id"], "second")
        self.assertEqual(json.loads(messages[-1]["content"])["error"]["code"], "turn_ended")


if __name__ == "__main__":
    unittest.main(verbosity=2)
