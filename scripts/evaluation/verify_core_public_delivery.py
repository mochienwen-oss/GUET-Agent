"""Synthetic public answer contract; network and release database are not required."""
import asyncio,json,os,sys,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
os.environ["DATABASE_URL"]="sqlite:///:memory:"
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from knowledge.regulations import claim_delivery as cd
from knowledge.regulations.dashscope_sai import apply_answer
from llm import business_response as br
Q="我预计选9门，限额多少？还有，最多能选几门？"
A="每次选报课程最多可以选8门。"
cards=[dict(title="演示",heading_path=["范围"],text=A,highlights=[])]
def claims(q=Q):
    return {"goals":[{"id":1,"span":q.split("还有")[0],"status":"supported"},
                     {"id":2,"span":"还有，最多能选几门？","kind":"restatement","ref":1,"status":"unknown"}],
        "claims":[{"goal_id":1,"evidence_id":1,"quote":A,"text":"你计划选9门，超出原文8门的上限。","premises":["我预计选9门"]}]}
def prep(x,q=Q):return cd.prepare(json.dumps(x,ensure_ascii=False),q,cards)
class Contract(unittest.IsolatedAsyncioTestCase):
    async def verified(self,x,verdict,q=Q):
        with patch.object(br,"_call",AsyncMock(return_value=verdict)):
            return await cd.finish(None,prep(x,q),q,cards)
    async def test_conditional_premise_and_restated_ask(self):
        out=await self.verified(claims(),cd.Review(verdicts=[cd.Judgment(claim=1,supported=True)]))
        self.assertIn("9门",out.text);self.assertNotIn("未能证实",out.text);self.assertEqual(len(out.spans),1)
    async def test_unbound_premise(self):
        x=claims();x["claims"][0]["premises"]=["我打算选19门"];x["claims"][0]["text"]="19门超过上限。"
        _,good,_=prep(x);self.assertFalse(good)
    async def test_cannot_promote_a_user_number_to_policy_limit(self):
        x=claims();x["claims"][0]["text"]="条文规定选课最多9门。"
        _,good,_=prep(x);self.assertFalse(good)
    async def test_cannot_reverse_published_numeric_limit(self):
        x=claims();x["claims"][0]["text"]="每次必须至少选8门。"
        _,good,_=prep(x);self.assertFalse(good)
    async def test_mismatched_unit(self):
        x=claims();x["claims"][0]["text"]="8个月才允许。"
        _,good,_=prep(x);self.assertFalse(good)
    async def test_service_error_not_a_policy_gap(self):
        out=await self.verified(claims(),None)
        self.assertIn("核证",out.text);self.assertNotIn("未能证实",out.text)
        result=apply_answer({"regulation_cards":cards,"text":"","regulations_status":"ok"},out)
        self.assertEqual(result["regulation_cards"][0]["text"],A)
    async def test_unknown_not_a_verifier_outage(self):
        q="窗口从什么时候开始？";x={"goals":[dict(id=1,span=q,status="unknown")],"claims":[]}
        out=await self.verified(x,None,q);self.assertIn("原文",out.text);self.assertNotIn("核证服务",out.text)
    async def test_rejected_polarity_is_not_supported(self):
        out=await self.verified(claims(),cd.Review(verdicts=[cd.Judgment(claim=1,supported=False)]))
        self.assertFalse(out.spans);self.assertNotIn("超出",out.text)
class Identity(unittest.TestCase):
    def test_version_binding_and_ambiguous_legacy(self):
        from knowledge.regulations import dashscope_sai as sai
        from unittest.mock import patch
        common=dict(title="同名资料",text="这一段正文相同，发布批次不同。",heading_path=["同条"])
        def card(v):return dict(**common,doc_id="policy",version_id=v,section_id="sec-"+v)
        originals=sai.ApprovedSources([card("v1"),card("v2")])
        with patch.object(sai,"_approved_sections",return_value=originals),patch.object(sai,"_key",return_value="test"):
            self.assertTrue(sai.verified_source(card("v1")));self.assertTrue(sai.verified_source(card("v2")))
            self.assertFalse(sai.verified_source({**card("v1"),"section_id":"sec-v2"}))
            self.assertFalse(sai.verified_source(common));self.assertFalse(sai.verified_source({**common,"doc_id":"policy"}))
            self.assertFalse(sai.verified_source({**card("v2"),"text":"伪造原文"}))

class FullTransport(unittest.IsolatedAsyncioTestCase):
    async def test_mocked_generation_and_verification_http(self):
        from knowledge.regulations import dashscope_sai as sai
        from llm.dashscope_live import LiveModel
        from llm.dashscope_connection import MODEL
        import httpx
        d=claims();d["goals"][0]["status"]="partial"
        seen=[]
        def response(req):
            body=json.loads(req.content);seen.append(body)
            if "tools" not in body:
                return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"stop","message":{"content":json.dumps(d,ensure_ascii=False)}}]})
            name=body["tools"][0]["function"]["name"]
            return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","tool_calls":[{"id":"s1","type":"function","function":{"name":name,"arguments":json.dumps({"verdicts":[{"claim":1,"supported":True}]})}}]}}]})
        m=LiveModel("test-fixture-not-real",transport=httpx.MockTransport(response))
        payload=json.dumps({"question":Q,"sources":[{"source":1,"rank_group":"primary","title":"演示","headings":["范围"],"original":A}]},ensure_ascii=False)
        prepared=await sai.request(payload,cards,key=m._key,tls=m._tls,transport=m._transport)
        result=await cd.finish(m,prepared,Q,cards);self.assertIn("9门",result.text)
        self.assertEqual(len(seen),2);self.assertEqual(seen[1]["tool_choice"]["function"]["name"],"check_goal_support")
        self.assertNotIn("账号",json.loads(seen[1]["messages"][-1]["content"])["sources"][0]["original"])
if __name__=="__main__":unittest.main()
