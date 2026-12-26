"""Native context contract tests; no persistent records or live accounts."""
import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from conversations import desktop_context as ctx
from core.errors import ApiError


class NativeContext(unittest.TestCase):
    def test_verified_tokenizer_and_reserve(self):
        from llm.campus_tokenizer import provenance, count
        from llm.dashscope_connection import MODEL
        self.assertTrue(provenance()["tokenizer_verified"])
        messages = [{"role": "user", "content": "hello world"}]
        packet = {"model": MODEL, "messages": messages, "temperature": 0,
                  "enable_thinking": False, "stream": True,
                  "stream_options": {"include_usage": True}, "max_tokens": 4096}
        self.assertEqual(ctx.native_request_tokens(messages), count(json.dumps(packet, ensure_ascii=False)) + 4096)

    def test_exact_wire_variants(self):
        from llm.native_request import native_body, NATIVE_OUTPUT_RESERVE
        from llm.campus_tokenizer import count
        from llm.dashscope_connection import MODEL
        messages = [{"role":"user","content":"query"}]
        tools = [{"type":"function","function":{"name":"sample","parameters":{"type":"object"}}}]
        for schemas in ([], tools):
            for stream in (False, True):
                for choice in ("auto", "none"):
                    expected = {"model":MODEL,"messages":messages,"temperature":0,
                                "enable_thinking":False,"stream":stream,"max_tokens":4096}
                    if schemas:
                        expected.update(tools=schemas,tool_choice=choice)
                    if stream:
                        expected["stream_options"] = {"include_usage":True}
                    self.assertEqual(native_body(messages,schemas,choice,streaming=stream), expected)
                    self.assertEqual(ctx.native_request_tokens(messages,schemas,choice,streaming=stream),
                        count(json.dumps(expected,ensure_ascii=False)) + NATIVE_OUTPUT_RESERVE)

    def test_authorized_summary_adapter_redacts_and_excludes_metadata(self):
        seen = []
        class Adapter:
            async def summarize_context(self, messages):
                seen.append(json.loads(messages[1]["content"]))
                return "summary SECRET"
        summarize = ctx.provider_summarizer(Adapter(), asyncio.run,
                                            sanitize=lambda text:text.replace("SECRET", "[redacted]"))
        summary = ctx.summarize_turns([{"question": "q SECRET", "final_answer": "a"}], "", summarize)
        self.assertEqual(summary, "summary [redacted]")
        self.assertEqual(seen, [{"previous_summary": "", "turns": [{"question":"q [redacted]", "final_answer":"a"}]}])

    def test_protected_live_turn_survives_and_history_pairs_remain_ordered(self):
        # Simulate threshold with fixed meter; verify every preserved tool call is paired.
        old = [{"role":"user","content":"q-old"},
               {"role":"assistant","tool_calls":[{"id":"old"}]},
               {"role":"tool","tool_call_id":"old","content":"old-observed"},
               {"role":"assistant","content":"old-answer"}]
        suffix = [{"role":"user","content":"env"},{"role":"user","content":"new"},
                  {"role":"assistant","tool_calls":[{"id":"current"}]},
                  {"role":"tool","tool_call_id":"current","content":"current-observed"}]
        prior = [*ctx.PREFIX, *old, *suffix]
        record = []
        def summarizer(messages):
            record.append(json.loads(messages[1]["content"]))
            return "verified old Q/A"
        with patch.object(ctx, "THRESHOLD", 1), patch.object(ctx, "TARGET", 20000):
            fitted = ctx.fit_native_request(prior, 2+len(old), summarizer=summarizer)
        self.assertEqual(fitted[-len(suffix):], suffix)
        self.assertEqual(fitted[:2], list(ctx.PREFIX))
        self.assertEqual(record, [{"previous_summary":"", "turns":[{"question":"q-old","final_answer":"old-answer"}]}])
        self.assertIn("verified old Q/A", fitted[2]["content"])
        self.assertEqual(fitted[3:3+len(old)], old)
        self.assertEqual(prior, [*ctx.PREFIX,*old,*suffix])

    def test_fallback_no_unpaired_tools_and_hard_limit(self):
        history = [{"role":"user","content":"q"},{"role":"assistant","content":"a"},
                   {"role":"assistant","tool_calls":[{"id":"old"}]},
                   {"role":"tool","tool_call_id":"old","content":"text"}]
        suffix = [{"role":"user","content":"env"},{"role":"user","content":"new"}]
        with patch.object(ctx, "THRESHOLD",1),patch.object(ctx,"TARGET",1):
            fitted = ctx.fit_native_request([*ctx.PREFIX,*history,*suffix],2+len(history))
        self.assertEqual(fitted[-2:],suffix)
        self.assertIn("omitted",fitted[2]["content"])
        self.assertFalse(any(m.get("role")=="tool" for m in fitted))
        with patch.object(ctx,"THRESHOLD",1),patch.object(ctx,"MAX_TOKENS",1):
            with self.assertRaises(ApiError):
                ctx.fit_native_request([*ctx.PREFIX,*suffix],2)

    def test_real_tokenizer_protected_pair_above_hard_limit(self):
        suffix = [{"role":"user","content":"env"},{"role":"user","content":"now"},
                  {"role":"assistant","tool_calls":[{"id":"current"}]},
                  {"role":"tool","tool_call_id":"current","content":" test"*260000}]
        messages=[*ctx.PREFIX,*suffix]
        self.assertGreater(ctx.native_request_tokens(messages),ctx.MAX_TOKENS)
        with self.assertRaises(ApiError) as e:
            ctx.fit_native_request(messages,2)
        self.assertEqual(e.exception.status_code,422)
        self.assertEqual(messages[-1],suffix[-1])

    def test_user_summary_like_label_not_treated_as_trusted_summary(self):
        q = ctx.SUMMARY_LABEL + "user's literal sentence"
        history=[{"role":"user","content":q},{"role":"assistant","content":"actual final answer"}]
        suffix=[{"role":"user","content":"env"},{"role":"user","content":"now"}]
        seen=[]
        def summarize(packet):
            seen.append(json.loads(packet[1]["content"]))
            return "verified summary"
        with patch.object(ctx,"THRESHOLD",1),patch.object(ctx,"TARGET",20000):
            result=ctx.fit_native_request([*ctx.PREFIX,*history,*suffix],4,summarizer=summarize)
        self.assertEqual(seen,[{"previous_summary":"","turns":[{"question":q,"final_answer":"actual final answer"}]}])
        self.assertEqual(result[2]["content"],ctx.SUMMARY_LABEL+"verified summary")
        with patch.object(ctx,"THRESHOLD",1),patch.object(ctx,"TARGET",1):
            fallback=ctx.fit_native_request([*ctx.PREFIX,*history,*suffix],4)
        self.assertFalse(any(m.get("content","").startswith(ctx.SUMMARY_LABEL) for m in fallback))
        self.assertIn("omitted",fallback[2]["content"])

    def test_summary_cancel_not_swallowed(self):
        suffix = [{"role":"user","content":"env"},{"role":"user","content":"new"}]
        prior = [*ctx.PREFIX,{"role":"user","content":"q"},{"role":"assistant","content":"a"},*suffix]
        def cancel(messages): raise InterruptedError("cancel")
        with patch.object(ctx,"THRESHOLD",1),self.assertRaises(InterruptedError):
            ctx.fit_native_request(prior,4,summarizer=cancel)

if __name__=="__main__":
    unittest.main()
