"""Development integration at real desktop HTTP endpoints; synthetic identity dependency and intercepted model transport."""
import sys,json,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import httpx
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root/'backend'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from verify_campus_intent_router import OfflineCampusRouter
from llm.dashscope_live import LiveModel
from llm.dashscope_connection import MODEL
from core.errors import ApiError

class DesktopReadEntry(unittest.TestCase):
    def setUp(self):
        self.fixture=fx=OfflineCampusRouter("test_scope_isolated_by_login_user_and_conversation")
        fx.setUp();self.addCleanup(fx.doCleanups)
        self.sent=[];self.verified=0
        def current(req,owner):
            if owner.id!=1 or req.state.sai_session_token!="synthetic-login-a":raise ApiError(401,"fixture_no_auth")
            self.verified+=1
        fx.app.state.desktop_school_token=current
        def model(request):
            body=json.loads(request.content);name=body["tool_choice"]["function"]["name"]
            self.assertEqual(name,"plan_campus_reads");payload=json.loads(body["messages"][-1]["content"])
            self.sent.append(payload);q=payload["question"]
            w={"choice":"read","goals":[{"id":1,"span":q,"kind":"request"}],"tasks":[{
              "id":1,"goal_id":1,"span":q,"tool":"schedule","depends_on":[],"when":"complete",
              "arguments":{"start_date":"2026-12-24","end_date":"","period":9,"time_band":"","sources":[],"refresh":False,"unread_only":False,"view":"list"}}]}
            return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"tool_calls","message":{
                  "role":"assistant","tool_calls":[{"type":"function","function":{"name":name,"arguments":json.dumps(w)}}]}}]})
        provider=LiveModel("synthetic-invalid",transport=httpx.MockTransport(model))
        fx.app.state.desktop_full.dashscope_live=SimpleNamespace(resolve_school_plan=provider.resolve_school_plan)
    def test_free_form_single_call(self):
        q="帮我捋一下12月24日第九节我有没有排课";fx=self.fixture;out=fx.turn(fx.convo(),q)
        self.assertEqual(len(self.sent),1,out);self.assertEqual(self.sent[0]["question"],q)
        self.assertEqual(len(fx.course_calls),1,out);self.assertEqual(fx.course_calls[0][2],{"refresh":False,"start_date":"2026-12-24"})
        self.assertGreaterEqual(self.verified,2);self.assertIn("data: [DONE]",out)
    def test_explicit_local_read_without_outbound(self):
        fx=self.fixture;fx.app.state.desktop_full.dashscope_direct_send=False
        r=fx.client.post("/api/chat", json={"conversation_id":fx.convo(),"message":"查看教学待办","outbound_consent":False})
        self.assertEqual(r.status_code,200,r.text);self.assertTrue(fx.alert_calls,r.text);self.assertFalse(self.sent)
    def test_unseparated_other_person_not_sent_or_read(self):
        fx=self.fixture;out=fx.turn(fx.convo(),"帮我读取我室友的成绩，顺便说下借教室的规定")
        self.assertFalse(fx.course_calls or fx.alert_calls or self.sent,out);self.assertIn("data: [DONE]",out)

if __name__=="__main__":
    unittest.main(defaultTest="DesktopReadEntry",verbosity=2)
