"""Signed desktop POST /api/chat context window acceptance; SQLite and model fixtures only."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_campus_intent_router as routing_fixture
from conversations import desktop_context as ctx


def frames(stream):
    return [json.loads(line[6:]) for line in stream.splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"]


class DesktopContextRoute(unittest.TestCase):
    def setUp(self):
        self.fixture = routing_fixture.OfflineCampusRouter()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.cid = self.fixture.convo()
        self.db = self.fixture.db
        self.Message = self.fixture.dbmod.Message
        # Deterministic total high enough to exercise real 206400/167700 thresholds.
        meter = patch.object(ctx, "_tokens", lambda v: len(json.dumps(v, ensure_ascii=False)))
        meter.start()
        self.addCleanup(meter.stop)

    def seed(self, *, tag="first"):
        with self.db.begin() as db:
            db.add(self.Message(conversation_id=self.cid, role="user", content=f"draft-{tag}"))
            for i in range(10):
                db.add(self.Message(conversation_id=self.cid, role="user", content=f"question-{tag}-{i}"))
                db.add(self.Message(conversation_id=self.cid, role="assistant",
                                    content=f"final-{tag}-{i}-" + ("x" * 22000),
                                    answer_json={"tool": "RAW_TOOL_PAYLOAD_SENTINEL",
                                                 ctx.SESSION_KEY:ctx.scope(1,self.cid,"synthetic-login-a")}))

    def send(self, **headers):
        result = self.fixture.turn(self.cid, "\u67e5\u4e00\u4e0b\u4eca\u5929\u7684\u8bfe\u8868", **headers)
        return next(frame for frame in frames(result) if frame.get("type") == "context_usage")

    def test_fallback_preserves_originals_and_never_claims_summary(self):
        self.seed()
        first = self.send()
        self.assertEqual(first["compression_status"], "fallback")
        self.assertFalse(first["compressed"])
        self.assertEqual(first["mode"], "local")
        self.assertEqual(first["compression_threshold_tokens"], 206400)
        self.assertLessEqual(first["used_tokens"], 167700)
        self.fixture.assert_local()
        with self.db() as db:
            self.assertEqual(db.query(self.Message).count(), 23)
            for row in db.query(self.Message):
                self.assertNotIn(ctx.SNAPSHOT_KEY, row.answer_json or {})

    def test_model_rounds_are_atomic_and_checkpoint_is_backend_only(self):
        self.seed()
        summary = Mock(side_effect=["obsolete preferences", "corrected preferences"])
        self.fixture.app.state.desktop_local_summarizer = summary
        first = self.send()
        self.assertTrue(first["compressed"])
        self.assertEqual(first["compression_round"], 1)
        request = json.loads(summary.call_args.args[0][1]["content"])
        self.assertFalse(request["previous_summary"])
        self.assertTrue(request["turns"][0]["question"].startswith("question-first-0"))
        self.assertTrue(request["turns"][0]["final_answer"].startswith("final-first-0"))
        self.assertEqual([p["question"] for p in request["turns"]],[f"question-first-{i}" for i in range(10)])
        self.assertNotIn("draft-first", repr(request))
        self.assertNotIn("RAW_TOOL_PAYLOAD_SENTINEL", repr(request))
        self.seed(tag="second")
        second = self.send()
        self.assertEqual(second["compression_round"], 2)
        request = json.loads(summary.call_args.args[0][1]["content"])
        self.assertEqual(request["previous_summary"], "obsolete preferences")
        self.assertNotIn("question-first-0", repr(request))
        with self.db() as db:
            records = db.query(self.Message).filter_by(role="assistant").all()
            values = [r.answer_json[ctx.SNAPSHOT_KEY] for r in records if ctx.SNAPSHOT_KEY in (r.answer_json or {})]
        self.assertEqual([v["round"] for v in values], [1, 2])
        self.assertNotIn("synthetic-login-a", repr(values))
        response = self.fixture.client.get(f"/api/conversations/{self.cid}/messages")
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(ctx.SNAPSHOT_KEY, response.text)
        self.assertNotIn(ctx.SESSION_KEY, response.text)
        self.assertNotIn("corrected preferences", response.text)
        self.fixture.assert_local()

    def test_failed_model_does_not_commit_and_wrong_owner_is_rejected(self):
        self.seed()
        adapter = Mock(side_effect=RuntimeError("offline"))
        self.fixture.app.state.desktop_local_summarizer = adapter
        self.fixture.turn(self.cid, "\u67e5\u8bfe\u8868", status=404, **{"x-test-owner": "2"})
        adapter.assert_not_called()
        self.assertEqual(self.send()["compression_status"], "fallback")
        self.assertEqual(adapter.call_count, 1)
        self.assertFalse(self.send()["compressed"])

    def test_native_tool_pairs_are_real_local_only_and_filtered_by_session(self):
        self.send()
        with self.db() as db:
            row=db.query(self.Message).filter_by(role="assistant",conversation_id=self.cid).one()
            records=[{"id":row.id,"role":row.role,"content":row.content,"meta":row.answer_json}]
            rec=row.answer_json[ctx.TOOLS_KEY]
            self.assertEqual(rec["call"]["name"],"schedule")
            self.assertEqual(rec["result"]["value"][0],row.content)
            own=ctx.scope(1,self.cid,"synthetic-login-a")
            groups=ctx.native_pairs(records,own,"schedule")
            self.assertEqual(len(groups),1)
            self.assertEqual(groups[0].messages(),(rec["call"],rec["result"]))
            self.assertEqual(ctx.native_pairs(records,"other","schedule"),[])
            with self.assertRaises(ValueError):ctx.top_level_messages("ask", stage_tools=groups)
        listing=self.fixture.client.get(f"/api/conversations/{self.cid}/messages").text
        self.assertNotIn(ctx.TOOLS_KEY,listing)
        self.assertNotIn(ctx.SESSION_KEY,listing)
        self.fixture.assert_local()

    def test_relogin_does_not_reuse_raw_turns_or_summary(self):
        self.seed(tag="prior-login")
        summary = Mock(return_value="local fixture")
        self.fixture.app.state.desktop_local_summarizer = summary
        isolated = self.send(**{"x-test-login":"different-synthetic-login"})
        self.assertEqual(isolated["compression_round"], 0)
        self.assertLess(isolated["used_tokens"], 10000)
        summary.assert_not_called()
        self.assertTrue(self.send()["compressed"])
        self.fixture.assert_local()

    def test_batch_summary_covers_all_turns_and_is_all_or_nothing(self):
        rows=[r for i in range(6) for r in (
            {"id":2*i+1,"role":"user","content":f"q{i}"},
            {"id":2*i+2,"role":"assistant","content":"a"*38000,"meta":{}})]
        calls=[]
        def model(msgs):
            data=json.loads(msgs[1]["content"])
            self.assertEqual(data["previous_summary"],f"ok{len(calls)}" if calls else "")
            calls.extend(p["question"] for p in data["turns"])
            return f"ok{len(calls)}"
        model.context_tokens=50000
        value=ctx.prepare(rows,"new","seal",local_summarizer=model)
        self.assertEqual(calls,[f"q{i}" for i in range(6)])
        self.assertEqual(value.checkpoint["covered"],12)
        self.assertEqual(value.checkpoint["text"],"ok6")
        error=Mock(side_effect=["partial",RuntimeError("interrupted generation")]);error.context_tokens=50000
        failed=ctx.prepare(rows,"new","seal",local_summarizer=error)
        self.assertIsNone(failed.checkpoint)
        self.assertEqual(failed.round,0)
        self.assertEqual(failed.status,"fallback")
        self.assertNotIn("partial",repr(failed.messages))

    def test_snapshot_scope_and_complete_tool_units(self):
        own = ctx.scope(1, 2, "login")
        active = ctx.ToolPair(4, {"role": "assistant", "tool_calls": [{"id": "keep"}]},
                              ({"role": "tool", "tool_call_id": "keep", "content": "unchanged"},),
                              relevance=1, expires_at=2, active=True)
        stale = ctx.ToolPair(3, {"role": "assistant", "tool_calls": [{"id": "stale"}]},
                             ({"role": "tool", "tool_call_id": "stale", "content": "old"},),
                             relevance=0, expires_at=2)
        rows = [{"id": 1, "role": "user", "content": "a"},
                {"id": 2, "role": "assistant", "content": "b", "meta": {}},
                {"id": 3, "role": "user", "content": "c"},
                {"id": 4, "role": "assistant", "content": "d", "meta": {ctx.SNAPSHOT_KEY: {
                    "scope": own, "covered": 2, "round": 1, "text": "first summary"}}}]
        good = ctx.prepare(rows, "current", own, tool_pairs=(stale, active), now=10)
        self.assertEqual(good.messages[:2], list(ctx.PREFIX))
        self.assertIn("first summary", good.messages[2]["content"])
        self.assertEqual(good.messages[-1], {"role": "user", "content": "current"})
        self.assertEqual(len(good.messages), 4)
        self.assertIn(stale, good.retained_tools)
        self.assertIn(active, good.retained_tools)
        self.assertNotIn(active.results[0], good.messages)
        staged = ctx.top_level_messages("current", "first summary", stage_tools=(active,))
        self.assertEqual(staged[-3:-1], [active.call, active.results[0]])
        other = ctx.prepare(rows, "current", ctx.scope(1, 2, "other"))
        self.assertNotIn("first summary", repr(other.messages))
        self.assertEqual(len(other.messages), 3)
        rows[3]["content"] = "z" * 210000
        compressed = ctx.prepare(rows, "current", own, tool_pairs=(stale, active), now=10)
        self.assertEqual(compressed.retained_tools, (active,))


if __name__ == "__main__":
    unittest.main()
