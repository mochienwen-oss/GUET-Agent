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
from knowledge.regulations import dashscope_sai as s, contextual as ctx, public_history as ph
def cards(ii):
 return [{k:E[i][k] for k in ('title','text','heading_path')}|{'rank_group':'related' if j else 'primary','highlights':[]} for j,i in enumerate(ii)]
def check(q,ii,ans,quote,which):
 c=cards(ii);raw=json.dumps({'status':'answered','answer':ans,'citations':[{'source':which,'quote':quote}]},ensure_ascii=False)
 try:d,status=s.project_answer(raw,q,c);return status,d.text
 except Exception as e:return 'reject',str(e)
q='国家英语四级成绩认定表中，折算成满分的门槛是多少？'
print('CET GOOD',check(q,[328,358,327],'CET4成绩A≥567时，折算为满分100。','| CET4 | A≥567 | 100 |',1))
print('CET WRONG',check(q,[328,358,327],'CET4成绩A≥500时，折算为满分100。','| CET6 | A≥500 | 100 |',1))
q1='国内交换生靠双创讲座拿实践积分，听课次数的下限是多少？'
def conflict(q,ii):
 d={'regulation_cards':cards(ii),'regulations_status':'ok','text':'公开原文'}
 try:d=ctx.source_notes(d,question=q)
 except TypeError:d=ctx.source_notes(d)
 return d.get('source_conflict'),d.get('text')[:150]
print('UNRELATED',conflict(q1,[339,359,311]))
print('RELEVANT',conflict('计算机二级双创积分，正文表和例子写得一样吗？',[358,366]))
q2='不是问转学公示期，改问审核完成后转入学籍变更的工作日期限。'
previous='桂电同意转学后在哪儿公示、至少要多少个工作日？'
print('HIST',bool(ph.pair_from_answer(previous,'通过学校网站进行不少于5 个工作日的公示。',cards([390]))),ph.safe_current(q2,cards([392,390,393])))

assert check('国家英语四级成绩认定表中，折算成满分的门槛是多少？',[328],'CET4成绩A≥567时，折算为满分100。','| CET4 | A≥567 | 100 |',1)[0]=='ok'
assert check('国家英语四级成绩认定表中，折算成满分的门槛是多少？',[328],'CET4成绩A≥500时，折算为满分100。','| CET6 | A≥500 | 100 |',1)[0]=='reject'
assert conflict(q1,[339,359,311])[0] is not True
assert 'X3' in conflict('计算机二级双创积分，正文表和例子写得一样吗？',[358,366])[1] and 'X4' not in conflict('计算机二级双创积分，正文表和例子写得一样吗？',[358,366])[1]
assert ph.pair_from_answer(previous,'通过学校网站进行不少于5 个工作日的公示。',cards([390])) and ph.safe_current(q2,cards([392,390,393]))
from llm.business_response import projections
assert projections([('schedule','课表：\n- 2026-12-24，甲组图论实验，A101','verified')],())
assert not projections([('other','与本轮无关','verified')],())
assert not projections([('schedule','账号：synthetic-fixture','verified')],())
from conversations import desktop_context as cx
from knowledge.regulations import desktop_turn as dt
a='通过学校网站进行不少于5 个工作日的公示。'
proof=ph.pair_from_answer(previous,a,cards([390]))
logs=[{'id':1,'role':'user','content':previous,'meta':{}},
      {'id':2,'role':'assistant','content':a,'meta':{cx.SESSION_KEY:'fixture-a',ph.PAIR_KEY:proof}}]
prior,pending=ph.load(logs,'fixture-a')
assert len(pending)==1 and ph.latest_followup(q2,cards([392]),prior,pending)
assert not ph.load(logs,'fixture-b')[1] and ph.latest_followup(q2,cards([328]),prior,pending) is None
assert pending[0][1].question!=previous and previous not in str(pending[0][1].payload())
from knowledge.regulations.verified_claims import _overlap_claim
try:_overlap_claim('国家级科研训练结题排第十，正文两个分段各对应哪个分数？','不属于“10名及之后”分段。',cards([356]))
except ValueError:pass
else:raise AssertionError('rank ten is inclusive on both source intervals')
sc=conflict('第十名科研训练分值，原文表格的两个分段是否重叠？',[356])
assert sc[0] is True and '25' in sc[1] and '10' in sc[1]
print('CHECKS',13)
