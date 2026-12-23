"""Offline contract checks for the real chat workflow with an in-process fake model."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from agent.orchestration import rag_graph
from agent.orchestration.tools import catalog


class Loading(unittest.TestCase):
    def turn(self, intent, *, stop_at=None, missing=False, max_calls=6):
        loads, sends, executed, budgets = [], [], [], []
        def load(name):
            loads.append(name)
            return None if missing else catalog.schema_for_model(name)

        def model(messages, **kw):
            names = [s["function"]["name"] for s in kw.get("tools", [])]
            sends.append(names)
            if not names:
                return {"text": "done"}
            name = names[0]
            call_id = f"call-{len(sends)}"
            return {"message": {"role": "assistant", "tool_calls": [{"id": call_id}]},
                    "calls": [{"id": call_id, "name": name, "arguments": {}}]}

        def execute(name, arguments):
            executed.append(name)
            return {"status": "error" if stop_at == name else "success"}

        with patch.object(rag_graph, "complete_sync", side_effect=model), patch.object(
            rag_graph.run_store, "record_tool_call"
        ):
            rag_graph.run_turn_graph([{"role": "user", "content": "synthetic input"}],
                intent=intent, task="planning", load_tool_schema=load, execute=execute,
                max_steps=4, max_calls=max_calls, on_tool_result=lambda *args: None,
                prepare=lambda step, messages, schemas: budgets.append(
                    [s["function"]["name"] for s in schemas]))
        return loads, sends, executed, budgets

    def test_conversation_never_builds_or_sends_tool_schemas(self):
        self.assertEqual(self.turn("conversation"), ([], [[]], [], [[]]))

    def test_table_routes_one_tool_at_a_time_and_budget_matches(self):
        names = ["describe_table", "compute_table"]
        stages = [["describe_table"], ["compute_table"], []]
        self.assertEqual(self.turn("table_qa"), (names, stages, names, stages))

    def test_stage_failure_never_loads_the_next_tool(self):
        self.assertEqual(self.turn("table_qa", stop_at="describe_table"),
            (["describe_table"], [["describe_table"], []], ["describe_table"], [["describe_table"], []]))

    def test_missing_tool_and_exhausted_budget_do_not_execute(self):
        self.assertEqual(self.turn("table_qa", missing=True),
            (["describe_table"], [[]], [], [[]]))
        self.assertEqual(self.turn("forget", max_calls=0), ([], [[]], [], [[]]))

    def test_catalog_only_materializes_the_requested_visible_tool(self):
        selected = Mock()
        other = Mock()
        server = Mock()
        with patch.dict(catalog.REGISTRY, {"describe_table": selected, "compute_table": other,
                                        "start_campus_service": server}):
            self.assertIs(catalog.schema_for_model("describe_table"), selected.schema.return_value)
            self.assertIsNone(catalog.schema_for_model("start_campus_service"))
            self.assertIsNone(catalog.schema_for_model("not_registered"))
        selected.schema.assert_called_once_with()
        other.schema.assert_not_called()
        server.schema.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
