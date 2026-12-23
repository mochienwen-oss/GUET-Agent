import sys,os,json,time,sqlite3,re,hashlib
from pathlib import Path
root=Path.cwd();rt=Path(os.environ.get('GUET_EDD_RUNTIME',r'D:\guet-agent-campus-mfa\release\0.9.22\Campus-RAG-Windows\runtime'))
sys.path[:0]=[str(root/'backend'),str(rt/'rag-deps')]
os.environ.update(DATABASE_URL='sqlite:///:memory:',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',REGULATIONS_SNAPSHOT_PATH=str(rt/'regulations'/'regulations.snapshot'),REGULATIONS_VECTORS_PATH=str(rt/'regulations'/'regulations.vectors.bin'),REGULATIONS_BGE_MODEL_PATH=str(root/'model'/'embedding_m3'),REGULATIONS_RERANK_MODEL_PATH=str(root/'model'/'rerank_m3'),HF_HUB_DISABLE_TELEMETRY='1',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4')
def guard(e,a):
 if e=='open' and (str(a[0]).lower().endswith('.env') or (type(a[2])==int and a[2]&(os.O_CREAT|os.O_TRUNC|os.O_WRONLY|os.O_RDWR))):raise PermissionError('test guard')
 if e in ('os.remove','os.rename','os.mkdir','os.rmdir'):raise PermissionError('test guard')
 if e in ('socket.connect','socket.bind') and (not isinstance(a[1],tuple) or a[1][0] not in ('127.0.0.1','::1','localhost')):raise PermissionError('network disabled')
 if e=='socket.getaddrinfo' and a[0] not in ('127.0.0.1','::1','localhost'):raise PermissionError('DNS disabled')
sys.addaudithook(guard)
from pydantic_settings import BaseSettings
orig=BaseSettings.__init__
def pure(self,*a,**kw):kw['_env_file']=None;return orig(self,*a,**kw)
BaseSettings.__init__=pure
snap=rt/'regulations'/'regulations.snapshot'
with sqlite3.connect(snap.as_uri()+'?mode=ro&immutable=1',uri=True) as db:E=[json.loads(v) for v, in db.execute('select payload from evidence order by ordinal')]
import asyncio,httpx
from llm import business_response as br
from llm.dashscope_live import LiveModel
from llm.dashscope_connection import MODEL
from conversations.business_plan import compile_reads
from datetime import date
owned=(('schedule','课表结果：\n- 2026-12-24，甲组图论实验，A101','verified'),)
def fake(body,finish='tool_calls',name='arrange_verified_answer'):
 return httpx.Response(200,json={'model':MODEL,'choices':[{'finish_reason':finish,
 'message':{'role':'assistant','tool_calls':[{'type':'function','function':{'name':name,'arguments':json.dumps(body)}}]}}]})
async def main():
 wire=[]
 for tag,resp,ok in [
 ('normal',fake({'sections':[{'task':1,'style':'plain','lines':[1,2]}]}),True),
 ('partial',fake({'sections':[{'task':1,'style':'plain','lines':[1]}]}),False),
 ('schema',fake({'sections':[{'task':1,'style':'plain'}]}),False),
 ('values',fake({'sections':[{'task':2,'style':'plain','lines':[1,2]}]}),False),
 ('reorder',fake({'sections':[{'task':1,'style':'plain','lines':[2,1]}]}),False),
 ('extra',fake({'sections':[{'task':1,'style':'plain','lines':[1,2]}],'unverified_text':'另一门课'}),False),
 ('wrong-tool',fake({},name='different_layout'),False),
 ('timeout-or-service',httpx.Response(503),False)]:
  def respond(req):
   body=json.loads(req.content);wire.append(body)
   assert body['tools'][0]['function']['strict'] is True and body['tool_choice']['function']['name']=='arrange_verified_answer'
   record=json.loads(body['messages'][-1]['content'])
   assert set(record[0])=={'tool','task','lines','status'} and record[0]['status']=='verified'
   return resp
  provider=LiveModel('synthetic-only',transport=httpx.MockTransport(respond))
  out=await br.organize(provider,owned)
  assert (out==owned[0][1]) if ok else out is None,tag
 assert len(wire)==8
 def no(req):raise AssertionError('should not leave device')
 provider=LiveModel('synthetic-only',transport=httpx.MockTransport(no))
 assert await br.organize(provider,(('schedule','账号：合成占位','verified'),)) is None
 p=compile_reads('先看明天的课表，再查教学待办',None,date(2026,12,23))
 for value,expect in [('clarify',False),('use_read_plan',True),('unrecognized',False)]:
  def decision(req):
   body=json.loads(req.content);task=json.loads(body['messages'][-1]['content'])
   assert all(set(k)=={'tool','when','sources','scope_complete','depends_on'} for k in task)
   assert '2026' not in json.dumps(task)
   return fake({'choice':value},name='choose_campus_read')
  provider=LiveModel('synthetic-only',transport=httpx.MockTransport(decision))
  assert await br.approve_plan(provider,p)==expect
 print('LOCAL provider-contract 12/12 (8 layouts, 1 no-send, 3 finite routing choices).')
asyncio.run(main())
