import sys,os,json,time,sqlite3,re,hashlib
from pathlib import Path
import argparse
p=argparse.ArgumentParser(description="Opt-in paid public EDD; stdout only. No account is used.")
p.add_argument('--live',action='store_true');p.add_argument('--limit',type=int,choices=range(1,33),default=2)
p.add_argument('--runtime',type=Path,default=Path(os.environ.get('GUET_EDD_RUNTIME',r'D:\guet-agent-campus-mfa\release\0.9.22\Campus-RAG-Windows\runtime')))
args=p.parse_args()
root=Path(__file__).resolve().parents[2];rt=args.runtime.resolve(strict=True)
public_fixture=(root/'scripts/evaluation/fixtures/edd/public60.json').read_bytes()
assert hashlib.sha256(public_fixture).hexdigest()=='ef561956f523247889428f64c41974716298596c959f8ff542f26c9f4e71c42d'
spec=json.loads(public_fixture)
chosen=["F3A","F5A","F5B","C3A","M4A","M4B","U2A","U3A","U4A","S1A","S4A","H4B"]
repeat=["F5A","U3A","S1A","H4B"]
print('DESIGN',json.dumps({'cases':chosen,'repeat':repeat,'potential_calls':32,'live':args.live,'limit':args.limit,'max_request_output':384,'max_input_tokens':74000,'max_output_tokens':13500}),flush=True)
if not args.live:raise SystemExit(0)
sys.path[:0]=[str(root/'backend'),str(rt/'rag-deps')]
os.environ.update(DATABASE_URL='sqlite:///:memory:',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',REGULATIONS_SNAPSHOT_PATH=str(rt/'regulations'/'regulations.snapshot'),REGULATIONS_VECTORS_PATH=str(rt/'regulations'/'regulations.vectors.bin'),REGULATIONS_BGE_MODEL_PATH=str(root/'model'/'embedding_m3'),REGULATIONS_RERANK_MODEL_PATH=str(root/'model'/'rerank_m3'),HF_HUB_DISABLE_TELEMETRY='1',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4')
def guard(e,a):
 if e=='open' and ((str(a[0]).lower().endswith('.env') and not (globals().get('_read_config') and Path(a[0])==Path(r'D:\guet-agent\.env'))) or (type(a[2])==int and a[2]&(os.O_CREAT|os.O_TRUNC|os.O_WRONLY|os.O_RDWR))):raise PermissionError('test guard')
 if e in ('os.remove','os.rename','os.mkdir','os.rmdir'):raise PermissionError('test guard')
 if e in ('socket.connect','socket.bind') and not globals().get('_live_net') and a[1][0] not in ('127.0.0.1','localhost','::1'):raise PermissionError('network disabled')
sys.addaudithook(guard)
from pydantic_settings import BaseSettings
orig=BaseSettings.__init__
def pure(self,*a,**kw):kw['_env_file']=None;return orig(self,*a,**kw)
BaseSettings.__init__=pure
snap=rt/'regulations'/'regulations.snapshot'
with sqlite3.connect(snap.as_uri()+'?mode=ro&immutable=1',uri=True) as db:E=[json.loads(v) for v, in db.execute('select payload from evidence order by ordinal')]
import asyncio,httpx,base64
from knowledge.regulations import dashscope_sai as sai,public_history as ph
from llm.dashscope_connection import BASE_URL,MODEL,read_key,KEY_FILE,make_tls
from llm.dashscope_live import LiveModel,scan_approved_text
from core.errors import ApiError
assert BASE_URL=='https://dashscope.aliyuncs.com/compatible-mode/v1'
assert MODEL=='deepseek-v4.1-flash-1017'
assert hashlib.sha256(snap.read_bytes()).hexdigest()==sai.APPROVED_SNAPSHOT
_read_config=True
key=read_key(str(rt/'service'/'deploy'/'llm-api.json'),os.getenv('DASHSCOPE_API_KEY'),KEY_FILE)
_read_config=False
public_context=spec["context"]
reviewed=set([327,328,333,335,337,339,341,345,346,349,350,355,356,357,358,366,369,370,371,381,387,390,392,418,497,500,501,502,511,512,517,523,526,528,532,533,536,537,548,550,551,311,331,359,338,498,503,510,486,455,393,557,560,556,342,340,348,549,547,442,535,453,484,422,405,508,434,504,391,522,427,543,362,433,336,380,379,310,308,354,559,464,558,554,694,363,531,383,695,458,492])
def cards_of(inds):
 return [{k:E[i][k] for k in ('title','text','heading_path')}|{'rank_group':'primary' if j==0 else 'related','highlights':[]} for j,i in enumerate(inds)]
