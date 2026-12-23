"""Resolve factual claims against the exact source document, section and quoted positions."""
from dataclasses import dataclass
from hashlib import sha256
import re,unicodedata
def norm(s):return re.sub(r'\s+','',unicodedata.normalize('NFKC',s)).casefold()

def concept(s):
 t=norm(s)
 for rx,repl in ((r'(?:国家|全国|大学)?英语四级(?:考试)?|cet[-－]?4','cet4'),
                 (r'(?:国家|全国|大学)?英语六级(?:考试)?|cet[-－]?6','cet6'),
                 (r'院校','学校'),(r'差旅费|路费','旅费')):
  t=re.sub(rx,repl,t)
 return t

def _number(word):
    if word.isdigit():return int(word)
    digits={"零":0,"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9}
    if word in digits:return digits[word]
    if word.count("十")==1:
        left,right=word.split("十")
        if (not left or left in digits) and (not right or right in digits):return 10*digits.get(left,1)+digits.get(right,0)
    return None

def _overlap_claim(question,answer,cards):
    """Check explicit negation of a published inclusive rank range against the asked rank."""
    m=re.search(r"(?:排(?:名)?(?:第)?|第)([一二两三四五六七八九十\d]{1,3})(?:名|位|[，,。]|$)",question)
    if not m:return
    rank=_number(m[1])
    if rank is None:return
    published=norm(" ".join(c['text'] for c in cards))
    for v in re.finditer(r"(?:不属于|不在|不含(?:于)?|未落入)[「“\"']?(第?(\d+)(?:[-~至—–](\d+)名?|名?及(?:之后|以后|以上)))",norm(answer)):
        bounds=v.group(1)
        if bounds not in published:continue
        lo=int(v.group(2));hi=int(v.group(3)) if v.group(3) else None
        if rank>=lo and (hi is None or rank<=hi):raise ValueError("denied a published inclusive rank interval")

@dataclass(frozen=True)
class GroundedClaim:
 text:str
 evidence_ids:tuple[str,...]
 offsets:tuple[tuple[int,int,int],...]
 resolution:str

def _claim_links(answer,proof,anchors,spans):
 # Don't present a weak lexical guess as a separate proof. If a paraphrase
 # needs more than one citation or cannot be isolated, keep the complete
 # accepted answer with all verified evidence as one compound claim.
 def linked(s,idx,kind):
  return GroundedClaim(s,tuple(dict.fromkeys(anchors[j][0] for j in idx)),
    tuple(spans[j][:3] for j in idx),kind)
 pieces=[x.strip() for x in re.split(r'(?<=[。；;])',answer) if x.strip()]
 atomic=[]
 for s in pieces:
  needle=concept(s).strip('。；;，,')
  ids=[i for i,(_,near) in enumerate(proof) if len(needle)>=4 and needle in near]
  if len(ids)!=1:break
  atomic.append(linked(s,ids,'exact_statement'))
 else:
  if atomic:return tuple(atomic)
 return (linked(answer,range(len(spans)),'whole_answer'),)

def support(question,answer,cards,spans):
 _overlap_claim(question,answer,cards)
 from .public_evidence import _terms,_parts_of_speech
 from .policy_coverage import _COHORT
 target=re.split(r'[，,；;]\s*(?:不要谈|不讨论|不谈|不用回答|不必说|不问|不需要介绍)',question,maxsplit=1)[0]
 proof=[];claims=[]
 for i,a,b,quote in spans:
  body=cards[i]['text'];lo=max(body.rfind('\n',0,a),body.rfind('。',0,a))+1
  hi=min((x for x in (body.find('\n',b),body.find('。',b)) if x>=0),default=len(body))
  local=body[max(lo,a-96):min(hi+1,b+96)]
  proof.append((concept(quote),concept(local)))
  eid=sha256(('\n'.join([cards[i]['title'],*cards[i]['heading_path'],body])).encode()).hexdigest()
  claims.append((eid,a,b,quote))
 evidence=' '.join(x for x,_ in proof);near=' '.join(x for _,x in proof)
 q=concept(target);v=concept(answer)
 for subj in ('cet4','cet6'):
  if subj in q and ('cet6' if subj=='cet4' else 'cet4') not in q and subj not in near:
   raise ValueError('requested exam is not supported by the cited row')
 # A correctly copied neighbouring number is still wrong when attached to another exam.
 for subj in ('cet4','cet6'):
  if subj in q and ('cet6' if subj=='cet4' else 'cet4') not in q and re.search(r'满分|折算|门槛|换算',q):
   rows=' '.join(rhs for _,rhs in proof if subj in rhs)
   if rows:
    vals=re.findall(r'(?<![a-z\d])\d+(?:\.\d+)?',re.sub('cet[46]','',v))
    if any(not re.search(r'(?<!\d)'+re.escape(n)+r'(?!\d)',rows) for n in vals):
     raise ValueError('value absent from the requested exam row')
 if _COHORT.search(question) and re.search(r'退学|执行|适用',question) and not re.search(r'未(?:说明|明确|提及|写)|无法(?:确定|确认)|不能据此',answer):
  if not any(re.search(r'(?:19|20)\d{2}年(?:及之前|及之后|以前|以后)?入学',ctx) for _,ctx in proof):
   raise ValueError('cohort applicability not evidenced')
 # Focus terms distinguish similar objects; an exact clause can omit its subject
 # when the SAME sentence/table row names it (but not when a different row does).
 bodies=[concept(c['text']) for c in cards]
 terms=[t for t in _terms(target) if t not in {'部门','机构','对象','结果','时间','期限','条件','步骤','原文','正文','表格','门槛','满分','成绩','样例','示例','折算'} and
        any(concept(t) in b for b in bodies) and not all(concept(t) in b for b in bodies)]
 focus=[t for t in terms if _parts_of_speech().get(t,'').startswith('n')]
 if len(focus)==1 and concept(focus[0]) not in near and not any(x in q and x in near for x in ('cet4','cet6')):
  # Short form 原文“全国计算机等级考试二级考试” encompasses the student wording.
  shared={concept(t) for t in _terms(target) if len(t)>=2 and concept(t) in near and t not in {'规定','原文','问题','学生','课程','学校','条件'}}
  if len(shared)<2:raise ValueError('specific question object absent from cited context')
 return _claim_links(answer,proof,claims,spans)

def format_answer(question,answer,proof):
 wanted=re.search(r'[「“]([\u4e00-\u9fff]{1,6})[：:](?:部门|机构|时间段|时间)[」”]',question)
 if wanted:
  label=wanted[1];x=answer
  if label in ('审批','受理','裁决'):
   names=re.findall(r'(?:校团委|(?:学院|学校|教务处|学生工作处|国际合作与交流处)[\u4e00-\u9fff]{0,12}?(?:委员会|主管领导|教务科|管理科)|教务处|教务科)',x)
   names=[n for n in names if n in proof]
   if names:return label+'：'+max(names,key=len)
  else:
   when=re.search(r'选课开始前[\u4e00-\u9fff\d]{1,4}周至(?:该学期)?选课结束',x)
   if when and when[0] in proof:return label+'：'+when[0]
 if ('材料一、材料二' in question or '顿号分开' in question) and '证明' in answer:
  names=re.findall(r'保留[\u4e00-\u9fff]{1,5}?证明书|退役证明|(?:学校)?录取通知书',answer)
  if len(names)>=2 and all(n in proof for n in names):return '、'.join(dict.fromkeys(names))
 return answer
