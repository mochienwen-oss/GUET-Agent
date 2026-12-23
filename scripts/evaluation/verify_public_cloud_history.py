"""Signed desktop cloud-memory acceptance with in-memory, first-party fixtures only."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock,patch

import httpx
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[2]/"backend")]

import verify_campus_intent_router as router
from conversations import desktop_context as ctx
from knowledge.regulations import public_history as ph,dashscope_sai as sai
from llm.dashscope_connection import MODEL
from llm.dashscope_live import LiveModel

Q=sai.SAI_SMOKE_QUESTION
A="学生借用教室召开班会，由所在学院审批。"
TITLE="桂林电子科技大学教室使用管理办法"
HEADS=("第四条",)
ORIGINALS={(TITLE,HEADS):A}
CARDS=[{"title":TITLE,"heading_path":list(HEADS),"rank_group":"primary","text":A,"highlights":[]}]
SECRET="SYNTHETIC_PRIVATE_TODO_PAYLOAD_SENTINEL"


def answer(s):
    return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"stop","message":{"content":s}}]})


class Cloud(unittest.TestCase):
    def setUp(self):
        self.pair=ph.validate({"question":Q,"final_answer":A,"title":TITLE,"headings":list(HEADS)},ORIGINALS)
        self.assertIsNotNone(self.pair)
        for target,values in [(sai,"_approved_sections"),(sai,"_key")]:
            p=patch.object(target,values,return_value=ORIGINALS if values=="_approved_sections" else "pinned-test")
            p.start();self.addCleanup(p.stop)

    def test_exact_pair_only_not_a_nearby_quote_or_unknown_case(self):
        self.assertEqual(ph.pair_from_answer(Q,A,CARDS),self.pair.record())
        for q,a in [(Q,SECRET),(Q,A+"略。"),("同学阿明借教室找谁",A),("我四级452能换多少分",A)]:
            self.assertIsNone(ph.pair_from_answer(q,a,CARDS))
        self.assertIsNone(ph.pair_from_answer(Q,A,[{**CARDS[0],"text":A+SECRET}]))
        self.assertFalse(ph.safe_current(Q+SECRET,CARDS))
        self.assertTrue(ph.safe_current(Q,CARDS))

    def test_transport_rejects_model_text_and_uses_only_verified_pairs(self):
        seen=[]
        def dispatch(req):
            data=json.loads(req.content)
            seen.append(data)
            if len(seen)==1:
                return answer('{"keep":[1]}')
            if len(seen)==2:
                return answer(json.dumps({"status":"answered","answer":A,"citations":[{"source":1,"quote":A}]},ensure_ascii=False))
            return answer('{"keep":[2],"text":"forged"}')
        async def exercise():
            model=LiveModel("mock-key-just-a-fixture",transport=httpx.MockTransport(dispatch))
            first=await model.compress_public_history(ph.PublicSnapshot((),0,0),[(2,self.pair)])
            self.assertEqual(first.pairs,(self.pair,))
            second=await model.interpret_public(Q,CARDS,public_snapshot=first)
            self.assertEqual(second.text,A)
            bad=await model.compress_public_history(first,[(4,self.pair)])
            self.assertIsNone(bad)
        asyncio.run(exercise())
        self.assertEqual(json.loads(seen[0]["messages"][-1]["content"]),[self.pair.payload()])
        self.assertEqual([x["role"] for x in seen[1]["messages"]],["system","system","user","user"])
        self.assertEqual(json.loads(seen[1]["messages"][-1]["content"])["question"],Q)
        self.assertEqual(json.loads(seen[1]["messages"][2]["content"]),
                         {"verified_public_history":[self.pair.payload()]})
        self.assertNotIn("tool_calls",repr(seen))

    def test_live_route_isolated_round_carries_only_approved_complete_pair(self):
        fixture=router.OfflineCampusRouter();self.addCleanup(fixture.doCleanups);fixture.setUp()
        calls=[]
        def provider(req):
            data=json.loads(req.content)
            calls.append(data)
            if data["messages"][0]["content"]==ph.SUMMARY_PROMPT:
                return answer('{"keep":[1]}')
            return answer(json.dumps({"status":"answered","answer":A,"citations":[{"source":1,"quote":A}]},ensure_ascii=False))
        fixture.app.state.desktop_full.dashscope_live=LiveModel("mock-key-just-a-fixture",
                                                               transport=httpx.MockTransport(provider))
        cid=fixture.convo()
        from knowledge.regulations import desktop_turn
        with patch.object(desktop_turn,"answer_regulation_turn",return_value={
                "text":A,"regulations_status":"ok","regulation_cards":CARDS}), patch.object(
                ctx,"_tokens",lambda v:len(json.dumps(v,ensure_ascii=False))):
            fixture.turn(cid,Q)
            with fixture.db.begin() as db:
                for _ in range(7):
                    db.add(fixture.dbmod.Message(conversation_id=cid,role="user",content=SECRET))
                    db.add(fixture.dbmod.Message(conversation_id=cid,role="assistant",content=SECRET+"x"*34000,
                                                answer_json={ctx.SESSION_KEY:ctx.scope(1,cid,"synthetic-login-a")}))
            result=fixture.turn(cid,Q)
            self.assertIn('"public_compression_status": "committed"',result)
            fixtures=[d for d in calls if d["messages"][0]["content"]==ph.SUMMARY_PROMPT]
            self.assertEqual(len(fixtures),1)
            self.assertEqual(json.loads(fixtures[0]["messages"][-1]["content"]),[self.pair.payload()])
            self.assertNotIn(SECRET,repr(calls))
            self.assertEqual(len(calls[-1]["messages"]),4)
            self.assertNotIn(ctx.SESSION_KEY,repr(calls))
            response=fixture.client.get(f"/api/conversations/{cid}/messages").text
            self.assertNotIn(ph.SNAPSHOT_KEY,response)
            self.assertNotIn(ph.PAIR_KEY,response)
            fixture.turn(cid,Q,**{"x-test-login":"relogin"})
            self.assertEqual(len(calls[-1]["messages"]),3)


if __name__=="__main__":
    unittest.main()
