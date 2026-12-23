import sys,os,json,time,sqlite3,re,hashlib
from pathlib import Path
root=Path.cwd();rt=Path(os.environ.get('GUET_EDD_RUNTIME',r'D:\guet-agent-campus-mfa\release\0.9.22\Campus-RAG-Windows\runtime'))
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
with sqlite3.connect(snap.as_uri()+'?mode=ro&immutable=1',uri=True) as db:E=[json.loads(v) for v, in db.execute('select payload from evidence order by ordinal')]
from knowledge.regulations import policy_coverage as pc
from collections import Counter
rows=[{**r,**pc.revision_metadata(r)} for r in E];pc.annotate_revisions(rows)
reg={r['revision_id']:r for r in rows};notes=sum(len(v['supersedes_references']) for v in reg.values())
print('META',len(rows),len(reg),len({r['document_family_id'] for r in rows}),notes,sum(bool(v['effective_from']) for v in reg.values()),sum(bool(v['supersedes']) for v in reg.values()),sum(bool(v['applicable_scope']) for v in reg.values()))
v=rows[526];print('529EDGE',[(k['title'],k['document_number'],k['revision_id']) for k in v['supersedes_references']],v['effective_from'],v['effective_to'])
by={r['section_id']:r for r in rows}
assert all(by[e['section_id']]['text'][e['start']:e['end']]==e['quote'] for v in reg.values() for e in v['supersedes_references'])
def row(title,number,version,text):return dict(title=title,document_number=number,revision_id=version,section_id=version,text=text,issue_date='2020-01-01')
z=pc.annotate_revisions([row('合成旧办法','桂电教〔2020〕1号','v1','有关安排。'),row('合成新办法','桂电教〔2023〕2号','v2','本办法自2023年9月1日起施行。原《合成旧办法》（桂电教〔2020〕1号）同时废止。')])
assert z[0]['effective_to']=='2023-09-01' and z[0]['effective_from'] is None and z[1]['supersedes']==('v1',) and z[1]['effective_from']=='2023-09-01'
print('SYNTHETIC',z[0]['effective_to'],z[1]['supersedes'])

sys.path.insert(0,str(root/'scripts/evaluation'))
from edd_business_grader import check
case=('A01','A','查一下明天的课表','S','甲组图论实验,A101,2026-12-24',200,'')
text='2026-12-24，甲组图论实验，A101'
def evt(uid=1,day='2026-12-24',shown=text,done=True):
 return [200,done,shown,[('schedule',uid,{'start_date':day,'refresh':False})],[('A','schedule')],[]]
assert all(check(case,'S',evt()).values())
for action,event in [('ST',evt()),('S',evt(uid=2)),('S',evt(day='2026-12-25')),('S',evt(shown='乙组记录')),('S',evt(done=False))]:
 assert not all(check(case,action,event).values())
from knowledge.regulations import related,dashscope_sai as ss
card={k:E[390][k] for k in ('title','text','heading_path')}
q='桂电转学公示期至少几个工作日？'
assert related._public_cache_scope(q,[card])==ss.APPROVED_SNAPSHOT
assert related._public_cache_scope('查一下我的课表',[card]) is None
assert related._public_cache_scope(q,[{**card,'text':'另一个章节'}]) is None
from conversations.business_plan import compile_reads
from datetime import date
for wording in ('别查今天的课表，查看明天的课表','查今天的课表和明天的课表，今天的课表别查'):
 p=compile_reads(wording,None,date(2026,12,23));assert len(p.tasks)==1 and p.tasks[0].arguments.course.start_date=='2026-12-24'
print('GRADER 1 good, 5 distinct bad; CACHE 3/3; NEGATION 2/2')
