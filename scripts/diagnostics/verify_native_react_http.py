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

def reply(message, stream=False):
    if stream:
        reason="tool_calls" if message.get("tool_calls") else "stop"
        delta={**message}
        if delta.get("tool_calls"):
            delta["tool_calls"]=[{"index":i,**c} for i,c in enumerate(delta["tool_calls"])]
        parts=[{"choices":[{"index":0,"delta":delta,"finish_reason":None}]},
               {"choices":[{"index":0,"delta":{},"finish_reason":reason}]}]
        data="".join("data: "+json.dumps({"model":MODEL,"id":"fixture-completion",**p})+"\n\n" for p in parts)
        return httpx.Response(200,headers={"content-type":"text/event-stream"},content=data+"data: [DONE]\n\n")

    return httpx.Response(200,json={"model":MODEL,"id":"fixture-completion","choices":[{
        "index":0,"message":message,"finish_reason":"tool_calls" if message.get("tool_calls") else "stop"}]})

class NativeHTTP(FullParity):
    def setup_model(self,decide):
        c=self.client()
        self.app.include_router(routes.router,prefix="/api")
        seen=[]
        def respond(req):
            body=json.loads(req.content);seen.append(body)
            return reply(decide(body),body.get("stream"))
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
        self.assertTrue(all(x.get("stream") for x in seen), "signed route must request provider SSE")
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


    def test_interrupted_receipt_survives_retry_without_a_second_write(self):
        from application import campus_memory
        attempts=[]
        def choose(body):
            obs=[m for m in body["messages"] if m["role"]=="tool"]
            if not obs:return calls("written","set_campus_preference",{"key":"answer_style","value":"brief"})
            self.assertEqual(obs[0]["tool_call_id"],"written")
            if not attempts:
                attempts.append(1)
                raise httpx.ConnectError("fixture interruption after successful write")
            self.assertFalse(any(t["function"]["name"]=="set_campus_preference" for t in body["tools"]))
            return {"role":"assistant","content":"Saved."}
        c,seen=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease),patch.object(campus_memory,"set_value",wraps=campus_memory.set_value) as setter:
            result=c.post("/api/chat",json={"message":"Use brief answers.","outbound_consent":True},headers=h)
            self.assertIn('"error"',result.text);self.assertEqual(setter.call_count,1)
            cid=c.get("/api/conversations").json()[0]["id"]
            prompt=c.get(f"/api/conversations/{cid}/messages").json()[0]["id"]
            retried=c.post("/api/chat",json={"message":"retry","conversation_id":cid,"retry_message_id":prompt,"outbound_consent":True},headers=h)
            self.assertIn("Saved.",retried.text)
            self.assertEqual(setter.call_count,1)
            self.assertEqual(len(seen),3)

    def test_second_rag_observation_is_not_vetoed_by_desktop_card_count(self):
        observed=[]
        async def retrieve(query,**_):
            start=0 if not observed else 5
            rows=[{"doc_id":"fixture","version_id":"one","section_id":str(i),"text":"sample "+str(i),
                   "title":"example","heading_path":["section "+str(i)]} for i in range(start,start+5)]
            observed.append(rows)
            return {"observation":{"status":"ok","sources":rows},"display":{"regulation_cards":rows,"regulations_status":"ok"}}
        def choose(body):
            obs=[m for m in body["messages"] if m["role"]=="tool"]
            if len(obs)<2:return calls("source"+str(len(obs)),"search_regulations",{"query":"public regulation","keywords":[]})
            self.assertEqual([len(json.loads(m["content"])["sources"]) for m in obs],[5,5])
            return {"role":"assistant","content":"Ten sources returned."}
        c,seen=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease),patch("knowledge.regulations.desktop_turn.retrieve_public_tool",retrieve):
            response=c.post("/api/chat",json={"message":"Compare public regulations.","outbound_consent":True},headers=h)
        frames=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]
        self.assertEqual(len(next(row["regulation_cards"] for row in frames if "regulation_cards" in row)),10)
        self.assertIn("Ten sources returned.",response.text)
    def test_independent_reads_overlap_with_ordered_partial_results(self):
        import threading,time
        pairs=[("get_course_table","email_status"),("read_notifications","read_todos")]
        chosen=[];active=peak=0;lock=threading.Lock();barrier=threading.Barrier(2)
        def choose(body):
            obs=[m for m in body["messages"] if m["role"]=="tool"]
            if not obs:
                a,b=chosen;msg=calls("first",a,{})
                msg["tool_calls"]+=calls("second",b,{})["tool_calls"]
                return msg
            self.assertEqual([m["tool_call_id"] for m in obs],["first","second"])
            self.assertEqual([json.loads(m["content"])["status"] for m in obs],["success","error"])
            return {"role":"assistant","content":"First read confirmed, second unavailable."}
        c,seen=self.setup_model(choose);h=self.login(c)
        def handler(request,viewer,cid,name,args):
            nonlocal active,peak
            with lock:active+=1;peak=max(peak,active)
            try:
                if tuple(chosen)==pairs[0]:barrier.wait(timeout=2)
                time.sleep(.025)
                if name==chosen[1]:raise RuntimeError("synthetic private detail")
                return {"status":"success","data":{"sample":True}}
            finally:
                with lock:active-=1
        with patch.object(routes,"ConversationLease",FixtureLease),patch.object(self.app.state,"desktop_native_tool",handler):
            for pair,expected in zip(pairs,(2,1)):
                chosen[:]=pair;peak=0
                response=c.post("/api/chat",json={"message":"Read two independent synthetic sources.","outbound_consent":True},headers=h)
                self.assertIn("First read confirmed",response.text);self.assertNotIn("synthetic private detail",response.text)
                self.assertEqual(peak,expected)
    def test_retry_rebuilds_verified_source_and_owned_download_not_stale_claims(self):
        from tempfile import TemporaryDirectory
        from artifacts import chat_files
        from application import campus_artifacts
        card={"doc_id":"fixture","version_id":"1","section_id":"s","title":"Example","heading_path":["One"],"text":"Rule text."}
        source={k:v for k,v in card.items() if k!="text"};source["original"]=card["text"]
        async def retrieve(*a,**kw):
            return {"observation":{"status":"ok","sources":[source]},"display":{"regulations_status":"ok","regulation_cards":[card]}}
        retry=stale=False
        def choose(body):
            obs=[json.loads(m["content"]) for m in body["messages"] if m["role"]=="tool"]
            if not obs:
                a=calls("policy","search_regulations",{"query":"fixture policy","keywords":[]})
                a["tool_calls"]+=calls("file","create_document",{"format":"md","title":"Sample","content":"Owned note."})["tool_calls"]
                return a
            if not retry:raise httpx.ConnectError("fixture stream unavailable")
            self.assertFalse(any(t["function"]["name"]=="create_document" for t in body["tools"]))
            if stale:
                self.assertEqual(obs[0]["sources"],[]);self.assertEqual(obs[1]["error"]["code"],"file_unavailable")
            else:self.assertEqual([obs[0]["sources"][0]["section_id"],obs[1]["file"]["filename"]],["s","Sample.md"])
            return {"role":"assistant","content":"Unavailable." if stale else "See original and note."}
        c,_=self.setup_model(choose);h=self.login(c)
        with TemporaryDirectory() as tmp,patch.object(chat_files,"STORAGE_ROOT",Path(tmp)),patch.object(routes,"ConversationLease",FixtureLease),patch("knowledge.regulations.desktop_turn.retrieve_public_tool",retrieve),patch("knowledge.regulations.dashscope_sai.verified_source",side_effect=lambda target:not stale),patch.object(campus_artifacts,"_doc",wraps=campus_artifacts._doc) as generator:
            for stale in (False,True):
                retry=False
                first=c.post("/api/chat",json={"message":"Read policy and create a note.","outbound_consent":True},headers=h)
                self.assertIn('"error"',first.text)
                cid=c.get("/api/conversations").json()[0]["id"]
                mid=c.get(f"/api/conversations/{cid}/messages").json()[0]["id"]
                if stale:
                    for item in (Path(tmp)/str(cid)).glob("*.md"):item.unlink()
                retry=True
                final=c.post("/api/chat",json={"message":"retry","conversation_id":cid,"retry_message_id":mid,"outbound_consent":True},headers=h)
                frames=[json.loads(line[6:]) for line in final.text.splitlines() if line.startswith("data: {")]
                files=[row["file"] for row in frames if "file" in row]
                cards=[v for row in frames for v in row.get("regulation_cards",())]
                self.assertEqual((len(cards),len(files)),(0,0) if stale else (1,1),final.text)
                if not stale:
                    self.assertEqual(cards[0]["text"],"Rule text.")
                    download=c.get(f"/api/conversations/{cid}/files/{files[0]['file_id']}/download")
                    self.assertEqual(download.status_code,200);self.assertIn(b"Owned note.",download.content)
                else:self.assertIn("Unavailable.",final.text)
            self.assertEqual(generator.call_count,2)
    def test_retried_observations_kept_original_time_and_expire(self):
        from database.db import Message,SessionLocal
        from conversations import desktop_context as ctx
        import time
        start=time.time();offset=0;phase=0
        def choose(body):
            observations=[m for m in body["messages"] if m["role"]=="tool"]
            if phase==0:
                if not observations:return calls("old","exams",{})
                raise httpx.ConnectError("fixture initial failure")
            if phase==1:
                self.assertEqual([m["tool_call_id"] for m in observations],["old"])
                return {"role":"assistant","content":"Recovered."}
            # A subsequent completed turn must not transmit expiring old observations.
            self.assertEqual(observations,[])
            return {"role":"assistant","content":"Fresh request."}
        c,_=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease),patch("time.time",side_effect=lambda:start+offset):
            failed=c.post("/api/chat",json={"message":"Read exams.","outbound_consent":True},headers=h)
            self.assertIn('"error"',failed.text)
            cid=c.get("/api/conversations").json()[0]["id"]
            mid=c.get(f"/api/conversations/{cid}/messages").json()[0]["id"]
            with SessionLocal() as db:
                at=db.get(Message,mid).answer_json[ctx.TOOLS_KEY][0]["at"]
            phase=1;offset=300
            retried=c.post("/api/chat",json={"message":"retry","conversation_id":cid,"retry_message_id":mid,"outbound_consent":True},headers=h)
            self.assertIn("Recovered.",retried.text)
            with SessionLocal() as db:
                row=db.query(Message).filter_by(conversation_id=cid,role="assistant").one()
                self.assertEqual(row.answer_json[ctx.TOOLS_KEY][0]["at"],at)
            phase=2;offset=610
            fresh=c.post("/api/chat",json={"message":"New question.","conversation_id":cid,"outbound_consent":True},headers=h)
            self.assertIn("Fresh request.",fresh.text)

    def test_no_cards_mixed_observations_preserve_truthful_transport_state(self):
        statuses=[]
        async def retrieve(*a,**kw):
            status=("not_found","clarify")[len(statuses)]
            statuses.append(status)
            return {"observation":{"status":status,"sources":[]},"display":{"regulations_status":status,"regulation_cards":[]}}
        def choose(body):
            obs=[m for m in body["messages"] if m["role"]=="tool"]
            if len(obs)<2:return calls("read"+str(len(obs)),"search_regulations",{"query":"public regulation","keywords":[]})
            return {"role":"assistant","content":"Could you clarify?"}
        c,_=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease),patch("knowledge.regulations.desktop_turn.retrieve_public_tool",retrieve):
            res=c.post("/api/chat",json={"message":"Two policy questions.","outbound_consent":True},headers=h)
        frames=[json.loads(line[6:]) for line in res.text.splitlines() if line.startswith("data: {")]
        answer=next(row["answer"] for row in frames if "answer" in row)
        self.assertEqual(answer["regulations_status"],"clarify")
        self.assertEqual(answer["regulation_cards"],[])

    def test_new_profile_budget_actual_rewrite_and_guest_ledger(self):
        from database.db import AgentBudgetDay,AgentBudgetReservation,AgentRun,AgentCall,SessionLocal
        from core.config import settings
        from knowledge.regulations.semantic_search import Questions,generate
        attempts=[]
        c,_=self.setup_model(lambda body:None);h=self.login(c)
        model=self.app.state.desktop_full.dashscope_live
        def respond(req):
            body=json.loads(req.content);attempts.append(body)
            if not body["stream"] and isinstance(body.get("tool_choice"),dict):
                msg=calls("rewrite","rewrite_public_question",{"first":"alternate phrasing","second":"other phrasing"})
                return httpx.Response(200,json={"model":MODEL,"choices":[{"index":0,"message":msg,"finish_reason":"tool_calls"}],
                                               "usage":{"prompt_tokens":7,"completion_tokens":2}})
            obs=[m for m in body["messages"] if m["role"]=="tool"]
            choice={"role":"assistant","content":"Confirmed."}
            if len(attempts)==1:choice=calls("search","search_regulations",{"query":"policy","keywords":[]})
            if not body["stream"]:return reply(choice)
            result=reply(choice,True)
            payload=result.content.replace(b"data: [DONE]",b'data: {"model":"'+MODEL.encode()+b'","id":"fixture-completion","choices":[],"usage":{"prompt_tokens":24,"completion_tokens":3}}\n\ndata: [DONE]') if len(attempts)<4 else result.content
            return httpx.Response(200,headers=result.headers,content=payload)
        model._transport=httpx.MockTransport(respond)
        async def retrieve(query,**_):
            self.assertIsInstance(await generate(model,query),Questions)
            return {"observation":{"status":"not_found","sources":[]},"display":{"regulations_status":"not_found","regulation_cards":[]}}
        with patch.object(routes,"ConversationLease",FixtureLease),patch.object(settings,"agent_daily_token_budget",100000),patch("knowledge.regulations.desktop_turn.retrieve_public_tool",retrieve):
            res=c.post("/api/chat",json={"message":"Read a public policy.","outbound_consent":True},headers=h)
            self.assertIn("Confirmed.",res.text);self.assertEqual(len(attempts),3)
            with SessionLocal() as db:
                self.assertEqual([(r.used,r.reserved) for r in db.query(AgentBudgetDay)],[(63,0)])
                self.assertEqual([r.status for r in db.query(AgentBudgetReservation)],["settled"]*3)
                self.assertEqual(db.query(AgentCall).filter_by(kind="llm").count(),3)
                self.assertEqual(db.query(AgentCall).filter_by(name="rewrite_public_question").count(),1)
            # Anonymous guest not subject to account-specific ledger but still tracked.
            c.cookies.clear()
            guest=c.post(PATH,json={"message":"Hello"},headers={HEADER:"v1",CLOUD_HEADER:"a"*64})
            self.assertEqual(guest.status_code,200,guest.text)
            self.assertEqual(guest.json()["text"],"Confirmed.")
            with SessionLocal() as db:
                self.assertEqual(db.query(AgentBudgetReservation).count(),3)
                run=db.query(AgentRun).filter_by(user_id=None).one()
                self.assertEqual(run.usage_status,"unknown")
    def test_normal_text_without_tool_protocol(self):
        c,seen=self.setup_model(lambda body:{"role":"assistant","content":"你好，我是桂电校园助手。"})
        res=c.post(PATH,json={"message":"你好"},headers={HEADER:"v1",CLOUD_HEADER:"a"*64})
        self.assertEqual(res.status_code,200,res.text);self.assertIn("桂电校园助手",res.json()["text"])
        self.assertEqual(len(seen),1)

if __name__=="__main__":
    suite=unittest.TestSuite(NativeHTTP(n) for n in ("test_signed_observation_drives_next_native_call","test_guest_denial_and_natural_stop","test_normal_text_without_tool_protocol","test_duplicate_write_uses_actual_receipt_and_history","test_interrupted_receipt_survives_retry_without_a_second_write","test_second_rag_observation_is_not_vetoed_by_desktop_card_count","test_independent_reads_overlap_with_ordered_partial_results","test_retry_rebuilds_verified_source_and_owned_download_not_stale_claims","test_retried_observations_kept_original_time_and_expire","test_no_cards_mixed_observations_preserve_truthful_transport_state","test_new_profile_budget_actual_rewrite_and_guest_ledger"))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
