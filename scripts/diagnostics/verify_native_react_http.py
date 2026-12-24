"""Native ReAct request/observation/stop contract at actual desktop routes, no live services."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from verify_desktop_business_entry import FullParity
from datetime import datetime,timedelta
from unittest.mock import patch
from types import SimpleNamespace
from application import campus_real_local as impl
from application.campus_guest_chat import HEADER,CLOUD_HEADER,PATH
from llm.dashscope_live import LiveModel
from llm.dashscope_connection import MODEL
from conversations import routes
import json
import httpx
import unittest
from notifications.mail import BEIJING

class FixtureLease:
    def __init__(self,_):pass
    def close(self):pass

def calls(frame_id,tool,arguments):
    return {"role":"assistant","content":None,"tool_calls":[{"id":frame_id,"type":"function",
        "function":{"name":tool,"arguments":json.dumps(arguments)}}]}

def reply(message):
    return httpx.Response(200,json={"model":MODEL,"id":"fixture-completion","choices":[{
        "index":0,"message":message,"finish_reason":"tool_calls" if message.get("tool_calls") else "stop"}]})

class NativeHTTP(FullParity):
    def setup_model(self,decide):
        c=self.client()
        self.app.include_router(routes.router,prefix="/api")
        seen=[]
        def respond(req):
            body=json.loads(req.content);seen.append(body)
            return reply(decide(body))
        model=LiveModel("synthetic-no-cloud",transport=httpx.MockTransport(respond))
        profile=self.app.state.desktop_full
        object.__setattr__(profile,"dashscope_live",model)
        object.__setattr__(profile,"guest_cloud_token","a"*64)
        return c,seen
    def test_signed_observation_drives_next_native_call(self):
        future=datetime.now(BEIJING).date()+timedelta(days=2)
        def choose(body):
            obs=[json.loads(m["content"]) for m in body["messages"] if m["role"]=="tool"]
            if len(obs)==0:return calls("call_exam","exams",{})
            if len(obs)==1:
                row=next(v for v in obs[0]["data"]["items"] if v.get("when"))
                date=row["when"][:10]
                return calls("call_course","get_course_table",{"refresh":True,"start_date":date,"end_date":date})
            self.assertEqual(obs[-1]["data"]["date_range"],{"start_date":str(future),"end_date":str(future)})
            return {"role":"assistant","content":"已查询考试安排和考试当天的课表。"}
        c,seen=self.setup_model(choose);h=self.login(c)
        table=impl._synthetic_table
        def exam_fixture(term=None):
            data=table(term);data["activities"][0].update(isExam=True,examTime=f"{future} 14:30");return data
        with patch.object(routes,"ConversationLease",FixtureLease),patch.object(impl,"_synthetic_table",exam_fixture):
            res=c.post("/api/chat",json={"message":"先看看我最近的考试，查到日期后看当天课表。","outbound_consent":True},headers=h)
        self.assertEqual(res.status_code,200,res.text)
        self.assertIn("已查询考试安排和考试当天的课表",res.text)
        self.assertEqual(len(seen),3,res.text)
        self.assertEqual(seen[0]["tool_choice"],"auto")
        props=next(t["function"]["parameters"]["properties"] for t in seen[0]["tools"] if t["function"]["name"]=="get_course_table")
        self.assertEqual(set(props),{"refresh","semester_id","start_date","end_date"})
        self.assertEqual([m["tool_call_id"] for m in seen[-1]["messages"] if m["role"]=="tool"],["call_exam","call_course"])
        # No manufactured goal, condition or result summaries in the provider protocol.
        self.assertNotIn("choose_campus_step",json.dumps(seen,ensure_ascii=False))
    def test_guest_denial_and_natural_stop(self):
        def choose(body):
            observations=[m for m in body["messages"] if m["role"]=="tool"]
            if not observations:return calls("denied_call","get_course_table",{})
            self.assertEqual(observations[-1]["tool_call_id"],"denied_call")
            returned=json.loads(observations[-1]["content"]);self.assertEqual(returned["status"],"error")
            return {"role":"assistant","content":"需要登录本人校园账号后才能查看课表。"}
        c,seen=self.setup_model(choose)
        with patch.object(self.app.state,"desktop_native_tool",side_effect=AssertionError("unauthorized read")):
            res=c.post(PATH,json={"message":"看我的课程"},headers={HEADER:"v1",CLOUD_HEADER:"a"*64})
        self.assertEqual(res.status_code,200,res.text);self.assertIn("需要登录",res.json()["text"]);self.assertEqual(len(seen),2)
    def test_duplicate_write_uses_actual_receipt_and_history(self):
        from application import campus_memory
        from database.db import SessionLocal
        turn=[0]
        def choose(body):
            messages=body["messages"]
            if turn[0]==1:
                pairs=[m for m in messages if m["role"]=="tool"]
                self.assertTrue(any(m["tool_call_id"]=="pref_one" for m in pairs))
                # No synthetic plan/goal state gets transmitted between turns.
                return {"role":"assistant","content":"你已保存简洁回答偏好。"}
            results=[m for m in messages if m["role"]=="tool"]
            if not results:
                one=calls("pref_one","set_campus_preference",{"key":"answer_style","value":"brief"})
                two=calls("pref_two","set_campus_preference",{"key":"answer_style","value":"brief"})
                one["tool_calls"]+=two["tool_calls"]
                return one
            self.assertEqual([json.loads(m["content"]) for m in results][0],json.loads(results[1]["content"]))
            return {"role":"assistant","content":"已保存回答偏好。"}
        c,seen=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease),patch.object(campus_memory,"set_value",wraps=campus_memory.set_value) as setter:
            first=c.post("/api/chat",json={"message":"以后回答尽量简洁，记住这个偏好。","outbound_consent":True},headers=h)
            self.assertIn("已保存回答偏好",first.text)
            self.assertEqual(setter.call_count,1)
            cid=c.get("/api/conversations").json()[0]["id"]
            turn[0]=1
            second=c.post("/api/chat",json={"message":"我刚才让你记住的是什么？","conversation_id":cid,"outbound_consent":True},headers=h)
            self.assertIn("你已保存简洁回答偏好",second.text)
            self.assertEqual(setter.call_count,1)
            # The historical assistant call, paired tool responses and final answer remain in chronological order.
            original=[m for m in seen[-1]["messages"] if m["role"] in ("assistant","tool")]
            self.assertEqual([m["role"] for m in original],["assistant","tool","tool","assistant"])

    def test_normal_text_without_tool_protocol(self):
        c,seen=self.setup_model(lambda body:{"role":"assistant","content":"你好，我是桂电校园助手。"})
        res=c.post(PATH,json={"message":"你好"},headers={HEADER:"v1",CLOUD_HEADER:"a"*64})
        self.assertEqual(res.status_code,200,res.text);self.assertIn("桂电校园助手",res.json()["text"])
        self.assertEqual(len(seen),1)

if __name__=="__main__":
    suite=unittest.TestSuite(NativeHTTP(n) for n in ("test_signed_observation_drives_next_native_call","test_guest_denial_and_natural_stop","test_normal_text_without_tool_protocol","test_duplicate_write_uses_actual_receipt_and_history"))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
