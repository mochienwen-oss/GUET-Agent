"""ASGI desktop login and chat, synthetic school services, actual LiveModel with in-memory transport."""
import unittest,json,httpx,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from datetime import date,timedelta
from dataclasses import replace
from unittest.mock import patch
import verify_desktop_business_entry as fixture
from llm.dashscope_live import LiveModel
from llm.dashscope_connection import MODEL
from conversations import routes
from conversations.read_request import ReadStep

class Entry(unittest.TestCase):
    room='花江校区明天第二节的空教室'
    todo='我的教学待办'
    exam='本学期课表里的考试标注'
    mail='考试提醒邮件预览'
    pref='邮件通知设置'
    def prepare(self):
        f=fixture.FullParity('test_room_source_exams_portal_mfa_and_realtime')
        self.addCleanup(f.doCleanups);self.wire=[];self.states=[]
        provider=LiveModel('synthetic-only',transport=httpx.MockTransport(self.respond))
        orig=fixture.LocalDesktop
        with patch.object(fixture,'LocalDesktop',side_effect=lambda *a,**k:replace(orig(*a,**k),dashscope_live=provider,dashscope_direct_send=True)):
            c=f.client()
        # Separate development school/CAS fixtures from the retail chat selector.
        # The synthetic preview intentionally exercises another route; network stays blocked.
        f.app.state.desktop_full=replace(f.app.state.desktop_full,synthetic=False)
        # In-memory SQLite lacks PG advisory locks. Single request only, no concurrency claim.
        with fixture.db.engine.connect() as con:
            raw=con.connection.driver_connection
            leases=set()
            def acquire(a,b):
                if (a,b) in leases:return 0
                leases.add((a,b));return 1
            def release(a,b):
                if (a,b) not in leases:return 0
                leases.remove((a,b));return 1
            raw.create_function('pg_try_advisory_lock',2,acquire)
            raw.create_function('pg_advisory_unlock',2,release)
        f.app.include_router(routes.router,prefix='/api',tags=['chat'])
        auth=f.login(c); conversation=c.post('/api/conversations',json={'title':'校园查询'},headers=auth)
        self.assertIn(conversation.status_code,(200,201),conversation.text)
        return c,auth,conversation.json()['id'],f.app.state
    def respond(self,req):
        body=json.loads(req.content);name=body['tool_choice']['function']['name'];self.wire.append(name)
        self.assertTrue(body['tools'][0]['function']['strict'])
        data=json.loads(body['messages'][-1]['content'])
        def select(g,tool,span,args=None):
            return ReadStep(action='select',goal_id=g,tool=tool,subject='self',span=span,args=args or {}).model_dump()
        if name=='choose_campus_step':
            rows=data['state'];self.states.append(rows)
            if getattr(self,'mail_test',False):
                self.assertNotIn('email_send',data['inventory'])
                if not rows:v=select(1,'exams',self.exam)
                elif len(rows)==1:
                    self.assertGreater(rows[0]['fact_counts']['count'],0)
                    v=select(2,'email_preview',self.mail)
                elif len(rows)==2:
                    self.assertEqual(rows[1]['status'],'verified')
                    v=select(3,'email_status',self.pref)
                else:v=ReadStep(action='finish').model_dump()
            elif not rows:v=select(1,'free_classrooms',self.room)
            elif len(rows)==1:
                self.assertEqual(rows[0]['status'],'verified');self.assertEqual(rows[0]['fact_counts'],{'count':1,'shown':1})
                v=select(2,'campus_alerts',self.todo,{'sources':['todo']})
            elif len(rows)==2:
                self.assertEqual(rows[1]['status'],'needs_user')
                todo=rows[1].get('sources',{}).get('todo',{});self.assertNotIn('fetched',todo)
                if getattr(self,'strict_mfa',False) and not (todo.get('status')=='needs_mfa' or rows[1].get('auth')=='verification_required'):
                    v=ReadStep(action='clarify',question='请确认哪个来源需要验证。').model_dump()
                else:v=select(3,'exams',self.exam)
            else:
                self.assertEqual(rows[-1]['status'],'verified');self.assertGreater(rows[-1]['fact_counts']['count'],0)
                v=ReadStep(action='finish').model_dump()
            self.assertNotIn('fixture-student',json.dumps(data,ensure_ascii=False))
        elif name=='free_classrooms':
            self.assertEqual(data['question'],self.room)
            v=dict.fromkeys(body['tools'][0]['function']['parameters']['properties'])
            v.update(start_date=(date.fromisoformat(data['today'])+timedelta(days=1)).isoformat(),units=[2])
        elif name=='email_preview':
            self.assertEqual(data['question'],self.mail);v={'sources':['exam']}
        elif name=='arrange_verified_answer':
            v={'claims':[dict(goal_id=r['goal_id'],task=r['task'],style='plain',evidence_ids=[e['id'] for e in r['evidence']]) for r in data]}
        else:raise AssertionError('unexpected provider tool: '+name)
        msg={'role':'assistant','tool_calls':[{'id':'call_test','type':'function','function':{'name':name,'arguments':json.dumps(v)}}]}
        return httpx.Response(200,json={'model':MODEL,'choices':[{'finish_reason':'tool_calls','message':msg}]})
    def exercise(self):
        c,h,i,st=self.prepare()
        with patch.object(st,'desktop_campus_extra',wraps=st.desktop_campus_extra) as extra,patch.object(st,'desktop_chat_alerts',wraps=st.desktop_chat_alerts) as alerts:
            r=c.post('/api/chat',headers=h,json={'conversation_id':i,'intentional_desktop_send':True,
                'message':'麻烦先看看'+self.room+'；另外看下'+self.todo+'，即便教学平台还需验证，也帮我看'+self.exam})
        self.assertEqual(r.status_code,200,str(self.wire)+' '+repr(self.states)+' '+r.text)
        self.assertEqual([a.args[2] for a in extra.call_args_list],['free_classrooms','exams'],r.text);self.assertEqual(alerts.call_count,1)
        self.assertEqual([len(s) for s in self.states],[0,1,2,3],r.text);self.assertEqual(self.wire.count('arrange_verified_answer'),3)
        for t in ('合成空教室','验证','合成课程'):self.assertIn(t,r.text)
        self.assertNotIn('没有查到待办',r.text)
        print('PASS provider sequence: '+','.join(self.wire))
        print('PASS rooms=1; teaching-todo=needs_user without fetched count; independent exam count=',self.states[-1][-1]['fact_counts']['count'])

    def test_preflight_failure_does_not_invent_counts(self):
        from conversations.campus_read import local_business_read
        from core.errors import ApiError
        for code,msg,expected,status in ((428,'portal_mfa_required','needs_mfa','needs_user'),(403,'portal_resource_denied','denied','needs_user'),(503,'portal_origin_unavailable','failed','not_verified')):
            with self.subTest(code=code):
                def fail(_):raise ApiError(code,msg)
                observed={}
                _,actual=local_business_read('campus_alerts','',None,fail,alert_sources=('todo','notification'),observed=observed)
                self.assertEqual(actual,status)
                for source in ('todo','notification'):
                    self.assertEqual(observed['sources'][source],{'status':expected})

    def test_chat_can_preview_but_cannot_send_mail(self):
        self.mail_test=True;c,h,i,st=self.prepare()
        q='先查'+self.exam+'，给我生成'+self.mail+'，再列出'+self.pref
        with patch.object(st,'desktop_campus_extra',wraps=st.desktop_campus_extra) as extra,patch.object(fixture.mail,'send',side_effect=AssertionError('unapproved mail transmission')) as send:
            result=c.post('/api/chat',headers=h,json={'conversation_id':i,'intentional_desktop_send':True,'message':q})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual([a.args[2] for a in extra.call_args_list],['exams','email_preview','email_status'],result.text)
        self.assertEqual(extra.call_args_list[1].args[3],{'sources':['exam']})
        self.assertIn('尚未发送',result.text);self.assertIn('不向外投递',result.text)
        self.assertNotIn('fixture@example.invalid',result.text);send.assert_not_called()
        self.assertEqual([x['status'] for x in self.states[-1]],['verified']*3)
        print('PASS exam -> mail preview -> settings; zero SMTP calls')

    def test_composition(self):
        self.exercise()
    def test_specific_teaching_mfa_reaches_step_selector(self):
        self.strict_mfa=True
        self.exercise()
        denied=self.states[-1][1]
        self.assertTrue(denied.get('auth')=='verification_required' or denied.get('sources',{}).get('todo',{}).get('status')=='needs_mfa',denied)

if __name__=='__main__':unittest.main(verbosity=2)