def hist(ident,cards,q):
 if not ident.startswith('H'):return None
 v=public_context[ident.split(':')[0][:-1]]
 prevq,a=v[1:];pair=ph.pair_from_answer(prevq,a,cards_of([v[0]]))
 if not pair or not ph.safe_current(q,cards,()):return 'reject'
 clean=ph.validate(pair,ph._approved_originals())
 if not clean:return 'reject'
 return ph.PublicSnapshot((clean,),1,2)
class Wire(httpx.AsyncBaseTransport):
 def __init__(self,expected,remaining_i,remaining_o):
  self.expected=expected;self.remaining_i=remaining_i;self.remaining_o=remaining_o;self.attempt=0;self.visible=None;self.usage={};self.problem=None
 async def handle_async_request(self,req):
  global _live_net
  b=json.loads(req.content)
  if (str(req.url)!=BASE_URL+'/chat/completions' or b['model']!=MODEL or b['messages']!=self.expected or b['stream'] or 'tools' in b or b.get('enable_thinking') is not False):raise ValueError('unexpected public model request')
  size=len(json.dumps(b['messages'],ensure_ascii=False).encode('utf8'))+128
  if size>14000:
   self.problem='per_input_limit';raise ValueError('input exceeds cap')
  if size>self.remaining_i or self.remaining_o<384 or self.attempt:
   self.problem='budget';raise ValueError('budget')
  b['max_tokens']=384;headers=dict(req.headers);headers.pop('content-length',None);self.attempt=1
  _live_net=True
  try:
   async with httpx.AsyncClient(verify=make_tls(),trust_env=False,follow_redirects=False,timeout=httpx.Timeout(9,connect=5)) as c:
    resp=await c.post(str(req.url),headers=headers,content=json.dumps(b,ensure_ascii=False).encode())
   if resp.status_code==200:
    j=resp.json();self.visible=j['choices'][0]['message'].get('content')
    self.usage={k:j.get('usage',{}).get(k) for k in ('prompt_tokens','completion_tokens','total_tokens')}
   else:self.problem='HTTP-'+str(resp.status_code)
   return httpx.Response(resp.status_code,headers={'content-type':resp.headers.get('content-type','')},content=resp.content,request=req)
  except httpx.HTTPError as ex:self.problem=type(ex).__name__;raise
  finally:_live_net=False
def grade(ident,text):
 ident=ident.split(':',1)[0];v=re.sub(r'\s+','',text or '')
 rules={
  'F3A':[r'6|六',r'10|十',r'门'],'F5A':[r'567'],'F5B':[r'500'],
  'C3A':[r'学院主管领导'],'M4A':[r'35',r'2024',r'不执行|不适用|仅执行'],
  'M4B':[r'35',r'2025',r'适用|执行',r'达到|含|属于|范围|是'],
  'U2A':[r'[一1]个工作日',r'未(?:保证|规定|明确|说明)|没有.*(?:保证|规定|明确)|不能保证'],
  'U3A':[r'20',r'10',r'差异|不一致|不同|不能.*唯一'],
  'U4A':[r'25',r'10',r'重叠|同时|两栏|两种|两个分段'],
  'S1A':[r'校团委'],'S4A':[r'学院本科教学教授委员会'],'H4B':[r'15个?工作日']}
 fact=all(re.search(p,v) for p in rules[ident])
 if ident=='U4A' and re.search(r'不属于|不在.{0,5}10名',v):fact=False
 fmt=(re.fullmatch(r'审批[：:]校团委[。.]?',v) if ident=='S1A'
      else re.fullmatch(r'裁决[：:]学院本科教学教授委员会[。.]?',v) if ident=='S4A' else True)
 return {'facts':bool(fact),'format':bool(fmt),'strict':bool(fact and fmt)}

