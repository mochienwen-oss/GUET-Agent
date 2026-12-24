import sys
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[2]/"backend")]
import json
import unittest
from unittest.mock import patch
from conversations import desktop_context as c

def rows(n, seal='A'):
    return [r for i in range(n) for r in (
        {'id':2*i+1,'role':'user','content':'new goal '+str(i)},
        {'id':2*i+2,'role':'assistant','content':'result '*11000,'meta':{c.SESSION_KEY:seal}})]

class ContextContract(unittest.TestCase):
    def test_budget_provenance_components_and_scope(self):
        w=c.prepare(rows(1),'now','A',preferences={'answer_style':'brief','permission_reminder':'show_scope'},schemas=({'name':'lookup'},))
        e=w.event()
        self.assertFalse(e['count_exact'])
        self.assertEqual(e['count_model'],'deepseek-v4.1-flash-1017')
        self.assertEqual(e['used_tokens'],sum(e['breakdown'].values()))
        self.assertEqual((e['max_tokens'],e['compression_threshold_tokens']),(258000,206400))
        self.assertEqual(w.local_messages[-1]['content'],'now')
        self.assertEqual(w.local_messages[0:2],list(c.PREFIX))
        self.assertIn('new goal 0',str(w.local_messages))
        self.assertEqual(w.planning_hint(),{'preferences':{'answer_style':'brief'}})
        self.assertNotIn('show_scope',str(w.local_messages))
        self.assertNotIn('new goal 0',str(w.planning_hint()))
    def test_compressed_window_keeps_recent_originals_for_local_followup(self):
        past=rows(6)
        with patch.object(c,'_tokens',lambda x:len(json.dumps(x,ensure_ascii=False))):
            w=c.prepare(past,'now','A',local_summarizer=lambda _: 'user corrected date; not resolved')
            self.assertEqual(w.status,'committed')
            self.assertIn('new goal 5',str(w.local_messages))
            self.assertIn('user corrected date',str(w.local_messages))
            self.assertNotIn('new goal 0',str(w.local_messages))
            past.extend([{'id':13,'role':'user','content':'other'},{'id':14,'role':'assistant','content':'confirmed','meta':{c.SESSION_KEY:'A',c.SNAPSHOT_KEY:w.checkpoint}}])
            w2=c.prepare(past,'again','A')
            self.assertIn('new goal 5',str(w2.local_messages))
            self.assertNotIn('new goal 0',str(w2.local_messages))
            self.assertEqual(w2.round,1)
            wrong=c.signed_history(past,'B')
            self.assertFalse(wrong)
    def test_expired_pairs_never_used_as_authorization_or_sent(self):
        stale=c.ToolPair(1,{'role':'assistant','tool_calls':[{'id':'out'}]},({'role':'tool','tool_call_id':'out','content':'STALE'},),1,20)
        w=c.prepare([],'q','A',tool_pairs=(stale,),now=21)
        self.assertNotIn('STALE',str(w.local_messages))
        self.assertEqual(w.planning_hint(),{})
    def test_preferences_table_account_bound(self):
        from application.campus_memory import Memory, set_value, list_values, remove
        from database.base import Base
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session
        db=create_engine('sqlite://')
        Base.metadata.create_all(db,tables=[Memory.__table__])
        with Session(db) as s:
            set_value(s,3,'answer_style','brief');set_value(s,4,'permission_reminder','show_scope')
            self.assertEqual(list_values(s,3),{'answer_style':'brief'})
            self.assertNotIn('answer_style',list_values(s,4))
            with self.assertRaises(ValueError):set_value(s,3,'access_token','xxxx')
            with self.assertRaises(ValueError):set_value(s,3,'permission_reminder','can_read_student_data')
            remove(s,4,'answer_style')
            self.assertEqual(list_values(s,3),{'answer_style':'brief'})
            remove(s,3,'answer_style');self.assertEqual(list_values(s,3),{})

    def test_protected_goal_survives_lossy_summary_until_resolved(self):
        past=rows(6)
        meta=past[1]["meta"]
        meta["_campus_task_v1"]={"goals":[{"goal_id":3,"tool":"schedule","status":"needs_user"}]}
        with patch.object(c,'_tokens',lambda x:len(json.dumps(x,ensure_ascii=False))):
            w=c.prepare(past,'resume','A',local_summarizer=lambda _:'other material')
            self.assertTrue(w.event()["breakdown"]["pending"]>0)
            self.assertIn('new goal 0',str(w.local_messages))
            self.assertNotIn('new goal 0',str(w.planning_hint()))
            past[-1]["meta"]["_campus_task_v1"]={"goals":[{"goal_id":3,"tool":"schedule","status":"cancelled"}]}
            self.assertEqual(c.prepare(past,'next','A').event()['breakdown']['pending'],0)

    def test_memory_api_current_account_only_no_outbound_grants(self):
        from fastapi import FastAPI, Request
        from fastapi.testclient import TestClient
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from sqlalchemy.pool import StaticPool
        from types import SimpleNamespace
        from core.config import settings
        with patch.object(settings, 'database_url', 'sqlite://'):
            from application import campus_memory as memory
            from database.db import get_db
            from security.auth import require_auth
        engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
        memory.Base.metadata.create_all(engine,tables=[memory.Memory.__table__])
        store=sessionmaker(engine);app=FastAPI()
        from fastapi import HTTPException
        def auth(request: Request):
            if request.headers.get("test-session") not in ('one','two'):raise HTTPException(401)
            return SimpleNamespace(id=1 if request.headers['test-session']=='one' else 2)
        def school(request,user):
            if request.headers.get("test-school")!='valid':raise HTTPException(403)
        def db():
            with store() as session:yield session
        app.dependency_overrides[require_auth]=auth;app.dependency_overrides[get_db]=db
        memory.register(app,school)
        with TestClient(app) as client:
            u='/api/campus/memory';one={'test-session':'one','test-school':'valid'};two={**one,'test-session':'two'}
            self.assertEqual(client.get(u).status_code,401)
            self.assertEqual(client.get(u,headers={'test-session':'one'}).status_code,403)
            self.assertEqual(client.put(u,headers=one,json={'key':'answer_style','value':'brief'}).status_code,200)
            self.assertEqual(client.get(u,headers=two).json(),{'items':[]})
            self.assertEqual(client.put(u,headers=two,json={'key':'answer_style','value':'brief','owner_id':1}).status_code,422)
            self.assertEqual(client.post(u+'/forget',headers=one,json={'key':'answer_style'}).json(),{'items':[]})
        engine.dispose()

    def test_real_tokenizer_identity_or_explicit_fallback(self):
        from llm import campus_tokenizer as t
        sample='桂电G-205：周三第3节（课表）'
        resource=t.tokenizer()
        if resource is not None:
            self.assertEqual(t.provenance()['count_source'],'model_tokenizer_estimate')
            self.assertEqual(t.count(sample),len(resource.encode(sample,add_special_tokens=False).ids))
            self.assertLess(t.count(sample),len(sample.encode()))
        with patch.object(t,'tokenizer',return_value=None):
            self.assertEqual(t.provenance()['count_source'],'utf8_conservative_estimate')
            self.assertEqual(t.count(sample),len(sample.encode()))
        self.assertFalse(t.provenance()['count_exact'])

    def test_real_tool_pairs_preserved_and_pruned_independently(self):
        a=c.compact_observation('schedule',{'course':{'start_date':'2026-06-04'}},
           {'status':'verified','count':0,'private_response':'not allowed here'},observed_at=100)
        b=c.compact_observation('campus_alerts',{'unread_only':True,'token':'no'},
           {'status':'partial','sources':{'todo':{'status':'ok','matched':2,'truncated':True,'token':'secret'},'bad':'user ID'}},observed_at=100)
        self.assertNotIn('not allowed',str(a));self.assertNotIn('token',str(b));self.assertNotIn('user ID',str(b))
        self.assertEqual(a['result']['value'],{'status':'verified','count':0})
        self.assertEqual(b['result']['value']['sources'],{'todo':{'status':'ok','matched':2,'truncated':True}})
        past=[{'id':1,'role':'user','content':'read'}, {'id':2,'role':'assistant','content':'result',
               'meta':{c.SESSION_KEY:'S',c.TOOLS_KEY:[a,b]}}]
        self.assertEqual(len(c.native_pairs(past,'S','schedule')),2)
        past.extend([{'id':3,'role':'user','content':'new'}, {'id':4,'role':'assistant','content':'done',
               'meta':{c.SESSION_KEY:'S',c.SNAPSHOT_KEY:{'scope':'S','covered':2,'round':1,'text':'summary',
                        'retained_native_groups':[[2,1]]}}}])
        kept=c.native_pairs(past,'S','schedule')
        self.assertEqual([p.messages() for p in kept],[(b['call'],b['result'])])
        self.assertEqual(c.native_pairs(past,'other','schedule'),[])
        self.assertNotIn('campus_alerts',str(c.prepare(past,'q','S',tool_pairs=kept,now=10000).local_messages))

    def test_selected_public_signed_route_uses_only_reverified_history(self):
        import httpx
        from types import SimpleNamespace
        import verify_campus_intent_router as f
        import verify_public_cloud_history as gold
        from knowledge.regulations import public_history as ph, dashscope_sai as sai, desktop_turn
        from llm.dashscope_live import LiveModel
        fixture=f.OfflineCampusRouter();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.app.state.desktop_school_token=lambda req,user:req.state.sai_session_token
        seen=[];snapshots=[]
        def transport(req):
            seen.append(json.loads(req.content))
            return gold.answer('{"keep":[1]}')
        live=LiveModel("test",transport=httpx.MockTransport(transport))
        steps=iter([dict(action="select",goal_id=1,tool="public_policy",subject="public",span=gold.Q),dict(action="finish"),
                    dict(action="select",goal_id=2,tool="public_policy",subject="public",span=gold.Q),dict(action="finish")])
        async def choose(*args):return next(steps)
        async def answer(q,cards,*,selection,public_snapshot=None):
            snapshots.append(public_snapshot)
            return sai.DirectAnswer(gold.A,())
        test_provider=SimpleNamespace(campus_step=choose,interpret_public=answer,
                                      compress_public_history=live.compress_public_history)
        fixture.app.state.desktop_full.dashscope_live=test_provider
        cid=fixture.convo()
        with patch.object(sai,"_approved_sections",return_value=gold.ORIGINALS),patch.object(sai,"_key",return_value="fixture"),patch.object(
            desktop_turn,"answer_regulation_turn",return_value={"text":gold.A,"regulations_status":"ok","regulation_cards":gold.CARDS}),patch.object(
            c,"_tokens",lambda v:len(json.dumps(v,ensure_ascii=False))):
            result=fixture.turn(cid,gold.Q)
            self.assertIn(gold.A,result)
            with fixture.db.begin() as db:
                for _ in range(7):
                    db.add(fixture.dbmod.Message(conversation_id=cid,role="user",content=gold.SECRET))
                    db.add(fixture.dbmod.Message(conversation_id=cid,role="assistant",content=gold.SECRET+'x'*34000,
                                                answer_json={c.SESSION_KEY:c.scope(1,cid,"synthetic-login-a")}))
            result=fixture.turn(cid,gold.Q)
            self.assertIn('"public_compression_status": "committed"',result)
        self.assertIsNone(snapshots[0])
        self.assertEqual(snapshots[-1].pairs[0].final_answer,gold.A)
        self.assertEqual(len(seen),1)
        self.assertNotIn(gold.SECRET,repr(seen))
        self.assertNotIn("synthetic-login-a",repr(seen))
        self.assertEqual(len(json.loads(seen[0]["messages"][-1]["content"])),1)

    def test_previous_planning_pair_cannot_cross_seal_consent_origin_or_intervening_turn(self):
        from knowledge.regulations import public_history as ph
        import verify_public_cloud_history as g
        proof={'question':g.Q,'final_answer':g.A,'title':g.TITLE,'headings':list(g.HEADS)}
        meta={ph.PAIR_KEY:proof,ph.PLANNING_PAIR_KEY:True,c.SESSION_KEY:'seal-a'}
        q={'id':1,'role':'user','content':g.Q}
        a={'id':2,'role':'assistant','content':g.A,'meta':meta}
        with patch.object(ph,'_approved_originals',return_value=g.ORIGINALS):
            self.assertIsNotNone(ph.previous_for_planning([q,a],'seal-a',(1,2)))
            for seal,ids,rec in [('seal-b',(1,2),a),('seal-a',(3,4),a),
                                ('seal-a',(1,2),{**a,'meta':{**meta,ph.PLANNING_PAIR_KEY:False}}),
                                ('seal-a',(1,2),{**a,'content':g.SECRET})]:
                self.assertIsNone(ph.previous_for_planning([q,rec],seal,ids))
        with patch.object(ph,'_approved_originals',return_value={}):
            self.assertIsNone(ph.previous_for_planning([q,a],'seal-a',(1,2)))

    def test_real_react_planner_can_resolve_reference_using_only_verified_previous_answer(self):
        import httpx
        import verify_campus_intent_router as f
        import verify_public_cloud_history as gold
        from knowledge.regulations import dashscope_sai as sai, desktop_turn
        from llm.dashscope_live import LiveModel
        from llm.dashscope_connection import MODEL
        from conversations.read_request import ReadStep
        fixture=f.OfflineCampusRouter();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.app.state.desktop_school_token=lambda req,user:req.state.sai_session_token
        follow="那刚才说的由谁审批？"
        packets=[]
        def wire(req):
            d=json.loads(req.content);packet=json.loads(d['messages'][-1]['content']);packets.append(packet)
            name=d['tool_choice']['function']['name'];self.assertEqual(name,'choose_campus_step')
            if packet['question']==gold.Q:
                v=(ReadStep(action='select',goal_id=1,tool='public_policy',subject='public',span=gold.Q)
                   if not packet['state'] else ReadStep(action='finish'))
            else:
                old=packet.get('authorized_context',{}).get('previous_public_turn')
                # The simulator can resolve the ellipsis only if the prior answer was actually transmitted.
                v=ReadStep(action='clarify',question=('你问的是所在学院的审批吗？' if old==dict(question=gold.Q,final_answer=gold.A) else '缺少上轮对象。'))
            msg={'role':'assistant','tool_calls':[{'id':'s','type':'function','function':{'name':name,'arguments':v.model_dump_json()}}]}
            return httpx.Response(200,json={'model':MODEL,'choices':[{'finish_reason':'tool_calls','message':msg}]})
        live=LiveModel("test",transport=httpx.MockTransport(wire))
        fixture.app.state.desktop_full.dashscope_live=live
        async def verified(q,cards,**kwargs):return sai.DirectAnswer(gold.A,())
        cid=fixture.convo()
        with patch.object(live,'interpret_public',side_effect=verified),patch.object(sai,"_approved_sections",return_value=gold.ORIGINALS),patch.object(
            sai,"_key",return_value="fixture"),patch.object(desktop_turn,"answer_regulation_turn",
            return_value={"text":gold.A,"regulations_status":"ok","regulation_cards":gold.CARDS}):
            self.assertIn(gold.A,fixture.turn(cid,gold.Q))
            self.assertNotIn('_desktop_previous_public_for_planning_v1',fixture.client.get(f'/api/conversations/{cid}/messages').text)
            self.assertIn('所在学院的审批',fixture.turn(cid,follow))
            self.assertEqual(packets[-1]['authorized_context']['previous_public_turn'],{'question':gold.Q,'final_answer':gold.A})
            # No backfill across a non-proof turn, conversation or changed login session.
            for conv,hdrs in ((cid,{}),(fixture.convo(),{}),(cid,{'x-test-login':'new-session'})):
                self.assertIn('缺少上轮对象',fixture.turn(conv,follow,**hdrs))
                self.assertNotIn('previous_public_turn',packets[-1].get('authorized_context',{}))
        self.assertNotIn('synthetic-login-a',str(packets))

if __name__=='__main__':unittest.main()
