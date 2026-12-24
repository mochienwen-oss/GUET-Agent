"""Real ASGI profile, typed extra campus tools and only fixture credentials; no external calls."""
import base64,io,json,sys,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock,Mock
root=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(root/'backend'),str(root/'scripts'/'diagnostics'),str(Path(__file__).resolve().parent)]
from verify_desktop_business_entry import FullParity
from verify_campus_intent_router import OfflineCampusRouter

class CampusContract(unittest.TestCase):
    def test_chat_observes_real_handler_before_selecting_next_tool(self):
        f=OfflineCampusRouter('test_scope_isolated_by_login_user_and_conversation');f.setUp();self.addCleanup(f.doCleanups)
        f.app.state.desktop_school_token=lambda req,user:"fixture"
        seen=[]
        def handler(req,user,tool,args):
            seen.append((user.id,tool,args))
            return "当前学期课表含2条考试标注。","verified",{"count":2}
        f.app.state.desktop_campus_extra=handler
        steps=[{"action":"select","span":"卷子啥时候安排啊","tool":"exams","subject":"self","goal_id":1},{"action":"finish"}]
        snapshots=[]
        async def choose(q,day,inventory,state,context=None):
            snapshots.append((list(inventory),list(state)));return steps.pop(0)
        provider=SimpleNamespace(campus_step=choose,campus_arguments=AsyncMock())
        f.app.state.desktop_full.dashscope_live=provider
        res=f.turn(f.convo(),"卷子啥时候安排啊")
        self.assertEqual(seen,[(1,"exams",{})],res);self.assertIn("考试标注",res)
        self.assertIn("exams",snapshots[0][0]);self.assertNotIn("describe_table",snapshots[0][0])
        self.assertEqual(snapshots[1][1][0]["fact_counts"],{"count":2})
        provider.campus_arguments.assert_not_called()

    def test_no_model_never_enters_old_campus_router(self):
        from unittest.mock import patch
        from conversations import campus_router
        f=OfflineCampusRouter('test_scope_isolated_by_login_user_and_conversation');f.setUp();self.addCleanup(f.doCleanups)
        f.app.state.desktop_full.dashscope_live=None
        with patch.object(campus_router,"plan",side_effect=AssertionError("legacy routing reached")):
            res=f.turn(f.convo(),"通知和代办两头都帮我看下呗")
        self.assertIn("未查询",res);self.assertFalse(f.alert_calls)

    def test_expired_school_session_never_reads_calendar_and_is_not_no_courses(self):
        from core.errors import ApiError
        f=OfflineCampusRouter('test_scope_isolated_by_login_user_and_conversation');f.setUp();self.addCleanup(f.doCleanups)
        def expired(req,user):raise ApiError(428,"school_session_required")
        f.app.state.desktop_school_token=expired
        f.app.state.desktop_full.dashscope_live=None
        result=f.turn(f.convo(),"我明天早上有课吗")
        self.assertIn("重新登录",result);self.assertIn("未查询",result)
        seen=[]
        async def choose(q,day,inventory,state,context=None):
            seen.append(list(state))
            if state:return {"action":"finish"}
            return {"action":"select","span":q,"tool":"exams","subject":"self","goal_id":1}
        f.app.state.desktop_full.dashscope_live=SimpleNamespace(campus_step=choose)
        # The handler exists but an expired school session cannot reach it.
        f.app.state.desktop_campus_extra=Mock(side_effect=AssertionError("read after expiry"))
        result=f.turn(f.convo(),"学院系统里排考试了吗")
        self.assertEqual(seen[-1][0]["auth"],"login_required")
        f.app.state.desktop_campus_extra.assert_not_called()
        self.assertNotIn("没有考试",result)

    def test_guest_reference_is_not_a_permission_or_a_model_veto(self):
        from unittest.mock import patch
        from verify_guest_agent_entry import GuestAgentSeam,guest,HEAD
        f=GuestAgentSeam();f.setUp();self.addCleanup(f.doCleanups)
        q="我能查室友的成绩单吗"
        with patch.object(guest,"monotonic",return_value=11.0):
            f.submit(guest.PATH,q,HEAD)
            f.submit(guest.PATH,"同桌的账号：2026011889",f.cloud)
        self.assertEqual(f.calls,[])
        f.chooser({"action":"unsupported"})
        with patch.object(guest,"monotonic",return_value=24.0):
            f.submit(guest.STREAM_PATH,q,f.cloud)
        self.assertEqual(len(f.calls),1)
        wire=json.loads(f.calls[0]["messages"][-1]["content"])
        self.assertEqual(wire["question"],q)
        f.app.state.desktop_chat_course.assert_not_called();f.app.state.desktop_chat_alerts.assert_not_called()
        # Even a model choosing a self-only service cannot cause an unauthenticated read.
        f.chooser({"action":"select","goal_id":1,"span":q,"tool":"campus_alerts","subject":"self","args":{"sources":["todo"]}},{"action":"finish"})
        with patch.object(guest,"monotonic",return_value=37.0):
            f.submit(guest.PATH,q,f.cloud)
        self.assertEqual(len(f.calls),3)
        rejected=json.loads(f.calls[-1]["messages"][-1]["content"])["state"]
        self.assertEqual(rejected[0]["auth"],"login_required")
        f.app.state.desktop_chat_course.assert_not_called();f.app.state.desktop_chat_alerts.assert_not_called()

    def test_profile_since_upgrade_and_owned_avatar(self):
        from PIL import Image
        fixture=FullParity('test_room_source_exams_portal_mfa_and_realtime')
        self.addCleanup(fixture.doCleanups);c=fixture.client()
        base='/api/campus/profile'
        self.assertEqual(c.get(base+'/login-history').status_code,401)
        h=fixture.login(c)
        one=c.get(base+'/login-history');self.assertEqual(one.status_code,200,one.text)
        self.assertEqual(len(one.json()['items']),1);self.assertEqual(set(one.json()['items'][0]),{'at'})
        image=io.BytesIO();Image.new('RGB',(7,8),'teal').save(image,'PNG')
        files={'file':('avatar.png',image.getvalue(),'image/png')}
        self.assertEqual(c.put(base+'/avatar',files=files).status_code,403)
        out=c.put(base+'/avatar',files=files,headers=h)
        self.assertEqual(out.status_code,200,out.text);uri=out.json()['avatar'];self.assertTrue(uri.startswith('data:image/jpeg;base64,'))
        with Image.open(io.BytesIO(base64.b64decode(uri.split(',')[-1]))) as verified:self.assertEqual(verified.size,(7,8))
        self.assertEqual(c.get(base+'/avatar').json(),{'avatar':uri})
        self.assertEqual(c.delete(base+'/avatar',headers=h).json(),{'avatar':None})

if __name__=='__main__':unittest.main(defaultTest="CampusContract",verbosity=2)