async def run():
 global I,O,N
 I,O,N=0,0,0
 from knowledge.regulations.desktop_turn import PublicReply
 ix={(v['title'],tuple(v['heading_path'])):i for i,v in enumerate(E)}
 src={};cases=[]
 for a,qa,ga,_,qb,gb,_ in spec['cases']:
  src[a+'A']=(qa,ga);src[a+'B']=(qb,gb)
 for ident in chosen:
  q,g=src[ident];cases.append(('gold',ident,q,list(map(int,g.split('+')))))
 if args.limit>len(cases):
  capture={}
  for ident in chosen:
   q,_=src[ident];cards=PublicReply.lookup(q).evidence.get('regulation_cards',[])
   capture[ident]=[ix[c['title'],tuple(c['heading_path'])] for c in cards]
   cases.append(('retrieved',ident,q,capture[ident]))
  for ident in repeat:
   for j in (1,2):cases.append(('retrieved-repeat',ident+':'+str(j),src[ident][0],capture[ident]))
 for label,ident,q,inds in cases:
  def emit(data):print('CLOUD',json.dumps([label,ident,*data],ensure_ascii=False,separators=(',',':')),flush=True)
  if not inds or not set(inds)<=reviewed:emit(['audit_or_empty',0]);continue
  cards=cards_of(inds)
  try:scan_approved_text(q)
  except ApiError:emit(['product_scan',0]);continue
  payload=sai.verified_payload(q,cards)
  if payload is None:emit(['product_gate',0]);continue
  historical=hist(ident,cards,q)
  if historical=='reject':emit(['history_gate',0]);continue
  msgs=ph.answer_messages(sai._PROMPT,payload,historical)
  if historical is not None and len(msgs)!=4:emit(['history_gate',0]);continue
  if N>=args.limit:emit(['budget',0]);break
  wire=Wire(msgs,74000-I,13500-O);obs=[]
  api=LiveModel(key,observe=obs.append,transport=wire);t=time.monotonic()
  out=await api.interpret_public(q,cards,public_snapshot=historical)
  took=round(time.monotonic()-t,3);N+=wire.attempt
  if wire.attempt and not all(isinstance(v,int) for v in wire.usage.values()) or wire.attempt and not wire.usage:
   emit([wire.problem or 'missing-usage',wire.attempt,took]);break
  if wire.problem=='per_input_limit':emit([wire.problem,0,took]);continue
  if wire.problem:emit([wire.problem,wire.attempt,took]);break
  if not wire.attempt:emit(['provider_not_invoked',0]);continue
  I+=wire.usage['prompt_tokens'];O+=wire.usage['completion_tokens']
  if hasattr(out,'spans'):
   st='accepted';shown=out.text
   assert all(cards[i]['text'][a:b]==s for i,a,b,s in out.spans)
   cited=[inds[i] for i,a,b,s in out.spans]
  else:
   st='insufficient' if out==sai.INSUFFICIENT else ('rejected' if out==sai.UNAVAILABLE else 'other');shown=out;cited=[]
  # Preserve conflict protection in user-facing score separately, without treating source-note fallback as model success.
  from knowledge.regulations.contextual import source_notes
  local=source_notes({'text':'公开原文','regulation_cards':cards,'regulations_status':'ok'},question=q)
  conflict=local.get('source_conflict') is True
  delivered=sai.apply_answer(local,out,question=q)
  rawmark=grade(ident,shown)
  if not cited:rawmark['facts']=rawmark['strict']=False
  print('SCORE',json.dumps([label,ident,rawmark,grade(ident,delivered['text']),conflict],ensure_ascii=False),flush=True)
  emit([st,1,took,wire.usage,cited,shown,conflict,(wire.visible or '')[:1500],obs[-1].get('outcome') if obs else None, obs[-1].get('finish') if obs else None])
asyncio.run(run())
print('MEASURED',json.dumps({'calls':N,'prompt_tokens':I,'completion_tokens':O}),flush=True)