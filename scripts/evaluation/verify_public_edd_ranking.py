import sys,os,json,time,sqlite3,re,hashlib
from pathlib import Path
root=Path.cwd();rt=Path(os.getenv('GUET_EDD_RUNTIME',r'D:\guet-agent-campus-mfa\release\0.9.22\Campus-RAG-Windows\runtime'))
sys.path[:0]=[str(root/'backend'),str(rt/'rag-deps')]
os.environ.update(DATABASE_URL='sqlite:///:memory:',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',REGULATIONS_SNAPSHOT_PATH=str(rt/'regulations'/'regulations.snapshot'),REGULATIONS_VECTORS_PATH=str(rt/'regulations'/'regulations.vectors.bin'),REGULATIONS_BGE_MODEL_PATH=str(root/'model'/'embedding_m3'),REGULATIONS_RERANK_MODEL_PATH=str(root/'model'/'rerank_m3'),HF_HUB_DISABLE_TELEMETRY='1',TOKENIZERS_PARALLELISM='false',OMP_NUM_THREADS='4',MKL_NUM_THREADS='4')
def guard(e,a):
 if e=='open' and (str(a[0]).lower().endswith('.env') or (type(a[2])==int and a[2]&(os.O_CREAT|os.O_TRUNC|os.O_WRONLY|os.O_RDWR))):raise PermissionError('test guard')
 if e in ('os.remove','os.rename','os.mkdir','os.rmdir'):raise PermissionError('test guard')
 if e in ('socket.connect','socket.bind'):raise PermissionError('network disabled')
sys.addaudithook(guard)
from pydantic_settings import BaseSettings
orig=BaseSettings.__init__
def pure(self,*a,**kw):kw['_env_file']=None;return orig(self,*a,**kw)
BaseSettings.__init__=pure
snap=rt/'regulations'/'regulations.snapshot'
assert hashlib.sha256(snap.read_bytes()).hexdigest()=='4837dffdfe13de0179636a259ab3146b78a64fdf412066c2ba3bebd4b74725c2'
with sqlite3.connect(snap.as_uri()+'?mode=ro&immutable=1',uri=True) as db:E=[json.loads(v) for v, in db.execute('select payload from evidence order by ordinal')]
import collections,sys,time,threading
from knowledge.regulations import desktop_turn as dt,related,search,bge
from pathlib import Path
f=Path('scripts/evaluation/fixtures/edd')
for n,sha in {"public60.json":"ef561956f523247889428f64c41974716298596c959f8ff542f26c9f4e71c42d","public_holdout8.json":"b263e3187350de8456f971206ac461ce18c25a84f933d9fb860f1b9b03adb4d4"}.items():assert hashlib.sha256((f/n).read_bytes()).hexdigest()==sha
spec=json.loads((f/'public60.json').read_bytes());extra=json.loads((f/'public_holdout8.json').read_bytes())
jobs=[(a[0]+'A',a[1],a[2]) for a in spec['cases']]+[(a[0]+'B',a[4],a[5]) for a in spec['cases']]+spec['anchors']+extra
scope=(f/'public_scope_2.json').read_bytes();assert hashlib.sha256(scope).hexdigest()=='8de07ae4082644d74ee89112f368acc84dde4b98efe088bb4b19bf7e8c2551e5'
jobs+=json.loads(scope)
order=list(dict.fromkeys(['R18A','R18B','R30A','M4A','M4B','V1','V2','D1','R27A','R27B']+[j[0] for j in jobs]))
if '--ids' in sys.argv:
 wanted=set(sys.argv[sys.argv.index('--ids')+1].split(','));order=[v for v in order if v in wanted]
idx={(v['title'],tuple(v['heading_path'])):i for i,v in enumerate(E)}
ctx=threading.local()
def wrap(obj,n,key):
 old=getattr(obj,n)
 def timed(*a,**kw):
  t=time.perf_counter()
  try:return old(*a,**kw)
  finally:
   ctx.d[key]=round(ctx.d.get(key,0)+time.perf_counter()-t,4)
 setattr(obj,n,timed)
for ob,n,k in [(related,'local_scores','rerank'),(search,'_rrf','rrf'),(search.HybridIndex,'prepare_sparse','bm25'),(bge.LocalBGE,'embed_query','bge'),(search.HybridIndex,'candidate_features','hybrid')]:wrap(ob,n,k)
allhit=0;hit3=0;count=0;groups=0;recalled=0;top1=0;mrr=0.;scope_checks={}
for k in order:
 id,q,g=next(r for r in jobs if r[0]==k)
 ctx.d={};tt=time.perf_counter();res=dt.PublicReply.lookup(q).evidence
 picks=[idx.get((c['title'],tuple(c['heading_path']))) for c in res.get('regulation_cards',())]
 if not g.startswith(('-','!')):
  required=set(map(int,g.split('+')));count+=1;covered=required.intersection(picks);recalled+=len(covered);groups+=len(required);hit3+=bool(covered);allhit+=required.issubset(picks)
  top1+=bool(picks and picks[0] in required);mrr+=next((1.0/j for j,v in enumerate(picks,1) if v in required),0.)
 if g.startswith('!'):
  expected='not_found' if g=='!no_substitute' else 'clarify'
  scope_checks[id]=(res['regulations_status']==expected and not picks)
 print('RANK',json.dumps([id,g,res['regulations_status'],picks,round(time.perf_counter()-tt,4),ctx.d],ensure_ascii=False),flush=True)
print('RECALL',json.dumps({'rows':len(order),'answerable':count,'top_1':top1,'any_at_3':hit3,'all_at_3':allhit,'mrr_at_3':round(mrr/count,5) if count else None,'groups_recalled':recalled,'required_groups':groups,'scope_checks':scope_checks}))
if count:
 assert hit3/count>=0.95 and allhit/count>=0.95 and all(scope_checks.values()),'EDD retrieval/scope threshold not met'
