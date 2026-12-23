"""Offline context budget boundary tests; no model, network or database."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from agent.runtime import context_builder as context
from core.config import settings
from core.errors import ApiError
from llm.llm_api_config import get_api_config
from memory.history import check_request


class Window(unittest.TestCase):
    def test_single_config_and_safety_limit(self):
        self.assertEqual(get_api_config().deepseek.context_window_tokens, 258_000)
        with patch.object(settings, "memory_context_safety_fraction", 0.75):
            self.assertEqual(context.planning_budget(), 193_500)
        with patch.object(settings, "memory_context_safety_fraction", 1.0):
            self.assertEqual(context.planning_budget(), 252_840)

    def test_hard_window_reserves_output_and_blocks_overflow(self):
        estimate = 258_000 - 5_160
        with patch.object(context, "_estimate", return_value=estimate - 768):
            prepared = context.check([], [], task="planning", reserve=768)
            self.assertEqual(prepared.output_reserve, 768)
            self.assertEqual(prepared.total, 258_000)
        with patch.object(context, "_estimate", return_value=estimate):
            with self.assertRaises(context.ContextBudgetError) as error:
                context.check([], [], task="planning", reserve=768)
            self.assertEqual(error.exception.code, "hard_limit")

    def test_chat_budget_counts_output_before_accepting_history(self):
        reserve = get_api_config().tasks["planning"].max_output_tokens
        with patch.object(settings, "memory_context_safety_fraction", 0.75):
            with patch("memory.history._tokens", return_value=193_500-reserve):
                check_request([], [])
            with patch("memory.history._tokens", return_value=193_501-reserve):
                with self.assertRaises(ApiError):
                    check_request([], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
