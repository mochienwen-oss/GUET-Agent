"""Desktop ASGI and actual business callbacks, deterministic model decisions; no real account or provider."""
import json,sys,unittest
from pathlib import Path
from types import SimpleNamespace
root=Path(__file__).resolve().parents[2];sys.path[:0]=[str(root/'backend'),str(Path(__file__).resolve().parent)]
from verify_campus_intent_router import OfflineCampusRouter
from core.errors import ApiError

class CampusAgentEntry(unittest.TestCase):
 def setUp(self):
    self.f=f=OfflineCampusRouter("test_scope_isolated_by_login_user_and_conversation")
    f.setUp();self.addCleanup(f.doCleanups)
    def owner(req,user):
        if req.state.sai_session_token!="synthetic-login-a" or user.id!=1:raise ApiError(401,"no_fake_login")
    f.app.state.desktop_school_token=owner
    self.frames=[];self.actions=[]
    async def choose(q,day,m,state):
        self.frames.append((q,state));return self.actions.pop(0)
    f.app.state.desktop_full.dashscope_live=SimpleNamespace(campus_step=choose)
 def test_observe_before_next_action(self):
    p="能瞅瞅明儿课室里有没有我的安排";n="要是得去，就再翻下教务消息";q=p+"；"+n
    self.actions=[dict(action="select",goal_id=1,tool="schedule",subject="self",span=p,args={"window":{"kind":"dates","start":{"kind":"day_offset","offset":1}}}),
                  dict(action="select",goal_id=2,tool="campus_alerts",subject="self",span=n,args={"sources":["notification"]},observation_goal=1,when="has_courses"),
                  dict(action="finish")]
    out=self.f.turn(self.f.convo(),q)
    self.assertEqual(len(self.frames),3,out)
    self.assertEqual(self.frames[1][1][0]["has_courses"],True)
    self.assertEqual(len(self.f.course_calls),1);self.assertEqual(self.f.alert_calls[0][1],("notification",))
 def test_followup_uses_previous_target_without_a_trigger_phrase(self):
    cid=self.f.convo();a="烦请看下明日的课表";b="第八节单拿出来"
    self.actions=[dict(action="select",goal_id=4,tool="schedule",subject="self",span=a,args={"window":{"kind":"dates","start":{"kind":"day_offset","offset":1}}}),dict(action="finish")]
    self.f.turn(cid,a)
    self.actions=[dict(action="revise",goal_id=4,ref_goal=4,tool="schedule",subject="self",span=b,args={"period":8}),dict(action="finish")]
    out=self.f.turn(cid,b)
    self.assertEqual(len(self.f.course_calls),2,out)
    self.assertEqual(self.f.course_calls[0][2]["start_date"],self.f.course_calls[1][2]["start_date"])
    self.assertEqual(self.frames[2][1][0]["goal_id"],4)
    self.assertNotIn("离线第一节",repr(self.frames))
 def test_untrusted_goal_and_other_user_rejected(self):
    q="看下一项";self.actions=[dict(action="revise",goal_id=5,ref_goal=5,tool="schedule",subject="self",span=q,args={"period":1})]
    self.f.turn(self.f.convo(),q);self.assertFalse(self.f.course_calls)
 def test_public_tool_and_private_login_error_can_coexist(self):
    from unittest.mock import patch
    from knowledge.regulations.desktop_turn import PublicReply
    q="请问重修可以免听吗；再看看明日课表";a,b=q.split("；")
    self.actions=[dict(action="select",goal_id=2,tool="public_policy",subject="public",span=a),
                  dict(action="select",goal_id=3,tool="schedule",subject="self",span=b,args={"window":{"kind":"dates","start":{"kind":"day_offset","offset":1}}}),dict(action="finish")]
    self.f.app.state.desktop_school_token=lambda *args:(_ for _ in ()).throw(ApiError(401,"school_session_required"))
    seen=[]
    async def acquire(query,**kw):
        seen.append((query,kw["selection"].clause));return PublicReply({"text":"本地公开依据测试","regulations_status":"not_found","regulation_cards":[]})
    with patch.object(PublicReply,"acquire",side_effect=acquire):
        out=self.f.turn(self.f.convo(),q)
    self.assertEqual(seen,[(a,a)],out);self.assertFalse(self.f.course_calls);self.assertIn("本地公开依据测试",out)
    self.assertEqual(self.frames[-1][1][-1]["auth"],"login_required")
 def test_multi_goal_evidence_obeys_existing_window(self):
    from conversations.campus_agent import Outcome,_reply
    def group(start):
        return Outcome({"text":str(start),"regulations_status":"ok","regulation_cards":[{"doc_id":"d","version_id":"v","section_id":str(i),"text":str(i),"title":"d"} for i in range(start,start+6)]},"verified")
    out=_reply([group(0),group(6)])
    self.assertLessEqual(len(out["regulation_cards"]),8)
    self.assertEqual(out["regulations_status"],"partial")
    self.assertNotIn("\n\n6",out["text"])
    out=_reply([Outcome({"text":"A","regulations_status":"not_found","regulation_cards":[]},"no_data"),Outcome({"text":"B","regulations_status":"clarify","regulation_cards":[]},"needs_user")])
    self.assertNotIn(out["regulations_status"],("ok","partial"))
if __name__=="__main__":unittest.main(defaultTest="CampusAgentEntry",verbosity=2)
