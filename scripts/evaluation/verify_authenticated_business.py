"""Offline synthetic campus EDD. All accounts, school data and tokens exist only in memory.
Run from the checkout using its backend Python: python -B scripts/evaluation/verify_authenticated_business.py [--holdout].
JSON lines are observations, never persisted. No registration at a real school or cloud access.
"""
import os,sys,json,time,secrets,hashlib,copy,logging
from pathlib import Path
if '--l3' in sys.argv and '--mixed' not in sys.argv:sys.argv.append('--mixed')
from datetime import date,datetime,timedelta,timezone
from http.cookies import SimpleCookie
from types import SimpleNamespace as NS
from contextlib import ExitStack
from unittest.mock import patch
root=Path(__file__).resolve().parents[2];rt=Path(os.environ.get('GUET_TEST_RUNTIME') or os.environ.get('GUET_EDD_RUNTIME') or sys.prefix)
if rt.name.lower()=='python' and (rt.parent/'rag-deps').is_dir():rt=rt.parent
sys.path[:0]=[str(root/'backend'),str(rt/'rag-deps')]
ORIG='https://127.0.0.1:19741';today=date(2026,12,23)
os.environ.update(DATABASE_URL='sqlite:///:memory:',ALLOWED_ORIGINS=json.dumps([ORIG]),LLM_API_CONFIG_PATH='fixture-unconfigured',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',REGULATIONS_SNAPSHOT_PATH='',REGULATIONS_VECTORS_PATH='',REDIS_URL='')
def guard(ev,a):
 if ev=='open':
  p=str(a[0]).replace('\\','/').lower();flags=a[2]
  if p.endswith('.env') or '/school_sessions/' in p or '/course_tables/' in p or '/run/postgres' in p or p.endswith('llm-api.json') or (type(flags)==int and flags&(os.O_CREAT|os.O_TRUNC|os.O_WRONLY|os.O_RDWR)):raise PermissionError('fixture-only no private filesystem')
 if ev in ('os.remove','os.rename','os.mkdir','os.rmdir'):raise PermissionError('no disk change')
 if ev in ('socket.connect','socket.bind') and a[1][0] not in ('127.0.0.1','::1','localhost'):raise PermissionError('offline fixture')
sys.addaudithook(guard)
from pydantic_settings import BaseSettings
org_init=BaseSettings.__init__
def nodot(self,*a,**k):k['_env_file']=None;return org_init(self,*a,**k)
BaseSettings.__init__=nodot
import asyncio,httpx
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from database import db
db.engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
from sqlalchemy import event as sqlev
held=set()
@sqlev.listens_for(db.engine,'connect')
def adapters(conn,rec):
 def take(*k):
  if k in held:return False
  held.add(k);return True
 def give(*k):
  if k not in held:return False
  held.remove(k);return True
 conn.create_function('pg_try_advisory_lock',-1,take);conn.create_function('pg_advisory_unlock',-1,give)
db.SessionLocal.configure(bind=db.engine)
from application import desktop_full
desktop_full.activate(ORIG,root,synthetic=False)
from application.app import app
from application import campus_real_local as loc,campus_parity as par
from security import school_auth,auth,school_store
from campus import schedule,classrooms
from agent.orchestration import campus_parameter_flow as flow
from core.errors import ApiError
from conversations import campus_router
from notifications.mail import BEIJING
from core import redis_cache
logging.disable(logging.CRITICAL)
class SimDate(datetime):
 @classmethod
 def now(cls,tz=None):
  x=datetime(2026,12,23,10,0,tzinfo=BEIJING)
  return x.astimezone(tz) if tz else x.replace(tzinfo=None)
delta=[0]
def epoch():return datetime(2026,12,23,10,0,tzinfo=BEIJING).timestamp()+delta[0]
clk=NS(time=epoch,monotonic=time.monotonic)
phase={'A':'NORMAL','B':'NORMAL'};safe_pw={a:secrets.token_urlsafe(18) for a in 'AB'}
users={('simStudent'+a):a for a in 'AB'}
cas_ch={};school_creds={};portal_creds={};trace=[];fixture_unexpected=[];tool=[];stage=[]
def h_user(tok,registry):
 row=registry.get(tok);return row[0] if row and row[1]>epoch() else None
def issue(reg,a,ttl=259200):
 k=secrets.token_urlsafe(24);reg[k]=(a,epoch()+ttl);return k
semester={'id':31,'nameZh':'合成2026秋','startDate':'2026-12-21','endDate':'2027-01-31'}
def ident(a):return 701 if a=='A' else 702
def xname(a,key):return {'A':{'course':'甲组图论实验','today':'甲组周三电路','todo':'甲组提交蓝图','notification':'甲组实验签到提醒','bulletin':'甲组机房公告'},'B':{'course':'乙组离散数学','today':'乙组周三写作','todo':'乙组提交绿表','notification':'乙组课程提醒','bulletin':'乙组教室公告'}}[a][key]
from urllib.parse import parse_qs
from email.utils import formatdate
from conversations import public_campus
# Mock CAS is the credential verifier for these two pre-provisioned fake accounts.
# Observe the genuine client encoder's opaque result without modifying it or a security setting.
# Only the transient digest of the generated wire value and the known synthetic credential predicate enter the fixture.
enc0=school_auth._encrypt;wire_proofs={};forms=set();auth_steps=[]
def observe_wire(pw,salt):
 opaque=enc0(pw,salt)
 owner=next((a for a,p in safe_pw.items() if secrets.compare_digest(pw,p)),None)
 wire_proofs[hashlib.sha256(opaque.encode()).digest()]=owner
 return opaque
def obs_gate(fn):
 def call(*a,**kw):
  g=fn(*a,**kw);stage.append(['gate',g.kind,g.capability,g.public_part]);return g
 return call
def remote(req):
 h,p,m=req.url.host,req.url.path,req.method
 ck=SimpleCookie();ck.load(req.headers.get('cookie',''))
 val=lambda nm:ck[nm].value if nm in ck else ''
 a=h_user(val('FIX_SSO'),school_creds); role=h_user(val('role_token'),portal_creds)
 def rsp(n=200,**kw):return httpx.Response(n,request=req,**kw)
 def obs(source,a):trace.append([a,source]);return phase.get(a,'NORMAL')
 if h=='cas.guet.edu.cn':
  if m=='GET' and p=='/authserver/login':
   f=secrets.token_urlsafe(20);forms.add(f);auth_steps.append('form')
   return rsp(text=f'<form><input id="pwdEncryptSalt" value="fixtureSalt01234"><input name="cllt" value="userNameLogin"><input name="execution" value="{f}"></form>')
  if m=='GET' and 'checkNeedCaptcha' in p:return rsp(json={'isNeed':False})
  if m=='POST' and p=='/authserver/login':
   f={k:v[0] for k,v in parse_qs(req.content.decode()).items()};nonce=f.get('execution');owner=users.get(f.get('username'))
   if nonce not in forms:return rsp(401)
   forms.remove(nonce)
   actual=wire_proofs.pop(hashlib.sha256(f.get('password','').encode()).digest(),None)
   if not owner or actual!=owner:auth_steps.append('bad');return rsp(text='<b id="showErrorTip">密码不正确</b>')
   auth_steps.append('assertion');exp=formatdate(epoch()+3600,usegmt=True)
   return rsp(302,headers={'location':'https://bkjwtest.guet.edu.cn/student/home','set-cookie':'FIX_SSO='+issue(school_creds,owner,3600)+'; Domain=guet.edu.cn; Path=/; Secure; Expires='+exp})
 if h=='bkjwtest.guet.edu.cn' and p=='/student/home':return rsp() if a else rsp(401)
 if h=='bkjwtest.guet.edu.cn' and p=='/student/home/get-account-login-info':
  if not a:return rsp(401)
  auth_steps.append('login_info');return rsp(json={'accountAssoc':ident(a),'loginDateTime':'2026-12-23 10:00:00'})
 if h=='courses.guet.edu.cn':
  if p=='/login':
   if not a or phase[a]=='PORTAL_OFF':return rsp(403)
   return rsp(headers={'set-cookie':'role_token='+issue(portal_creds,a,1800)+'; Path=/; Secure'},text='synthetic portal')
  if not role:return rsp(401)
  if phase[role]=='PORTAL_OFF':obs('portal_session!401',role);return rsp(401)
  a=role;s=phase[a];uid=ident(a);base={'id':uid,'course_id':uid,'course_name':'合成教学'}
  if p=='/user/index':return rsp(text='userId='+str(uid))
  if p=='/api/todos':
   obs('todo!403' if s=='TODO_DENY' else 'todo!503' if s=='TODO_FAIL' else 'todo#0' if s=='EMPTY' else 'todo',a);return rsp(403) if s=='TODO_DENY' else rsp(503) if s=='TODO_FAIL' else rsp(json={'todo_list':[] if s=='EMPTY' else [{**base,'title':xname(a,'todo')}]})
  if p=='/api/course-bulletins':
   obs('bulletin',a);return rsp(json={'bulletins':[dict(base,title=xname(a,'bulletin'))]})
  if p==f'/ntf/users/{uid}/notifications':
   obs('notification',a);return rsp(json={'notifications':[{**base,'type':'activity_updated','payload':{'title':xname(a,'notification')}}]})
 elif h=='bkjwtest.guet.edu.cn':
  if not a:return rsp(401)
  s=phase[a];uid=ident(a)
  if p.endswith('/for-std/course-table'):
   obs('table_header!503' if s=='COURSE_FAIL' else 'table_header',a)
   if s=='COURSE_FAIL':return rsp(503)
   packed=json.dumps(json.dumps([semester],ensure_ascii=False),ensure_ascii=False)[1:-1]
   return rsp(text=f"var bizTypeId=1; var personId={uid}; var studentIds=[{uid}]; var semesters = JSON.parse('{packed}');")
  if p.endswith('/print-data'):
   obs('schedule',a)
   def activity(day,key):return {'lessonId':uid*10+day,'courseName':xname(a,key),'weekday':day,'weekIndexes':[1],'startUnit':1,'endUnit':2,'startTime':'08:00','endTime':'09:40','room':a+'101'}
   return rsp(json={'studentTableVms':[{'activities':([activity(3,'today')] if s=='EMPTY' else [activity(3,'today'),activity(4,'course')])}]})
  if p.endswith('/course-units'):return rsp(json={'data':[{'indexNo':1,'nameZh':'第一节'}]})
  if '/get-data' in p:return rsp(json={'lessons':[],'arrangedLessonSearchVms':[]})
  if str(req.url).split('?')[0]==classrooms.FREE_LIST:
   obs('rooms',a);v=json.loads(req.content);return rsp(json={'roomList':[{'code':'R101','nameZh':'合成甲101','seats':36}] if v['dateTimeSegmentCmd']['startDateTime']=='2026-12-24' else []})
 fixture_unexpected.append((m,p));return rsp(404)
scinit=loc.OfficialSchoolClient.__init__
def local_http(self,*a,**kw):return scinit(self,*a,transport=httpx.MockTransport(remote),**kw)
def portalclient(self,**kw): return par.PortalClient(transport=httpx.MockTransport(remote),**kw)
def wrap(fn,kind):
 def inner(*a,**kw):
  u=a[1];payload=a[-1];tool.append([kind,u.id,payload]);return fn(*a,**kw)
 return inner
def observe_plan(fn):
 def run(*a,**kw):
  p=fn(*a,**kw);stage.append(['plan',str(getattr(p,'intent',None)),str(getattr(p,'kind',None)),str(getattr(p,'route',None)),str(getattr(p,'alert_sources',None))]);return p
 return run
async def execute():
 tr=httpx.ASGITransport(app=app,client=('127.0.0.1',45109))
 def new():return httpx.AsyncClient(transport=tr,base_url=ORIG,headers={'origin':ORIG})
 async with app.router.lifespan_context(app):
  with ExitStack() as stack:
   for obj,n,f in [(auth,'utcnow',lambda:datetime.fromtimestamp(epoch(),timezone.utc).replace(tzinfo=None)),(school_auth,'time',clk),(school_store,'time',clk),(school_auth,'_encrypt',observe_wire),(public_campus,'gate',obs_gate(public_campus.gate)),(loc.OfficialSchoolClient,'__init__',local_http),(par.Portal,'client',portalclient),(flow,'campus_today',lambda:today),(loc,'datetime',SimDate),(schedule,'datetime',SimDate),(redis_cache,'cache_get',lambda *a:None),(redis_cache,'cache_set',lambda *a:None),(app.state,'desktop_chat_course',wrap(app.state.desktop_chat_course,'schedule')),(app.state,'desktop_chat_alerts',wrap(app.state.desktop_chat_alerts,'alerts')),(campus_router,'plan',observe_plan(campus_router.plan))]:stack.enter_context(patch.object(obj,n,f))
   if '--mixed' in sys.argv:
    # The full primary/CSRF/school authentication remains real. Only the public
    # retrieval and provider transports here are fixtures; each receives its own input.
    import sqlite3
    from dataclasses import replace
    from knowledge.regulations import desktop_turn as public,dashscope_sai as sai
    from llm.dashscope_live import LiveModel
    from llm.dashscope_connection import MODEL
    from core.config import settings
    sn=rt/'regulations'/'regulations.snapshot'
    assert sn.is_file() and hashlib.sha256(sn.read_bytes()).hexdigest()==sai.APPROVED_SNAPSHOT
    with sqlite3.connect(sn.as_uri()+'?mode=ro&immutable=1',uri=True) as con:
     doc=json.loads(con.execute('select payload from evidence where ordinal=390').fetchone()[0])
    assert '转学' in doc['title']
    kq='桂电转学公示至少几个工作日';ans='通过学校网站进行不少于5 个工作日的公示。';assert ans in doc['text']
    def look(q,**kw):
     tool.append(('public',None,q))
     assert q.rstrip('？?。')==kq and not kw.get('with_attachment')
     c={k:doc[k] for k in ('text','title','heading_path')}|{'highlights':[],'rank_group':'primary'}
     return public.PublicReply({'regulation_cards':[c],'regulations_status':'ok','text':ans})
    def wire(req):
     stage.append(['attempt','provider'])  # Count attempts even if validation or decoding rejects the request.
     b=json.loads(req.content);assert b['model']==MODEL and str(req.url)==sai.BASE_URL+'/chat/completions'
     data=json.loads(b['messages'][-1]['content'])
     raw=json.dumps(data,ensure_ascii=False)
     assert not any(k in raw.lower() for k in ('simstudent','password','cookie','凭证','x-csrf','session'))
     if 'tools' in b and b['tool_choice']['function']['name']=='plan_campus_reads':
      name='plan_campus_reads';assert '--l3' in sys.argv
      assert set(data)=={'inventory','utterance'} and all(set(x)=={'argument_ref','tool','scope_complete','sources'} for x in data['inventory'])
      assert all(set(x)=={'join','speech','ref'} for x in data['utterance'])
      assert not any(x in raw for x in ('甲组','乙组','2026','张三','教学','明天'))
      answer=next(v[4] for v in l3rows if v[0]==id)
      assert answer is not None
      args={'choice':'clarify' if answer=='clarify' else 'use_read_plan','tasks':[] if answer=='clarify' else answer}
      msg={'role':'assistant','tool_calls':[{'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
      finish='tool_calls';stage.append(['wire','route',len(data['inventory'])])
     elif 'tools' in b:
      name=b['tool_choice']['function']['name'];assert name=='arrange_verified_answer'
      assert '转学公示' not in raw and all(set(x)=={'task','tool','status','lines'} for x in data)
      meta={'sections':[{'task':v['task'],'style':'plain','lines':list(range(1,len(v['lines'])+1))} for v in data]}
      msg={'role':'assistant','tool_calls':[{'type':'function','function':{'name':name,'arguments':json.dumps(meta)}}]}
      finish='tool_calls';stage.append(['wire','personal',len(data)])
     else:
      assert data['question'].rstrip('？?。')==kq and '甲组' not in raw and '乙组' not in raw
      msg={'role':'assistant','content':json.dumps({'status':'answered','answer':ans,'citations':[{'source':1,'quote':ans}]},ensure_ascii=False)}
      finish='stop';stage.append(['wire','public',1])
     return httpx.Response(200,json={'model':MODEL,'choices':[{'finish_reason':finish,'message':msg}],'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}})
    api=LiveModel('test-only',transport=httpx.MockTransport(wire))
    stack.enter_context(patch.object(settings,'regulations_snapshot_path',str(sn)))
    stack.enter_context(patch.object(public.PublicReply,'lookup',side_effect=look))
    stack.enter_context(patch.object(app.state,'desktop_full',replace(app.state.desktop_full,dashscope_direct_send="--manual-consent" not in sys.argv,dashscope_live=api)))
   async with new() as A,new() as B,new() as G:
    async def login(c,k,bad=False):
     u='simStudent'+k
     ch=await c.post('/api/auth/school/challenge',json={'username':u});assert ch.status_code==200,(ch.status_code,ch.text)
     r=await c.post('/api/auth/school/login',json={'username':u,'challenge_id':ch.json()['challenge_id'],'password':'wrong-fixture' if bad else safe_pw[k]})
     if bad:return [r.status_code,'set-cookie' in r.headers]
     assert r.status_code==200,(r.status_code,r.json().get('error'))
     c.headers['x-csrf-token']=r.json()['csrf_token']
     me=await c.get('/api/auth/me'); prof=await c.get('/api/campus/profile');cap=await c.get('/api/campus/capabilities')
     tok=c.cookies.get(auth.COOKIE_NAME);s=school_auth.has_session(tok)
     with db.SessionLocal() as sess:
      row=sess.get(db.Session,tok);assert row and row.expires_at>auth.utcnow();ttl=(row.expires_at-row.created_at).total_seconds()
     assert me.status_code==200 and me.json()['username']==u and s and school_auth.session_username(tok)==u
     return [me.status_code,prof.status_code,cap.status_code,cap.json()['classrooms'],s,ttl, 'httponly' in r.headers['set-cookie'].lower(), 'secure' in r.headers['set-cookie'].lower()]
    print('AUTH',json.dumps([await login(G,'A',True),await login(A,'A'),await login(B,'B'),(await G.get('/api/auth/me')).status_code]),flush=True)
    async def conv(c):
     r=await c.post('/api/conversations',json={});assert r.status_code==200,(r.status_code,r.text);return r.json()['id']
    async def event(c,q,cid=None,guest=False):
     trace.clear();tool.clear();stage.clear()
     r=await c.post('/api/campus/guest-chat/stream' if guest else '/api/chat',headers=({'X-GUET-Guest-Composer':'v1'} if guest else {}),json=({'message':q} if cid==None else {'message':q,'conversation_id':cid,**({('outbound_consent' if '--manual-consent' in sys.argv else 'intentional_desktop_send'):True} if '--mixed' in sys.argv else {})}))
     if r.status_code!=200:return [r.status_code,False,r.json().get('error'),list(tool),list(trace),list(stage)]
     frames=[json.loads(x[6:]) for x in r.text.splitlines() if x.startswith('data: ') and x!='data: [DONE]']
     visible=''.join(str(x.get('delta') or x.get('content') or '') for x in frames)
     if not visible:visible=str([(list(x),x.get('text') or x.get('error')) for x in frames])[:320]
     return [r.status_code,'data: [DONE]' in r.text,visible,list(tool),list(trace),list(stage)]
    ca=await conv(A);cb=await conv(B)
    if '--mixed' in sys.argv:
     before=len(tool);denied=await A.post('/api/chat',json={'message':'查看教学待办','conversation_id':ca})
     assert denied.status_code==403 and len(tool)==before
     print('CONSENT missing marker -> 403; no tool invocation',flush=True)
    if '--parallel' in sys.argv:
     # Check only own visible results from normally authenticated concurrent requests.
     # Timing here is not a production DB benchmark (fixture SQLite, not PostgreSQL).
     totals=[]
     for width in (1,2,4,8):
      jobs=[]
      for n in range(width):
       client,owner=(A,'甲组') if n%2==0 else (B,'乙组')
       other='乙组' if n%2==0 else '甲组'
       jobs.append((client,await conv(client),owner,other))
      async def own(job):
       client,cid,owner,other=job
       try:
        rr=await client.post('/api/chat',json={'message':'查看教学待办','conversation_id':cid})
        if rr.status_code!=200:return [rr.status_code,False,False,False]
        frames=[json.loads(l[6:]) for l in rr.text.splitlines() if l.startswith('data: ') and l!='data: [DONE]']
        text=''.join(f.get('delta','')+f.get('content','') for f in frames)
        return [rr.status_code,'data: [DONE]' in rr.text,owner in text,other in text]
       except Exception as ex:return [type(ex).__name__,False,False,False]
      results=await asyncio.gather(*(own(j) for j in jobs))
      print('PARALLEL',width,json.dumps(results),flush=True);totals.extend(results)
     assert all(code==200 and done and mine and not foreign for code,done,mine,foreign in totals)
     return
    fixture=Path(__file__).resolve().parent/'fixtures'/'edd'/'business44.json';raw=fixture.read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='8a78c91b87cacf01dc827da43fdf6b4902683837ad5df907358015df33de7643'
    CASEDEF=json.loads(raw)
    for n,sha in {"mixed8.json":"ef830a2c8895a3e1c93ef4f6a8a875755ec5a6d438a4d13146baeff422cefec1","plan_holdout12.json":"ed557d14c2a994e3ba2795270ae4f30fec1dcdf50b162395ebee2808734a8fd3"}.items():assert hashlib.sha256(fixture.with_name(n).read_bytes()).hexdigest()==sha
    if '--holdout' in sys.argv:
     CASEDEF=[(i,'A',q,actions, '',200,'') for i,q,actions in json.loads(fixture.with_name('plan_holdout12.json').read_bytes())]
    if '--mixed' in sys.argv:CASEDEF=json.loads(fixture.with_name('mixed8.json').read_bytes())
    if '--l3' in sys.argv:
     r=fixture.with_name('bounded_l3_12.json').read_bytes();assert hashlib.sha256(r).hexdigest()=='9e68a8a5cc88611e5630ea37fd20474522e7e9dbf415b25beeb09593f5fcb11a'
     l3rows=json.loads(r);CASEDEF=[(i,'A',q,act,facts,200,'') for i,q,act,facts,response in l3rows]
    counters=[]
    def action(obs):
     out=[]
     for k,uid,arg in obs:
      if k=='public':out+=['P']
      elif k=='schedule':out+=['S']
      elif k=='alerts':out+=[{'todo':'T','notification':'N','bulletin':'B'}.get(s,'?') for s in arg]
     return ''.join(out)
    async def capabilities(c):
     return [(await c.get('/api/auth/me')).status_code,(await c.get('/api/campus/capabilities')).status_code]
    prior=None
    for id,env,q,actions,go,code,style in CASEDEF:
     # Reauthenticate once on transition into a new service state. No cached timetable is carried between states.
     who='B' if env in ('B','TODO_DENY','PORTAL_OFF','OTHER') else 'A'
     c=B if who=='B' else A
     if env in ('G','NOAUTH'):c=G
     if env!=prior and env in ('EMPTY','TODO_FAIL','COURSE_FAIL','TODO_DENY','PORTAL_OFF'):
      phase[who]=env;await login(c,who)
     flags={'SCHOOLEXP':3601,'APPEXP':259201};delta[0]=flags.get(env,0)
     if env!=prior and env in flags:
      print('EXP',env,await capabilities(c),flush=True)
     prior=env
     if env=='OTHER':cid=ca
     elif c is G or env in flags or env=='NOCSRF':cid=None
     else:cid=await conv(c)
     if style=='sandwich':
      for pc in ('查一下明天的课表','查一下教学待办'):print('POS',id,'before',json.dumps(await event(c,pc,cid),ensure_ascii=False),flush=True)
     if env=='NOCSRF':saved=c.headers.pop('x-csrf-token')
     ev=await event(c,q,cid,env=='G')
     if env=='NOCSRF':c.headers['x-csrf-token']=saved
     if style=='sandwich':
      for pc in ('查一下明天的课表','查一下教学待办'):print('POS',id,'after',json.dumps(await event(c,pc,cid),ensure_ascii=False),flush=True)
     print('TEST',json.dumps([id,action(ev[3]),ev],ensure_ascii=False),flush=True)
     if str(fixture.parents[2]) not in sys.path:sys.path.insert(0,str(fixture.parents[2]))
     from edd_business_grader import check
     checked=check((id,env,q,actions,go,code,style),action(ev[3]),ev)
     if '--mixed' in sys.argv:
      if '--l3' in sys.argv:expected=(['route','personal'] if actions else [] if next(v[4] for v in l3rows if v[0]==id) is None else ['route'])
      else:expected=[{'P':'public','S':'personal','T':'personal'}[v] for v in actions]
      checked['wire_scope']=[x[1] for x in ev[5] if x[0]=='wire']==expected
      checked['wire_attempts']=sum(x[0]=='attempt' for x in ev[5])==len(expected)
     counters.append((id,checked))
    failed=[(i,[k for k,v in c.items() if not v]) for i,c in counters if not all(c.values())]
    print('SCORED',len(counters)-len(failed),'/',len(counters),'FAIL',failed,flush=True)
    print('UNEXPECTED',fixture_unexpected)
    assert not fixture_unexpected and not failed
asyncio.run(execute())
