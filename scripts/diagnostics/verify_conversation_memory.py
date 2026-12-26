"""Actual signed ASGI conversation-memory and campus-grant boundary; synthetic only."""
import asyncio,json,time,unittest,sys
import httpx
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from verify_native_react_http import NativeHTTP,FixtureLease,calls
from conversations import routes,desktop_context as ctx
from database.db import Message,SessionLocal
from application import campus_memory

class ConversationMemory(NativeHTTP):
    def conversation(self,client,headers):
        response=client.post("/api/conversations",headers=headers,json={"title":"Fixture"})
        self.assertEqual(response.status_code,200,response.text)
        return response.json()["id"]

    def ask(self,client,headers,cid,text,**kwargs):
        return client.post("/api/chat",headers=headers,json={"conversation_id":cid,"message":text,"outbound_consent":True,**kwargs})

    def logout(self,client,headers):
        self.assertEqual(client.post("/api/auth/logout",headers=headers).status_code,200)

    def other_login(self,c):
        username="fixture-captcha";path="/api/auth/school/"
        challenge=c.post(path+"challenge",json={"username":username}).json()["challenge_id"]
        response=c.post(path+"login",json={"username":username,"challenge_id":challenge,"password":"fixture-password","captcha":"3141"})
        self.assertEqual(response.status_code,200,response.text)
        return {"x-csrf-token":response.json()["csrf_token"]}

    def test_two_accounts_two_conversations_and_relogin(self):
        phase="first"
        retired={"list_memories","forget_memories","read_campus_preferences","set_campus_preference","forget_campus_preference"}
        def choose(body):
            history=body["messages"];rendered=repr(history)
            self.assertFalse(retired & {t["function"]["name"] for t in body["tools"]})
            self.assertNotIn("Campus presentation preferences",rendered)
            observations=[m["tool_call_id"] for m in history if m["role"]=="tool"]
            if phase=="first":
                return {"role":"assistant","content":"Lotus plan saved in this chat."} if observations else calls("old_exam","exams",{})
            if phase in ("parallel","other"):
                self.assertNotIn("Lotus plan",rendered);self.assertFalse(observations)
                return {"role":"assistant","content":"Other conversation."}
            self.assertIn("Lotus plan saved in this chat.",rendered)
            if phase=="same_login":
                self.assertIn("old_exam",observations)
                return {"role":"assistant","content":"Continuing earlier chat."}
            self.assertNotIn("old_exam",observations)
            if phase=="reauth":
                return {"role":"assistant","content":"Latest data checked."} if observations else calls("new_exam","exams",{})
            self.assertFalse(observations)
            return {"role":"assistant","content":"Historic answer retained."}
        c,seen=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease):
            a=self.conversation(c,h);b=self.conversation(c,h)
            direct=c.put("/api/campus/memory",headers=h,json={"key":"answer_style","value":"brief"})
            self.assertEqual(direct.status_code,200,direct.text)
            first=self.ask(c,h,a,"Remember Lotus plan in this chat.")
            self.assertIn("Lotus plan saved",first.text)
            with SessionLocal() as db:
                row=db.query(Message).filter_by(conversation_id=a,role="assistant").one()
                stable=row.answer_json[ctx.SESSION_KEY];grant=row.answer_json[ctx.AUTH_KEY]
                self.assertTrue(grant);self.assertNotEqual(stable,grant)
            phase="parallel";self.assertIn("Other conversation.",self.ask(c,h,b,"A different chat.").text)
            phase="same_login";self.assertIn("Continuing earlier",self.ask(c,h,a,"Continue this chat.").text)
            self.logout(c,h);h=self.login(c);phase="reauth"
            self.assertIn("Latest data checked.",self.ask(c,h,a,"Check current exams.").text)
            with SessionLocal() as db:
                last=db.query(Message).filter_by(conversation_id=a,role="assistant").order_by(Message.id.desc()).first()
                self.assertEqual(last.answer_json[ctx.SESSION_KEY],stable);self.assertNotEqual(last.answer_json[ctx.AUTH_KEY],grant)
            self.assertNotIn(grant,repr(seen));self.assertNotIn(stable,repr(seen))
            self.assertNotIn(ctx.AUTH_KEY,c.get(f"/api/conversations/{a}/messages").text)
            self.assertEqual(c.get("/api/campus/memory").json()["items"],[{"key":"answer_style","value":"brief"}])
            self.logout(c,h);h=self.other_login(c);phase="other"
            self.assertEqual(c.get(f"/api/conversations/{a}/messages").status_code,404)
            self.assertEqual(self.ask(c,h,a,"Try another account.").status_code,404)
            self.assertEqual(c.get("/api/campus/memory").json()["items"],[])
            other=self.conversation(c,h);self.assertIn("Other conversation.",self.ask(c,h,other,"My distinct chat.").text)

    def test_owned_file_and_externalized_result_remain_separate(self):
        phase="create";ref=None;file=None
        def choose(body):
            nonlocal ref,file
            observations=[json.loads(m["content"]) for m in body["messages"] if m["role"]=="tool"]
            direct=[m for m in body["messages"] if m.get("role")=="tool" and m.get("tool_call_id")=="read_now"]
            if phase=="create":
                if not observations:return calls("school","exams",{})
                if len(observations)==1:
                    ref=observations[0]["data"]["result_ref"]
                    return calls("read_now","read_tool_result",{"ref":ref})
                if len(observations)==2:
                    self.assertEqual(observations[1]["status"],"success")
                    return calls("note","create_document",{"format":"md","title":"Owned","content":"Only mine."})
                file=observations[-1]["file"]["file_id"]
                return {"role":"assistant","content":"Owned note."}
            if not direct:return calls("read_now","read_tool_result",{"ref":ref})
            result=json.loads(direct[-1]["content"])
            self.assertEqual(result["error"]["code"],"observation_expired" if phase=="renewed" else "not_found")
            return {"role":"assistant","content":"No current result."}
        c,seen=self.setup_model(choose);h=self.login(c)
        def school(*a):return {"status":"success","data":{"rows":["synthetic academic observation"]*1200}}
        with patch.object(routes,"ConversationLease",FixtureLease),patch.object(self.app.state,"desktop_native_tool",school):
            a=self.conversation(c,h);b=self.conversation(c,h)
            self.assertIn("Owned note.",self.ask(c,h,a,"See exams and make a note.").text)
            self.assertTrue(ref and file)
            self.assertEqual(c.get(f"/api/conversations/{a}/files/{file}/download").status_code,200)
            self.assertEqual(c.get(f"/api/conversations/{b}/files/{file}/download").status_code,404)
            phase="sibling";self.assertIn("No current result.",self.ask(c,h,b,"Try to read an old ref.").text)
            self.assertEqual(self.ask(c,h,b,"Use wrong chat file.",attachments=[file]).status_code,400)
            self.logout(c,h);h=self.login(c);phase="renewed"
            self.assertIn("No current result.",self.ask(c,h,a,"Read the old campus result.").text)
            self.assertEqual(c.get(f"/api/conversations/{a}/files/{file}/download").status_code,200)
            self.logout(c,h);h=self.other_login(c);phase="other"
            self.assertEqual(c.get(f"/api/conversations/{a}/files/{file}/download").status_code,404)
            x=self.conversation(c,h)
            self.assertEqual(self.ask(c,h,x,"Use outside file.",attachments=[file]).status_code,400)
            self.assertIn("No current result.",self.ask(c,h,x,"Try other result.").text)

    def test_real_threshold_legacy_checkpoint_and_new_summary_across_relogin(self):
        packets=[]
        def choose(body):
            if not body["stream"]:
                data=json.loads(body["messages"][1]["content"])
                self.assertIsInstance(data["turns"],list);packets.append(data)
                return {"role":"assistant","content":"Retain Lotus and its revised plan."}
            self.assertIn("Retain Lotus",repr(body["messages"]))
            return {"role":"assistant","content":"Continued from summary."}
        c,seen=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease):
            cid=self.conversation(c,h)
            old="d"*64
            with SessionLocal() as db:
                q=Message(conversation_id=cid,role="user",content="Original Lotus plan.");db.add(q);db.flush()
                a=Message(conversation_id=cid,role="assistant",content="Acknowledged.");db.add(a);db.flush()
                # Genuine persisted legacy checkpoint written on a later completed turn.
                db.add(Message(conversation_id=cid,role="user",content="First revision."));db.flush()
                db.add(Message(conversation_id=cid,role="assistant",content="Revision accepted.",
                    answer_json={ctx.SESSION_KEY:old,ctx.SNAPSHOT_KEY:{"scope":old,"round":3,"covered":a.id,
                        "text":"Legacy Lotus plan.","recent_anchors":[],"retained_native_groups":[]}}));db.flush()
                for i in range(5):
                    db.add(Message(conversation_id=cid,role="user",content="Revision "+str(i)+" "+("campus textbook note "*16500)))
                    db.flush()
                    db.add(Message(conversation_id=cid,role="assistant",content="Answer "+str(i)+" "+("confirmed course item "*14000)))
                    db.flush()
                db.commit()
            response=self.ask(c,h,cid,"Continue from previous conversation.")
            self.assertIn("Continued from summary.",response.text)
            self.assertTrue(packets)
            self.assertEqual(packets[0]["previous_summary"],"Legacy Lotus plan.")
            self.assertEqual(sum(len(p["turns"]) for p in packets),6) # legacy-covered Q/A not reprocessed
            with SessionLocal() as db:
                saved=db.query(Message).filter_by(conversation_id=cid,role="assistant").order_by(Message.id.desc()).first()
                self.assertEqual(saved.answer_json[ctx.SNAPSHOT_KEY]["round"],4)
                self.assertEqual(saved.answer_json[ctx.SNAPSHOT_KEY]["scope"],ctx.scope(1,cid))
            self.logout(c,h);h=self.login(c)
            self.assertIn("Continued from summary.",self.ask(c,h,cid,"Resume after new login.").text)
            self.assertNotIn(old,repr(seen))

    def test_expired_grant_and_failed_turn_no_fake_assistant(self):
        phase="base"
        from core.errors import ApiError
        from database.db import Message
        def choose(body):
            content=repr(body["messages"])
            if phase=="base":return {"role":"assistant","content":"Keep the prior decision."}
            self.assertIn("Keep the prior decision.",content)
            self.assertNotIn("abandoned answer",content)
            if phase=="failed":raise httpx.ConnectError("synthetic cancelled transport")
            observations=[m for m in body["messages"] if m["role"]=="tool"]
            if observations:
                self.assertEqual(json.loads(observations[-1]["content"])["status"],"error")
                return {"role":"assistant","content":"Current campus grant unavailable."}
            return calls("fresh","exams",{})
        c,_=self.setup_model(choose);h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease):
            cid=self.conversation(c,h);self.assertIn("Keep the prior",self.ask(c,h,cid,"Remember decision.").text)
            phase="failed";self.assertIn('"error"',self.ask(c,h,cid,"Abandoned question.").text)
            with SessionLocal() as db:self.assertEqual(db.query(Message).filter_by(conversation_id=cid,role="assistant").count(),1)
            phase="after"
            with patch.object(self.app.state,"desktop_school_token",side_effect=ApiError(428,"school_session_expired")):
                self.assertIn("Current campus grant unavailable.",self.ask(c,h,cid,"Recheck campus now.").text)

    def test_same_app_session_renewed_campus_grant_and_legacy_pair_filter(self):
        from types import SimpleNamespace
        viewer=SimpleNamespace(id=1)
        request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
            desktop_school_token=lambda *_:"fixture-app-session",
            desktop_full=SimpleNamespace(synthetic=False))))
        stable=ctx.scope(viewer.id,99)
        with patch("security.school_auth.session_cookies",return_value=[{"name":"ticket","value":"grant-old"}]):
            old=ctx.observation_scope(request,viewer,99)
        with patch("security.school_auth.session_cookies",return_value=[{"name":"ticket","value":"grant-new"}]):
            new=ctx.observation_scope(request,viewer,99)
        self.assertNotEqual(old,new);self.assertNotEqual(stable,new)
        self.assertEqual(stable,ctx.scope(viewer.id,99))
        names=["exams","search_regulations","list_memories"];ids=["private","public","retired"]
        original={"role":"assistant","content":"not authoritative preface","tool_calls":[
                  {"id":key,"type":"function","function":{"name":name,"arguments":"{}"}} for key,name in zip(ids,names)]}
        observed=[original,*({"role":"tool","tool_call_id":key,"content":key} for key in ids)]
        meta={ctx.SESSION_KEY:stable,ctx.AUTH_KEY:old,ctx.TOOLS_KEY:ctx.record_provider_groups(observed,observed_at=77)}
        rows=[{"id":1,"role":"user","content":"Earlier question"},{"id":2,"role":"assistant","content":"Earlier answer","meta":meta}]
        rebound=ctx.owned_history(rows,stable)
        pair=ctx.provider_pairs(rebound,stable,new)[0]
        self.assertEqual(pair.expires_at,677)
        self.assertEqual([r["tool_call_id"] for r in pair.results],["public"])
        self.assertIsNone(pair.call["content"])
        self.assertEqual([r["tool_call_id"] for r in ctx.provider_pairs(rebound,stable,old)[0].results],["private","public"])
        # Legacy session-bound metadata without a real new-scheme grant retains
        # finalized Q/A, not the past personal tool payload or retired memory.
        legacy=[rows[0],{**rows[1],"meta":{**meta,ctx.SESSION_KEY:"old-login",ctx.AUTH_KEY:None}}]
        recovered=ctx.owned_history(legacy,stable)
        self.assertEqual(recovered[-1]["content"],"Earlier answer")
        self.assertEqual([r["tool_call_id"] for r in ctx.provider_pairs(recovered,stable,new)[0].results],["public"])

    def test_signed_disconnect_does_not_commit_abandoned_turn(self):
        from verify_native_react_http import reply
        from verify_desktop_business_entry import ORIGIN
        from security.auth import COOKIE_NAME
        c,seen=self.setup_model(lambda body:{"role":"assistant","content":"Prior decision."})
        h=self.login(c);cancelled=[];requests=[]
        with patch.object(routes,"ConversationLease",FixtureLease):
            cid=self.conversation(c,h)
            self.assertIn("Prior decision.",self.ask(c,h,cid,"Keep decision.").text)
            model=self.app.state.desktop_full.dashscope_live
            async def disconnect():
                started=asyncio.Event();disconnected=asyncio.Event();received=False
                async def respond(req):
                    requests.append(json.loads(req.content));started.set()
                    try:await asyncio.sleep(30)
                    except asyncio.CancelledError:
                        cancelled.append(True);raise
                model._transport=httpx.MockTransport(respond)
                headers={**h,"host":"127.0.0.1:18443","origin":ORIGIN,"content-type":"application/json",
                         "cookie":COOKIE_NAME+"="+c.cookies.get(COOKIE_NAME)}
                raw=json.dumps({"conversation_id":cid,"message":"Abandoned signed turn.","outbound_consent":True}).encode()
                async def receive():
                    nonlocal received
                    if not received:
                        received=True
                        return {"type":"http.request","body":raw,"more_body":False}
                    await disconnected.wait()
                    return {"type":"http.disconnect"}
                async def send(message):pass
                scope={"type":"http","asgi":{"version":"3.0","spec_version":"2.3"},"http_version":"1.1",
                        "method":"POST","scheme":"https","path":"/api/chat","raw_path":b"/api/chat","query_string":b"",
                        "headers":[(k.encode(),v.encode()) for k,v in headers.items()],
                        "server":("127.0.0.1",18443),"client":("127.0.0.1",42000),"root_path":""}
                task=asyncio.create_task(self.app(scope,receive,send))
                await asyncio.wait_for(started.wait(),5)
                disconnected.set()
                await asyncio.wait_for(task,5)
                # Cooperative worker detects the disconnect event before committing anything.
                for _ in range(30):
                    if cancelled:break
                    await asyncio.sleep(.05)
            with patch.object(routes.logger,"warning",wraps=routes.logger.warning) as warning:
                c.portal.call(disconnect)
                self.assertFalse(any(v.args and v.args[0].startswith("campus_turn_failed") for v in warning.call_args_list))
            self.assertEqual(cancelled,[True]);self.assertEqual(len(requests),1)
            with SessionLocal() as db:
                self.assertEqual(db.query(Message).filter_by(conversation_id=cid,role="assistant").count(),1)
            def recover(req):
                body=json.loads(req.content)
                self.assertNotIn("Abandoned signed turn.",repr(body["messages"]))
                self.assertIn("Prior decision.",repr(body["messages"]))
                return reply({"role":"assistant","content":"Resumed."},True)
            model._transport=httpx.MockTransport(recover)
            self.assertIn("Resumed.",self.ask(c,h,cid,"Resume.").text)

if __name__=="__main__":
    names=("test_two_accounts_two_conversations_and_relogin","test_owned_file_and_externalized_result_remain_separate",
           "test_real_threshold_legacy_checkpoint_and_new_summary_across_relogin","test_expired_grant_and_failed_turn_no_fake_assistant","test_signed_disconnect_does_not_commit_abandoned_turn","test_same_app_session_renewed_campus_grant_and_legacy_pair_filter")
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite(ConversationMemory(n) for n in names)).wasSuccessful())
